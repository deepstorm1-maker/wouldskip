# Which failing tests still need attention?

Two test runs may both fail on the same input. A second defect can remain hidden behind the first failed assertion. The question this preview answers is narrower. Which of the previously omitted failing IDs fail on the next full run?

## Two controls

In [twins.py](twins.py), a session fixture reads two flags. Ten existing tests assert that both are good. One new test only checks A. On the first failing revision, Testmon selects the new test. It fails, and all ten omitted tests fail in the full run. Test IDs, selection reasons, phase outcomes and both exit codes agree between two different input states. Repair A in both. The new test passes in both, but the omitted group now has zero failures in one case and ten in the other. The ten failures in the second case all respond to restoring B.

In [packaging53.py](packaging53.py), we use the 348 tests in the metadata module of the packaging 26.4 source release. We add one focused version check and edit a fixture locally. A full reference and the real Testmon selection both first report failure. The selected test and an upstream test both stop at the version check. Only one of the inputs also contains a platform error. The original upstream test can reach it only after the version has been restored.

| Controlled change | Failure IDs inside / outside the earlier plan | Earlier selected failures passing now | Earlier outside failures failing now |
|---|---:|---:|---:|
| A | 1 / 10 | 1 / 1 | 0 / 10 |
| A and B | 1 / 10 | 1 / 1 | 10 / 10 |
| Version | 1 / 1 | 1 / 1 | 0 / 1 |
| Version and platform | 1 / 1 | 1 / 1 | 1 / 1 |

A matching ID does not imply a matching cause. The last row is a direct example. The first failing assertion changes inside the same test. These are deliberately edited copies. No defect rate or upstream endorsement is implied.

## Why keep the histories separate?

A full audit records failures Testmon would otherwise never see. In the packaging audit, the next predicted plan includes both earlier failures. [selection_history.py](selection_history.py) therefore runs an independent timeline with a fresh directory and database, using pytest and Testmon directly. It runs the whole passing baseline once, then actual Testmon selection twice. Only after these two selections does it run the previously omitted upstream ID explicitly and check the full reference. The ID is fixed in advance from the separate full audit. It cannot be inferred from that selection-only history.

The selection after the version repair runs one test and passes in both cases. The full reference fails only when the platform was also changed. The single targeted check distinguishes these two cases. It cannot cover other regressions, and the preview never changes the required checks or runs it automatically. Keeping a full baseline, maintaining a database and executing additional checks all cost time. These observations measure outcomes only.

## Replay

From this checkout use a fresh Python 3.12 environment. The scripts use temporary copies. Run only on a development machine where you would run the upstream tests.

```sh
python -m pip install . pytest==9.2.0 coverage==7.18.1
python examples/twins.py
python -m pip download --no-deps --no-binary=:all: packaging==26.4
python examples/packaging53.py packaging-26.4.tar.gz
python examples/selection_history.py packaging-26.4.tar.gz
```

The two archive-based scripts verify the source digest before extraction. Both experiments that use WouldSkip also work with the 0.1.0 wheel in a separate environment. On 0.1.0 the harness reconstructs the groups, while the tool itself lacks the follow-up field. The independent timeline uses the same local pytest-testmon 2.4.2. Run `python -m unittest discover -s tests -v` for the regression suite.
