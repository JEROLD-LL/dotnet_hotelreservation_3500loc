# unit_test_facts

Deterministic helper for the canonical unit test suite. It does the mechanical work (inventory, schema and consistency checks, hashes, the gate, reports) so the agents only supply judgement. It knows no programming language: language words only ever come from the MCM (`identity.language`) or from an adapter manifest.

```bash
python3 -B .legacyleap/tool/leap-os/unit_test_facts <command> [options]
```

Every command prints one JSON object. Exit codes: `0` ok, `1` check failed or action needed (see `error`, `errors[]`), `2` error (bad input, missing MCM, invalid feature id).

Options on every command: `--root` (default `.`), `--mcm` (default `scan_assessment_reports/meta_cognitive_model.json`), `--features` (default `scan_assessment_reports/features/features.json`), `--specs-dir` (default `scan_assessment_reports/canonical`), `--config-dir` (default `.legacyleap/config/leap-os`), `--legacy-root` (default: `--root`). The MCM, `features.json` and the legacy code are only read.

## Commands

| Command | Reads | Writes | Notes |
|---|---|---|---|
| `inventory` | MCM, features.json, existing `inventory.json` | `inventory.json` | One unit per callable MCM part. Merges: classifications of units still present are kept; reports `added`, `removed`, `mcm_changed`, `by_feature`, `unclassified`. |
| `classify --input FILE` | `inventory.json`, FILE (list of `{part_id, kind, testability, scope, reason}`) | `inventory.json` | All or nothing: an unknown `part_id` or an invalid entry refuses the whole file. |
| `units --feature ID [--unclassified \| --all] [--part-id ID] [--brief]` | inventory, MCM, code | nothing (prints) | Everything known about each unit of a feature: facts, current classification, intent, behavior, inputs / outputs / key operations, parsed dependencies, callees, code. Works before any classification exists. `--part-id` prints one unit. `--brief` drops the numbered copy of the code and the siblings, to keep the output short. |
| `evidence --feature ID` | inventory, MCM, code | `<ID>/evidence.json` | Units whose scope is `canonical` or `collaborator-only`, with `id_prefix` (the case id prefix), code, callees, siblings, parent classes, and `collaborators`: every outside call the MCM records for the unit (`called_entity`), resolved to the unit it names even when that unit belongs to another feature, with its description and code (capped at 80 lines), or `matched: false` when no unit could be found. Refuses (exit 1) while a unit of the feature is unclassified. A feature with nothing in scope prints `skipped: true` and writes nothing. |
| `scaffold-ctc --feature ID [--force]` | MCM | `<ID>/ctc.json` | Empty skeleton with the MCM hash. |
| `assign-ids --feature ID` | raw `ctc.json`, `evidence.json`, inventory | `ctc.json` | Cases whose `id` is `TBD` or empty get the next free id for their unit prefix (after the highest number among the existing cases and the root `retired_ids` list, so a removed case's number is never reused; existing ids are never renumbered). Works before schema validation. |
| `check-ctc --feature ID` | `ctc.json`, `evidence.json`, MCM, code | nothing | Errors: `schema`, `duplicate_id`, `id_unit_mismatch`, `unit_unknown`, `evidence_ref_unresolved`, `failure_message_misuse`, `outcome_failure_missing`, `specified_without_reason`, `approved_without_approval`, `delta_fix_without_rationale`, `stale`, `evidence_missing`. Warnings: `unit_uncovered`, `duplicate_case`, `no_negative_case`. |
| `approve-ctc --feature ID --by NAME [--date YYYY-MM-DD]` | as `check-ctc` | `ctc.json`, `frozen.json` | Needs zero errors. Draft cases become approved with `{by, date}`; `frozen.json` gets `ctc_sha256`. Reports unanswered `open_questions`. |
| `apply-legacy-results --feature ID` | `results/legacy.json`, `ctc.json` | `ctc.json` (only `legacy_verification`) | `pass` becomes `executed`; `not-executable` becomes `specified` with the runner's reason; `fail` / `error` with a failure class other than the two below are left alone and listed in `legacy_mismatch` (exit 1). `error` with class `environment` is listed in `not_run` and with class `build-error` in `build_errors`: both are tooling problems, not mismatches, and the cases stay `pending` (exit 1). |
| `scaffold-tbs --feature ID --adapter NAME [--force]` | `ctc.json`, adapter manifest | `<ID>/tbs.json` | One binding per unit, every undecided value is the literal `TODO`; collaborator roles and failure kinds from the cases are pre-listed. The adapter must be a valid `target` manifest. Prints its `structure_rules`. |
| `check-tbs --feature ID` | `tbs.json`, `ctc.json`, adapter manifest | nothing | Errors: `schema`, `todo_left`, `binding_missing`, `type_unknown`, `outcome_uncovered`, `collaborator_uncovered`, `unfrozen`, `adapter_mismatch`. Warning: `binding_orphan`. |
| `approve-tbs --feature ID --by NAME` | as `check-tbs` | `tbs.json`, `frozen.json` | Needs zero errors. Sets `status: approved` and `approval.sha256`; `frozen.json` gets `tbs_sha256`. |
| `seal-tests --feature ID --side legacy\|modern --path P [--path P ...]` | the test files | `frozen.json` | Records the sha256 of each generated test file (paths relative to `--root`, inside it). Nothing is written if one path is missing. |
| `freeze-check --feature ID` | `ctc.json`, `tbs.json`, `frozen.json`, sealed files | nothing | Problems: `not_frozen`, `ctc_not_frozen`, `tbs_not_frozen`, `ctc_changed`, `tbs_changed`, `test_changed:<path>`, `test_missing:<path>`. Exit 1 on any. |
| `check-results --feature ID --side legacy\|modern` | `results/<side>.json`, `ctc.json` | nothing | Result schema, `feature_mismatch`, `side_mismatch`, `duplicate_result`, `unknown_ids`, `missing_ids`; counts by status and failure class. |
| `gate --feature ID [--attempt N] [--max-attempts 3]` | everything above | `<ID>/gate.json` | Verdict `pass`, `fail` or `escalate` (attempt >= max and not passing). Lists failing ids by failure class. Appends to `history`. When every failing case failed only with class `environment` (the tests could not run), the verdict is `fail` with `blocked_by: environment` and `attempt_recorded: false`: nothing was tested, so nothing is written to `gate.json` and it never escalates. Exit 0 only on `pass`. |
| `review-pack --feature ID` | `ctc.json`, `tbs.json`, inventory | `<ID>/review-pack.md` | Rewrites only the generated blocks (`summary`, `cases`, `deltas`, `binding`); the `## Decisions needed` section is left as `<!-- agent: fill in -->` on first write and kept untouched afterwards. If a marker is missing it refuses rather than overwrite. |
| `status` | inventory, features.json, all per-feature files | nothing | Per feature: units in scope, ctc and tbs state, legacy / modern result counts, gate, `phase`; plus `next` and `waiting_on`. Exit 1 when `inventory.json` is missing. |
| `parity` | all per-feature files | `parity.json`, `parity.md` | Cases, approved, executed, specified, legacy and modern pass counts, deltas by decision, gate verdict per feature; totals and the executed share. |
| `adapters [--check NAME]` | `<config-dir>/unit-test-adapter-*.yml` | nothing | Lists manifests with `role`, `language` and validation errors. |
| `adapters --resolve --role source\|target` | `.legacyleap/metadata.json` (else `metadata.json`), manifests, `<legacyleap_plugin>/configs/<migration_config>/target_tech.json` | nothing | Prints `{adapter, role, via, manifest_path}`. `via: explicit` when the metadata names `unit_test_source_adapter` / `unit_test_target_adapter`; otherwise `via: match`: the manifests' lowercase `match` words are looked for in the stack values of the metadata (source: `legacy_backend`, `legacy_framework`, `legacy_frontend`, `legacy_application_type`; target: `target_backend`, `target_language`, `target_backend_technology`, `target_technology`, plus the three stack values of `target_tech.json`). One manifest with the most matches wins; a tie, or no match, exits 1 with `error` and `candidates`. Metadata paths that are absolute or leave `--root` are ignored. |

## Files

| File | Written by | Notes |
|---|---|---|
| `<specs-dir>/inventory.json` | `inventory`, `classify` | Schema `schemas/inventory.schema.json`. |
| `<specs-dir>/<ID>/evidence.json` | `evidence` | Not schema-checked; the source of truth for `unit_unknown`, `id_unit_mismatch`. |
| `<specs-dir>/<ID>/ctc.json` | agents, `scaffold-ctc`, `assign-ids`, `approve-ctc`, `apply-legacy-results` | Schema `schemas/ctc.schema.json`. |
| `<specs-dir>/<ID>/tbs.json` | agents, `scaffold-tbs`, `approve-tbs` | Schema `schemas/tbs.schema.json`. |
| `<specs-dir>/<ID>/frozen.json` | `approve-ctc`, `approve-tbs`, `seal-tests` | `ctc_sha256`, `tbs_sha256`, `tests.<side>.<path>`. |
| `<specs-dir>/<ID>/results/legacy.json`, `modern.json` | runner agents | Schema `schemas/result.schema.json`. Optional `results/supplemental.json` (`{"total": n, "passed": m}`) is read by `parity`. |
| `<specs-dir>/<ID>/gate.json` | `gate` | `history[]` and `latest`. |
| `<specs-dir>/<ID>/review-pack.md` | `review-pack`, agents | |
| `<specs-dir>/parity.json`, `parity.md` | `parity` | |

Writes are atomic (a sibling `.tmp` file, then `os.replace`).

## Case id rule

An id is `CTC-<SLUG>-<NNN>`.

- `SLUG` is the unit's name in upper case, every run of characters outside `A-Z 0-9` becoming one `-`, dashes trimmed at both ends (`applyDiscount` gives `APPLYDISCOUNT`, an empty result gives `UNIT`).
- Units that end up with the same slug are told apart in three steps, each applied only to the units still colliding: add `-` plus the slug of the last segment of the parent's qualified name; add `-A<n>` where `n` is the number that follows the unit name in its qualified name (the parameter count); add `-V<k>`, `k` counting from 1 in part id order.
- `NNN` is a three-digit sequence per prefix, starting at 001. `assign-ids` continues after the highest number in the file or in `retired_ids`; `check-ctc` fails with `retired_id_reused` if a case uses a retired id.

The prefix is computed from the whole inventory when `evidence` runs and stored in `evidence.json` (`id_prefix`); `check-ctc` and `assign-ids` use that stored value. Adding a unit with a colliding name later changes the prefix of the units it collides with, so run `evidence` again and check the ids.

## Code and line numbers

`code.text` is the text the scan kept for the part (`scan_assessment_reports/code/part/<file>`; only the file name of the MCM's `code_file` is used, because it can hold a path from the machine that ran the scan). The MCM's `line_start` / `line_end` are relative to that text, not to the legacy file, so they are returned as `mcm_line_start` / `mcm_line_end` and are not used for citations. The tool finds the text in the legacy file and returns `file_line_start`, `file_line_end` and `numbered` (every line prefixed with its file line number). `code.basis` says how: `file` (text located), `estimated` (unit found by name, no scan text), `unknown`. `code:<path>:<a>-<b>` evidence refs are file lines and are checked against the file length.

## Result and gate rules

- `check-results`: a legacy result is required for every case (cases are verified on legacy before they are approved); a modern result is required for every approved case.
- `gate` passes only when there is at least one approved case, every approved case has a modern result `pass`, `freeze-check` is clean (both hashes present and unchanged, sealed files unchanged), and the build did not fail.
- The cases hash leaves out `status`, `approval` and `legacy_verification`, so approving or applying legacy results does not change it. The binding hash sorts bindings by `part_id`.

## Binding types

Neutral types: `string`, `integer`, `decimal`, `boolean`, `date`, `datetime`, `id`, `bytes`, `list<T>`, `optional<T>`, `map<K,V>`, or a record declared in the same binding. A return type may also be `none`.

## Standalone use

The package imports only the Python standard library. Manifests are read with PyYAML when it is installed and otherwise with a small built-in reader (maps, lists, quoted and plain scalars, inline `[a, b]` and `{a: b}`, `|` and `>` block scalars, `#` comments).

Tests: `python3 -B -m unittest tests/test_unit_test_facts.py` from the repository root.
