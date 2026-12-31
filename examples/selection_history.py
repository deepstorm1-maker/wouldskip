"""What if the team only ran pytest --testmon after a passing baseline?

Run with the same packaging archive as packaging53.py. This independent control
never loads WouldSkip. A single database follows the real selection over time.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest
from packaging53 import FOCUSED, NEW_TEST, ORIGINAL, SDIST_HASH


def worker(mode):
    rows = {}
    chosen_modes = []

    class Recorder:
        def pytest_sessionstart(self, session):
            chosen_modes.append(session.config.testmon_config.select)

        def pytest_runtest_logreport(self, report):
            rows.setdefault(report.nodeid, {})[report.when] = report.outcome

    scope = (
        [ORIGINAL]
        if mode == "target"
        else ["tests/test_metadata.py", "tests/test_focused.py"]
    )
    code = pytest.main(
        [
            "--testmon" if mode == "select" else "--no-testmon",
            "-q",
            "--tb=no",
            "-o",
            "addopts=",
            *scope,
        ],
        plugins=[Recorder()],
    )
    assert chosen_modes == [mode == "select"]
    assert rows and all(
        r.get("setup") == r.get("teardown") == "passed"
        and r.get("call") in ("failed", "passed")
        for r in rows.values()
    )
    failed = sorted(k for k, r in rows.items() if r["call"] == "failed")
    assert int(code) == int(bool(failed))
    print(
        "RESULT "
        + json.dumps(
            {
                "exit": int(code),
                "tests": len(rows),
                "failed": failed,
                "ran_focused": FOCUSED in rows,
                "ran_original": ORIGINAL in rows,
            }
        )
    )
    return int(code)


def replay(root, both):
    env = dict(
        os.environ,
        PYTHONPATH="src",
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="testmon.pytest_testmon",
        PYTEST_ADDOPTS="",
        TESTMON_DATAFILE=str(root / ".testmondata"),
    )

    def run(mode):
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", mode],
            env=env,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode not in (0, 1) or "RESULT " not in proc.stdout:
            raise RuntimeError((proc.stdout[-600:], proc.stderr[-600:]))
        report = json.loads(proc.stdout.rsplit("RESULT ", 1)[1])
        assert report["exit"] == proc.returncode
        return report

    extra = root / "tests/test_focused.py"
    extra.write_text("", encoding="utf-8")
    initial = run("select")
    assert initial["tests"] == 348 and not initial["failed"]
    fixture = root / "tests/metadata/everything.metadata"
    pristine = fixture.read_bytes()
    restored = (
        pristine.replace(b"Platform: RareDOS", b"Platform: OtherOS")
        if both
        else pristine
    )
    fixture.write_bytes(restored.replace(b"Version: 1.0a2", b"Version: 1.0a3"))
    extra.write_text(NEW_TEST, encoding="utf-8")
    broken = run("select")
    assert broken["failed"] == [FOCUSED] and broken["tests"] == 1
    fixture.write_bytes(restored)
    after = run("select")
    # This additional check is chosen up front from the first full audit in
    # packaging53.py. It is not discoverable from the selection-only history.
    targeted = run("target")
    assert targeted["tests"] == 1 and targeted["ran_original"]
    reference = run("plain")
    assert targeted["failed"] == reference["failed"]
    assert reference["tests"] == 349
    assert reference["failed"] == ([ORIGINAL] if both else [])
    return {
        "passing_baseline": initial,
        "broken_selection": broken,
        "selection_after_version_fix": after,
        "full_after_version_fix": reference,
        "targeted_previous_omission": targeted,
    }


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions to check this experiment.")
    if sys.argv[1:2] == ["--worker"]:
        raise SystemExit(worker(sys.argv[2]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    archive = parser.parse_args().archive
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SDIST_HASH:
        raise ValueError("Expected the packaging 26.4 source release")
    results = {}
    for trial, both in (("version_only", False), ("version_and_platform", True)):
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(archive) as source:
                source.extractall(tmp, filter="data")
            results[trial] = replay(Path(tmp) / "packaging-26.4", both)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
