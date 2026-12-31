"""Read-only observer for local pytest-testmon 2.4.2. Never replaces session.items."""

from importlib.metadata import version

import pytest

try:
    from _pytest.subtests import SubtestReport
except ImportError:  # pytest 8 has no native subtests
    SubtestReport = ()


class Audit:
    def __init__(self, mode="audit"):
        self.mode = mode
        self.items = {}
        self.problems = []
        self.ready = False
        self.root = None
        self.explicitly_included = set()

    @pytest.hookimpl(tryfirst=True)
    def pytest_configure(self, config):
        opts = config.option
        incompatible = {
            "parallel workers": getattr(opts, "numprocesses", None)
            or getattr(opts, "dist", "no") != "no",
            "collection only": opts.collectonly,
            "filtered collection": opts.keyword
            or opts.markexpr
            or getattr(opts, "lf", False)
            or getattr(opts, "deselect", [])
            or getattr(opts, "stepwise", False)
            or any("::" in str(arg) for arg in config.args),
            "tmnet": getattr(opts, "tmnet", False) or getattr(config, "tmnet", None),
            "testmon override": (
                getattr(opts, "testmon_forceselect", False)
                or getattr(opts, "testmon_nocollect", False)
                or (self.mode != "plain" and getattr(opts, "no-testmon", False))
            ),
        }
        for name, enabled in incompatible.items():
            if enabled:
                raise pytest.UsageError(
                    f"WouldSkip requires a full serial run. Disable {name}."
                )

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self, session):
        self.root = session.config.rootpath
        conf = getattr(session.config, "testmon_config", None)
        expected = {
            "audit": (False, True),
            "plain": (False, False),
            "subset": (True, True),
        }
        if not conf or (conf.select, conf.collect) != expected[self.mode] or conf.tmnet:
            raise pytest.UsageError(f"Unexpected testmon settings in {self.mode} run.")

    def pytest_deselected(self, items):
        if items and self.mode != "subset":
            self.problems.append("another plugin deselected tests")

    def pytest_collectreport(self, report):
        if report.failed or report.skipped:
            self.problems.append("incomplete collection: " + report.nodeid)

    @pytest.hookimpl(wrapper=True)
    def pytest_ignore_collect(self, collection_path, config):
        result = yield
        if result is False:
            self.explicitly_included.add(collection_path)
        return result

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):
        collected = {item.nodeid for item in items}
        result = yield
        if self.mode != "subset" and collected != {item.nodeid for item in items}:
            self.problems.append("the test list changed after collection")
        return result

    def pytest_collection_finish(self, session):
        sel = None
        if self.mode == "audit":
            sel = session.config.pluginmanager.get_plugin("TestmonSelect")
            if not sel or version("pytest-testmon") != "2.4.2":
                self.problems.append("expected the pytest-testmon 2.4.2 selector")
                return
            if sel.checked_files or sel.unlisted_files:
                self.problems.append("remote plans are unsupported")
                return
        # The local selector skips whole stable files before collection, then
        # stable node IDs in the remaining files. Capture this before reports
        # update the dependency database. No tests are removed here.
        for item in session.items:
            node = item.nodeid
            if node in self.items:
                self.problems.append("duplicate node ID: " + node)
            # Pytest bypasses pytest_ignore_collect for explicitly named files.
            # Their newly parametrized nodes can still be selected by name.
            by_file = (
                sel is not None
                and not session.isinitpath(item.path)
                and node.split("::", 1)[0] in sel.deselected_files
            )
            by_name = sel is not None and node in sel.deselected_tests
            if by_file and not by_name and item.path in self.explicitly_included:
                self.problems.append("custom file selection: " + node)
            self.items[node] = {
                "id": node,
                "selected": not (by_file or by_name),
                "reason": "stable file"
                if by_file
                else "stable test"
                if by_name
                else "selected",
                "phases": {},
                "seconds": 0.0,
            }
        # The noselect hook records the stable count among collected items.
        if (
            sel is not None
            and sum(i in sel.deselected_tests for i in self.items) != sel._deselected
        ):
            self.problems.append("testmon selection count disagrees")
        self.ready = True

    def pytest_runtest_logreport(self, report):
        row = self.items.get(report.nodeid)
        if row is None:
            self.problems.append("unmatched test report: " + report.nodeid)
            return
        if isinstance(report, SubtestReport):
            # The containing call already includes this time. Testmon selects
            # the parent node as a whole, even for multiple failing subtests.
            counts = row.setdefault("subtests", {"total": 0, "failed": 0})
            counts["total"] += 1
            counts["failed"] += int(report.failed)
            return
        phases = row["phases"]
        if report.when in phases or report.outcome not in {
            "passed",
            "failed",
            "skipped",
        }:
            self.problems.append("ambiguous test report: " + report.nodeid)
        outcome = report.outcome
        if hasattr(report, "wasxfail") and not report.failed:
            outcome = "xfailed" if report.skipped else "xpassed"
        phases[report.when] = outcome
        row["seconds"] += report.duration

    def finish(self, code, elapsed, cold):
        if (
            not self.ready
            or (not self.items and self.mode != "subset")
            or code not in (0, 1)
        ):
            self.problems.append(f"no complete run (pytest exit {code})")
        rows = list(self.items.values())
        for row in rows:
            phases = row["phases"]
            required = {"setup", "teardown"}
            if phases.get("setup") == "passed":
                required.add("call")
            if set(phases) != required:
                self.problems.append("missing or unexpected phases: " + row["id"])
            row["outcome"] = next(
                (
                    out
                    for out in ("failed", "xfailed", "skipped", "xpassed", "passed")
                    if out in phases.values()
                ),
                "unknown",
            )
            if row.get("subtests", {}).get("failed"):
                row["outcome"] = "failed"
            row["seconds"] = round(row["seconds"], 9)
        bad = [row for row in rows if row["outcome"] == "failed"]
        if code in (0, 1) and bool(bad) != (code == 1):
            self.problems.append("test outcomes disagree with pytest exit")
        omitted = [row for row in rows if not row["selected"]]
        # A shared fixture can move from one node to another under selection.
        if omitted or self.mode != "audit":
            for row in bad:
                if any(
                    row["phases"].get(phase) == "failed"
                    for phase in ("setup", "teardown")
                ):
                    self.problems.append(
                        "fixture failure cannot be attributed: " + row["id"]
                    )
        missed = [row["id"] for row in bad if not row["selected"]]
        kept = len(rows) - len(omitted)
        if self.problems:
            verdict = "INCOMPLETE"
        elif missed and not kept:
            verdict = "EMPTY_PLAN_MISSES_FAILURES"
        elif missed and len(missed) == len(bad):
            verdict = "ALL_FAILURES_MISSED"
        elif missed:
            verdict = "SOME_FAILURES_MISSED"
        elif not omitted:
            verdict = "NO_OMISSIONS"
        elif not kept:
            verdict = "EMPTY_PLAN"
        else:
            verdict = "NO_OBSERVED_MISS"
        return {
            "schema": 2,
            "verdict": verdict,
            "cold": cold,
            "pytest_exit": code,
            "pytest_seconds": round(elapsed, 6),
            "total": len(rows),
            "selected": kept,
            "omitted": len(omitted),
            "failures": len(bad),
            "missed": None if self.problems else missed,
            "omitted_phase_seconds": round(sum(r["seconds"] for r in omitted), 6),
            "problems": self.problems[:5],
            "tests": rows,
        }
