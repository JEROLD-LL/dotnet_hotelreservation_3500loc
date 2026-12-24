## Canonical unit test standard

This standard applies to the canonical unit test suite only: the cases written to `scan_assessment_reports/canonical/<FEATURE_ID>/ctc.json` and the tests rendered from them for the legacy and the modernized application. It deliberately goes further than `test-writing.md`, which asks for minimal tests during feature work. For canonical cases, completeness against the legacy behavior is the point. Everywhere else, `test-writing.md` still rules.

### What a canonical case is

- **A canonical case describes behavior, not code.** It says what goes in, what the unit's collaborators answer, and what must come out. It never names a language, a test framework or a mocking library, so the same case can be rendered for any stack.
- **One case, one behavior.** If a case needs the word "and" to describe its outcome, it is probably two cases.
- **Every case is traceable.** Each case lists at least one `source_evidence` entry: an MCM part (`mcm:<part id>`) or a code range (`code:<path>:<first>-<last>`). A case with no evidence is not written. If the evidence does not settle what the behavior is, the case is not guessed; the gap goes into the review pack as an open question.
- **Cases describe what the legacy code does today**, including surprising behavior. When the legacy behavior looks like a defect, the case still records it, and a `behavior_delta` says whether the modern code should preserve it or fix it. A human decides; the designer never decides silently.

### Which units are in scope

Units are classified by what they are, not by where they live or what language they are written in.

| Kind | Meaning |
|---|---|
| `pure-function` | Computes a result from its inputs only: validators, formatters, calculators, mappers |
| `service` | Business logic that coordinates rules and collaborators |
| `entity` | Holds data and the rules about that data: records, models, value objects with behavior |
| `data-access` | Reads or writes a store |
| `ui-handler` | Reacts to user interface events or renders a screen |
| `batch-job` | Runs on a schedule or as a one-off script |

| Testability | Meaning |
|---|---|
| `pure` | Can be exercised with inputs alone |
| `pre-io` | Contains logic that runs before any input/output (for example validation ahead of a database call) and can be exercised without performing it |
| `io-bound` | The behavior only exists through input/output (transactions, locks, queries, files, network) |

| Scope | Applies to |
|---|---|
| `canonical` | `pure-function`, `service` and `entity` units that have behavior of their own and are `pure` or `pre-io` (an `io-bound` service is canonical only when its description shows rules worth specifying; its cases are then all `specified`) |
| `collaborator-only` | `data-access` units: they are never tested here, but their contracts appear as collaborators in cases |
| `supplemental` | `ui-handler` and `batch-job` units: they are tested after the modern code exists |
| `out-of-scope` | Generated code, trivial pass-through code, and units with no behavior of their own |

A `data-access` or `ui-handler` unit keeps its scope (`collaborator-only` or `supplemental`) even when part of it is plain logic; that logic is canonical only if it lives in a unit of its own. A `service` unit can have `io-bound` behavior and still be `canonical` when part of it is `pre-io`: write cases for the part that can run without input/output, and describe the rest as `specified` cases (see below).

### Designing the cases for a unit

Work through the evidence for the unit and ask these questions in turn. Skip a question when the evidence gives no answer; do not invent one.

1. **What is the normal outcome?** One `happy-path` case per distinct successful path.
2. **What does each rule reject?** One `validation` case per rule, with an input that breaks only that rule. Rules that are checked together are still tested apart, so a failure points at one rule. For every input that can be absent (a missing value, not only an empty one), include a case with it absent: that is what a caller usually sends when it forgets a field.
3. **Where are the edges?** For every limit (length, size, range, count, date), a `boundary` case on each side: the last accepted value and the first rejected one.
4. **What happens when a collaborator fails or answers "nothing"?** An `error` case per distinct failure the unit handles.
5. **What changes besides the return value?** A `state-change` case for each effect the unit is responsible for (saved, deleted, emitted, rolled back).
6. **What must always hold?** An `invariant` case when the evidence states a property that no input may break. A case holds exact values, so a property cannot be written once for all inputs: choose a few representative inputs, each with its exact expected result, and state the property in the title. If the property cannot be shown that way, raise it as an open question instead of making a single example look like a rule.

The number of cases comes from the evidence. A short pure function can have two; a long service can have thirty. Do not pad, and do not stop early. A case is padding when another case already drives the same line of the code with the same kind of input and expects the same kind of outcome; a second example of the same class adds nothing a reader or a failing test can use. A case that looks like a property ("always...") must assert the property, not one value.

### Writing a case

- **Title:** one plain sentence a reviewer can read on its own, in the form "<situation>: <result>".
- **Inputs:** use the smallest values that prove the point, and make the intent visible (a name that is exactly at the length limit should look like it).
- **Types:** use JSON values. For things JSON cannot say, use the typed wrappers: `decimal`, `date`, `datetime`, `duration`, `id`, `bytes`.
- **Collaborators:** name each by its role in domain words ("the store that holds orders") and the operation it is asked to perform. Say what it returns or how it fails. Never name a framework class.
- **Outcome:** `success` (optionally with a value), `failure` (with a kind: `validation`, `not-found`, `conflict`, `unauthorized`, `unexpected`), or `no-result` (the unit finishes and returns nothing). Give the exact message text only when the legacy behavior produces one that users or other code can see.
- **Output:** a unit that prints, sends a response or redirects rather than returning a value states what it writes in `then.output`, with the exact text only when the legacy behavior produces it. An `emitted` effect under `verifies` may carry a `value`.
- **Verifies:** assert on effects only when they are part of the business behavior (a rollback after a failure, nothing saved after a rejection). Do not assert on how many times an internal helper was called unless the evidence makes that observable behavior.
- **No hidden clock, randomness or identity:** if the unit reads the current time, a random value or a generated id, say so in `given.state` and give it a fixed value.

### Naming and structure of rendered tests

- Test name: `<Unit>_<Scenario>_<ExpectedOutcome>`, in the casing the target language uses.
- Body: arrange, act, assert, in that order, with nothing after the assert.
- Each rendered test carries the case id as a tag, so a single case can be run and compared on the legacy and the modern side.
- Rendered tests never share mutable state, never depend on run order, and never touch the network, a database, the file system or the real clock.

### Legacy verification

Every case ends up in one of two states on the legacy side:

- `executed`: a legacy test was run in isolation and passed. The case is proven against real legacy behavior.
- `specified`: the behavior cannot be run in isolation, because of a concrete obstacle the case names (a live object that cannot be created without the real system, an outside capability that cannot be replaced, or a stack that gives no way to isolate the code at all). Merely involving a store or another collaborator is not an obstacle, since collaborators can usually be replaced by their described answers. The case was written from the evidence and reviewed by a person. It is still enforced on the modern side.

The legacy adapter, not the designer, has the last word on which cases are `executed` and which are `specified`: it tries to run every case, and the tool records the outcome.

A legacy test that fails means the case is wrong, or the legacy code has a defect. It is never fixed by making the test less strict.

### Approval and freezing

- A case is `draft` until the App Mod Engineer approves the feature's cases.
- After approval the cases and the target binding are frozen. The code that is written to satisfy them may not change them. Any change goes through a new review and a new approval.
- A feature is complete only when every approved case passes against the modern code. Skipping or weakening a case is not a way to complete it; a justified difference is recorded as a `behavior_delta` with a decision and a rationale, and approved like any other change.

### Tests that are not canonical

Tests written after the modern code exists for things the canonical cases do not cover (guard clauses, asynchronous behavior, mapping, wiring, request/response handling) are supplemental. They are tagged separately from canonical tests, never reuse a canonical case id, and are measured separately.
