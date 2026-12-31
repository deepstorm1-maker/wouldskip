# WouldSkip

**Which failing tests would pytest-testmon skip on your next change?**

A green run can mean zero tests ran. WouldSkip runs every test in scope and names failures outside Testmon’s selection. Keep your regular checks in place.

In a [controlled replay on packaging](examples/packaging.md), we changed one line in a text fixture. The real selection exited 0 with **0 of 348 tests**. The full run caught a failure in `test_complete`. This is a documented limitation of tracking Python dependencies.

[Русское руководство](README.ru.md) · [Reproduce the example](examples/packaging.md) · [Pilot results](examples/more-itertools.md)

## Did the other failures go away?

In this 0.2.0a2 preview, run `wouldskip run -q` again after fixing the failure you saw in the selection. If tests failed both inside and outside the previous plan, WouldSkip checks the same IDs in your next full audit. No extra pytest invocation is needed.

```text
Previously failing test IDs, grouped by the PREVIOUS plan
  In plan    1/1 now pass
  Outside    1/1 fail now
  Review tests/test_metadata.py::TestRawMetadata::test_complete
```

In this [controlled example](examples/followup.md), two tests initially broke on the same version field. After restoring the version, only the previously omitted test reached a second assertion on the platform. This test may already be included in the new plan. Counts describe test IDs. They cannot establish how many independent defects exist.

## See it happen

Open the directory containing this checkout’s `pyproject.toml` in a fresh Python 3.11+ virtual environment. The first install fetches dependencies from PyPI.

```sh
python -m pip install .
python -m wouldskip demo
```

The demo creates a temporary project and warms the local Testmon database. Then it changes a text fixture and adds an unrelated passing test. Both tests run.

```text
IN PLAN  passed  test_price.py::test_price
MISSED   failed  test_recipe.py::test_recipe
```

The demo exits successfully when it reproduces this specific omission. It leaves your own tests alone.

## Try it on your project

Use a copy of the project's test environment. Install the wheel or the source directory into that environment and start from the project root. Only run code you trust.

```sh
python -m wouldskip run -q
# Edit some code or a data fixture. Keep the same scope.
python -m wouldskip run -q
python -m wouldskip history
```

The first run seeds a separate database. Subsequent runs report how many tests the plan would run and which observed failures fall outside it. Use a fixed test directory or file after `run` to investigate one scope. A test failure keeps its failing exit code.

| Question | Command | What runs |
|---|---|---|
| Which tests would be omitted? | `wouldskip run -q` | All tests in scope, once, with Testmon tracing |
| How long do the two choices actually take? | `wouldskip measure -q` | Plain pytest first, then a real Testmon selection |
| Did the last checks expose gaps? | `wouldskip history` | Reads local summaries only |

### Measure a change

Run `measure` **after the edit and before the next** `run`. It needs the database from the previous revision. Both processes run in your current worktree. The second uses a temporary copy of the database. The audit history stays on the earlier revision until you run `run` again. Use only repeatable tests. Fixtures, files and external services can change between invocations.

The paired report includes both wall times, both exit codes, every failure outside the subset and changed outcomes on shared IDs. A positive time difference means the second run finished sooner. A single pair is sensitive to warmed caches and order. The cost of the two runs, database preparation and independent acceptance still matters.

### Interpret the report

| Observation | Meaning |
|---|---|
| `NO_OMISSIONS` | The plan includes every collected ID. Common on the first run. |
| `NO_OBSERVED_MISS` | No failing ID was outside the plan on this run. Future changes can behave differently. |
| `SOME_FAILURES_MISSED` | Both groups contain failed IDs. An exit code comparison alone would hide the gap. |
| `ALL_FAILURES_MISSED` | Every failed ID is outside a nonempty plan. |
| `EMPTY_PLAN` or `EMPTY_PLAN_MISSES_FAILURES` | The plan is empty. The second verdict means the full run found failures. |
| `DIFFERENT_EVIDENCE` | The two real runs disagree on failures, shared outcomes or exit codes. |
| `INCOMPLETE` | Missing or ambiguous evidence. Keep the full checks and investigate. |

In `run`, “missed” means a failing ID was outside the recorded plan. Only `measure` executes the subset. Order, shared fixtures and flaky tests can change the outcome. A paired difference is a reason to investigate. No command changes which checks your CI requires.

### Reading the follow-up

`last.json` schema 2 records `in_plan_failures`, the `missed` ID list and a `followup` object when the preceding full audit reported `SOME_FAILURES_MISSED`. The current verdict describes the current plan. The follow-up always groups by the previous plan. It reports the number of previously selected failing IDs now passing and lists previously excluded failing IDs that fail now. Other new failures are still visible in the current run. All CLI ID lists are truncated for readability. See JSON for all IDs.

- `OBSERVED` requires two complete, comparable runs. `UNAVAILABLE` gives a reason. A null follow-up means no eligible predecessor. The previous report is read locally, then replaced. History keeps totals only.
- Keep the same working directory, pytest root, arguments, pytest options in `PYTEST_ADDOPTS`, tool versions and collected IDs. A scope digest avoids storing those paths and arguments directly. Use a separate state directory per project. Identical IDs can still change meaning. This check cannot exclude changes in fixtures, configuration, environment, order or flaky results.
- Ambiguous outcomes on the tracked IDs, including subtests, skips and failed fixture phases, prevent the comparison. A setup or teardown failure with any omissions makes the audit incomplete. For incomplete observations, `missed` and the new history count are null and history displays `?`, including for old incomplete rows. Raw phase outcomes remain available in completed audit files. Read the verdict before using a count. Never treat missing data as zero.
- `measure` compares two actual processes and leaves the prior audit intact. Seeing two failed runs does not establish that the same diagnosis or fix applies.

### How it works

The adapter observes [pytest-testmon](https://www.testmon.org/local/) 2.4.2 with `--testmon-noselect`. Testmon can reorder tests. WouldSkip records the local selector's stable files and test IDs before execution. It compares them with pytest setup, call and teardown reports. Native pytest 9 subtests count under their parent. Shared fixture failures can make attribution ambiguous. Time spent in omitted phases includes fixtures and is never presented as wall time saved.

This preview supports Python 3.11+, pytest 8.4–9.x, coverage 7.10–7.x, local Testmon 2.4.2 and serial execution. The version pin is deliberate because the adapter reads internal selector fields. Avoid xdist, remote plans, custom collection, retries and filters such as `-m`, `-k`, `--lf` and individual node arguments. Check project `addopts` if an audit is rejected. An interrupted or partial run cannot establish coverage.

## Files and exit codes

Use a separate empty state directory per project and test scope. The default `.wouldskip/` contains a local `.testmondata`, `last.json` with all IDs and outcomes, `history.jsonl` with summaries, and `pair.json` after a measurement. Set `WOULDSKIP_DIR` to change the directory. Test IDs can contain private parameters. Keep reports and the database local. WouldSkip sends no telemetry. Normal pytest plugins and project code still execute. After a hard interruption start in a new empty directory.

`run` preserves nonzero pytest status. An otherwise successful but incomplete audit exits 2. `measure` uses the full run's nonzero exit first, then the subset's nonzero exit. With two zero exits an empty subset or a discrepancy still returns 2. Tool or usage errors can occur before a report is written. Check the process status and report timestamp.

## Help evaluate the tool

[Share a field report](https://github.com/deepstorm1-maker/wouldskip/issues/new?template=pilot.md) after trying WouldSkip on a real change. Did the result change which checks you kept? Did you use WouldSkip a second time? Reports of no benefit are useful too. Share sanitized counts only. There is no automatic tracking. The included trials used controlled edits to public source releases. Their maintainers have not been asked to endorse this project.

Run the developer checks from this checkout with `python -m unittest discover -s tests -v`.
