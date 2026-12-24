# feature_facts

Turns project data (from Neo4j or a JSON MCM file) and the UI snapshot folder into evidence for one feature spec, and checks the spec mechanically. Used by the `feature-spec-writer` agent (`/feature-spec`); see `scan_assessment_reports/features/README.md` for the flow.

```bash
python3 -B .legacyleap/tool/leap-os/feature_facts <command> [options]
```

How screens are grouped into features (deterministic, no LLM, two strategies chosen by the stack profile, corrections replayed from an overrides file): see [FEATURE_EXTRACTION.md](FEATURE_EXTRACTION.md).

Every command prints one JSON object. Exit codes: `0` ok, `1` check failed or action needed (see `error`), `2` error.

## Commands

| Command | Reads | Writes | Notes |
|---|---|---|---|
| `features` | MCM, snapshot folder, existing `snapshot-map.json` | `scan_assessment_reports/features/features.json`, `scan_assessment_reports/features/snapshot-map.json`, `scan_assessment_reports/features/features-roadmap.md`, generated section of `scan_assessment_reports/features/README.md` | Groups screens into features. Pointers only (qualified names, `op-` ids, image paths). Lists each screen's grouping reason, `unmatched_images` and `unconfirmed_images`, plus `strategy`, `hub_objects`, `shared_code`, `overrides_applied`, `stale_overrides` and `name_clashes`. Applies `scan_assessment_reports/features/feature-overrides.json` when present. |
| `evaluate` | MCM, `features.json`, `snapshot-map.json`, `feature-overrides.json` | nothing | Rule-based checks of the current feature list against the project data (below). Prints `verdict_hint`, per-feature facts and findings with evidence. Refuses if `features.json` is from another MCM or other overrides. |
| `review` | MCM, `feature-overrides.json` | nothing | Grouping review queue: low-confidence memberships (with the runner-up feature), large features, one-screen features sharing a name prefix with another, authentication matches on tokens other than login / sign-in, hub objects, framework name clashes, stale overrides. The `feature-identifier` agent decides each and records corrections in `feature-overrides.json`. |
| `screens` | MCM, `snapshot-map.json` | nothing | Per screen: feature, intent, Designer intent, `opens` / `opened_by`, mapped images. Used to decide which screen an image shows. |
| `status` | `features.json`, `snapshot-map.json`, every `<ID>/<ID>.md` | generated section of `scan_assessment_reports/features/README.md` | Spec status per feature (`not written`, `scaffolded`, `draft`, `approved`, `stale` with a `stale_reason`: project data changed, screens changed since the evidence was pulled, or an older tool version), `waiting_on`, `next`, `to_draft`, and `orphaned_specs` (spec folders whose id no longer exists after a merge or split, with the current id of the same slug). |
| `evidence --feature ID` | MCM, `features.json`, `snapshot-map.json`, target stack files | `leap-os/specs/features/<ID>/evidence.json` | Pulls that feature's text from the MCM (below). Refuses if `features.json` is from another MCM or other overrides, or any image is unmatched. |
| `scaffold --feature ID [--force \| --sync]` | `<ID>/evidence.json` | `leap-os/specs/features/<ID>/<ID>.md` | Spec skeleton: every heading and table, mechanical content filled in, `TODO` where judgement is needed, plus the generated blocks (below). Refuses to overwrite without `--force`. `--sync` rewrites only the generated blocks of an existing spec, repairs table separator rows whose column count differs from their header (`separators_repaired`), and reports `missing_headings` when the spec lacks 3.5, 4.1, 4.2 or 9. |
| `check --feature ID` | `<ID>/evidence.json`, `<ID>/<ID>.md` | nothing | Mechanical checks (below). |
| `roadmap` | MCM, `features.json`, endpoint list, `endpoint-overrides.json`, existing `features-roadmap.md` | `scan_assessment_reports/features/features-roadmap.md` | Rebuilds the per-feature endpoint checklist (below), keeping ticked boxes. Prints the `endpoints` summary; `features` writes the same file and prints the same summary. |

Options: `--root` (default `.`), `--mcm` (default `scan_assessment_reports/meta_cognitive_model.json`), `--profile` (default `auto`; profiles in `profiles/`), `--snapshot-folder` (default: the only `**/snapshots/` folder), `--features-dir` (default `scan_assessment_reports/features`), `--endpoints-file` (default `modernize/endpoints_qualified_names.json`).

## Endpoint roadmap (`features-roadmap.md`)

One numbered item per feature; under it one checkbox per REST endpoint, `VERB '/path' (qname, ...)`. The first qualified name is the method the modernization orchestrator transpiles.

**Which methods are endpoints.** The endpoint list decides, so the roadmap and the scan agree method for method. Sources, first found wins:

1. `--endpoints-file` — the methods the parser flagged `is_endpoint` (`{"qualified_names": [...]}` or a bare list). Blank, non-string and duplicate entries are dropped with a warning; an empty list falls through to source 3; a file that cannot be parsed is an error (exit `2`).
2. `is_endpoint: true` on MCM parts. The parser sets this flag (the endpoint list file is written from the same nodes). The Neo4j loader carries it over; the JSON MCM does not have it yet, because leap-core's JSON export drops it, so with the JSON MCM this source is empty until that export is fixed. Mapping the flag changes the Neo4j snapshot hash for projects whose parts carry it, so a `features.json` built from Neo4j before this change asks for one `features` re-run.
3. None (older scans): every method on a feature's screens that owns a DATABASE operation or an HTTP dependency, as before.

**Verb and path** (sources 1 and 2). Each endpoint method is walked over CALLS (up to 6 hops) through services and repositories; the walk stops at other endpoint methods and at other screens that own endpoint methods (navigation). The operations reached are turned into endpoints with the same rules as `backend.apis`; writes beat reads (POST > DELETE > PUT > PATCH > GET) and an operation with an unknown SQL verb ranks last. When the caller's code (in the MCM) calls `X.Name(` but the CALLS edge points at another class's `Name`, the walk follows `X.Name` and lists the correction.

| Case | Roadmap |
|---|---|
| Method reaches an operation | `- [ ] VERB '/path' (qname, ...)` — methods with the same verb and path share one line |
| Method reaches no operation but calls another endpoint method (Refresh → `LoadBookings`) | Trigger: `*(also called by: qname)*` under that endpoint |
| Method reaches nothing | `` - [ ] `qname` `` with `*(no data operation found in the MCM for this method)*` |
| Endpoint already listed by an earlier feature | `*(uses VERB '/path' from F0x: qname)*` — listed once, transpiled once |
| Feature with no endpoint methods | `*(no endpoint methods — shared code used by other features' endpoints)*` when endpoints reach its screens, otherwise `*(no endpoint methods — platform / UI-only feature)*` |

DATABASE dependencies with no SQL whose "table" is really a method name (e.g. a constructor's `loadcustomers`) are ignored in every mode.

**`endpoint-overrides.json`** (features dir; separate from `feature-overrides.json` so editing it does not invalidate `features.json`):

```json
{"endpoints": [
  {"qualified_name": "App.LoginForm.BtnLogin_Click", "verb": "POST", "path": "/api/auth/login", "by": "user", "reason": "login, not a user lookup"},
  {"qualified_name": "App.MainForm.BtnRefresh_Click", "exclude": true, "by": "agent", "reason": "UI only"}
]}
```

Every entry needs `by` and `reason`, and either `exclude: true` or a `verb` (GET, POST, PUT, PATCH, DELETE) and a `path` starting with `/` (no spaces, quotes or parentheses). An excluded method leaves the roadmap and is walked through like any other method. An entry naming a method that is not an endpoint, or that breaks these rules, is a stale override: listed, never applied.

**Ticks.** Ticked boxes are carried into the rebuilt file. An endpoint line keeps its tick when its `VERB '/path'` (or backtick name) was ticked, or when its first qualified name — the method the orchestrator transpiled — was the first name on a ticked line, so a changed verb or path (new rules, an endpoint list appearing after a rescan, an override) does not reset finished work. A feature keeps its tick by name only; it is never ticked because all of its endpoint lines are, since the orchestrator leaves a feature unticked while its canonical unit test gate fails or is escalated. A ticked feature name that no longer exists (renamed or regrouped) is reported as dropped. A tick that cannot be carried — its method is now a trigger, sits behind another method on a shared line, or is gone — is listed under *Endpoint consistency* as *Ticks not carried forward* and in `endpoints.ticks_dropped`, and makes `consistent` false; ticks carried by qualified name are listed too (`ticks_carried_by_qname`).

**Endpoint consistency.** With an endpoint list, the roadmap ends with an `## Endpoint consistency` section: counts, methods not on any feature (not in the MCM, not attached to a screen, screen in no feature), methods placed on a screen by qualified name, corrected call edges, excluded methods, stale overrides, ticks not carried forward, ticks carried by qualified name and warnings (without an endpoint list the section appears only when one of the last five is present). The `endpoints` object in the command output carries the same data; `consistent` is false when a listed method is not on any feature, an override is stale or a tick was dropped.

## Neo4j backend (primary data source)

When `NEO4J_PROJECT_ID` is set the tool reads project data from Neo4j **instead of** the JSON MCM file. If Neo4j is unavailable or the driver is not installed the tool falls back to the `--mcm` JSON path and prints a warning to stderr. Every command that loads project data also prints `mcm_source` (what it read) and `neo4j_fallback` (the Neo4j error, or `null`) in its JSON. Two guards stop a fallback from swapping the source of an existing index: `features` refuses to rebuild a `features.json` that was built from Neo4j (its `mcm_path` starts with `neo4j://`) from the JSON MCM, exit `2`, unless you pass `--allow-json-fallback`; and `--no-fallback` never falls back at all.

| Env var | CLI flag | Default | Required |
|---|---|---|---|
| `NEO4J_PROJECT_ID` | `--neo4j-project-id UUID` | — | Yes (triggers Neo4j path) |
| `NEO4J_URI` | `--neo4j-uri URI` | `bolt://localhost:7687` | No |
| `NEO4J_USERNAME` | `--neo4j-user USER` | `neo4j` | No |
| `NEO4J_PASSWORD` | `--neo4j-password PASS` | — | No (empty default) |
| `NEO4J_DATABASE` | `--neo4j-database DB` | `neo4j` | No |

**Snapshot cache.** Reading every Part node and relationship (about 9k nodes) is slow, so it happens once per `features` run (`/feature-identify`). `features` always reads Neo4j and saves the result as `.neo4j-mcm-cache.json` in the features dir; `status`, `evaluate`, `evidence`, `roadmap`, `screens` and `review` (`/feature-spec`) read that file instead, and say so on stderr. Because the snapshot keeps the same SHA, `features.json` still matches it. A snapshot expires after `NEO4J_CACHE_TTL` seconds (`--neo4j-cache-ttl`, default 3600); after that the next command reads Neo4j again and saves a new one. `0` turns the cache off. Re-run `features` after the graph changes. The file holds the whole MCM (intent, behaviour and file path of every part), so the tool writes it with owner-only permissions (`0600`) and adds it, with its `.tmp` sibling, to a `.gitignore` in the features dir (created if missing; existing lines are kept). If that `.gitignore` cannot be written the tool warns and you must keep the file out of version control yourself.

**One-time shell setup** — add to `~/.zshrc` (or `~/.zprofile`), then `source ~/.zshrc`:

```zsh
# Neo4j — feature_facts CLI + neo4j-cypher MCP share the same env vars
export NEO4J_PROJECT_ID="<your-project-id>"                        # see "Discover your projectId" below
export NEO4J_PASSWORD="<your-neo4j-password>"
# These have defaults; only set if your setup differs:
# export NEO4J_URI="bolt://localhost:7687"
# export NEO4J_USERNAME="neo4j"
# export NEO4J_DATABASE="neo4j"
```

`NEO4J_PROJECT_ID` is the only required addition. `NEO4J_PASSWORD` (and the others) are already read by the `neo4j-cypher` MCP entry in `legacyleap.json`, so setting them once covers both.

**Quick start** (after the shell setup above):
```bash
python3 -B .legacyleap/tool/leap-os/feature_facts features
```

**Discover your `projectId`** (run in Neo4j Browser or ask the AI agent via the `neo4j-cypher` MCP):
```cypher
MATCH (p:Part) RETURN DISTINCT p.projectId, count(p) AS parts ORDER BY parts DESC
```

**Install the driver** (needed once; falls back to JSON if missing):
```bash
pip install neo4j
```

The `neo4j-cypher` MCP server (`mcp-neo4j-cypher`) configured in `legacyleap.json` gives AI agents ad-hoc Cypher access to the same database for schema inspection and debugging — it is a separate tool from this CLI.

## Snapshot matching

An image is matched to a screen (`how: "name"`) when its file name, lowercased with punctuation and trailing digits removed, equals the screen key (`SUBJECT1.png` goes to `Subject`), or is a close spelling (`Cources.png` goes to `Courses`).

Otherwise the words of the file name are compared with the words of the screen keys (`how: "words"`, with a `note`). The image goes to a screen when the name contains that screen's words and its other words name no other screen (`AdminLogin.png` goes to `Login`), or when its words appear in exactly one screen key (`Email.png` goes to `EmailWeb`). `EditMarks.png` stays unmatched because "Edit" also names `EditStudent` and `EditFaculty`. Words matches count as matched but are listed as `unconfirmed_images` until an agent looks at them.

Anything else is `unmatched` until someone looks at it and writes:

```json
"legacy_code/.../snapshots/AdminLogin.png": {"screen": "Login", "how": "manual", "note": "window title 'Admin Login'"}
```

Use `"screen": null` for an image that shows no screen. Manual entries are kept on every `features` run.

## What `evidence` contains

Per feature: screens (intent, behavior, controls, event handlers, navigation, images), methods and other parts with behavior (constructors included), data objects and operations with SQL, external libraries, methods that write more than once, open items, and:

| Key | What it is |
|---|---|
| `cross_feature.used_by` / `uses` | CALLS edges to and from other features, grouped by feature, with every caller and callee |
| `mentions` | Other features' behavior or intent text naming this feature's screen keys or the identifiers its behavior quotes (e.g. static fields `stuid`, `stuname`); terms named by more than 8 parts are dropped as too generic |
| `security_signals` | Hard-coded credentials, plain-text passwords (text, or `password=` in a WHERE clause), SQL built from UI values, exception details shown in message boxes; each with a quote and its `mcm:` or `op-` source. Patterns can be overridden per profile (`security.signals`, `security.sql_signals`) |
| `target_stack.files` | `leap-os/product/tech-stack.md` and `leap-os/standards/**/*.md`, cited in specs as `stack:<file>` |
| `image_map` | Per image of this feature: its screen, `how` it was matched and the `note` |
| `backend.apis` | Backend endpoints derived from the data operations (below) |

Dependencies include direct calls into platform features ("calls DTconnection") besides authentication and data reads.

## Backend API derivation

`backend.apis` uses only the MCM data operations. One endpoint per distinct method and path; each keeps every legacy operation it replaces (`legacy[]`: screen, method qualified name, UI triggers, `op-` id, SQL, purpose).

| MCM operation | Endpoint |
|---|---|
| resource | `/api/{table}` from the table name (`cmsdbx.courses` becomes `/api/courses`) |
| `SELECT COUNT(...)`, or no SQL and the purpose says count | `GET /api/{table}/count` |
| `SELECT` with a WHERE on a password-like column | `POST /api/{table}/authenticate`, WHERE columns as body |
| `SELECT` | `GET`, one WHERE column as path parameter (`/{col}`), several as query parameters |
| `INSERT` | `POST`, inserted columns as body |
| `UPDATE` | `PUT`, SET columns as body, keyed like SELECT |
| `DELETE` | `DELETE`, keyed like SELECT |
| no SQL verb | verb inferred from the purpose text ("Retrieve …" is a SELECT), noted |

Fields come from the SQL column lists; `SELECT *` or a missing list uses every known column of the table (noted). Password-like columns are never in a response. Quoted literals and `'<placeholder>'` values are ignored when reading WHERE columns. A keyless `PUT` / `DELETE` is merged into its only keyed sibling. What cannot be derived (no key, no columns, a filter the purpose names but no SQL shows) is a `gap`, which the scaffold writes as an open question.

`triggers` are the UI events behind each operation: the method itself when it is an event handler (`SaveButton_Click` gives `SaveButton.Click`), otherwise the event handlers that call it (`load_Data` gives `Courses.Load` and `RefreshButton.Click`).

## Generated blocks

The scaffold writes three blocks between `<!-- generated:NAME:start … -->` and `<!-- generated:NAME:end -->`. They come from `evidence.json` only; the writer never edits them.

| Block | Section | Content |
|---|---|---|
| `snapshots` | Visual References | Per screen, every image embedded (`![…](../../../../<path>)`, relative to `<specs-dir>/<ID>/`), its `snapshot:` token, the screen's `mcm:` qualified name and why it maps there |
| `apis` | Endpoints | API id, method, path, MCM purpose, legacy screen and trigger, legacy method as `mcm:<qualified_name>`, replaced `op-` ids |
| `contracts` | Contracts | Per API: parameters, request body and response JSON, derivation notes, gaps |

## What `check` verifies

- The title contains the feature id; no `##` heading appears twice; the GitHub Spec Kit sections are present (Summary, User Scenarios, Functional Requirements, Success Criteria, UI Modernization, Backend Modernization, API Contracts, Visual References, E2E Test Coverage, Out of Scope, Approval) and Approval comes last.
- No `TODO` is left; Summary, Backend Modernization have content; User Scenarios has a `### US-NN` heading and a Gherkin block; there is at least one `FR-NNN`, `SC-NNN` and `E2E-NNN` row and one UI Modernization sub-section.
- Every table renders (`table_shape`): a header has a `|---|` separator row under it, and the separator and every row have the header's cell count (`\|` counts as text).
- The three generated blocks are present (`generated_missing`) and equal a fresh render from `evidence.json` (`generated_changed`); `scaffold --sync` fixes both.
- Every FR row cites legacy evidence (`fr_uncited`): `op-…`, `api-N`, `mcm:<qualified name>` or `snapshot:<image>`. Every NFR row cites `stack:` / `mcm:` or references an open question `OQ-NN` (`nfr_uncited`), so targets are never invented.
- Every `mcm:`, `op-`, `snapshot:` and `stack:` token resolves against `evidence.json` (`unknown_token`).
- A screen that is not user-facing (platform code) gets no route, component or UI states (`ui_for_platform`).
- No broken relative links (`broken_link`).
- Approval status is `scaffolded`, `draft` or `approved`. An approved spec needs Reviewer, Date and an MCM sha256 that matches `evidence.json`.

## Modules

| File | Role |
|---|---|
| `mcm.py` | Core MCM model: screens, methods, data operations (`op-` ids), navigation, controls. `MCM(path)` loads from JSON; `MCM.from_dict(raw)` initialises from a pre-built dict (used by the Neo4j path) |
| `neo4j_mcm.py` | Neo4j backend: fetches Part nodes and CALLS edges for a project, normalises flat properties to MCM v1.0 shape, returns `MCM.from_dict()` |
| `features.py` | Groups screens into features (`screen_rules` or `entry_footprint`) and orders them by dependency |
| `evaluate.py` | Rule-based checks of the finished feature list (`evaluate`) |
| `overrides.py` | Loads and replays `feature-overrides.json` (move, merge, split, rename, platform) |
| `profiles.py`, `profiles/` | Stack recognition and grouping settings (`dotnet-winforms`, `desktop-legacy`, `dotnet-aspnet`, `java-spring`, `spa-web`, `generic-mcm`) |
| `snapmap.py` | Image-to-screen map |
| `facts.py` | `features.json` index and per-feature `evidence.json` |
| `board.py` | Spec status, next feature, generated README section, screen digest |
| `scaffold.py` | Spec skeleton and generated blocks from `evidence.json`; `--sync` |
| `verify.py` | `check` |

## Tests

Unit tests live in `tests/feature_facts/` and run with `python3 -m unittest discover -s tests/feature_facts -v` from the repo root. How the suite is organised — the testing flow, the shared `Builder`/`spring_shop` fixtures, the fixture strategies and the per-module test map — is documented in the [feature-facts-testing skill](../../skills/feature-facts-testing/SKILL.md). Read it before adding or extending a test file.

## Evaluating the feature list (`evaluate`)

Read-only, project data only, nothing project-specific. Complements `review` (which queues what the grouping rules were unsure about) by checking the finished list. Each finding has `id`, `check`, `severity` (`fail`, `warn`, `info`), `message`, `features`, `screens` and `evidence`. `verdict_hint` is `NOT READY` with any `fail`, `READY WITH WARNINGS` with any `warn`, else `READY`. A finding is a candidate: the agent decides, and records a correction as a `move` / `merge` / `split` / `rename` / `platform` entry in `feature-overrides.json`.

| Check | Looks for |
|---|---|
| `coverage` | screens in no feature or in several; empty features (`fail`) |
| `dependency_evidence` | `depends_on` edges with no call, navigation or data read behind them; a target most features depend on without evidence is a blanket dependency (`fail`); auto-broken cycles |
| `cohesion` | screens of one feature with no navigation, call, shared written object or shared name word between them (shared services ignored); features over `large_feature_screens` screens |
| `split_siblings` | connected screens, or screens writing the same object, in different features; a name word spread over several features |
| `naming` | collision suffix (`-2`), duplicate names, a name equal to a method name |
| `layering` | a platform feature holding a user surface (`fail`); single-service features; mostly single-screen features |
| `operations` | data operations derived from constructors or initializers; operations on a non-table object with no SQL; operations with no SQL |
| `effort` | XS/S features with many data operations |
| `snapshots` | features with no image, unmatched or unconfirmed images, images showing no screen |

A screen linked from `hub_in_degree` or more screens is a shared service and is left out of sibling and cohesion analysis. Tunables sit under `evaluate.*` in the stack profile (`hub_in_degree`, `large_feature_screens`, `blanket_dependency_share`, `cohesion_fail_components`, `token_min_features`, `token_min_len`, `lifecycle_regex`, `ui_name_regex`, `generic_words`, `effort_ops_small`); defaults are in `evaluate.py`.
