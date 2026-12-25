# Requirements checklist: Task-by-dimension leaderboard view

- [x] User stories are independently testable.
- [x] The committed leaderboard, accepted submissions, workflows, and trusted validators are
  explicitly unchanged.
- [x] The matrix schema and every bucket enum are closed and versioned.
- [x] The matrix contains no free text and adds no private field.
- [x] Schema 1.0 tag derivation is defined and disclosed.
- [x] `not_applicable` and not-in-suite are distinct from each other and from fail.
- [x] No per-task rank, percentage, or interval is permitted.
- [x] Counts are never combined across suites.
- [x] Graduation entry, validity, and family rules are defined; eligibility creates nothing.
- [x] Missing, stale, tampered, and oversized matrices degrade to the standard board.
- [x] Empty facets and the clean-only default have stated behavior.
- [x] Superseded statements in specs 001 and 002 are named, not rewritten.
- [x] Live-corpus tests are restricted to invariants.
