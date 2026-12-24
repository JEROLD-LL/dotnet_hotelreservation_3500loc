---
name: feature-facts-testing
description: Use when writing or extending unit tests for the feature_facts tool (evaluate, overrides, board, neo4j_mcm, features, facts, mcm). Explains the testing flow, the shared Builder/spring_shop fixtures, the three fixture strategies, and the per-module test map so every new test file follows one pattern.
---

# feature_facts testing

The `feature_facts` tool turns an MCM (parts + CALLS) into a feature list, evaluates
it, and tracks spec status. Its modules are plain Python files imported by bare name.
This skill is the single reference for how the unit suite is built: the flow the tests
exercise, the fixtures they share, and which fixture strategy fits each module. Read it
before adding a test file, and point each new file's module docstring back at it so the
suite stays coherent.

Procedure for *running* the tool lives in `README.md`; the *algorithm* lives in
`FEATURE_EXTRACTION.md`. This skill covers only the tests.

## How the suite runs

- Plain `unittest`, no pytest, no `__init__.py`, no `conftest.py`.
- From the repo root:
  - whole suite — `python3 -m unittest discover -s tests/feature_facts -v`
  - one file — `python3 -m unittest discover -s tests/feature_facts -p test_evaluate.py -v`
- Every test file puts the tool directory on `sys.path` so the flat modules import by
  bare name. Copy this shim verbatim at the top of each new file:

  ```python
  import sys
  from pathlib import Path
  TOOL = Path(__file__).resolve().parents[2] / "profiles" / "default" / "tools" / "feature_facts"
  sys.path.insert(0, str(TOOL))
  ```

  `parents[2]` climbs from `tests/feature_facts/<file>.py` to the repo root. All module
  imports that follow carry `# noqa: E402` because they come after executable code.

## The testing flow (end to end)

Most behavior is reached through the real pipeline, not mocks. The chain, and where
each module sits in it:

```
Builder / spring_shop()         build synthetic parts + CALLS
      -> MCM.from_dict(...)      mcm.py        the graph: screens, operations, owned, navigation
      -> features.group(mcm,     features.py   group screens into features (_Features: feats, member)
           {"overrides": ...})   overrides.py  replay reviewed corrections (move/merge/split/rename/platform)
      -> facts.index(mcm, feats, facts.py      pointer-only index evaluate reads (SCHEMA_VERSION = "5")
           broken, snaps, rel)
      -> evaluate.evaluate(mcm,  evaluate.py   9 checks -> findings + verdict_hint
           index, snaps)
      -> board.rows / board.     board.py      spec status, stale_reason, orphaned specs (reads spec files)
           orphaned_specs(root, index)
```

`neo4j_mcm.py` sits *before* this chain — it is an alternative way to produce the same
`MCM` from a Neo4j database instead of JSON, so its tests stand alone (see its row).

To reach a specific `evaluate` check, build the index through the real pipeline, then
mutate the index dict just before evaluating (see the `run_evaluate(edit=None)` helper
pattern). `snaps` is always `{"snapshot_folder": None, "images": {}}` unless a test
needs images.

## Shared fixtures

`tests/feature_facts/test_grouping.py` owns the fixtures. **Import them, never copy them:**

```python
from test_grouping import Builder, spring_shop, membership
```

- `Builder` — accumulates `parts` and `rels`, then `.mcm(profile)` calls
  `MCM.from_dict`. API: `cls(qname, path, layer=, kind=, language=, intent=, behavior=,
  loc=)`, `method(owner, name, sql=, table=, behavior=)`, `call(a, b)`, `mcm(profile)`.
  `profile` is `"auto"` or an explicit name (`"java-spring"`, `"dotnet-aspnet"`). Reuse a
  Builder freely — `.mcm()` deep-copies, so one instance can be regrouped.
- `spring_shop()` — returns a populated `Builder` (call `.mcm("java-spring")` on it) for a
  layered app: Controllers -> Services -> Repositories, shared `AuditLogger`/`StringUtils`,
  an `Unused` util, and `Login`/`Author` screens. The backbone for evaluate/overrides tests.
- `membership(feats)` -> `{slug: sorted(screens)}`, for comparing groupings.

## Three fixture strategies — pick one per module

1. **Real pipeline (synthetic MCM).** Build with `Builder`/`spring_shop`, run
   `features.group` + `facts.index` + `evaluate.evaluate`, then assert on findings, or
   mutate the index to trigger one check. Use for `evaluate.py` and the integration side
   of `overrides.py`. Highest fidelity.
2. **Tiny object under test.** Import the real small class and drive it directly — no MCM.
   For `overrides.py` unit tests, use a real `features._Features` (`feats` OrderedDict,
   `member` dict, `add`, `join`), pre-populate it, and call `overrides._apply_one(None, fs,
   {...}, kebab, title)` — `mcm` and `title` are unused, pass `None`/`kebab`/`title` from
   `features`. Lets you assert the exact problem string per op.
3. **Temp filesystem.** For `board.py`, write `specs/<fid>/<fid>.md` (with an `## Approval`
   table) + `evidence.json` under a `tempfile.TemporaryDirectory()`, mirroring
   `test_grouping.py`'s `SpecStatusTest.write_spec`. For `neo4j_mcm.load()`, inject a fake
   `GraphDatabase` driver instead of a real DB.

## Per-module test map

| Module | File | What to cover | Fixture strategy |
|---|---|---|---|
| `evaluate.py` | `test_evaluate.py` | the 9 checks (coverage, dependency_evidence, cohesion, split_siblings, naming, layering, operations, effort, snapshots) + `verdict_hint`; pure `_words`/`_components` | 1 (real pipeline + `run_evaluate(edit)`), plus direct calls for the two pure helpers |
| `overrides.py` | `test_overrides.py` | every op (move/merge/split/rename/platform), each exact problem literal, empty-feature cleanup, slug suffixing, `load()` JSON branches | 2 (`_Features` + `_apply_one`), 3 (temp dir for `load`) |
| `board.py` | `test_board.py` | `spec_status` status coercion + stale-reason priority, `rows()`/`waiting_on`, `orphaned_specs()`, `next_feature`, `_short`, `_spec_cell`, `render`, `write_readme` (incl. its heading-splice edge case) | 3 (temp dir + spec files) |
| `neo4j_mcm.py` | `test_neo4j_mcm.py` | pure helpers (`_parse_json`, `_decode_blob`, `_source_loc_path`, `_from_flat`, `_from_blobs`, `_normalize`); `load()` happy/empty/error/missing-driver | pure dicts; fake `GraphDatabase` for `load()` |
| `features.py` | `test_features.py` (+ `test_grouping.py`, `test_overrides.py`) | `screen_rules` strategy end-to-end (platform/auth/shell/data/attach/standalone); `entry_footprint` edge cases (no-UI CALLS roots, shell, pure nav/name-prefix affinity, support-vote ties); `_plan`'s reads-merge and dependency-cycle breaking (`_cycle`); `_effort`'s XL fallback; `auth_token`'s regex fallback | 1 (real pipeline via `Builder` + `desktop-legacy`/`java-spring` profiles), plus direct calls for the two pure helpers |
| `facts.py` | `test_facts.py` | `index()` pointer shape + evaluate contract; `evidence()`'s `_method`/`_screens`/`_backend`/`_cross_feature`/`_terms`/`_mentions`/`_security`/`_triggers`/`_endpoint`/`_merge_ep`/`_apis` (incl. PUT/DELETE merge and gap-patch); `SCHEMA_VERSION == "5"` | 1 (real pipeline for `index()`/`evidence()`) + 2 (direct calls on synthetic dicts/MCMs and a `StubMCM` for `_apis` edge cases) |
| `mcm.py` | `test_mcm.py` (+ `test_grouping.py` and others) | constructor/`from_dict` error paths, `deps()` JSON edge cases, known-object/`_bare`/`_entity_object` resolution, `external_api_deps`/`screen_external_apis`/`libraries`, skip-reason branches, screen collisions & odd method attachment, designer UI evidence, operation merging, `contract_gap`, CALLS navigation, `reach()`'s unattached walk, `name_clash`/`event_of`/`controls` | 1 (`Builder`/raw dict construction) + 2 (direct calls on a built MCM for small branches) + 3 (tempfile for the `MCM(path)` constructor) |
| `scaffold.py` | `test_scaffold.py` | table helpers (`cells`/`repair_separators`/`_table`), evidence helpers (`_link`/`_fix`/`user_facing`/`_trigger_text`), the 3 generated blocks (`gen_snapshots`/`gen_apis`/`gen_contracts`) + orphaned `gen_evidence`, `block()`/`sync()` caching and idempotency, and `build()`'s header/FR/NFR/UI/Backend/DataModel/E2E/OutOfScope branches | 2 (hand-built evidence.json dicts; no profile exercises UI controls/events through the real pipeline) |
| `verify.py` | `test_verify.py` | file-existence (missing/malformed evidence & spec), title/duplicate/missing/ordering section checks, `table_shapes`, generated-block missing/changed, per-section emptiness (summary/scenario/gherkin/FR/SC/UI/backend/E2E), approval status+approved-field+sha checks, broken/external/anchor links, FR/NFR citation checks, all 4 `unknown_token` kinds, plus pure helpers (`paths`/`sections`/`table_shapes`/`approval`/`_norm`) | 3 (temp dir + evidence.json + spec built via `scaffold.build` then mutated) |
| `endpoint_strategies.py` | `test_endpoint_strategies.py` | `DatabaseEndpointStrategy` (SELECT/INSERT/UPDATE/DELETE branches, purpose-inference, sensitive-column handling), `HttpApiEndpointStrategy` (verb/path regex, path-param extraction, skip-on-no-match), `ExternalServiceStrategy`, `EndpointStrategyFactory` (dispatch/case-insensitivity/fallback/register), pure helpers | 2 (direct instantiation with synthetic operation/dep dicts — module has no feature_facts imports) |
| `snapmap.py` | `test_snapmap.py` | `discover`/`resolve_folder` directory walking, `_norm`/`words` helpers, `match`/`match_words` fuzzy-matching branches, `build()`'s manual-entry preservation and JSON/unknown-screen errors, `unmatched`/`unconfirmed`/`counts`/`images_of` | 3 (temp dir for `build`/`discover`; direct calls for pure helpers) |
| `openapi.py` | `test_openapi.py` | `_props_to_schema`, `_response_content_schema` per RESP_* kind, `_build_responses` per HTTP verb (+fallback), `_operation_id` camelCase/collision/fallback branches, `_build_operation` (tags/params/body/security/traceability), `build()` (placeholder, security components, data_objects schemas, tags, multi-contract paths) | 2 (hand-built contract/evidence dicts, no MCM) |
| `roadmap.py` | `test_roadmap.py` | `build()` markdown (header, feature lines, depends_on note, grouped/fallback endpoint lines, checkbox round-trip via `existing_text`); `endpoint_entries`/`_grouped_entries` dedup + noise filtering; pure `_parse_checked`/`_method_name`/`_is_noise`/`_best_endpoint`/`_best_api_endpoint` | 1 (real pipeline via `spring_shop`/`Builder` + `facts.index`), 2 (direct calls for pure helpers) |
| `__main__.py` (Neo4j snapshot cache) | `test_neo4j_cache.py` | `features` writes the snapshot, other commands hit it, TTL expiry, TTL 0, other project, corrupt file, Neo4j down with a fresh snapshot, `_neo4j_cache_ttl` | 3 (temp root dir); fake `neo4j_mcm.load` that counts calls and returns a real MCM; `make_args` needs `command` and `neo4j_cache_ttl` |
| `__main__.py` | `test_main.py` | every `cmd_*` dispatcher (happy path + error branches), argparse wiring/dispatch via `main()`, and the small helpers (`emit`, `_write_atomic`, `write`, `_load_json`, `load`, `_overrides`, `snaps`, `refresh_readme`, `_name_clashes`) | 1 (real pipeline via `Builder`/`spring_shop`) + 3 (temp root dir with an on-disk MCM JSON file); module loaded via `importlib.util.spec_from_file_location` (never `import __main__`); Neo4j path exercised with a fake `neo4j_mcm` module patched into `sys.modules`, no real network |

## Conventions and gotchas

- **Assert findings by `check` + `message`, not by `id` or list position.** `evaluate`
  assigns ids `E01`, `E02`, … in emission order, then *re-sorts* findings by
  `(rank[severity], check, id)` before returning. Position and id order do not match.
  A helper like `findings_for(out, check)` or `has(out, check, severity)` keeps tests robust.
- **Exact string literals are the contract.** Error and stale messages are asserted
  verbatim: e.g. overrides `"unknown op 'foo'; use one of move, merge, split, rename,
  platform"`, `"every override needs 'by' and 'reason'"`; board
  `"screens changed: added X removed Y"` (note: no comma between the added and removed
  clauses). Match these character for character.
- **`verdict_hint`** is one of `"NOT READY"` (any fail), `"READY WITH WARNINGS"` (any
  warn), `"READY"`.
- **`spec_status` omits `stale_reason`** only in the `"not written"` branch — assert the
  key's absence there and its presence (possibly `None`) otherwise.
- **`board.rows()` raises `KeyError`** on a `depends_on` id that is not a current feature
  (the `waiting_on` pass indexes `state[d]`). A test should pin this failure mode so a
  future fix is a conscious choice, not a silent behavior change.
- **File-writing code** (`board.write_readme`, `overrides.load`) must be tested against a
  temp path, never a repo file.
- `facts.SCHEMA_VERSION` is `"5"`; the `old_tool` stale branch compares against it.

## Adding a new test file — checklist

1. Start the module docstring with: `Follows the feature-facts-testing skill.`
2. Paste the `sys.path` shim; import modules under test by bare name (`# noqa: E402`).
3. `from test_grouping import Builder, spring_shop, membership` as needed — don't re-create fixtures.
4. Choose one fixture strategy from the table above.
5. Assert by `check`/`message` and on exact literals; keep file-IO in a temp dir.
6. Run `python3 -m unittest discover -s tests/feature_facts -v` and confirm green.
