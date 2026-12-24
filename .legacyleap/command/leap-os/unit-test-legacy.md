---
agent: unit-test-legacy-driver
description: "Discovers all source units in the legacy codebase, auto-generates tests from the real code, runs them, and derives canonical test cases from the passing results — no pre-existing CTCs needed"
---

# `/unit-test-legacy [UNIT ...]`

Scans your legacy source directory, generates unit tests from the actual code, runs them, and records what the legacy code does as canonical test cases. No specification or design step is needed first.

## What happens

1. The agent discovers all source files in the legacy code directory (using the adapter's configured file extension).
2. It resolves the source adapter for your legacy stack and checks whether the native runtime or Docker is available.
3. For each source unit: the test harness is set up, tests are generated from the real code (one or more per public method), and the tests are run.
4. From the passing tests, canonical test cases (CTCs) are derived and written to `scan_assessment_reports/canonical/UT-<Unit>/ctc.json`.
5. A summary table shows counts per unit and flags anything that needs attention.
   Before and after each batch you see a numbered list of units marked Pending or Completed, and the same three choices: `1. All pending`, `2. Select from list` (answer with numbers such as `1,3` or `2-4`), `3. Cancel`.
6. A usage table shows the token usage and cost (USD) of each agent and the overall total, and is saved to `scan_assessment_reports/canonical/usage-unit-test-legacy-<start time>.json` (the start time to the millisecond, so each run keeps its own report; the tool prints the exact path in `written`).

## Then

- Passing tests become `executed` canonical cases — proven behaviour of the legacy code.
- Tests that could not be isolated become `specified` — the legacy behaviour at that path is documented but not proven by an automated run.
- Tests that failed are recorded as `fail` — investigate with the validator findings.
- Run `/unit-test-bind <ID>` to bind each CTC to the modern implementation, or `/unit-test-canonical-review` to review and approve the generated CTCs.
