"""Integration tests use a fresh subprocess and a disposable project."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
READ_FIXTURE = """from pathlib import Path

def test_tag():
    assert Path('tag').read_text() == 'A'
"""


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="wouldskip test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / ".wouldskip"
        self.write("pytest.ini", "[pytest]\n")
        self.env = dict(
            os.environ,
            PYTHONPATH=str(ROOT),
            PYTHONDONTWRITEBYTECODE="1",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTEST_ADDOPTS="",
            PYTEST_PLUGINS="testmon.pytest_testmon",
            WOULDSKIP_DIR="",
        )

    def write(self, name, value):
        (self.root / name).write_text(value, encoding="utf-8")

    def cli(self, *args, status=0):
        proc = subprocess.run(
            [sys.executable, "-m", "wouldskip", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
        return proc.stdout

    def audit(self, *args, status=0):
        self.cli("run", "-q", *args, status=status)
        return json.loads((self.state / "last.json").read_text())

    def seed(self):
        self.write("test_item.py", READ_FIXTURE)
        self.write("tag", "A")
        self.assertEqual(self.audit()["verdict"], "NO_OMISSIONS")
        self.write("tag", "B")

    def test_demo_in_isolation(self):
        self.assertIn("MISSED", self.cli("demo"))
        self.assertFalse(self.state.exists())

    def test_missed_and_actual_pair(self):
        self.seed()
        self.write("test_new.py", "def test_new(): pass")
        db = self.state / ".testmondata"
        original = hashlib.sha256(db.read_bytes()).digest()
        self.cli("measure", "-q", status=1)
        pair = json.loads((self.state / "pair.json").read_text())
        self.assertEqual(pair["verdict"], "DIFFERENT_EVIDENCE")
        self.assertEqual(pair["full"]["pytest_exit"], 1)
        self.assertEqual(pair["subset"]["pytest_exit"], 0)
        self.assertEqual(pair["missed"], ["test_item.py::test_tag"])
        self.assertEqual(hashlib.sha256(db.read_bytes()).digest(), original)
        result = self.audit(status=1)
        self.assertEqual(result["verdict"], "ALL_FAILURES_MISSED")
        self.assertEqual(result["missed"], pair["missed"])
        self.assertEqual(
            {r["id"] for r in result["tests"] if r["selected"]},
            {r["id"] for r in pair["subset"]["tests"]},
        )
        self.assertFalse((self.root / ".testmondata").exists())
        self.assertFalse((self.root / ".gitignore").exists())
        self.assertIn("ALL_FAILURES_MISSED", self.cli("history"))

    def test_empty_plan_failure(self):
        self.seed()
        result = self.audit(status=1)
        self.assertEqual(result["verdict"], "EMPTY_PLAN_MISSES_FAILURES")
        self.assertEqual(len(result["tests"]), 1)

    def test_failing_subset_and_omission(self):
        self.seed()
        self.write("test_new.py", "def test_new(): assert 0")
        result = self.audit(status=1)
        self.assertEqual(result["verdict"], "SOME_FAILURES_MISSED")
        self.assertEqual(result["failures"], 2)

    def test_repeated_failure_selected(self):
        self.write("test_false.py", "def test_false(): assert False")
        self.audit(status=1)
        self.assertEqual(self.audit(status=1)["selected"], 1)

    def test_explicit_file_parameter_change(self):
        self.write(
            "test_new.py",
            """from pathlib import Path
import pytest
@pytest.mark.parametrize('num', [int(Path('n').read_text())])
def test_num(num):
    assert num == 1
""",
        )
        self.write("n", "1")
        self.audit("test_new.py")
        self.write("n", "2")
        result = self.audit("test_new.py", status=1)
        self.assertEqual(result["selected"], 1)
        self.assertFalse(result["missed"])

    def test_ambiguous_teardown(self):
        self.write("tag", "A")
        self.write(
            "test_item.py",
            """from pathlib import Path
import pytest
@pytest.fixture(scope="module", autouse=True)
def shared():
    yield
    assert Path('tag').read_text() == 'A'
def test_a(): assert Path('tag').read_text() == 'B'
def test_b(): pass
""",
        )
        self.audit(status=1)
        self.write("tag", "B")
        self.assertEqual(self.audit(status=1)["verdict"], "INCOMPLETE")

    def test_fail_fast(self):
        self.write(
            "test_a.py", "def test_a(): assert False\ndef test_b(): assert False"
        )
        self.assertEqual(self.audit("-x", status=1)["verdict"], "INCOMPLETE")

    def test_rejected_filter(self):
        self.write("test_a.py", "def test_a(): pass")
        self.assertEqual(self.audit("-k", "a", status=4)["verdict"], "INCOMPLETE")

    def test_custom_filter(self):
        self.write(
            "conftest.py", "def pytest_collection_modifyitems(items): items.pop()"
        )
        self.write("test_a.py", "def test_a(): pass\ndef test_b(): pass")
        self.assertEqual(self.audit(status=2)["verdict"], "INCOMPLETE")

    def test_exit_no_tests(self):
        self.assertEqual(self.audit(status=5)["verdict"], "INCOMPLETE")

    def test_skipped_and_expected(self):
        self.write(
            "test_a.py",
            """import pytest
@pytest.mark.xfail
def test_x(): assert 0
@pytest.mark.skip(reason="platform")
def test_s(): pass
""",
        )
        result = self.audit()
        self.assertEqual(result["failures"], 0)
        self.assertEqual(
            {t["outcome"] for t in result["tests"]}, {"skipped", "xfailed"}
        )

    @unittest.skipUnless(pytest.version_tuple[0] == 9, "native pytest subtests")
    def test_subtests(self):
        self.write(
            "test_a.py",
            """def test_a(subtests):
    for n in (1, 0):
        with subtests.test(n=n):
            assert n
""",
        )
        result = self.audit(status=1)
        self.assertEqual(result["verdict"], "NO_OMISSIONS")
        self.assertEqual(result["tests"][0]["subtests"], {"total": 2, "failed": 1})
        self.assertEqual(result["failures"], 1)

    def test_existing_directory_untouched(self):
        self.env["WOULDSKIP_DIR"] = "."
        self.cli("run", status=2)
        self.assertEqual(list(self.root.iterdir()), [self.root / "pytest.ini"])


if __name__ == "__main__":
    unittest.main()
