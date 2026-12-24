#!/usr/bin/env bash
set -euo pipefail

# ═══════════════════════════════════════════════════════════════════════════
# fsd-orchestrate.sh — Deterministic FSD generation without the main agent
# ═══════════════════════════════════════════════════════════════════════════
#
# Replaces the main fsd.md agent by deterministically executing every step
# of the FSD workflow. Each step that needs LLM intelligence (section writing)
# delegates to  legacyleap-tui run --agent fsd-section .  Everything else is
# mechanical.
#
# Usage:
#   fsd-orchestrate.sh project_id=<id>
#   fsd-orchestrate.sh application_id=<id>
#
# Environment:
#   AI_GATEWAY_URL / MCP_URL          MCP server base URL
#   AI_GATEWAY_API_KEY / MCP_API_KEY  MCP server API key
#   FSD_BATCH_SIZE                    Section writer parallelism (default: 4)
#   FSD_MODEL                         Model override (provider/model format,
#                                     e.g. aigateway-Deepseek/bedrock/deepseek.v3.2)
#   FSD_SKIP_PREFETCH                 Set to 1 to skip prefetch (resume mode)
#   FSD_SKIP_PERSIST                  Set to 1 to skip the MongoDB citation persist
# ═══════════════════════════════════════════════════════════════════════════

die()  { printf '\e[31mFATAL:\e[0m %s\n' "$*" >&2; exit 1; }
info() { printf '\e[36m▸\e[0m %s\n' "$*"; }
ok()   { printf '\e[32m✓\e[0m %s\n' "$*"; }
warn() { printf '\e[33m⚠\e[0m %s\n' "$*"; }
step() { printf '\n\e[1;35m═══ Step %s ═══\e[0m\n' "$*"; }

# Kill all child processes on exit / Ctrl+C / error
cleanup() {
  local children
  children=$(jobs -p 2>/dev/null) || true
  if [ -n "$children" ]; then
    printf '\n\e[33m⚠\e[0m Stopping %d background agent(s)...\n' "$(echo "$children" | wc -w)"
    kill $children 2>/dev/null || true
    wait $children 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

# ── Parse arguments ───────────────────────────────────────────────────────

MODE=""
INPUT_ID=""

for arg in "$@"; do
  case "$arg" in
    project_id=*)     MODE="project";     INPUT_ID="${arg#project_id=}" ;;
    application_id=*) MODE="application"; INPUT_ID="${arg#application_id=}" ;;
    -h|--help)
      cat <<'HELP'
Usage:
  fsd-orchestrate.sh project_id=<id>
  fsd-orchestrate.sh application_id=<id>

Environment variables:
  AI_GATEWAY_URL / MCP_URL          MCP server base URL
  AI_GATEWAY_API_KEY / MCP_API_KEY  MCP server API key
  FSD_BATCH_SIZE                    Section writer parallelism (default: 4)
  FSD_MODEL                         Model as providerID/modelID
                                     (e.g. aigateway-Deepseek/bedrock/deepseek.v3.2)
  FSD_SKIP_PREFETCH                 Set to 1 to skip MCP prefetch (resume)
  FSD_SKIP_PERSIST                  Set to 1 to skip the MongoDB citation persist
HELP
      exit 0 ;;
  esac
done

[ -n "$MODE" ]     || die "Supply exactly one of:  project_id=<id>  application_id=<id>"
[ -n "$INPUT_ID" ] || die "ID value is empty"

BATCH_SIZE="${FSD_BATCH_SIZE:-4}"
MODEL_ARGS=()
if [ -n "${FSD_MODEL:-}" ]; then
  MODEL_ARGS=(-m "$FSD_MODEL")
fi

# ── Resolve paths ─────────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -f ".legacyleap/scripts/leap-os/fsd/sections.json" ]; then
  FSD_SCRIPTS="$(pwd)/.legacyleap/scripts/leap-os/fsd"
elif [ -f "$SCRIPT_DIR/sections.json" ]; then
  FSD_SCRIPTS="$SCRIPT_DIR"
else
  die "Cannot find sections.json — run from the project root"
fi

SECTIONS_JSON="$FSD_SCRIPTS/sections.json"
TEMPLATE_J2="$FSD_SCRIPTS/template.md.j2"
PREFETCH_SCRIPT="$FSD_SCRIPTS/prefetch-domain-bundles.sh"
BUILD_RAW_SCRIPT="$FSD_SCRIPTS/build-raw-sections.sh"
LINEAGE_PY="$FSD_SCRIPTS/lineage.py"
ASSEMBLE_PY="$FSD_SCRIPTS/assemble_editor_contract.py"
PERSIST_PY="$(dirname "$FSD_SCRIPTS")/mongodb-fsd-citations/persist_fsd.py"

[ -f "$SECTIONS_JSON" ]   || die "sections.json not found: $SECTIONS_JSON"
[ -f "$TEMPLATE_J2" ]     || die "template.md.j2 not found: $TEMPLATE_J2"
[ -f "$PREFETCH_SCRIPT" ] || die "prefetch-domain-bundles.sh not found: $PREFETCH_SCRIPT"
[ -f "$BUILD_RAW_SCRIPT" ] || die "build-raw-sections.sh not found: $BUILD_RAW_SCRIPT"
[ -f "$LINEAGE_PY" ]      || die "lineage.py not found: $LINEAGE_PY"
[ -f "$ASSEMBLE_PY" ]     || die "assemble_editor_contract.py not found: $ASSEMBLE_PY"
[ -f "$PERSIST_PY" ]      || die "persist_fsd.py not found: $PERSIST_PY"

if [ "$MODE" = "project" ]; then
  WORKING_ROOT=".legacyleap/fsd-output/$INPUT_ID"
else
  WORKING_ROOT=".legacyleap/fsd-output/app_$INPUT_ID"
fi

CATALOG="$WORKING_ROOT/domain_catalog.json"
BUNDLE_DIR="$WORKING_ROOT/bundles"
RAW_DIR="$WORKING_ROOT/raw_sections"
SECTIONS_DIR="$WORKING_ROOT/sections"
CONTEXT_JSON="$WORKING_ROOT/context.json"
CONTRACT_JSON="$WORKING_ROOT/fsd-editor.contract.json"
LOGS_DIR="$WORKING_ROOT/logs"

mkdir -p "$WORKING_ROOT" "$BUNDLE_DIR" "$RAW_DIR" "$SECTIONS_DIR" "$LOGS_DIR"

PROJECT_ROOT="$(pwd)"

info "Mode:         $MODE"
info "ID:           $INPUT_ID"
info "Working root: $WORKING_ROOT"
info "Batch size:   $BATCH_SIZE"
if [ ${#MODEL_ARGS[@]} -gt 0 ]; then
  info "Model:        ${FSD_MODEL}"
else
  info "Model:        (server default)"
fi
info "Scripts:      $FSD_SCRIPTS"

# ── Validate prerequisites ────────────────────────────────────────────────

command -v legacyleap-tui >/dev/null 2>&1 || die "legacyleap-tui not found in PATH"
command -v python3 >/dev/null 2>&1        || die "python3 not found in PATH"
python3 -c "import jinja2" 2>/dev/null    || die "python3 jinja2 not installed — run: pip install jinja2"

# Validate model override before doing any real work
if [ ${#MODEL_ARGS[@]} -gt 0 ]; then
  info "Model override: ${MODEL_ARGS[*]}"
  if ! legacyleap-tui run "${MODEL_ARGS[@]}" "reply with OK" >/dev/null 2>&1; then
    die "FSD_MODEL='${FSD_MODEL}' is rejected by the server. Either unset FSD_MODEL or use a valid provider/model (check legacyleap-tui config)."
  fi
  ok "Model override validated"
fi

MCP_URL="${MCP_URL:-${AI_GATEWAY_URL:-http://127.0.0.1:8000}}"
MCP_API_KEY="${MCP_API_KEY:-${AI_GATEWAY_API_KEY:-local-dev-key}}"
MCP_URL="${MCP_URL%/}"

export AI_GATEWAY_URL="$MCP_URL"
export AI_GATEWAY_API_KEY="$MCP_API_KEY"

# ═══════════════════════════════════════════════════════════════════════════
# Step 1-2: Preflight + Cache domain catalog with technical context
# ═══════════════════════════════════════════════════════════════════════════
step "1-2: Preflight and domain catalog"

if [ "${FSD_SKIP_PREFETCH:-0}" = "1" ] && [ -f "$CATALOG" ]; then
  info "Skipping preflight (FSD_SKIP_PREFETCH=1, catalog exists)"
else

python3 - "$MODE" "$INPUT_ID" "$MCP_URL" "$MCP_API_KEY" "$CATALOG" <<'PYEOF'
import json, sys, urllib.request, urllib.error, os

mode       = sys.argv[1]
input_id   = sys.argv[2]
base       = sys.argv[3].rstrip("/")
if base.endswith("/mcp"):
    base = base[: -len("/mcp")]
api_key    = sys.argv[4]
catalog_path = sys.argv[5]

# ── MCP helpers (same pattern as prefetch-domain-bundles.sh) ─────────

def probe_endpoint():
    for suffix in ("/mcp", "/mcp/"):
        candidate = base + suffix
        try:
            probe = urllib.request.Request(
                candidate,
                data=json.dumps({"jsonrpc":"2.0","id":0,"method":"ping"}).encode(),
                headers={"Content-Type":"application/json","X-API-Key":api_key},
                method="POST",
            )
            with urllib.request.urlopen(probe, timeout=15):
                return candidate
        except urllib.error.HTTPError as exc:
            if exc.code < 300 or exc.code >= 400:
                return candidate
        except Exception:
            continue
    return base + "/mcp/"

mcp_endpoint = probe_endpoint()
session_id = ""
call_id = 0

def mcp_post(payload):
    global session_id
    data = json.dumps(payload).encode()
    req = urllib.request.Request(mcp_endpoint, data=data, headers={
        "Content-Type":"application/json",
        "Accept":"application/json, text/event-stream",
        "X-API-Key":api_key,
    }, method="POST")
    if session_id:
        req.add_header("Mcp-Session-Id", session_id)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            session_id = resp.headers.get("Mcp-Session-Id", session_id)
            return resp.read().decode()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        print(f"FATAL: MCP HTTP {exc.code}: {body[:500]}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"FATAL: MCP connection failed: {exc}", file=sys.stderr)
        sys.exit(1)

def parse_sse(raw):
    for line in raw.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    return json.loads(raw)

def next_id():
    global call_id
    call_id += 1
    return call_id

def call_tool(tool_name, arguments):
    payload = {"jsonrpc":"2.0","id":next_id(),"method":"tools/call","params":{
        "name":tool_name, "arguments":arguments
    }}
    raw = mcp_post(payload)
    rpc = parse_sse(raw)
    if "error" in rpc:
        print(f"FATAL: MCP JSON-RPC error: {rpc['error']}", file=sys.stderr)
        sys.exit(1)
    content = rpc.get("result",{}).get("content",[])
    for item in content:
        if item.get("type") == "text":
            return json.loads(item["text"])
    sc = rpc.get("result",{}).get("structuredContent",{})
    if "result" in sc:
        return json.loads(sc["result"]) if isinstance(sc["result"], str) else sc["result"]
    return rpc.get("result",{})

# ── MCP session init ─────────────────────────────────────────────────

print(f"Connecting to MCP server at {mcp_endpoint}")
raw = mcp_post({"jsonrpc":"2.0","id":next_id(),"method":"initialize","params":{
    "protocolVersion":"2025-03-26","capabilities":{},
    "clientInfo":{"name":"fsd-orchestrate","version":"1.0"},
}})
init = parse_sse(raw)
if "error" in init:
    print(f"FATAL: MCP initialize failed: {init['error']}", file=sys.stderr)
    sys.exit(1)
si = init.get("result",{}).get("serverInfo",{})
print(f"MCP session: {si.get('name','?')} v{si.get('version','?')}")
mcp_post({"jsonrpc":"2.0","method":"notifications/initialized"})

# ── Discover tool names ──────────────────────────────────────────────

raw = mcp_post({"jsonrpc":"2.0","id":next_id(),"method":"tools/list"})
tools_result = parse_sse(raw)
available = {t["name"]: t for t in tools_result.get("result",{}).get("tools",[])}

def find_tool(suffix):
    for name in available:
        if name.endswith(suffix):
            return name
    return suffix

TOOL_LIST_DOMAINS  = find_tool("mcm_list_application_domains")
TOOL_LIST_PROJECTS = find_tool("mcm_list_application_projects")
TOOL_GET_BUNDLE    = find_tool("mcm_get_domain_bundle")
print(f"Tools: domains={TOOL_LIST_DOMAINS}, projects={TOOL_LIST_PROJECTS}, bundle={TOOL_GET_BUNDLE}")

# ── Preflight ────────────────────────────────────────────────────────

catalog = {}

if mode == "project":
    print(f"\n[Preflight] Listing domains for project_id={input_id}")
    result = call_tool(TOOL_LIST_DOMAINS, {"project_id": input_id})
    if "error" in result:
        print(f"FATAL: mcm_list_application_domains error: {result['error']}", file=sys.stderr)
        sys.exit(1)
    total = result.get("total_domains", 0)
    if total == 0:
        print("FATAL: total_domains=0 — run /extract-application-domain then /extend-meta-model first", file=sys.stderr)
        sys.exit(1)
    print(f"  Found {total} domains")
    domains = []
    for d in result.get("domains", []):
        entry = {"domain_key": d["domain_key"]}
        if d.get("item_type"):     entry["item_type"]     = d["item_type"]
        if d.get("record_count"):  entry["record_count"]  = d["record_count"]
        if d.get("category_count"):entry["category_count"] = d["category_count"]
        domains.append(entry)
    catalog = {"project_id": input_id, "domains": domains}
    project_ids = [input_id]

elif mode == "application":
    print(f"\n[Preflight] Listing projects for application_id={input_id}")
    proj_result = call_tool(TOOL_LIST_PROJECTS, {"application_id": input_id})
    if "error" in proj_result:
        print(f"FATAL: mcm_list_application_projects error: {proj_result['error']}", file=sys.stderr)
        sys.exit(1)
    projects_raw = proj_result.get("projects", [])
    if not projects_raw:
        print("FATAL: no projects returned for this application_id", file=sys.stderr)
        sys.exit(1)

    project_ids = [p["project_id"] for p in projects_raw]
    projects_list = []
    for pid in project_ids:
        print(f"  Listing domains for project_id={pid}")
        dom_result = call_tool(TOOL_LIST_DOMAINS, {"project_id": pid})
        if "error" in dom_result:
            print(f"FATAL: mcm_list_application_domains error for {pid}: {dom_result['error']}", file=sys.stderr)
            sys.exit(1)
        total = dom_result.get("total_domains", 0)
        if total == 0:
            print(f"FATAL: project {pid} has total_domains=0 — run /extract-application-domain application_id={input_id} then /extend-meta-model", file=sys.stderr)
            sys.exit(1)
        domains = []
        for d in dom_result.get("domains", []):
            entry = {"domain_key": d["domain_key"]}
            if d.get("item_type"):     entry["item_type"]     = d["item_type"]
            if d.get("record_count"):  entry["record_count"]  = d["record_count"]
            if d.get("category_count"):entry["category_count"] = d["category_count"]
            domains.append(entry)
        projects_list.append({"project_id": pid, "domains": domains})
        print(f"    {total} domains")
    catalog = {"application_id": input_id, "projects": projects_list}

# ── Technical context ────────────────────────────────────────────────

print("\n[Technical context] Fetching architecture_element and technology_dependency bundles")
tech_context = {"system_type": "Unknown application", "type_evidence": [], "layers": []}

for pid in project_ids:
    # architecture_element bundle
    try:
        arch_bundle = call_tool(TOOL_GET_BUNDLE, {
            "domain_key": "architecture_element", "project_id": pid,
            "detail": "essential", "evidence_per_record": 1,
        })
    except SystemExit:
        print("FATAL: could not fetch architecture_element bundle", file=sys.stderr)
        sys.exit(1)

    arch_records = []
    rbc = arch_bundle.get("records_by_category", [])
    if isinstance(rbc, list):
        for cat in rbc:
            arch_records.extend(cat.get("records", []))
    if not arch_records:
        arch_records = arch_bundle.get("records", [])

    for rec in arch_records:
        name = rec.get("item_name", rec.get("item_key", ""))
        stmt = rec.get("statement", "")
        role = stmt.split(".")[0] if stmt else name
        if len(role) > 150:
            role = role[:147] + "..."
        tech_context["layers"].append({"name": name, "role": role})

    # technology_dependency bundle
    try:
        tech_bundle = call_tool(TOOL_GET_BUNDLE, {
            "domain_key": "technology_dependency", "project_id": pid,
            "detail": "essential", "evidence_per_record": 1,
        })
    except SystemExit:
        print("FATAL: could not fetch technology_dependency bundle", file=sys.stderr)
        sys.exit(1)

    tech_records = []
    rbc = tech_bundle.get("records_by_category", [])
    if isinstance(rbc, list):
        for cat in rbc:
            tech_records.extend(cat.get("records", []))
    if not tech_records:
        tech_records = tech_bundle.get("records", [])

    # Derive system_type heuristically from technology and architecture records
    all_names_lower = " ".join(
        (r.get("item_name","") + " " + r.get("statement","")).lower()
        for r in tech_records + arch_records
    )
    lang = "Unknown"
    for candidate, keyword in [
        ("Java", "java"), ("VB6", "vb6"), ("VB6", "visual basic"),
        (".NET", ".net"), (".NET", "c#"), ("Python", "python"),
        ("Node.js", "node"), ("Node.js", "javascript"), ("Go", "golang"),
        ("Ruby", "ruby"), ("PHP", "php"), ("Rust", "rust"),
    ]:
        if keyword in all_names_lower:
            lang = candidate
            break

    app_type = "application"
    for candidate, keywords in [
        ("web application",                ["web framework", "react", "angular", "django", "flask", "spring boot", "express", "http server"]),
        ("command-line batch application", ["batch", "command-line", "cli", "cron", "scheduled"]),
        ("desktop application",            ["desktop", "winforms", "wpf", "swing", "javafx", "form", ".frm", "gui"]),
        ("mobile application",             ["android", "ios", "react native", "flutter"]),
        ("microservice",                   ["microservice", "grpc", "api gateway"]),
        ("service",                        ["api", "rest", "service", "server"]),
    ]:
        if any(kw in all_names_lower for kw in keywords):
            app_type = candidate
            break

    tech_context["system_type"] = f"{lang} {app_type}"
    tech_context["type_evidence"] = [
        r.get("item_name","") for r in tech_records[:6] if r.get("item_name")
    ]

catalog["technical_context"] = tech_context

# ── Write domain_catalog.json ────────────────────────────────────────

os.makedirs(os.path.dirname(catalog_path), exist_ok=True)
with open(catalog_path, "w", encoding="utf-8") as fh:
    json.dump(catalog, fh, indent=2)
print(f"\nDomain catalog written to {catalog_path}")
print(f"  system_type: {tech_context['system_type']}")
print(f"  layers: {len(tech_context['layers'])}")
PYEOF

[ -f "$CATALOG" ] || die "domain_catalog.json was not written — preflight failed"
ok "Domain catalog ready"

fi  # end skip-prefetch guard

# ═══════════════════════════════════════════════════════════════════════════
# Step 3: Prefetch domain bundles + build raw section drafts
# ═══════════════════════════════════════════════════════════════════════════
step "3a: Prefetch domain bundles"

if [ "${FSD_SKIP_PREFETCH:-0}" = "1" ]; then
  info "Skipping prefetch (FSD_SKIP_PREFETCH=1)"
else
  info "Fetching bundles..."
  bash "$PREFETCH_SCRIPT" fetch \
    --sections "$SECTIONS_JSON" \
    --catalog  "$CATALOG" \
    --bundle-dir "$BUNDLE_DIR" \
    || die "prefetch-domain-bundles.sh fetch failed"
  ok "All bundles fetched"

  step "3b: Validate bundles"
  bash "$PREFETCH_SCRIPT" validate \
    --bundle-dir "$BUNDLE_DIR" \
    --sections   "$SECTIONS_JSON" \
    --catalog    "$CATALOG" \
    || die "prefetch-domain-bundles.sh validate failed — missing bundles"
  ok "All bundles validated"
fi

step "3c: Build raw section drafts"
bash "$BUILD_RAW_SCRIPT" \
  --sections   "$SECTIONS_JSON" \
  --catalog    "$CATALOG" \
  --bundle-dir "$BUNDLE_DIR" \
  --raw-dir    "$RAW_DIR" \
  || die "build-raw-sections.sh failed"
ok "Raw section drafts ready"

# ═══════════════════════════════════════════════════════════════════════════
# Step 4: Fan out section writers in parallel batches
# ═══════════════════════════════════════════════════════════════════════════
step "4: Fan out section writers"

# Read section order and metadata from sections.json
readarray -t SECTION_ORDER < <(python3 -c "
import json, sys
with open('$SECTIONS_JSON') as f:
    data = json.load(f)
for key in data['order']:
    print(key)
")

# Build a lookup of template_path per section
declare -A SECTION_TEMPLATE_PATH
while IFS='|' read -r key tpath; do
  SECTION_TEMPLATE_PATH["$key"]="$tpath"
done < <(python3 -c "
import json
with open('$SECTIONS_JSON') as f:
    data = json.load(f)
for key in data['order']:
    sec = data['sections'].get(key, {})
    print(f\"{key}|{sec.get('template_path','')}\")
")

# Project mode names the project; application mode names every project, because
# each MCP read must pass an explicit project_id.
mode_context() {
  if [ "$MODE" = "project" ]; then
    printf 'project_id: %s' "$INPUT_ID"
    return
  fi
  local pids
  pids=$(python3 -c "
import json, sys
with open(sys.argv[1]) as f:
    cat = json.load(f)
print(', '.join(p['project_id'] for p in cat.get('projects', [])))
" "$CATALOG")
  printf 'application_id: %s\nOrdered project_ids: %s\nEvery MCP read must pass an explicit project_id from this list.' \
    "$INPUT_ID" "$pids"
}

# Retries and the test stubs read the "output fragment:" and "lineage sidecar:"
# lines, so keep them one path per line.
writer_prompt() {
  local key="$1"
  local abs_catalog="${PROJECT_ROOT}/${CATALOG##./}"
  local abs_raw="${PROJECT_ROOT}/${RAW_DIR##./}"
  local abs_sections="${PROJECT_ROOT}/${SECTIONS_DIR##./}"
  printf '%s' "Write the FSD section fragment for section_key: ${key}

Inputs:
- sections.json: ${SECTIONS_JSON}
- domain_catalog.json: ${abs_catalog}
- raw draft: ${abs_raw}/${key}.md
- output fragment: ${abs_sections}/${key}.json
- lineage sidecar: ${abs_sections}/${key}.lineage.json
- ${MODE_CONTEXT}

The fragment must use template_path: \"${SECTION_TEMPLATE_PATH[$key]:-}\"
Read the raw draft at raw_sections/${key}.md first, then compose stakeholder prose.
Return the paths of both files when done."
}

# Starts one fsd-section writer in the background; the caller reads $!.
launch_writer() {
  legacyleap-tui run --agent fsd-section "${MODEL_ARGS[@]}" "$1" > "$2" 2>&1 &
}

MODE_CONTEXT="$(mode_context)"

info "Sections to write: ${#SECTION_ORDER[@]}"

# Determine which sections need writing vs can be skipped
sections_to_write=()
sections_skipped=()

for key in "${SECTION_ORDER[@]}"; do
  frag="$SECTIONS_DIR/${key}.json"
  lineage="$SECTIONS_DIR/${key}.lineage.json"
  if [ -f "$frag" ] && [ -f "$lineage" ]; then
    sections_skipped+=("$key")
  else
    sections_to_write+=("$key")
  fi
done

if [ ${#sections_skipped[@]} -gt 0 ]; then
  info "Skipping ${#sections_skipped[@]} existing sections: ${sections_skipped[*]}"
fi

if [ ${#sections_to_write[@]} -eq 0 ]; then
  ok "All ${#SECTION_ORDER[@]} sections already have fragments — nothing to write"
else
  info "Writing ${#sections_to_write[@]} sections in batches of $BATCH_SIZE"

  # Process sections in batches. A failed writer does not cancel the others.
  # Sections that already have both files are skipped on the next run.
  batch_num=0
  total_batches=$(( (${#sections_to_write[@]} + BATCH_SIZE - 1) / BATCH_SIZE ))
  batch_failed=0
  declare -A section_prompt

  for (( i=0; i<${#sections_to_write[@]}; i+=BATCH_SIZE )); do
    ((batch_num++)) || true
    batch=("${sections_to_write[@]:i:BATCH_SIZE}")
    info "Batch $batch_num/$total_batches: ${batch[*]}"

    pids_arr=()
    batch_keys=()
    failed_keys=()

    for key in "${batch[@]}"; do
      if [ -f "$LOGS_DIR/${key}.attempt-1.log" ]; then
        warn "  $key — retry already used; not launching again"
        ((batch_failed++)) || true
        continue
      fi
      section_prompt[$key]="$(writer_prompt "$key")"
      launch_writer "${section_prompt[$key]}" "$LOGS_DIR/${key}.log"
      pids_arr+=($!)
      batch_keys+=("$key")
      info "  Launched $key (PID ${pids_arr[-1]})"
    done

    for j in "${!pids_arr[@]}"; do
      pid_val="${pids_arr[$j]}"
      key="${batch_keys[$j]}"
      if wait "$pid_val"; then
        if [ -f "$SECTIONS_DIR/${key}.json" ] && [ -f "$SECTIONS_DIR/${key}.lineage.json" ]; then
          ok "  $key — fragment + lineage written"
        elif [ -f "$SECTIONS_DIR/${key}.json" ]; then
          warn "  $key — fragment written but lineage missing"
        else
          warn "  $key — agent exited 0 but fragment missing"
          failed_keys+=("$key")
        fi
      else
        warn "  $key — agent failed (exit code $?). Log: $LOGS_DIR/${key}.log"
        failed_keys+=("$key")
      fi
    done

    if [ ${#failed_keys[@]} -gt 0 ]; then
      warn "Retrying failed sections once: ${failed_keys[*]}"
      pids_arr=()
      batch_keys=()
      for key in "${failed_keys[@]}"; do
        mv "$LOGS_DIR/${key}.log" "$LOGS_DIR/${key}.attempt-1.log"
        launch_writer "${section_prompt[$key]}" "$LOGS_DIR/${key}.log"
        pids_arr+=($!)
        batch_keys+=("$key")
      done
      for j in "${!pids_arr[@]}"; do
        key="${batch_keys[$j]}"
        if wait "${pids_arr[$j]}" && [ -f "$SECTIONS_DIR/${key}.json" ] && [ -f "$SECTIONS_DIR/${key}.lineage.json" ]; then
          ok "  $key — recovered"
        else
          warn "  $key — retry failed. Log: $LOGS_DIR/${key}.log"
          ((batch_failed++)) || true
        fi
      done
    fi

    ok "Batch $batch_num/$total_batches complete"
  done

  if [ "$batch_failed" -gt 0 ]; then
    die "$batch_failed section(s) failed after one retry. Finished sections were kept. Running this command again will not launch them. Delete logs/<section>.attempt-1.log to allow another try. Logs: $LOGS_DIR/"
  fi
fi

# ═══════════════════════════════════════════════════════════════════════════
# Step 5: Verify all fragments exist
# ═══════════════════════════════════════════════════════════════════════════
step "5: Verify fragments"

missing_frags=()
for key in "${SECTION_ORDER[@]}"; do
  [ -f "$SECTIONS_DIR/${key}.json" ] || missing_frags+=("$key")
done

if [ ${#missing_frags[@]} -gt 0 ]; then
  die "Missing section fragments: ${missing_frags[*]}"
fi
ok "All ${#SECTION_ORDER[@]} section fragments present"

# ═══════════════════════════════════════════════════════════════════════════
# Step 5b: Validate JSON fragments — retry broken ones via agent
# ═══════════════════════════════════════════════════════════════════════════
info "Validating JSON fragments..."

invalid_keys=()
for key in "${SECTION_ORDER[@]}"; do
  frag="$SECTIONS_DIR/${key}.json"
  json_err=$(python3 -c "import json; json.load(open('$frag'))" 2>&1) || invalid_keys+=("$key|$json_err")
done

if [ ${#invalid_keys[@]} -eq 0 ]; then
  ok "All fragments are valid JSON"
else
  warn "${#invalid_keys[@]} fragment(s) have invalid JSON — re-running agents to fix"

  retry_failed=0
  retry_pids=()
  retry_keys=()

  for entry in "${invalid_keys[@]}"; do
    key="${entry%%|*}"
    err="${entry#*|}"
    tpath="${SECTION_TEMPLATE_PATH[$key]:-}"
    frag="$SECTIONS_DIR/${key}.json"
    abs_catalog="${PROJECT_ROOT}/${CATALOG##./}"
    abs_raw="${PROJECT_ROOT}/${RAW_DIR##./}"
    abs_sections="${PROJECT_ROOT}/${SECTIONS_DIR##./}"

    # Back up the broken fragment so the agent can read it
    cp "$frag" "${frag}.broken"

    retry_prompt="The previous attempt to write section_key: ${key} produced invalid JSON.

Error: ${err}

The broken file is at: ${abs_sections}/${key}.broken

Please read the broken file, fix the JSON so it is valid, and write the corrected version to: ${abs_sections}/${key}.json
Also ensure the lineage sidecar exists at: ${abs_sections}/${key}.lineage.json
Then run lineage.py --build on these two files, as your instructions describe.

The fragment must use template_path: \"${tpath}\"
Every blocks[].text value must be a valid JSON string (all newlines escaped as \\n, no literal newlines inside string values, and the JSON object must be complete with a closing brace).

Additional context:
- sections.json: ${SECTIONS_JSON}
- domain_catalog.json: ${abs_catalog}
- raw draft: ${abs_raw}/${key}.md
- ${MODE_CONTEXT}"

    log_file="$LOGS_DIR/${key}.retry.log"
    info "  Retrying $key..."

    launch_writer "$retry_prompt" "$log_file"
    retry_pids+=($!)
    retry_keys+=("$key")
  done

  # Wait for all retries
  for j in "${!retry_pids[@]}"; do
    pid_val="${retry_pids[$j]}"
    key="${retry_keys[$j]}"
    frag="$SECTIONS_DIR/${key}.json"
    if wait "$pid_val" && python3 -c "import json; json.load(open('$frag'))" 2>/dev/null; then
      ok "  $key — fixed"
      rm -f "${frag}.broken"
    else
      warn "  $key — still invalid after retry. Log: $LOGS_DIR/${key}.retry.log"
      rm -f "${frag}.broken"
      ((retry_failed++)) || true
    fi
  done

  if [ "$retry_failed" -gt 0 ]; then
    die "$retry_failed fragment(s) still have invalid JSON after retry"
  fi
  ok "All fragments repaired"
fi

# ═══════════════════════════════════════════════════════════════════════════
# Step 5c: Build and validate lineage — retry each failing writer once
# ═══════════════════════════════════════════════════════════════════════════
# lineage.py --build derives the section content that render reads, so a section
# that fails here would render empty. The build is idempotent.
step "5c: Build and validate lineage"

build_lineage() {
  local key="$1"
  python3 "$LINEAGE_PY" \
    --section "$SECTIONS_DIR/${key}.json" \
    --lineage "$SECTIONS_DIR/${key}.lineage.json" \
    --build > /dev/null 2> "$LOGS_DIR/${key}.lineage-errors.txt"
}

lineage_failed=()
for key in "${SECTION_ORDER[@]}"; do
  build_lineage "$key" || lineage_failed+=("$key")
done

if [ ${#lineage_failed[@]} -eq 0 ]; then
  ok "All ${#SECTION_ORDER[@]} sections passed lineage.py"
else
  warn "${#lineage_failed[@]} section(s) failed lineage.py — re-running their writers once: ${lineage_failed[*]}"

  still_failed=()
  retry_pids=()
  retry_keys=()
  for key in "${lineage_failed[@]}"; do
    retry_log="$LOGS_DIR/${key}.lineage-retry.log"
    if [ -f "$retry_log" ]; then
      warn "  $key — lineage retry already used; not launching again"
      still_failed+=("$key")
      continue
    fi
    retry_prompt="$(writer_prompt "$key")

The previous attempt failed lineage.py with:
$(cat "$LOGS_DIR/${key}.lineage-errors.txt")

Rewrite both files so lineage.py --build prints OK: valid ${key}."
    launch_writer "$retry_prompt" "$retry_log"
    retry_pids+=($!)
    retry_keys+=("$key")
    info "  Relaunched $key (PID ${retry_pids[-1]})"
  done

  for j in "${!retry_pids[@]}"; do
    key="${retry_keys[$j]}"
    if wait "${retry_pids[$j]}" && build_lineage "$key"; then
      ok "  $key — lineage recovered"
    else
      warn "  $key — lineage still invalid. Errors: $LOGS_DIR/${key}.lineage-errors.txt"
      still_failed+=("$key")
    fi
  done

  if [ ${#still_failed[@]} -gt 0 ]; then
    die "${#still_failed[@]} section(s) still fail lineage.py: ${still_failed[*]}. Nothing was rendered. Delete logs/<section>.lineage-retry.log to allow another try. Logs: $LOGS_DIR/"
  fi
fi

# ═══════════════════════════════════════════════════════════════════════════
# Step 6-7: Build context.json, resolve version, render template + metrics
# ═══════════════════════════════════════════════════════════════════════════
step "6-7: Assemble context, resolve version, render"

python3 - \
  "$SECTIONS_DIR" \
  "$CONTEXT_JSON" \
  "$TEMPLATE_J2" \
  "$SECTIONS_JSON" \
  "$PROJECT_ROOT" \
  <<'PYEOF'
import json, os, sys, re, glob as globmod

sections_dir  = sys.argv[1]
context_path  = sys.argv[2]
template_path = sys.argv[3]
sections_json = sys.argv[4]
project_root  = sys.argv[5]

# ── Load section fragments ───────────────────────────────────────────

fragments = {}
for fname in sorted(os.listdir(sections_dir)):
    if fname.endswith(".json") and not fname.endswith(".lineage.json"):
        key = fname.replace(".json", "")
        with open(os.path.join(sections_dir, fname), "r", encoding="utf-8") as fh:
            fragments[key] = json.load(fh)

print(f"Loaded {len(fragments)} section fragments")

# ── Build nested context from template_path ──────────────────────────

context = {}
for key, frag in fragments.items():
    tpath = frag.get("template_path", "")
    if not tpath:
        print(f"  WARNING: {key} has no template_path — skipping")
        continue
    parts = tpath.split(".")
    current = context
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    leaf = {k: v for k, v in frag.items() if k != "template_path"}
    current[parts[-1]] = leaf

# Write context.json
with open(context_path, "w", encoding="utf-8") as fh:
    json.dump(context, fh, indent=2, ensure_ascii=False)
print(f"Context written to {context_path}")

# ── Resolve version number ───────────────────────────────────────────

publish_root = os.path.join(project_root, "comprehend", "functional_doc")
os.makedirs(publish_root, exist_ok=True)

existing_versions = []
for entry in os.listdir(publish_root):
    if entry.startswith("v_") and os.path.isdir(os.path.join(publish_root, entry)):
        try:
            n = int(entry[2:])
            existing_versions.append(n)
        except ValueError:
            pass

if not existing_versions:
    version_n = 0
else:
    highest = max(existing_versions)
    fsd_path = os.path.join(publish_root, f"v_{highest}", "Latest_fsd.md")
    if os.path.isfile(fsd_path):
        version_n = highest + 1
    else:
        version_n = highest

version_dir = os.path.join(publish_root, f"v_{version_n}")
os.makedirs(version_dir, exist_ok=True)
output_md = os.path.join(version_dir, "Latest_fsd.md")
output_metrics = os.path.join(version_dir, "Latest_fsd_metrics.json")

print(f"Publish version: v_{version_n}")
print(f"Output: {output_md}")

# ── Render Jinja2 template ───────────────────────────────────────────

try:
    from jinja2 import Environment, FileSystemLoader, Undefined

    class SilentUndefined(Undefined):
        """Return empty string for undefined variables instead of raising."""
        def __str__(self):
            return ""
        def __iter__(self):
            return iter([])
        def __bool__(self):
            return False

    env = Environment(
        loader=FileSystemLoader(os.path.dirname(template_path)),
        undefined=SilentUndefined,
        keep_trailing_newline=True,
    )
    template = env.get_template(os.path.basename(template_path))
    rendered = template.render(**context)
except Exception as exc:
    print(f"FATAL: Jinja2 rendering failed: {exc}", file=sys.stderr)
    sys.exit(1)

# ── Validate Mermaid fences ──────────────────────────────────────────

mermaid_pattern = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL)
mermaid_blocks = mermaid_pattern.findall(rendered)
mermaid_errors = []

for i, block in enumerate(mermaid_blocks, 1):
    block = block.strip()
    if not block:
        mermaid_errors.append(f"Mermaid block {i}: empty")
        continue
    first_line = block.split("\n")[0].strip()
    valid_starts = ["flowchart", "graph", "sequenceDiagram", "classDiagram",
                    "stateDiagram", "erDiagram", "gantt", "pie", "gitgraph",
                    "journey", "mindmap", "timeline", "quadrantChart",
                    "sankey-beta", "xychart-beta", "block-beta"]
    if not any(first_line.startswith(vs) for vs in valid_starts):
        mermaid_errors.append(f"Mermaid block {i}: unknown diagram type '{first_line}'")

if mermaid_errors:
    for err in mermaid_errors:
        print(f"  WARNING: {err}", file=sys.stderr)
    print(f"  {len(mermaid_errors)} Mermaid warning(s) — rendering continues", file=sys.stderr)

print(f"Mermaid blocks found: {len(mermaid_blocks)}")

# ── Clean up rendered output ─────────────────────────────────────────

# Remove excessive blank lines (more than 2 consecutive)
rendered = re.sub(r"\n{4,}", "\n\n\n", rendered)

# Ensure file ends with single newline
rendered = rendered.rstrip() + "\n"

# ── Write Latest_fsd.md ─────────────────────────────────────────────

with open(output_md, "w", encoding="utf-8") as fh:
    fh.write(rendered)
print(f"Latest_fsd.md written ({len(rendered):,d} chars)")

# ── Build and write metrics ──────────────────────────────────────────

with open(sections_json, "r", encoding="utf-8") as fh:
    sec_defs = json.load(fh)

metrics = {}
for key, frag in fragments.items():
    sec_def = sec_defs.get("sections", {}).get(key, {})
    metric_key = frag.get("metric_key") or sec_def.get("metric_key")
    if metric_key:
        items = frag.get("metric_items", [])
        # Deduplicate by id
        seen_ids = set()
        unique = 0
        for item in items:
            item_id = item.get("id", "")
            if item_id not in seen_ids:
                seen_ids.add(item_id)
                unique += 1
        metrics[metric_key] = unique

with open(output_metrics, "w", encoding="utf-8") as fh:
    json.dump(metrics, fh, indent=2)
print(f"Latest_fsd_metrics.json written: {metrics}")

print("\nRender complete.")
PYEOF

render_exit=$?
if [ "$render_exit" -ne 0 ]; then
  die "Rendering failed (exit code $render_exit)"
fi

ok "Template rendered successfully"

VERSION_DIR=$(python3 -c "
import os, json
root = os.path.join('$PROJECT_ROOT', 'comprehend', 'functional_doc')
versions = []
for e in os.listdir(root):
    if e.startswith('v_') and os.path.isdir(os.path.join(root, e)):
        try: versions.append(int(e[2:]))
        except: pass
n = max(versions) if versions else 0
print(os.path.join(root, f'v_{n}'))
")
VERSION_N="${VERSION_DIR##*/v_}"

# ═══════════════════════════════════════════════════════════════════════════
# Step 7b: Editor contract and MongoDB persist
# ═══════════════════════════════════════════════════════════════════════════
# Latest_fsd.md is already published, so a failure here only warns.
step "7b: Editor contract and persist"

if [ "$MODE" = "application" ]; then
  PERSIST_KEY=(--app-id "$INPUT_ID")
else
  PERSIST_APP_ID="$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("application_id") or "")
except Exception: print("")' "$PROJECT_ROOT/.legacyleap/metadata.json")"
  PERSIST_KEY=(--app-id "${PERSIST_APP_ID:-$INPUT_ID}" --project-id "$INPUT_ID")
fi

if ! python3 "$ASSEMBLE_PY" \
    --sections-dir  "$SECTIONS_DIR" \
    --sections-json "$SECTIONS_JSON" \
    --output        "$CONTRACT_JSON" > "$LOGS_DIR/assemble.log" 2>&1; then
  persist_status="assemble failed (log: $LOGS_DIR/assemble.log)"
  warn "Editor contract: $persist_status"
elif [ "${FSD_SKIP_PERSIST:-0}" = "1" ]; then
  persist_status="skipped (FSD_SKIP_PERSIST=1)"
  ok "Editor contract written: $CONTRACT_JSON"
  info "Persist $persist_status"
elif python3 "$PERSIST_PY" \
    "${PERSIST_KEY[@]}" \
    --type        fsd \
    --version     "$VERSION_N" \
    --editor-json "$CONTRACT_JSON" > "$LOGS_DIR/persist.log" 2>&1; then
  persist_status="$(tail -n 1 "$LOGS_DIR/persist.log")"
  ok "Editor contract written: $CONTRACT_JSON"
  ok "$persist_status"
else
  persist_status="persist failed (log: $LOGS_DIR/persist.log)"
  ok "Editor contract written: $CONTRACT_JSON"
  warn "Citations: $persist_status"
fi

# ═══════════════════════════════════════════════════════════════════════════
# Step 8: Report
# ═══════════════════════════════════════════════════════════════════════════
step "8: Summary"

FSD_PATH="$VERSION_DIR/Latest_fsd.md"
METRICS_PATH="$VERSION_DIR/Latest_fsd_metrics.json"

echo ""
if [ "$MODE" = "project" ]; then
  info "Mode:                project"
  info "project_id:          $INPUT_ID"
else
  info "Mode:                application"
  info "application_id:      $INPUT_ID"
fi
info "Working root:        $WORKING_ROOT"
info "Domain catalog:      $CATALOG"
info "Context:             $CONTEXT_JSON"

total_sections=${#SECTION_ORDER[@]}
skipped=${#sections_skipped[@]}
written=$(( total_sections - skipped ))
info "Sections written:    $written"
info "Sections skipped:    $skipped"

echo ""
if [ -f "$FSD_PATH" ]; then
  fsd_size=$(wc -c < "$FSD_PATH")
  ok "Latest_fsd.md:       $FSD_PATH  ($fsd_size bytes)"
else
  warn "Latest_fsd.md:       NOT FOUND at $FSD_PATH"
fi

if [ -f "$METRICS_PATH" ]; then
  ok "Metrics:             $METRICS_PATH"
  cat "$METRICS_PATH"
  echo ""
fi

# List lineage status
lineage_count=0
for key in "${SECTION_ORDER[@]}"; do
  [ -f "$SECTIONS_DIR/${key}.lineage.json" ] && ((lineage_count++)) || true
done
info "Lineage sidecars:    $lineage_count / $total_sections"
info "Editor contract:     $CONTRACT_JSON"
info "Citation persist:    $persist_status"

echo ""
ok "FSD generation complete"
