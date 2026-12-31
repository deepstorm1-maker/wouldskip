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


def show(result):
    print(f"\nWouldSkip   {result['verdict']}")
    if result["problems"]:
        for reason in result["problems"]:
            print("  " + reason)
        return
    print(
        f"  Full run {result['total']}  |  would run {result['selected']}  |  would omit {result['omitted']}"
    )
    print(
        f"  Failures {result['failures']}  |  outside the plan {len(result['missed'])}"
    )
    for node in result["missed"][:10]:
        print(f"  MISS  {node}")
    print(
        f"  Pytest {result['pytest_seconds']:.3f}s  |  omitted test phases {result['omitted_phase_seconds']:.3f}s"
    )
    print("  Phase durations include fixtures. Actual wall time saved is unknown.")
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
    stamp = datetime.now(UTC).isoformat()
    write_last(folder, {"schema": 1, "verdict": "INCOMPLETE", "started": stamp})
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
    write_last(folder, result)
    summary = {
        k: v for k, v in result.items() if k not in ("tests", "problems", "missed")
    }
    summary["missed_count"] = len(result["missed"])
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
    print("UTC start             Full    Plan  Missed   Verdict")
    for row in records[-20:]:
        print(
            f"{row['started'][:19]} {row['total']:6} {row['selected']:7} {row['missed_count']:7}   {row['verdict']}"
        )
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
