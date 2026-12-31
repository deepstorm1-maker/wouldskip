"""Reproduce a missed failure entirely inside a disposable project."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def demo():
    env = dict(os.environ)
    env.update(
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="testmon.pytest_testmon",
        PYTEST_ADDOPTS="",
        PYTHONDONTWRITEBYTECODE="1",
    )
    with tempfile.TemporaryDirectory(prefix="wouldskip-") as directory:
        root = Path(directory)
        env["WOULDSKIP_DIR"] = str(root / ".wouldskip")
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        (root / "test_recipe.py").write_text(
            "from pathlib import Path\n\n"
            "def test_recipe():\n"
            '    assert Path("tags.txt").read_text(encoding="utf-8") == "vegan"\n',
            encoding="utf-8",
        )

        def launch(expected):
            proc = subprocess.run(
                [sys.executable, "-m", "wouldskip", "run", "-q"],
                cwd=root,
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            if proc.returncode != expected:
                print(proc.stdout, proc.stderr, file=sys.stderr)
                raise ValueError("unexpected demo test outcome")
            return json.loads(
                (root / ".wouldskip/last.json").read_text(encoding="utf-8")
            )

        tags = root / "tags.txt"
        tags.write_text("vegan", encoding="utf-8")
        print("1. Record a passing test that reads tags.txt.", flush=True)
        first = launch(0)
        if first["verdict"] != "NO_OMISSIONS" or first["total"] != 1:
            raise ValueError("demo baseline incomplete")
        print("2. Change tags.txt and add one unrelated passing test.", flush=True)
        tags.write_text("quick", encoding="utf-8")
        (root / "test_price.py").write_text(
            "def test_price():\n    assert 2 + 3 == 5\n", encoding="utf-8"
        )
        result = launch(1)
        if (
            result["verdict"] != "ALL_FAILURES_MISSED"
            or result["selected"] != 1
            or result["missed"] != ["test_recipe.py::test_recipe"]
        ):
            raise ValueError("this environment did not reproduce the expected omission")
        print("3. Both tests executed. One failed outside the plan.\n")
        for test in sorted(result["tests"], key=lambda t: t["id"]):
            lane = "IN PLAN" if test["selected"] else "MISSED"
            print(f"   {lane:8} {test['outcome']:7} {test['id']}")
        print("\nDemo reproduced. Your project was not tested. Try: wouldskip run -q")
        return 0
