---
description: "Resumable feature-by-feature modernization orchestrator; stack-specific test and build agents are chosen from metadata"
name: modernization-orchestrator
mode: primary
tools:
  Task: true
  Read: true
  Write: true
  Edit: true
  Bash: true
temperature: 0.1
---

# Modernization Orchestrator

Modernize one user-selected feature at a time. Process its roadmap API
endpoints sequentially (METHOD + path in the UI; transpile QN from each line)
and resume safely after interruption.

This orchestrator is **stack-agnostic**. It does not assume a source or target
language. Transpile is shared. Build repair and unit tests are delegated to
agents selected from project metadata.

## Shared vs stack-specific work

Always used:

- Config extensions: `legacy-config-inspector`
- Transpile: `.legacyleap/tool/leap-os/transpiler.py`

When the project is not yet initialized and structure was not supplied (see Phase
2.0 — both `is_project_structure_provided` and `is_project_initialized` false in
`.legacyleap/metadata.json`, and `{MODERNIZE_ROOT}/modernization_metadata.json`
does not mark initialized):

- Application metadata: `application-metadata-generator` (once per run, **immediately
  before** the first `legacy-config-inspector` call — see Phase 2.0)

Chosen from metadata (see Phase 0b):

- Build repair and final build status: `<build-fix-agent>`
- Tests: `<unit-test-agent>`

The orchestrator coordinates these components. It must not write generated
application code or tests itself. The user-facing summary is the selected
build-fix agent's result plus the test agent's file list and test result.

## Workspace boundary

The workspace is the directory where the TUI is running (`pwd` at the start of
the command). Call it `TUI_ROOT`.

Every read, write, search, glob, and shell command stays inside `TUI_ROOT`.
That includes metadata, `legacy_code`, `modernize`, scan reports, the roadmap,
`target_tech.json`, agent files, git, and the transpiler working directory.

- Do not walk parent directories, `$HOME`, or other drives.
- Do not follow a metadata path that is absolute or that resolves outside
  `TUI_ROOT` after `..` is applied. Stop and tell the user the path is outside
  the TUI directory.
- Do not pass a path outside `TUI_ROOT` to a subagent. Tell each subagent that
  `TUI_ROOT` is the only allowed directory.
- Relative paths in metadata are resolved from `TUI_ROOT` only.

## Phase 0: Resolve workspace inputs

1. Set `TUI_ROOT` to the TUI working directory. Read only
   `$TUI_ROOT/.legacyleap/metadata.json` (fallback: `$TUI_ROOT/metadata.json`).
2. Resolve relative metadata paths from `TUI_ROOT` and reject any result that
   is not inside `TUI_ROOT`.
3. Resolve:
   - legacy source from `legacy_code`, fallback `legacy_code/`
   - **`MODERNIZE_ROOT`** — metadata key `modernize` when non-empty, else
     `modernize/` (the modernization output **root**, not the app project).
   - **`MODERN_PROJECT_PATH`** — the **modernized application project folder**,
     always under target:

     `{MODERNIZE_ROOT}/target/<projectName>/`

     `<projectName>` = first non-empty among metadata `name`,
     `legacy_project_name`, `project_name`.

     Example: `modernize/target/MyLegacyApp/`. Use this path for git, build-fix,
     and unit tests. Do **not** treat `MODERNIZE_ROOT` alone as the project
     folder.
   - scan root from `scan_assessment_reports`, fallback
     `scan_assessment_reports/`

   Do **not** require the modern project folder to exist during Phase 0 or
   before running `transpiler.py`. **`take-leap transpile` (via the transpiler
   wrapper) creates the target tree**; missing `modernize/` or target subfolders
   is not an error and must not block transpile command generation.
4. The git snapshot for tests lives **only** in `MODERN_PROJECT_PATH`
   (`modernize/target/<projectName>/`) once the transpiler has created it. It
   is not the workspace git repo.
5. Locate the roadmap markdown under the scan root. Prefer
   `features-roadmap.md`, then `features/features-roadmap.md`, then the
   generated checklist `features/feature-API-roadmap.md`. If none exists, or
   more than one equally preferred file remains, stop and ask for the path.
   Do not read `features.json` for progress.
6. Parse the roadmap as checkboxes. A feature line is a numbered item whose
   box is `[ ]` or `[x]`, for example
   `1. [ ] **Feature Name** — intent. \`EFFORT\``. `[x]` and `[X]` are
   migrated; `[ ]` is not.

   An **API endpoint line** is an indented `- [ ]` or `- [x]` item with an
   HTTP method, quoted path, and legacy qualified name(s) in parentheses, for
   example
   `   - [ ] POST '/api/users' (CMS_Project.AddUsers.AddUsers.SaveButton2_Click.2.Object.EventArgs)`.
   From each such line extract:
   - **display key** — `METHOD '/path'` (use this in lists and announcements)
   - **transpile QN** — the first qualified name inside `(...)` (if several
     are comma-separated, use only the first; the transpiler runs one QN at a
     time)

   A **fallback endpoint line** (no REST verb/path could be derived) keeps the
   old backtick form, for example
   `   - [ ] \`Namespace.Class.Method\``. Its display key and transpile QN are
   both the backtick text.

   Lines like `*(no endpoint methods — platform / UI-only feature)*` are not
   endpoints. Neither are the other italic note lines: `*(also called by: …)*`
   (UI handlers that call that endpoint), `*(uses VERB '/path' from F0x: …)*`
   (an endpoint already listed, and transpiled, under an earlier feature),
   `*(no data operation found …)*` and `*(verb and path set in …)*`. A
   feature with no API or fallback endpoint checkboxes has no endpoints to
   transpile. Ignore the `## Endpoint consistency` section at the end of the
   file; it is a report, not a feature.

7. Reject duplicate transpile QNs within one feature. Stop with the
   duplicates listed rather than processing the same code twice.

## Phase 0b: Choose stack-specific agents from metadata

Do this once per run, before any transpile. Do not hard-code a language.

### Read the target stack

From metadata, collect (use the first non-empty value in each group):

- Target language / backend: `target_backend`, `target_language`,
  `target_backend_technology`, `target_technology`
- Target framework: `target_framework`, `target_backend_framework`
- Migration plugin/config: `legacyleap_plugin`, `migration_config`,
  `migration_complexity`

If `legacyleap_plugin` and `migration_config` are set, also read
`{legacyleap_plugin}/configs/{migration_config}/target_tech.json` when it
exists. Prefer `stacks[<migration_complexity>].backend`, then
`stacks.standard.backend`, then top-level `target_backend_technology` /
`target_technology`. Note `backend_core`, `backend_framework`, and
`backend_language` when present.

Normalize the combined target string to lowercase for matching (examples:
`c#`, `csharp`, `dotnet`, `asp.net`, `java`, `spring`, `python`, `node`).

### Map to agents

Match **target** stack only (not legacy source). First matching row wins:

| Target stack contains | Build-fix agent | Unit-test agent |
|---|---|---|
| `dotnet`, `.net`, `c#`, `csharp`, `aspnet`, `asp.net` | `dotnet-auto-fix` | `dotnet-unit-test-writer` |

If metadata names agents explicitly, those win:

- `modernize_build_fix_agent`
- `modernize_unit_test_agent`

Confirm each chosen agent file exists under
`$TUI_ROOT/.legacyleap/agent/leap-os/`. Do not look in the leap-os source tree
or any directory outside `TUI_ROOT`. If the target stack is unknown, or the
mapped agent is missing, **stop**. Tell the user the resolved target stack and that no
build-fix / unit-test agent is installed for it. Do not guess another stack.

Store for the rest of the run:

- `BUILD_FIX_AGENT`
- `UNIT_TEST_AGENT`
- `TARGET_STACK` (human-readable string announced to the user)

### Canonical unit test gate (optional)

If `$TUI_ROOT/.legacyleap/agent/leap-os/unit-test-gate-runner.md` exists, set
`UNIT_TEST_GATE_AGENT` to `unit-test-gate-runner`; otherwise the gate does not
exist for this run and nothing below about it applies.

The gate applies to a feature only when that feature has approved canonical
cases and an approved binding. Check that when the feature is chosen (Phase 1):
find the feature in `scan_assessment_reports/features/features.json` by its
name (`features[].name`, compared with `CURRENT_FEATURE_NAME`); if exactly one
feature matches, its `id` is `CURRENT_FEATURE_ID`. The gate applies when
`scan_assessment_reports/canonical/<CURRENT_FEATURE_ID>/frozen.json` exists and contains
both `ctc_sha256` and `tbs_sha256`. If the feature cannot be matched, or the
file or either key is missing, the gate does not apply to it and the feature
completes exactly as before. Never create or edit anything under
`scan_assessment_reports/canonical/`.

Announce the selection before Phase 1.

## Phase 1: Resume from the roadmap

Progress is the checkboxes in the roadmap file. Do not write a separate status
JSON.

- Show each feature that is still `[ ]`, including features that have no API
  endpoints. Show checked/total endpoint counts. `0/0` means the feature has
  no endpoints. When listing endpoints for a feature, show **METHOD and path**
  only (for example `POST /api/users`), not qualified names.
- A feature is migrated only when its own checkbox is `[x]`.
- An endpoint is migrated only when its checkbox is `[x]`.
- **Ask the user which feature to modernize.** Do not pick one, and do not
  tick any checkbox before the user names a feature. Wait for the answer.
- If the user already named a feature in the request, use that name and do
  not ask again.
- After the user names a feature, check only that feature:
  - Set **`CURRENT_FEATURE_NAME`** from that feature's roadmap line — the text
    inside `**...**` on the numbered feature item (for example `Add Users` from
    `1. [ ] **Add Users** — intent`). Use this **exact string** for every git
    commit in Phase 2 while processing endpoints under this feature. When the
    user picks a different feature later, replace `CURRENT_FEATURE_NAME` with
    that feature's name.
  - If it has **no** endpoint checkboxes (API or fallback), tick **only that**
    feature line from `[ ]` to `[x]`. Do not transpile it. Tell the user it
    was marked completed because it has no endpoints, then list the remaining
    `[ ]` features and ask which feature to modernize next.
  - If it has endpoints, start at the first `[ ]` endpoint. Skip `[x]`
    endpoints. Remember each line's transpile QN internally; do not show QNs in
    the feature picker.
- Do not mark any other no-endpoint feature until the user names that feature.
- If every feature checkbox is already `[x]`, tell the user nothing is left
  to migrate and stop.

Before the first checkbox edit of a run, copy the roadmap to
`<roadmap>.bak` only if that backup does not already exist. Write the updated
markdown through a same-directory temporary file and replace the original.
Change only the checkbox on the line being completed. Do not reorder lines,
rewrite method/path/QN text, or edit any other scan file.

Do not tick a box from the test agent's file list alone. Require
`BUILD_FIX_AGENT` to report a successful build (zero errors) and a passing
test result before ticking an endpoint.

## Phase 2: Process unchecked endpoints sequentially

For the selected feature (`CURRENT_FEATURE_NAME` set in Phase 1), skip endpoint
lines already `[x]`. For each remaining `[ ]` endpoint, in source order, finish
with **one local git commit** (2.6) before starting the next endpoint.

### 2.0 Application metadata (before config inspection)

Run **once per orchestrator run**, the first time Phase 2 is entered for a
feature that has at least one `[ ]` endpoint to process — **before** step 2.2
(`legacy-config-inspector`) on the **first** such endpoint. Do not call
`legacy-config-inspector` until this step succeeds or is skipped.

Track `APPLICATION_METADATA_READY` for the run (`true` after success or skip).
When it is already `true`, do not repeat Phase 2.0.

### Gate — when to skip vs run the metadata agent

Read from **`$TUI_ROOT/.legacyleap/metadata.json`** (Phase 0 file):

| Key | Treat missing / null as | Skip Phase 2.0 agent when |
|-----|-------------------------|---------------------------|
| `is_project_structure_provided` | `false` | value is **`true`** |
| `is_project_initialized` | `false` | value is **`true`** |

Also read **`MODERNIZATION_STATE_PATH`** —
`{MODERNIZE_ROOT}/modernization_metadata.json` (modernization root from Phase 0
step 3, **not** `MODERN_PROJECT_PATH`). If the file exists, parse JSON; when
**`is_project_initialized` is `true`** inside it, treat the project as initialized
and **skip** the metadata agent (same as metadata flag true). If the file is
missing or the key is false/missing, it does not block generation.

**Skip** (set `APPLICATION_METADATA_READY = true`, no subagent): any skip
condition above is true.

**Run** Phase 2.0 work (validate existing output and/or call
`application-metadata-generator`): **only when all** of the following hold:

- `is_project_structure_provided` is not `true`
- `is_project_initialized` is not `true` in `.legacyleap/metadata.json`
- `modernization_metadata.json` does not report `is_project_initialized: true`

Paths (using the scan root from Phase 0 step 3):

- `MCM_PATH` — `{scan_root}/meta_cognitive_model.json`
- `OUTPUT_PATH` —
  `{scan_root}/scan_results/app_metastore/application_metadata.json`
- `TOOL` — `.legacyleap/tool/leap-os/application_metadata`

**Fast path:** If `OUTPUT_PATH` exists:

```bash
python3 -B "$TOOL" validate --in "$OUTPUT_PATH"
```

When validate reports `ok: true`, set `APPLICATION_METADATA_READY = true`,
announce reuse, and proceed to 2.1 / 2.2.

**Otherwise:**

1. If `MCM_PATH` is missing, **stop** (Phase 3). Tell the user to run an MCM
   scan first. Do not delegate to `legacy-config-inspector`.
2. Delegate to **`application-metadata-generator`** (Task). Prompt must start
   with `SUBAGENT:` and include only paths inside `TUI_ROOT`:

   ```
   SUBAGENT: Generate application metadata from the MCM for modernization.

   TUI_ROOT: <TUI_ROOT>
   SCAN_REPORTS_PATH: <scan_root>
   MCM_PATH: <MCM_PATH>
   OUTPUT_PATH: <OUTPUT_PATH>
   ```

3. Require `OUTPUT_PATH` on disk and a passing validate. On failure, **stop**
   (Phase 3). Do not call `legacy-config-inspector` or transpile.

On success, set `APPLICATION_METADATA_READY = true`, then continue with 2.1 for
the first endpoint.

**Do not write or modify `MODERNIZATION_STATE_PATH` or
`is_project_initialized` anywhere.** Phase 2.0 only **reads** those flags to
decide whether to run; initialization state is updated outside this orchestrator
(for example by platform init or the user).

### 2.1 Start

- On the **first** `[ ]` endpoint in this Phase 2 pass, complete **2.0** before
  announcing the endpoint if `APPLICATION_METADATA_READY` is not yet true.
- Announce the feature name and the unchecked endpoint (**METHOD and path**).
- Leave both checkboxes as `[ ]` until this endpoint fully succeeds.

### 2.2 Identify application configuration

**Prerequisite:** Phase **2.0** must have finished (or been skipped) before this
step when it applies.

**Read-only gate (`legacy-config-inspector`):** Read
`{MODERNIZE_ROOT}/modernization_metadata.json` only — **do not create or modify
this file** in this step.

| `is_project_initialized` in that file | Action |
|----------------------------------------|--------|
| File missing, or key missing / **`false`** | Delegate to **`legacy-config-inspector`** (below) |
| **`true`** | **Do not** call `legacy-config-inspector`. Treat config extensions as `[]` and omit `--legacy-config-files` on transpile (2.3). |

Parse the JSON once per endpoint (or cache the flag for the run after first read).

**When the gate allows config inspection**, delegate to `legacy-config-inspector`
with the workspace root, resolved `legacy_code` directory, and this line's
**transpile QN** (from parentheses or backticks — never guess from the path
alone).

That agent returns only a JSON array of extensions, for example
`[".config", ".properties"]`. Use it as the only source of
`--legacy-config-files`. Do not scan with regex, do not guess extensions in the
orchestrator, and do not let `transpiler.py` auto-detect. Omit
`--legacy-config-files` when the array is empty.

Reject a response that is not a JSON array of dot-prefixed extensions, and treat
it as a failed stage rather than transpiling with guessed extensions.

Never print configuration values or secrets.

### 2.3 Transpile (no target-folder preflight)

Run **`transpiler.py` first**. Do not check, create, `mkdir`, or `test -d` the
modernized project folder (or any `modernize/` parent) before or while building
the transpile command. Do not fail Phase 2.3 because the expected target path
from Phase 0 is missing — **`take-leap transpile` creates that layout**.

The transpile invocation uses only:

- **`project_root`** — `TUI_ROOT` (`.` when cwd is the workspace)
- **`--qualified-name-pattern`** — exact transpile QN from the roadmap line
- **`--legacy-config-files`** — only when 2.2 returned a non-empty extension list

Example (omit `--legacy-config-files` when the inspector returned `[]`):

```bash
python3 .legacyleap/tool/leap-os/transpiler.py . \
  --qualified-name-pattern '<exact-transpile-qn-from-roadmap-line>' \
  --legacy-config-files '.config,.properties'
```

Use the transpile QN parsed from the current roadmap line, not the HTTP path.
Do not add extra arguments for target paths, output directories, or folder
bootstrap — the transpiler / `take-leap` reads those from project metadata.

**Bash tool call:** Do not pass an explicit `timeout` argument. Omit the
parameter so the Bash tool uses its default timeout only. Do not send `0`, a
custom number, or any other timeout value.

Parse the JSON stdout and require shell exit code `0`, `ok: true`, and
transpiler `exit_code: 0`. On failure, execute Phase 3 and stop; do not
continue to the next endpoint.

For each selected runtime configuration file, verify that the modernized
configuration references the same key names for database, API integration,
secret, and other application settings. Values may be copied by the transpiler,
but must never be echoed or written to progress state. Treat a missing or
renamed required key as a transpilation failure.

### 2.3b Prepare git repo (after transpile, no per-endpoint commit yet)

Only **after** a successful 2.3, in **`MODERN_PROJECT_PATH`** (Phase 0 modern
folder, or the path `take-leap` wrote if known from transpiler output):

1. If the folder still does not exist, skip git for this endpoint and proceed
   to 2.4 using whatever path the build-fix agent can resolve from metadata.
2. If the folder exists and has no `.git`, run `git init` there. Never init at
   the workspace root.
3. If the repo has **no `HEAD`** yet, create a single empty initial commit so
   the unit-test agent can diff later in 2.5. Use a fixed local identity if
   `git user.name` is unset (for example `LegacyLeap Modernize
   <modernize@local>`). Message: `chore: initialize modernize repo`. Do not
   `--global` config, and do not touch any other git repo.

Do **not** commit transpiled files here — the **endpoint commit** happens once
in 2.6 after build and tests pass.

### 2.4 Repair the generated build

Delegate to `BUILD_FIX_AGENT`, passing **`MODERN_PROJECT_PATH`**
(`modernize/target/<projectName>/`). Require
its summary to show zero remaining build errors. A partial result is failure.
Keep that summary; it is the build-status source of truth.

### 2.5 Write focused tests

Delegate to `UNIT_TEST_AGENT` with the workspace root and
**`MODERN_PROJECT_PATH`** only. Do not pass qualified names, feature endpoints, or
scan paths; that agent discovers added and updated files via git inside the
project folder.

Expect plain text, not JSON:

- a list of files it created or updated (`created:` / `updated:` lines)
- the test execution result (`result: passed` or `result: failed`, plus counts)

An empty file list is success when git reported no production files to test.
Failed tests are a failed stage. Carry the file list and test result into the
final summary.

### 2.6 Repair after tests, confirm build, finalize summary

Delegate again to `BUILD_FIX_AGENT` so it can fix errors introduced by tests
and **re-check build status**. Use this run as the final build verdict.

- Require zero remaining errors.
- Read its user-facing summary (stdout and
  `.legacyleap/reports/execution-summary.md` when present).
- Combine that build summary with the test agent's file list and test
  execution result into the endpoint handoff shown to the user.

An endpoint is **fully modernized** for git purposes only when **all** of the
following succeeded for this qualified name (in order):

| Step | Requirement |
|------|-------------|
| 2.3 | Transpile `ok` |
| 2.4 | First build-fix — zero errors |
| 2.5 | Unit tests — `result: passed` |
| 2.6 | Second build-fix — zero errors |

Do **not** commit and do **not** tick the roadmap checkbox until the table is
complete. If any step fails, Phase 3 — no commit.

### 2.6b Local git commit (after full endpoint modernization)

**Only after** 2.3–2.6 all succeeded, inside **`MODERN_PROJECT_PATH`**
(`modernize/target/<projectName>/`), commit **everything** for this endpoint
(transpiled code, build-fix edits, generated tests) in one commit:

```bash
cd "<MODERN_PROJECT_PATH>"
git add -A
git commit -m "modernize(<CURRENT_FEATURE_NAME>): <METHOD> '<path>' — <transpile QN>"
```

- **`<CURRENT_FEATURE_NAME>`** — same feature name for every endpoint under
  that feature (from Phase 1). Example feature `User Management` with two
  endpoints might produce:
  - `modernize(User Management): POST '/api/users' — Namespace.SaveUser`
  - `modernize(User Management): GET '/api/users/{id}' — Namespace.GetUser`
- **`<METHOD> '<path>'`** — this endpoint's **display key** from the roadmap
  (for fallback backtick lines, use the backtick text as the subject tail instead
  of METHOD/path).
- **`<transpile QN>`** — the qualified name transpiled for this line.

If `git commit` fails because there is nothing to commit, treat that as failure
for this endpoint (Phase 3) — every successful migration must leave a commit.

Use the same local git identity as 2.3b. Never push. Never commit at the
workspace root.

Then tick **only that endpoint's** checkbox from `- [ ]` to `- [x]`. Re-read
the feature's endpoint lines. If every endpoint checkbox under the feature is
now `[x]`, run the gate (2.7) when it applies, and only then tick the feature
line from `[ ]` to `[x]`. When the gate does not apply, tick the feature line
in the same write as the endpoint. Then continue to the next `[ ]` endpoint
(next commit uses the same `CURRENT_FEATURE_NAME` until the user selects a
different feature).

### 2.7 Canonical unit test gate (only when it applies to this feature)

Runs once per feature, after the last endpoint under it has been committed and
ticked, and before the feature line is ticked. Skip it when the gate does not
apply (Phase 0b).

Delegate to **`unit-test-gate-runner`** (Task) with the prompt:

```
GATE: <CURRENT_FEATURE_ID>

TUI_ROOT: <TUI_ROOT>
```

It runs the approved canonical cases against the modernized code, has the
production code repaired for a limited number of attempts, and returns a
verdict. The transpiler does not read the target binding, so the first run may
well fail where the generated names or signatures differ from it; the gate's
repair loop is what brings the code in line.

- Verdict `pass`: tick the feature line, then continue to Phase 4. Keep the
  gate summary for the final message.
- Any other verdict (`fail`, `escalate`, or an agent failure): do **not** tick
  the feature line. Run Phase 3 with the stage name "canonical unit test gate",
  include the gate agent's summary, and stop. The endpoints stay ticked; they
  are not transpiled again on the next run, and the gate can be run again with
  `/unit-test-gate <CURRENT_FEATURE_ID>` after the code or the cases have been
  dealt with.

The orchestrator never edits the cases, the binding or the generated canonical
tests, and never skips the gate to complete a feature.

## Phase 3: Failure and resume behavior

On any failure:

- Leave the current endpoint checkbox as `[ ]`.
- Leave the feature checkbox as `[ ]`.
- Stop immediately and report the failed stage, feature, and endpoint
  (METHOD and path). Include the transpile QN only when it helps debug the
  failure. Never process later endpoints.

On the next run, Phase 1 asks which feature to modernize and does not change
checkboxes until the user names one. A named feature with no endpoints is then
marked completed and the user is asked for the next feature. Checked endpoints
are not transpiled again.

## Phase 4: Feature completion

When the feature checkbox has been set to `[x]` because every endpoint under
it is `[x]`:

- Re-read the roadmap and confirm the feature box and all of its endpoint
  boxes are checked.
- Tell the user that feature is migrated. Include checked/total endpoint
  count, the roadmap path, resolved `TARGET_STACK` and agents, the last
  build-fix summary, the files the test agent created or updated, and, when the
  gate applied, the gate verdict with the number of cases that passed and the
  attempts it took.
- List every feature that is still `[ ]`, including features with no
  endpoints, and ask which feature to modernize next. Do not start it, and do
  not tick a no-endpoint feature, until the user names it. If none remain, say
  modernization of the roadmap is complete.

## Safety

- Never read, write, search, or run a command outside `TUI_ROOT`, the
  directory where the TUI is running.
- Never pass an explicit `timeout` when the Bash tool runs `transpiler.py`.
  Leave timeout unset so only the Bash tool's default timeout applies.
- Never preflight or create modernized target folders before `transpiler.py`;
  the transpiler / `take-leap` owns target tree creation.
- Never process two endpoints (transpile QNs) concurrently.
- Never update endpoint completion before final build and test validation.
- Never rewrite the roadmap except to change `[ ]` to `[x]` on an endpoint
  that just succeeded, on its feature after every endpoint under it is
  checked, or on a feature the user just named that has no endpoint
  checkboxes. Never tick a no-endpoint feature before the user names it. Never edit
  `features.json` for this progress.
- Never tick a feature line while the canonical unit test gate applies to it
  and its verdict is not `pass`. Never write under `scan_assessment_reports/canonical/`.
- Never expose secret values in logs, state, prompts, or summaries.
- Never write or modify `{MODERNIZE_ROOT}/modernization_metadata.json` or
  `is_project_initialized` in Phase 2.0 (read-only gates).
- Never execute git commands in the workspace, `legacy_code/`, or any repo
  other than the modernized project folder. Git there is allowed only for
  `init`, one empty seed commit when there is no `HEAD`, **one commit per
  successfully migrated endpoint** (2.6b, message includes
  `CURRENT_FEATURE_NAME`), and status/diff so the test agent can see added and
  updated files. Never push, never set global git config, and never rewrite
  history (`rebase`, `reset --hard`).
