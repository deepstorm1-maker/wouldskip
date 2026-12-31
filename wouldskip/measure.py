"""Opt-in paired replay. A full reference always runs first."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter


def worker(mode, path, args):
    import pytest

    from .audit import Audit

    observer = Audit(mode)
    switch = {"plain": "--no-testmon", "subset": "--testmon"}[mode]
    start = perf_counter()
    code = int(pytest.main([switch, *args], plugins=[observer]))
    result = observer.finish(code, perf_counter() - start, False)
    # Each worker only knows which tests it executed. Only the parent can
    # compare the two sets, or decide that a failure was left out.
    for key in (
        "cold",
        "verdict",
        "selected",
        "omitted",
        "missed",
        "omitted_phase_seconds",
    ):
        del result[key]
    for item in result["tests"]:
        del item["selected"], item["reason"]
    result["mode"] = mode
    path.write_text(json.dumps(result), encoding="utf-8")
    return code


def launch(mode, folder, args):
    path = folder / (mode + ".json")
    env = dict(os.environ, TESTMON_DATAFILE=str(folder / ".testmondata"))
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH")))
    )
    print(f"WouldSkip | {mode} run", flush=True)
    start = perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "wouldskip.measure", mode, path, *args],
        env=env,
        check=False,
    )
    wall = perf_counter() - start
    if not path.exists():
        raise ValueError(f"{mode} process did not return a report")
    result = json.loads(path.read_text(encoding="utf-8"))
    if proc.returncode != result["pytest_exit"]:
        raise ValueError("inconsistent process status")
    result["wall_seconds"] = round(wall, 6)
    return result


def compare(plain, subset):
    def outcomes(run):
        return {t["id"]: t["outcome"] for t in run["tests"]}

    full = outcomes(plain)
    actual = outcomes(subset)
    missed = sorted(k for k in full.keys() - actual.keys() if full[k] == "failed")
    changed = sorted(k for k in full.keys() & actual.keys() if full[k] != actual[k])
    extra = sorted(actual.keys() - full.keys())
    issues = plain["problems"] + subset["problems"]
    if issues or extra:
        verdict = "INCOMPLETE"
    elif missed or changed or plain["pytest_exit"] != subset["pytest_exit"]:
        verdict = "DIFFERENT_EVIDENCE"
    elif not actual:
        verdict = "EMPTY_PLAN"
    else:
        verdict = "NO_OBSERVED_MISS"
    return {
        "schema": 2,
        "verdict": verdict,
        "missed": None if verdict == "INCOMPLETE" else missed,
        "changed": changed,
        "unexpected": extra,
        "problems": issues,
        "full": plain,
        "subset": subset,
        "wall_difference_seconds": round(
            plain["wall_seconds"] - subset["wall_seconds"], 6
        ),
    }


def measure(args, folder):
    from .cli import write_last

    if not (folder / ".testmondata").is_file():
        raise ValueError(
            "first run 'wouldskip run' on the baseline, then change the project"
        )
    write_last(folder, {"schema": 2, "verdict": "INCOMPLETE", "missed": None}, "pair")
    with tempfile.TemporaryDirectory(prefix="wouldskip-pair-") as directory:
        tmp = Path(directory)
        uri = (folder / ".testmondata").as_uri() + "?mode=ro"
        with (
            closing(sqlite3.connect(uri, uri=True)) as db,
            closing(sqlite3.connect(tmp / ".testmondata")) as clone,
        ):
            db.backup(clone)
        plain = launch("plain", tmp, args)
        if plain["problems"]:
            print(
                "Incomplete reference. Subset cancelled.",
                *plain["problems"],
                sep="\n",
                file=sys.stderr,
            )
            return plain["pytest_exit"] or 2
        subset = launch("subset", tmp, args)
    pair = compare(plain, subset)
    write_last(folder, pair, "pair")
    print(f"\nWouldSkip   {pair['verdict']}")
    for title, report in [("Full", plain), ("Subset", subset)]:
        print(
            f"  {title:7} {report['total']} tests  |  exit {report['pytest_exit']}  |  {report['wall_seconds']:.3f}s"
        )
    if pair["missed"] is not None:
        print(f"  Failing full-run IDs absent from subset: {len(pair['missed'])}")
        if pair["missed"]:
            print("  Independent defect count unknown.")
        if plain["pytest_exit"] == 1 and subset["pytest_exit"] == 1:
            print("  Both runs failed. They may expose different problems.")
    for item in (
        (pair["missed"] or []) + pair["changed"] + pair["unexpected"] + pair["problems"]
    )[:8]:
        print("  Review  " + item)
    print(
        f"  Full minus subset {pair['wall_difference_seconds']:+.3f}s. Single pair, full first."
    )
    print("  Both runs cost time. Details  " + str(folder / "pair.json"))
    return (
        plain["pytest_exit"]
        or subset["pytest_exit"]
        or (2 if pair["verdict"] != "NO_OBSERVED_MISS" else 0)
    )


if __name__ == "__main__":
    raise SystemExit(worker(sys.argv[1], Path(sys.argv[2]), sys.argv[3:]))
