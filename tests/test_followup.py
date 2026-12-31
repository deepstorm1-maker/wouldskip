"""Follow-up evidence is local to one comparable pair of complete full runs."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from wouldskip.followup import followup
from wouldskip.measure import compare


def row(name, chosen, outcome):
    return {
        "id": name,
        "selected": chosen,
        "outcome": outcome,
        "phases": {"setup": "passed", "call": outcome, "teardown": "passed"},
    }


class Comparison(unittest.TestCase):
    def setUp(self):
        self.old = {
            "schema": 2,
            "started": "first",
            "scope_key": "scope",
            "cold": False,
            "problems": [],
            "pytest": "9",
            "testmon": "2",
            "wouldskip": "alpha",
            "verdict": "SOME_FAILURES_MISSED",
            "missed": ["b"],
            "failures": 2,
            "tests": [row("a", True, "failed"), row("b", False, "failed")],
        }
        self.new = dict(
            self.old,
            tests=[row("b", True, "failed"), row("a", True, "passed")],
            started="second",
            missed=[],
            failures=1,
            verdict="NO_OMISSIONS",
        )

    def test_group_by_previous_plan_even_if_everything_selected_now(self):
        info = followup(self.old, self.new)
        self.assertEqual(info["status"], "OBSERVED")
        self.assertEqual(info["selected_passing_now"], 1)
        self.assertEqual(info["outside_failing_now"], ["b"])
        self.assertEqual(self.new["missed"], [])

    def test_original_selected_still_failing(self):
        state = followup(self.old, self.old)
        self.assertEqual(state["selected_passing_now"], 0)
        self.assertEqual(state["outside_failing_now"], ["b"])

    def test_skip_xfail_subtest_or_fixture_never_counts_as_resolved(self):
        for kind in ("skipped", "xpassed", "xfailed", "subtests", "setup", "teardown"):
            with self.subTest(kind=kind):
                current = deepcopy(self.new)
                test = current["tests"][1]
                if kind == "subtests":
                    test[kind] = {"total": 1, "failed": 0}
                elif kind in ("setup", "teardown"):
                    test["phases"][kind] = "failed"
                    test["outcome"] = "failed"
                else:
                    test["outcome"] = test["phases"]["call"] = kind
                self.assertEqual(followup(self.old, current)["status"], "UNAVAILABLE")

    def test_scope_and_integrity_guards(self):
        for update in (
            {"scope_key": "other"},
            {"cold": True},
            {"pytest": "8"},
            {"verdict": "INCOMPLETE"},
            {"tests": [row("b", True, "passed")]},
        ):
            self.assertEqual(
                followup(self.old, dict(self.new, **update))["status"], "UNAVAILABLE"
            )
        for update in (
            {"schema": 1},
            {"missed": ["a"]},
            {"tests": [{}]},
            {"tests": self.old["tests"] * 2},
            {"failures": 3},
        ):
            self.assertEqual(
                followup(dict(self.old, **update), self.new)["status"], "UNAVAILABLE"
            )

    def test_bad_previous_timestamp_cannot_break_the_next_json_report(self):
        for stamp in (None, "", [], json.loads("1e309")):
            with self.subTest(stamp=stamp):
                result = followup(dict(self.old, started=stamp), self.new)
                self.assertEqual(result["status"], "UNAVAILABLE")
                json.dumps(result, allow_nan=False)

    def test_incomplete_measurement_masks_count(self):
        subset = {
            "tests": [],
            "problems": ["ambiguous"],
            "pytest_exit": 0,
            "wall_seconds": 1,
        }
        full = dict(subset, tests=self.old["tests"], problems=[], pytest_exit=1)
        pair = compare(full, subset)
        self.assertEqual(pair["verdict"], "INCOMPLETE")
        self.assertIsNone(pair["missed"])


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.state = self.path / ".wouldskip"
        self.data = self.path / "value"
        self.data.write_text("good")
        (self.path / "pytest.ini").write_text("[pytest]\n")
        (self.path / "test_old.py").write_text("""import pytest
@pytest.mark.parametrize("i", range(10))
def test_item(shared,i):
    assert shared == "good"
""")
        (self.path / "conftest.py").write_text("""from pathlib import Path
import pytest
@pytest.fixture(scope="session")
def shared():
    with Path("starts").open("a") as out:
        out.write("1")
    value=Path("value").read_text()
    if value == "error":
        raise RuntimeError("shared failure")
    return value
""")

    def cli(self, *args, status=0):
        proc = subprocess.run(
            [sys.executable, "-m", "wouldskip", *args],
            cwd=self.path,
            check=False,
            text=True,
            capture_output=True,
            timeout=90,
            env=dict(
                os.environ,
                PYTHONPATH=str(Path(__file__).resolve().parents[1]),
                PYTHONDONTWRITEBYTECODE="1",
                PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                PYTEST_ADDOPTS="",
                PYTEST_PLUGINS="testmon.pytest_testmon",
                WOULDSKIP_DIR="",
            ),
        )
        self.assertEqual(proc.returncode, status, (proc.stdout, proc.stderr))
        return proc.stdout

    def last(self):
        return json.loads((self.state / "last.json").read_text(encoding="utf-8"))

    def test_fixture_error_masks_raw_counts_in_both_history_formats(self):
        self.cli("run", "-q")
        self.data.write_text("error")
        out = self.cli("run", "-q", status=1)
        self.assertIn("INCOMPLETE", out)
        self.assertNotIn("  OUTSIDE  ", out)
        r = self.last()
        self.assertIsNone(r["missed"])
        self.assertIsNone(r["in_plan_failures"])
        self.assertEqual(r["failures"], 10)
        self.assertTrue(all(t["phases"]["setup"] == "failed" for t in r["tests"]))
        self.assertEqual((self.path / "starts").read_text(), "11")
        hist = self.state / "history.jsonl"
        prior = json.loads(hist.read_text(encoding="utf-8").splitlines()[-1])
        self.assertIsNone(prior["missed_count"])
        prior.update(schema=1, missed_count=10)
        with hist.open("a", encoding="utf-8") as file:
            print(json.dumps(prior), file=file)
        lines = [
            s.split()
            for s in self.cli("history").splitlines()
            if s.endswith("INCOMPLETE")
        ]
        self.assertEqual([s[-2] for s in lines], ["?", "?"])

    def test_followup_reuses_only_requested_full_runs(self):
        self.cli("run", "-q")
        self.data.write_text("bad")
        (self.path / "test_new.py").write_text(
            "def test_a(shared): assert shared == 'good'\n"
        )
        self.cli("run", "-q", status=1)
        self.assertEqual(self.last()["in_plan_failures"], 1)
        self.assertEqual(len(self.last()["missed"]), 10)
        self.data.write_text("good")
        out = self.cli("run", "-q")
        self.assertIn("0/10 fail now", out)
        info = self.last()["followup"]
        self.assertEqual(info["outside_failing_now"], [])
        self.assertEqual(info["selected_passing_now"], 1)
        self.assertEqual((self.path / "starts").read_text(), "111")
        self.assertNotIn("test_old", (self.state / "history.jsonl").read_text())

    def test_test_side_effect_cannot_rewrite_invocation_scope(self):
        path = self.path / "test_side_effect.py"
        path.write_text("def test_options(): pass\n")
        self.cli("run", "-q")
        key = self.last()["scope_key"]
        path.write_text(
            "import os\ndef test_options():\n    os.environ['PYTEST_ADDOPTS'] = '-v'\n"
        )
        self.cli("run", "-q")
        self.assertEqual(self.last()["scope_key"], key)

    def test_unreadable_previous_report_does_not_block_tests(self):
        self.cli("run", "-q")
        (self.state / "last.json").write_text("{")
        self.cli("run", "-q")
        self.assertIsNone(self.last()["followup"])


if __name__ == "__main__":
    unittest.main()
