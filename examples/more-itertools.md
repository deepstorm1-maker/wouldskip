# Did the predicted IDs match a real Testmon run?

**Yes, on all five local snapshots.** These cases use controlled edits to [more-itertools v10.5.0](https://github.com/more-itertools/more-itertools/tree/4998a257373f36e91edef7324572ed8df10f39d1). The actual Testmon plan is measured against a copy of the preceding full audit's database.

| Cumulative step | Full IDs | Predicted | Executed by Testmon | Failed outside plan | Plain pytest (s) | Testmon (s) | Full audit (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cold | 665 | 665 | 665 | 0 | 5.105 | 15.589 | 13.148 |
| Range fix | 665 | 9 | 9 | 0 | 6.475 | 3.354 | 12.873 |
| JSON-only change | 665 | 0 | 0 | 1 | 5.586 | 0.926 | 14.094 |
| Partial minmax fix | 666 | 7 | 7 | 0 | 6.752 | 2.515 | 13.607 |
| Complete minmax fix | 666 | 7 | 7 | 0 | 7.218 | 2.664 | 13.873 |

The audit cost more than plain pytest in every row. Use it to decide whether to adopt or revisit a selection rule. These timings do not justify adding it to every build.

The third row changed only an input. An omitted test observed a different winner on a tie. The fourth row contained another failure, which the selector caught. On every row, the full audit and plain pytest agreed on failing and skipped IDs.

[Recorded counts, checks and node-set digests](more-itertools.json). This summary records a development replay of the release audit code. The optional paired report format was subsequently simplified. The two comparisons here used separate ordinary pytest processes.

## Local selection check

A local replay used the two upstream test files from more-itertools v10.5.0, commit 4998a257373f36e91edef7324572ed8df10f39d1. One new test read [18, 80, 79] for A, B and C from JSON. It checked whether minmax kept A for the minimum and B for the maximum. All subsequent edits were cumulative.

1. Apply a local candidate for issue #1215 so iter_index handles ranges.
2. Change only the last score in JSON from 79 to 80. The expected maximum is still B because it appears first. The original implementation returned C.
3. Replace minmax with a partial solution for #1005 and add an extended test. The score test passed. The new test found that the key function was called an extra time.
4. Replace minmax with the complete local candidate. Both regressions passed.

These are deliberately chosen examples. The patches were created locally against the release. They do not establish the frequency of missed failures in upstream development.

For each snapshot, run the following in three separate project copies with identical sources, keeping the audit's local database across edits. Before each edit, use SQLite backup to copy the audit's previous dependency database into the reference copy as .testmondata. The cold reference starts with no database.

```sh
python -m pytest -q
python -m pytest --testmon -q
python -m wouldskip run -q
```

Record the set of IDs from pytest_runtest_logstart for every mode. Compare the second set with IDs whose selected flag is true in .wouldskip/last.json. Compare the full set and outcomes against the first run. This checks the next selection given the same dependency history. A continuously filtered run could have a different history after a missed failure. Terminal counts of deselected tests exclude entire files skipped at collection.

The first development build flagged the 2,332 unittest subtests as duplicate calls and returned INCOMPLETE. The adapter was corrected to group subtests under their parent. The full audit sequence then ran on a fixed copy of the corrected build. The initial reference run remained valid. Each full suite included one platform-specific skip. Timings are single process-wall observations on a shared host, including startup, pytest and reporting. They exclude preparing files, copying databases and comparing reports. Test phase duration is not a forecast of reduced wall time.
