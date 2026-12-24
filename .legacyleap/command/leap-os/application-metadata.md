---
description: Analyze the MCM and generate application_metadata.json in the app metastore
agent: application-metadata-generator
---

# `/application-metadata`

Builds **`scan_assessment_reports/scan_results/app_metastore/application_metadata.json`** by analyzing **`scan_assessment_reports/meta_cognitive_model.json`**. The output conforms to the `ApplicationAnalysisResult` schema (Pydantic models in the `application_metadata` tool).

## When to run

- After an MCM scan exists (`meta_cognitive_model.json` with `nodes.parts`)
- Before downstream consumers need structured application metadata in the app metastore
- **`/modernize-feature`** runs this automatically in **Phase 2.0** (before
  `legacy-config-inspector`) only when `is_project_structure_provided` and
  `is_project_initialized` are not `true` in `.legacyleap/metadata.json` and
  `{modernize}/modernization_metadata.json` does not mark the project initialized.
  See `profiles/default/docs/project-structure-metadata.md`.

## Arguments

Optional (pass via `$ARGUMENTS`):

| Flag | Default | Purpose |
|------|---------|---------|
| `--mcm <path>` | `scan_assessment_reports/meta_cognitive_model.json` | MCM input (resolved under project root unless absolute) |
| `--out <path>` | `scan_assessment_reports/scan_results/app_metastore/application_metadata.json` | Output JSON |

## Step 1 — Resolve paths

```bash
WORKSPACE=$(pwd)
METADATA_FILE="$WORKSPACE/.legacyleap/metadata.json"

if [ -f "$METADATA_FILE" ]; then
  SCAN_REPORTS=$(python3 -c "import json, os; m=json.load(open('$METADATA_FILE')); p=m.get('scan_assessment_reports','scan_assessment_reports'); print(p if os.path.isabs(p) else os.path.join('$WORKSPACE', p))")
else
  SCAN_REPORTS="$WORKSPACE/scan_assessment_reports"
fi

MCM="${SCAN_REPORTS}/meta_cognitive_model.json"
OUT="${SCAN_REPORTS}/scan_results/app_metastore/application_metadata.json"

# Apply user overrides from $ARGUMENTS when present ( --mcm / --out )
```

If the user passed `--mcm` or `--out`, use those paths instead of the defaults.

## Step 2 — Verify MCM

```bash
if [ ! -f "$MCM" ]; then
  echo "FATAL: MCM not found at $MCM. Run the MCM scan first (e.g. run-mcm-scan.sh or /fsd-generate phase 1a)."
  exit 1
fi
```

## Step 3 — Delegate

Delegate to **`application-metadata-generator`** with:

```
Generate application metadata for this project.

MCM_PATH: {MCM}
OUTPUT_PATH: {OUT}
SCAN_REPORTS_PATH: {SCAN_REPORTS}
WORKSPACE: {WORKSPACE}

Follow your agent workflow: baseline tool → semantic enrichment from MCM → validate → write final JSON.
```

Wait for completion, then confirm the output file exists and passes validate.

## Output

| File | Description |
|------|-------------|
| `scan_assessment_reports/scan_results/app_metastore/application_metadata.json` | Full application analysis (architecture, stack, domains, APIs, Mermaid diagrams) |

## Tooling (deterministic helper)

```bash
python3 -B .legacyleap/tool/leap-os/application_metadata baseline --mcm "$MCM" --out "$OUT"
python3 -B .legacyleap/tool/leap-os/application_metadata validate --in "$OUT"
```

Install once: `pip install -r .legacyleap/tool/leap-os/application_metadata/requirements.txt`
