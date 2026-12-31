"""Describe outcomes of the previous audit's failing IDs in the next full run."""

import hashlib
import json


def scope_key(args, root, cwd, addopts):
    # Avoid recording absolute paths or pytest arguments in the report.
    scope = [str(cwd), str(root), args, addopts]
    return hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def read_previous(folder):
    try:
        record = json.loads((folder / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if isinstance(record, dict) and record.get("verdict") == "SOME_FAILURES_MISSED":
        return record
    return None


def unavailable(reason):
    return {"status": "UNAVAILABLE", "reason": reason}


def followup(previous, current):
    if previous is None:
        return None
    if previous.get("schema") != 2 or current["cold"]:
        return unavailable("no comparable baseline")
    if not isinstance(previous.get("started"), str) or not previous["started"]:
        return unavailable("invalid previous timestamp")
    if previous.get("problems") != [] or current["verdict"] == "INCOMPLETE":
        return unavailable("incomplete audit")
    for field in ("scope_key", "pytest", "testmon", "wouldskip"):
        if previous.get(field) != current[field]:
            return unavailable("scope or tool version changed")
    try:
        before = {row["id"]: row for row in previous["tests"]}
        after = {row["id"]: row for row in current["tests"]}
        if len(before) != len(previous["tests"]) or before.keys() != after.keys():
            return unavailable("collected test IDs changed")
        # Always freeze membership at the earlier audit. A failing test often
        # becomes selected next time, even when no code has changed.
        selected, outside = [], []
        for node, row in before.items():
            if row["outcome"] != "failed":
                continue
            now = after[node]
            if type(row["selected"]) is not bool:
                return unavailable("invalid selection")
            if row["phases"].get("call") != "failed" or any(
                "subtests" in item
                or item["phases"].get("setup") != "passed"
                or item["phases"].get("teardown") != "passed"
                or item["phases"].get("call") not in ("passed", "failed")
                or item["phases"]["call"] != item["outcome"]
                for item in (row, now)
            ):
                return unavailable("ambiguous phase or outcome on a previous failure")
            (selected if row["selected"] else outside).append(node)
        if (
            not selected
            or not outside
            or sorted(outside) != sorted(previous["missed"])
            or len(selected) + len(outside) != previous["failures"]
        ):
            return unavailable("inconsistent previous report")
        return {
            "status": "OBSERVED",
            "previous_started": previous["started"],
            "selected_failed_before": len(selected),
            "selected_passing_now": sum(
                after[k]["outcome"] == "passed" for k in selected
            ),
            "outside_failed_before": len(outside),
            "outside_failing_now": sorted(
                k for k in outside if after[k]["outcome"] == "failed"
            ),
        }
    except (KeyError, TypeError, AttributeError):
        return unavailable("unreadable previous report")


def show_followup(result):
    if not result:
        return
    if result["status"] == "UNAVAILABLE":
        print("  Previous failures | comparison unavailable |", result["reason"])
        return
    remaining = result["outside_failing_now"]
    print("  Previously failing test IDs, grouped by the PREVIOUS plan")
    print(
        f"    In plan    {result['selected_passing_now']}/{result['selected_failed_before']} now pass"
    )
    print(f"    Outside    {len(remaining)}/{result['outside_failed_before']} fail now")
    for name in remaining[:10]:
        print("    Review", name)
    print("  These outcomes cannot establish a common cause or prove a fix.")
