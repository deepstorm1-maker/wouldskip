"""Controlled replay on an unmodified packaging test plus a local version check.

Run with Python 3.12 and WouldSkip installed. Pass packaging-26.4.tar.gz as
the only argument. Each trial runs in a newly extracted disposable copy.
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

SDIST_HASH = "c4b671c41ddb9bf26e543c37723610d28fb6bf7affc4da17cf048d419d2c062a"
ORIGINAL = "tests/test_metadata.py::TestRawMetadata::test_complete"
FOCUSED = "tests/test_focused.py::test_fixture_version"
NEW_TEST = """from pathlib import Path
from packaging import metadata


def test_fixture_version():
    path = Path(__file__).parent / "metadata" / "everything.metadata"
    raw, _ = metadata.parse_email(path.read_text(encoding="utf-8"))
    assert raw["version"] == "1.0a2"
"""


def replay(root, second_change):
    env = dict(
        os.environ,
        PYTHONPATH="src",
        PYTHONDONTWRITEBYTECODE="1",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_ADDOPTS="",
        PYTEST_PLUGINS="testmon.pytest_testmon",
        WOULDSKIP_DIR="",
    )
    scope = ["tests/test_metadata.py", "tests/test_focused.py"]
    (root / "tests/test_focused.py").write_text("", encoding="utf-8")

    def invoke(verb, expected):
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "wouldskip",
                verb,
                "-q",
                "--tb=short",
                "-o",
                "addopts=",
                *scope,
            ],
            check=False,
            env=env,
            cwd=root,
            text=True,
            capture_output=True,
            timeout=120,
        )
        if process.returncode != expected:
            raise RuntimeError(
                (process.returncode, process.stdout[-1800:], process.stderr[-1000:])
            )
        path = "pair.json" if verb == "measure" else "last.json"
        report = json.loads((root / ".wouldskip" / path).read_text(encoding="utf-8"))
        assert not report["problems"]
        return report, process.stdout

    baseline, _ = invoke("run", 0)
    assert baseline["total"] == baseline["selected"] == 348
    fixture = root / "tests/metadata/everything.metadata"
    clean = fixture.read_bytes()
    assert clean.count(b"Version: 1.0a2") == clean.count(b"Platform: RareDOS") == 1
    after = (
        clean.replace(b"Platform: RareDOS", b"Platform: OtherOS")
        if second_change
        else clean
    )
    fixture.write_bytes(after.replace(b"Version: 1.0a2", b"Version: 1.0a3"))
    (root / "tests/test_focused.py").write_text(NEW_TEST, encoding="utf-8")
    measured, _ = invoke("measure", 1)
    broken, trace = invoke("run", 1)
    assert measured["full"]["total"] == broken["total"] == 349
    assert measured["full"]["pytest_exit"] == measured["subset"]["pytest_exit"] == 1
    assert measured["subset"]["total"] == broken["selected"] == 1
    assert measured["subset"]["tests"][0]["id"] == FOCUSED
    assert measured["missed"] == broken["missed"] == [ORIGINAL]
    rows = {r["id"]: r for r in broken["tests"]}
    assert [r["id"] for r in rows.values() if r["selected"]] == [FOCUSED]
    assert {k for k, r in rows.items() if r["outcome"] == "failed"} == {
        FOCUSED,
        ORIGINAL,
    }
    assert trace.count('assert raw["version"]') == 2 and "OtherOS" not in trace, trace[
        -1600:
    ]

    # Restore just the version. Retain the same 349 tests and both Python files.
    fixture.write_bytes(after)
    follow, trace_after = invoke("run", int(second_change))
    now = {r["id"]: r for r in follow["tests"]}
    assert rows.keys() == now.keys() and now[FOCUSED]["outcome"] == "passed"
    remaining = sorted(k for k, r in now.items() if r["outcome"] == "failed")
    assert remaining == ([ORIGINAL] if second_change else [])
    if follow["schema"] >= 2:
        info = follow["followup"]
        assert info["status"] == "OBSERVED"
        assert info["selected_failed_before"] == info["selected_passing_now"] == 1
        assert info["outside_failed_before"] == 1
        assert info["outside_failing_now"] == remaining
    if second_change:
        assert 'assert raw["platforms"]' in trace_after and "OtherOS" in trace_after, (
            trace_after[-1300:]
        )
    return {
        "wouldskip": broken["wouldskip"],
        "pytest": broken["pytest"],
        "testmon": broken["testmon"],
        "baseline_tests": baseline["total"],
        "full_tests": broken["total"],
        "actual_subset_tests": measured["subset"]["total"],
        "full_exit": measured["full"]["pytest_exit"],
        "subset_exit": measured["subset"]["pytest_exit"],
        "before_fix": {
            k: {
                "selected": rows[k]["selected"],
                "reason": rows[k]["reason"],
                "phases": rows[k]["phases"],
                "failed_on": "version",
            }
            for k in (FOCUSED, ORIGINAL)
        },
        "verdict": broken["verdict"],
        "missed": broken["missed"],
        "after_version_fix": {
            "current_selection_count": follow["selected"],
            "original_selected_now": now[ORIGINAL]["selected"],
            "previously_selected": now[FOCUSED]["outcome"],
            "previously_omitted": now[ORIGINAL]["outcome"],
            "remaining_failed_ids": remaining,
            "failed_on": "platforms" if remaining else None,
            "followup": follow.get("followup"),
        },
    }


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions to check this experiment.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    archive = parser.parse_args().archive
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SDIST_HASH:
        raise ValueError("Expected the packaging 26.4 source release")
    results = {}
    for trial, changed in (("version_only", False), ("version_and_platform", True)):
        with tempfile.TemporaryDirectory() as tmp:
            with tarfile.open(archive) as source:
                source.extractall(tmp, filter="data")
            results[trial] = replay(Path(tmp) / "packaging-26.4", changed)
    assert (
        results["version_only"]["before_fix"]
        == results["version_and_platform"]["before_fix"]
    )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
