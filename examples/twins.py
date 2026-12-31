"""Reproduce two indistinguishable test selections, then fix input A in both.

Run with a Python environment containing WouldSkip. Prints JSON on success.
All edits are confined to two disposable pytest projects.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FIXTURE = """from pathlib import Path
import pytest

@pytest.fixture(scope="session")
def flags():
    return tuple(Path(name).read_text() == "good" for name in ("A.txt", "B.txt"))
"""
OLD = """import pytest

@pytest.mark.parametrize("index", range(10))
def test_both(flags, index):
    ready = all(flags)
    assert ready
"""
NEW = """def test_a(flags):
    assert flags[0]
"""
PREVIOUS = {f"test_old.py::test_both[{i}]" for i in range(10)}
VISIBLE = "test_new.py::test_a"


def snapshot(report):
    """Match outcomes by ID, including phases, independently of order and time."""
    assert not report["problems"]
    rows = {r["id"]: (r["outcome"], r["phases"]) for r in report["tests"]}
    assert len(rows) == report["total"] == len(report["tests"])
    return rows


def replay(root, break_b):
    state = root / ".wouldskip"
    env = dict(
        os.environ,
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="testmon.pytest_testmon",
        PYTEST_ADDOPTS="",
        WOULDSKIP_DIR=str(state),
    )

    def invoke(verb, expected):
        command = (
            ["pytest", "--no-testmon"] if verb == "control" else ["wouldskip", verb]
        )
        proc = subprocess.run(
            [sys.executable, "-m", *command, "-q", "--tb=no"],
            check=False,
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert proc.returncode == expected, (verb, proc.stdout, proc.stderr)
        if verb == "control":
            assert "11 passed" in proc.stdout, proc.stdout
            return
        file = "pair.json" if verb == "measure" else "last.json"
        return json.loads((state / file).read_text(encoding="utf-8"))

    def write(name, text):
        (root / name).write_text(text, encoding="utf-8")

    write("pytest.ini", "[pytest]\n")
    write("conftest.py", FIXTURE)
    write("test_old.py", OLD)
    write("A.txt", "good")
    write("B.txt", "good")
    baseline = snapshot(invoke("run", 0))
    assert baseline.keys() == PREVIOUS and all(
        x[0] == "passed" for x in baseline.values()
    )

    write("A.txt", "bad")
    if break_b:
        write("B.txt", "bad")
    write("test_new.py", NEW)
    pair = invoke("measure", 1)
    audit = invoke("run", 1)
    full, subset = snapshot(pair["full"]), snapshot(pair["subset"])
    assert full == snapshot(audit) and full.keys() == PREVIOUS | {VISIBLE}
    assert subset == {VISIBLE: full[VISIBLE]}
    assert all(
        x == ("failed", {"setup": "passed", "call": "failed", "teardown": "passed"})
        for x in full.values()
    )
    assert pair["full"]["pytest_exit"] == pair["subset"]["pytest_exit"] == 1
    assert set(pair["missed"]) == set(audit["missed"]) == PREVIOUS
    plan = {r["id"]: (r["selected"], r["reason"]) for r in audit["tests"]}
    assert {node for node, (selected, _) in plan.items() if selected} == subset.keys()

    # Freeze membership at the first failing revision. Testmon can change its
    # selection on the next run because the old tests have just failed.
    write("A.txt", "good")
    next_run = invoke("run", int(break_b))
    after = snapshot(next_run)
    assert after.keys() == full.keys() and after[VISIBLE][0] == "passed"
    expected = "failed" if break_b else "passed"
    assert all(after[node][0] == expected for node in PREVIOUS)
    remaining = sum(after[node][0] == "failed" for node in PREVIOUS)
    info = next_run.get("followup")
    if next_run["schema"] >= 2:
        assert info["status"] == "OBSERVED"
        assert info["selected_failed_before"] == info["selected_passing_now"] == 1
        assert info["outside_failed_before"] == 10
        assert set(info["outside_failing_now"]) == (PREVIOUS if break_b else set())
    if break_b:
        write("B.txt", "good")
    invoke("control", 0)
    return (full, subset, plan), {
        "wouldskip": audit["wouldskip"],
        "pytest": audit["pytest"],
        "testmon": audit["testmon"],
        "baseline_passed": len(baseline),
        "full_failed": len(full),
        "selected_failed": len(subset),
        "full_exit": pair["full"]["pytest_exit"],
        "subset_exit": pair["subset"]["pytest_exit"],
        "omitted_failed": len(pair["missed"]),
        "after_fixing_A": {
            "followup": info,
            "current_selection_count": next_run["selected"],
            "previous_selected_passed": after[VISIBLE][0] == "passed",
            "previous_omitted_still_failed": remaining,
        },
        "all_good_plain_pytest_passed": 11,
    }


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions to check this experiment.")
    results = {}
    observations = []
    for case, break_b in [("A_only", False), ("A_and_B", True)]:
        with tempfile.TemporaryDirectory() as work:
            observed, results[case] = replay(Path(work), break_b)
            observations.append(observed)
    assert observations[0] == observations[1]
    results["same_ids_phases_outcomes_and_plan_before_repair"] = True
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
