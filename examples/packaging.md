# A change in one test input

We replayed a deliberately broken metadata fixture in the [packaging 26.4 source release](https://pypi.org/project/packaging/26.4/). This illustrates a [documented limit of Python dependency tracking](https://www.testmon.org/local/). The fault is in our edited copy.

The full scope initially passed all 348 tests. We then changed only the version in the fixture. The next real Testmon selection ran zero tests and exited 0. The plain reference and WouldSkip audit each ran all 348 tests, failed the same test and exited 1.

```text
tests/test_metadata.py::TestRawMetadata::test_complete
```

[Measured outcomes and timings](packaging.json) · CPython 3.12.16 on Linux. We ran the pair once in a shared environment. The full run came first. Its result differed from the subset, so the shorter time cannot be reported as a successful optimization.

## Replay

In a disposable environment, install WouldSkip with pytest 9.2.0, pytest-testmon 2.4.2 and coverage 7.18.1. In a separate scratch directory on Linux or macOS run the following.

```sh
python -m pip download --no-deps --no-binary=:all: packaging==26.4
tar -xzf packaging-26.4.tar.gz
cd packaging-26.4
export PYTHONPATH=src
python -m wouldskip run -o addopts= -q tests/test_metadata.py
```

The SHA-256 of the downloaded archive we used was `c4b671c41ddb9bf26e543c37723610d28fb6bf7affc4da17cf048d419d2c062a`. We cleared the source distribution's default pytest flags in this disposable copy because its marker expression disables normal Testmon selection. Keep the same arguments on all three commands.

Change `Version: 1.0a2` to `Version: 1.0a3` in `tests/metadata/everything.metadata` without changing the existing assertion. Run each line separately. Both commands should exit 1.

```sh
python -m wouldskip measure -o addopts= -q tests/test_metadata.py
python -m wouldskip run -o addopts= -q tests/test_metadata.py
```

The first command runs both processes, leaving the base database untouched. The second checks the prediction during one full audit. Inspect `.wouldskip/pair.json` and `.wouldskip/last.json` for the same ID. All fixtures and code belong to the upstream release. Nothing in that project was modified outside our local copy.
