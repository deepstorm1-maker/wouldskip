"""Local command line for shadow runs."""

import json
import os
import sqlite3
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from . import __version__
from .followup import followup, read_previous, scope_key, show_followup


def show(result):
    print(f"\nWouldSkip   {result['verdict']}")
    if result["problems"]:
        print(
            "  Omitted failure count unavailable. Raw phase reports are in last.json."
        )
        for reason in result["problems"]:
            print("  " + reason)
        show_followup(result["followup"])
        return
    print(
        f"  Full run {result['total']}  |  would run {result['selected']}  |  would omit {result['omitted']}"
    )
    outside = len(result["missed"])
    print(
        f"  CURRENT plan | failing test IDs in plan {result['in_plan_failures']} | outside {outside}"
    )
    if outside:
        print("  Only the full suite ran. Independent defect count unknown.")
    for node in result["missed"][:10]:
        print(f"  OUTSIDE  {node}")
    print(
        f"  Pytest {result['pytest_seconds']:.3f}s  |  omitted test phases {result['omitted_phase_seconds']:.3f}s"
    )
    print("  Phase durations include fixtures. Actual wall time saved is unknown.")
    show_followup(result["followup"])
    if result["cold"]:
        print("  First run. Keep the state directory and repeat after an edit.")


def write_last(folder, record, name="last"):
    tmp = folder / (name + ".tmp")
    tmp.write_text(
        json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    tmp.replace(folder / (name + ".json"))


def run(args, folder):
    import pytest

    from .audit import Audit

    database = folder / ".testmondata"
    cold = not database.exists()
    plugin = Audit()
    cwd = Path.cwd()
    addopts = os.getenv("PYTEST_ADDOPTS", "")
    baseline = read_previous(folder)
    stamp = datetime.now(UTC).isoformat()
    write_last(
        folder, {"schema": 2, "verdict": "INCOMPLETE", "started": stamp, "missed": None}
    )
    previous = os.environ.get("TESTMON_DATAFILE")
    os.environ["TESTMON_DATAFILE"] = str(database)
    try:
        start = time.perf_counter()
        code = int(pytest.main(["--testmon-noselect", *args], plugins=[plugin]))
        elapsed = time.perf_counter() - start
    finally:
        if previous is None:
            os.environ.pop("TESTMON_DATAFILE", None)
        else:
            os.environ["TESTMON_DATAFILE"] = previous
    result = plugin.finish(code, elapsed, cold)
    result.update(
        started=stamp, wouldskip=__version__, pytest=pytest.__version__, testmon="2.4.2"
    )
    result["scope_key"] = scope_key(args, plugin.root, cwd, addopts)
    count = None if result["missed"] is None else len(result["missed"])
    result["in_plan_failures"] = None if count is None else result["failures"] - count
    result["followup"] = followup(baseline, result)
    write_last(folder, result)
    summary = {
        k: v
        for k, v in result.items()
        if k not in ("tests", "problems", "missed", "scope_key", "followup")
    }
    summary["missed_count"] = count
    with (folder / "history.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(summary, allow_nan=False) + "\n")
    show(result)
    print(f"  Details  {folder / 'last.json'}")
    return code or (2 if plugin.problems else 0)


def history(folder):
    records = [
        json.loads(line)
        for line in (folder / "history.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    print("UTC start             Full    Plan  Outside   Verdict")
    for row in records[-20:]:
        # v1 saved raw counts even for ambiguous fixture failures.
        n = None if row["verdict"] == "INCOMPLETE" else row.get("missed_count")
        print(
            f"{row['started'][:19]} {row['total']:6} {row['selected']:7} {str(n) if n is not None else '?':>8}   {row['verdict']}"
        )
    print("Outside counts failing test IDs. ? means unavailable.")
    print("Last 20 runs at most. Incomplete runs cannot support a comparison.")
    return 0


def main():
    args = sys.argv[1:]
    folder = Path(os.getenv("WOULDSKIP_DIR") or ".wouldskip").resolve()
    try:
        if args[:1] in (["run"], ["measure"]):
            from .measure import measure

            if version("pytest-testmon") != "2.4.2":
                raise ValueError("Install pytest-testmon 2.4.2 for this adapter.")
            if folder == Path.cwd() or folder in Path.cwd().parents:
                raise ValueError(
                    "Choose a dedicated state directory outside the project root or below it."
                )
            folder.mkdir(parents=True, exist_ok=True)
            marker = folder / ".wouldskip-state"
            if not marker.exists():
                if any(folder.iterdir()):
                    raise ValueError(
                        f"Choose an empty WOULDSKIP_DIR. Refusing to modify {folder}"
                    )
                marker.touch(exist_ok=False)
                (folder / ".gitignore").write_text("*\n", encoding="utf-8")
            lock = folder / "running.lock"
            lock.touch(exist_ok=False)
            try:
                action = run if args[0] == "run" else measure
                return action(args[1:], folder)
            finally:
                lock.unlink(missing_ok=True)
        if args == ["history"]:
            return history(folder)
        if args == ["demo"]:
            from .demo import demo

            return demo()
        if args == ["--version"]:
            print(__version__)
            return 0
    except (OSError, ValueError, ImportError, sqlite3.Error) as error:
        print(f"WouldSkip: {error}", file=sys.stderr)
        return 2
    print(
        "wouldskip demo | run [pytest arguments] | measure [pytest arguments] | history | --version"
    )
    return 0 if args in (["--help"], ["-h"], []) else 2
