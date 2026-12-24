#!/usr/bin/env bash
set -euo pipefail

# Prefetch Domain Bundles — Manifest, Fetch, and Validation
#
# Deterministic helper for the FSD pipeline. Computes which domain bundles are
# needed, fetches them from the source-code-fabric MCP server over Streamable
# HTTP, saves each bundle to disk, and validates completeness.
#
# Subcommands:
#   manifest   --sections <path> --catalog <path>
#       Output a JSON manifest of (project_id, domain_key) pairs to stdout.
#
#   fetch      --sections <path> --catalog <path> --bundle-dir <dir>
#                [--mcp-url <url>] [--api-key <key>]
#       Compute the manifest, then fetch every bundle from the MCP server and
#       save to <bundle-dir>/<project_id>/<domain_key>.json. Handles MCP
#       session init, pagination, and page merging automatically.
#
#   validate   --bundle-dir <dir> --sections <path> --catalog <path>
#       Check that every required bundle file exists and is non-empty.
#       Exit 0 when all present, 1 when any are missing.
#
# Environment (fetch only):
#   AI_GATEWAY_URL    — MCP server base URL (production).
#   AI_GATEWAY_API_KEY — API key for the MCP server (production).
#   MCP_URL           — Override MCP server base URL (local dev).
#   MCP_API_KEY       — Override API key (local dev).
#   Precedence: --flag > MCP_* env > AI_GATEWAY_* env > defaults.
#   Default URL: http://127.0.0.1:8000   Default key: local-dev-key

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'USAGE'
Usage:
  prefetch-domain-bundles.sh manifest   --sections <path> --catalog <path>
  prefetch-domain-bundles.sh fetch      --sections <path> --catalog <path> --bundle-dir <dir>
                                         [--mcp-url <url>] [--api-key <key>]
  prefetch-domain-bundles.sh validate   --bundle-dir <dir> --sections <path> --catalog <path>
USAGE
}

# ── manifest ──────────────────────────────────────────────────────────────

cmd_manifest() {
  local sections_path="" catalog_path=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --sections) sections_path="${2:-}"; [ -n "$sections_path" ] || die "--sections requires a value"; shift 2 ;;
      --catalog)  catalog_path="${2:-}";  [ -n "$catalog_path" ]  || die "--catalog requires a value";  shift 2 ;;
      --help|-h)  usage; exit 0 ;;
      *)          die "Unknown argument for manifest: $1" ;;
    esac
  done
  [ -n "$sections_path" ] || die "manifest requires --sections"
  [ -n "$catalog_path" ]  || die "manifest requires --catalog"
  [ -f "$sections_path" ] || die "sections.json not found: $sections_path"
  [ -f "$catalog_path" ]  || die "domain_catalog.json not found: $catalog_path"

  python3 - "$sections_path" "$catalog_path" <<'PY'
import json, sys

sections_path, catalog_path = sys.argv[1], sys.argv[2]

with open(sections_path, "r", encoding="utf-8") as fh:
    sections_data = json.load(fh)
with open(catalog_path, "r", encoding="utf-8") as fh:
    catalog = json.load(fh)

needed_domains: set[str] = set()
for section_key in sections_data.get("order", []):
    section = sections_data.get("sections", {}).get(section_key, {})
    for domain in section.get("preferred_domains", []):
        needed_domains.add(domain)

if not needed_domains:
    print("ERROR: no preferred_domains found in any section", file=sys.stderr)
    sys.exit(1)

project_ids: list[str] = []
if "projects" in catalog:
    for proj in catalog["projects"]:
        project_ids.append(proj["project_id"])
elif "project_id" in catalog:
    project_ids.append(catalog["project_id"])
else:
    print("ERROR: domain_catalog.json has neither project_id nor projects", file=sys.stderr)
    sys.exit(1)

available: dict[str, set[str]] = {}
if "projects" in catalog:
    for proj in catalog["projects"]:
        pid = proj["project_id"]
        available[pid] = {d["domain_key"] for d in proj.get("domains", []) if d.get("domain_key")}
elif "domains" in catalog:
    pid = catalog["project_id"]
    available[pid] = {d["domain_key"] for d in catalog.get("domains", []) if d.get("domain_key")}

fetch_list = []
unavailable_list = []
for pid in project_ids:
    avail = available.get(pid, set())
    for domain_key in sorted(needed_domains):
        if domain_key in avail:
            fetch_list.append({"project_id": pid, "domain_key": domain_key})
        else:
            unavailable_list.append({"project_id": pid, "domain_key": domain_key})

manifest = {
    "fetch": fetch_list,
    "total_fetches": len(fetch_list),
    "unique_domains": sorted(needed_domains),
    "project_ids": project_ids,
}
if unavailable_list:
    manifest["unavailable_domains"] = unavailable_list

json.dump(manifest, sys.stdout, indent=2)
print()
PY
}

# ── fetch ─────────────────────────────────────────────────────────────────

cmd_fetch() {
  local sections_path="" catalog_path="" bundle_dir="" mcp_url="" api_key=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --sections)   sections_path="${2:-}"; [ -n "$sections_path" ] || die "--sections requires a value"; shift 2 ;;
      --catalog)    catalog_path="${2:-}";  [ -n "$catalog_path" ]  || die "--catalog requires a value";  shift 2 ;;
      --bundle-dir) bundle_dir="${2:-}";    [ -n "$bundle_dir" ]    || die "--bundle-dir requires a value"; shift 2 ;;
      --mcp-url)    mcp_url="${2:-}";       [ -n "$mcp_url" ]       || die "--mcp-url requires a value"; shift 2 ;;
      --api-key)    api_key="${2:-}";       [ -n "$api_key" ]       || die "--api-key requires a value"; shift 2 ;;
      --help|-h)    usage; exit 0 ;;
      *)            die "Unknown argument for fetch: $1" ;;
    esac
  done
  [ -n "$sections_path" ] || die "fetch requires --sections"
  [ -n "$catalog_path" ]  || die "fetch requires --catalog"
  [ -n "$bundle_dir" ]    || die "fetch requires --bundle-dir"
  [ -f "$sections_path" ] || die "sections.json not found: $sections_path"
  [ -f "$catalog_path" ]  || die "domain_catalog.json not found: $catalog_path"

  # Resolve MCP connection: flag > MCP_* env > AI_GATEWAY_* env > defaults
  mcp_url="${mcp_url:-${MCP_URL:-${AI_GATEWAY_URL:-http://127.0.0.1:8000}}}"
  api_key="${api_key:-${MCP_API_KEY:-${AI_GATEWAY_API_KEY:-local-dev-key}}}"

  # Strip trailing slash from URL for consistent concatenation
  mcp_url="${mcp_url%/}"

  mkdir -p "$bundle_dir"

  python3 - "$sections_path" "$catalog_path" "$bundle_dir" "$mcp_url" "$api_key" <<'PYEOF'
import json
import os
import sys
import urllib.request
import urllib.error

sections_path = sys.argv[1]
catalog_path  = sys.argv[2]
bundle_dir    = sys.argv[3]
mcp_url       = sys.argv[4]
api_key       = sys.argv[5]

# Probe the MCP endpoint: try /mcp first (gateway style), fall back to /mcp/
# (local uvicorn style). A base that already ends in /mcp is the host root;
# the probe appends the suffix itself.
base = mcp_url.rstrip("/")
if base.endswith("/mcp"):
    base = base[: -len("/mcp")]
mcp_endpoint = ""


def _probe_endpoint() -> str:
    """Try /mcp then /mcp/ and return the one that responds without a redirect."""
    for suffix in ("/mcp", "/mcp/"):
        candidate = base + suffix
        try:
            probe = urllib.request.Request(
                candidate,
                data=json.dumps({"jsonrpc": "2.0", "id": 0, "method": "ping"}).encode(),
                headers={"Content-Type": "application/json", "X-API-Key": api_key},
                method="POST",
            )
            with urllib.request.urlopen(probe, timeout=15) as resp:
                return candidate
        except urllib.error.HTTPError as exc:
            # Any non-redirect HTTP error means the endpoint exists
            if exc.code < 300 or exc.code >= 400:
                return candidate
        except Exception:
            continue
    # Default fallback
    return base + "/mcp/"


mcp_endpoint = _probe_endpoint()

# ── helpers ───────────────────────────────────────────────────────────

def mcp_post(payload: dict, session_id: str = "") -> tuple[str, str]:
    """POST a JSON-RPC request to the MCP endpoint.
    Returns (response_body, session_id_from_headers).
    """
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        mcp_endpoint,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "X-API-Key": api_key,
        },
        method="POST",
    )
    if session_id:
        req.add_header("Mcp-Session-Id", session_id)

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            sid = resp.headers.get("Mcp-Session-Id", session_id)
            body = resp.read().decode("utf-8")
            return body, sid
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        print(f"ERROR: MCP HTTP {exc.code}: {body[:500]}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"ERROR: MCP connection failed: {exc}", file=sys.stderr)
        sys.exit(1)


def parse_sse_result(raw: str) -> dict:
    """Parse an MCP response that may be SSE or plain JSON.
    SSE format:  'event: message\\ndata: {JSON-RPC}'
    Plain JSON:  '{JSON-RPC}'
    """
    for line in raw.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    # Not SSE — parse the whole body as JSON directly
    return json.loads(raw)


def extract_tool_text(rpc_result: dict) -> str:
    """Extract the text content from an MCP tools/call JSON-RPC result."""
    if "error" in rpc_result:
        code = rpc_result["error"].get("code", "")
        msg = rpc_result["error"].get("message", "")
        print(f"ERROR: MCP JSON-RPC error {code}: {msg}", file=sys.stderr)
        sys.exit(1)
    result = rpc_result.get("result", {})
    # FastMCP wraps tool results in content[].text
    content = result.get("content", [])
    for item in content:
        if item.get("type") == "text":
            return item["text"]
    # Fallback: structuredContent.result
    sc = result.get("structuredContent", {})
    if "result" in sc:
        return sc["result"]
    return json.dumps(result)


# ── MCP session init ──────────────────────────────────────────────────

print(f"Connecting to MCP server at {mcp_endpoint}")

init_payload = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "prefetch-domain-bundles", "version": "1.0"},
    },
}
raw, session_id = mcp_post(init_payload)
init_result = parse_sse_result(raw)
if "error" in init_result:
    print(f"ERROR: MCP initialize failed: {init_result['error']}", file=sys.stderr)
    sys.exit(1)

server_info = init_result.get("result", {}).get("serverInfo", {})
print(f"MCP session established: {server_info.get('name', '?')} v{server_info.get('version', '?')}")
if session_id:
    print(f"Session ID: {session_id}")

# Send initialized notification (required by MCP protocol)
mcp_post(
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    session_id,
)

# ── discover tool name ────────────────────────────────────────────────
# The tool may be registered as "mcm_get_domain_bundle",
# "mcm_domain_bundle", or prefixed (e.g. "llpmcp-mcm_get_domain_bundle").
# Discover the correct name from tools/list.

BUNDLE_TOOL_NAME = "mcm_get_domain_bundle"  # default

raw, session_id = mcp_post(
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    session_id,
)
tools_result = parse_sse_result(raw)
available_tools = tools_result.get("result", {}).get("tools", [])
bundle_candidates = [
    t["name"] for t in available_tools
    if "domain_bundle" in t.get("name", "")
]
if bundle_candidates:
    BUNDLE_TOOL_NAME = bundle_candidates[0]
    print(f"Domain bundle tool: {BUNDLE_TOOL_NAME}")
else:
    print(f"WARNING: no domain_bundle tool found, trying default: {BUNDLE_TOOL_NAME}")

# ── compute manifest ─────────────────────────────────────────────────

with open(sections_path, "r", encoding="utf-8") as fh:
    sections_data = json.load(fh)
with open(catalog_path, "r", encoding="utf-8") as fh:
    catalog = json.load(fh)

needed_domains: set[str] = set()
for section_key in sections_data.get("order", []):
    section = sections_data.get("sections", {}).get(section_key, {})
    for domain in section.get("preferred_domains", []):
        needed_domains.add(domain)

project_ids: list[str] = []
if "projects" in catalog:
    for proj in catalog["projects"]:
        project_ids.append(proj["project_id"])
elif "project_id" in catalog:
    project_ids.append(catalog["project_id"])

available: dict[str, set[str]] = {}
if "projects" in catalog:
    for proj in catalog["projects"]:
        pid = proj["project_id"]
        available[pid] = {d["domain_key"] for d in proj.get("domains", []) if d.get("domain_key")}
elif "domains" in catalog:
    pid = catalog["project_id"]
    available[pid] = {d["domain_key"] for d in catalog.get("domains", []) if d.get("domain_key")}

fetch_list = []
for pid in project_ids:
    avail = available.get(pid, set())
    for domain_key in sorted(needed_domains):
        if domain_key in avail:
            fetch_list.append((pid, domain_key))

print(f"Manifest: {len(fetch_list)} bundles across {len(project_ids)} project(s)")

# ── fetch each bundle ────────────────────────────────────────────────

call_id = 10
errors = []

for idx, (pid, domain_key) in enumerate(fetch_list, 1):
    proj_dir = os.path.join(bundle_dir, pid)
    os.makedirs(proj_dir, exist_ok=True)
    bundle_path = os.path.join(proj_dir, f"{domain_key}.json")

    print(f"  [{idx}/{len(fetch_list)}] {pid}/{domain_key} ...", end=" ", flush=True)

    all_records = []
    offset = 0
    max_records = 150
    page = 0

    while True:
        call_id += 1
        page += 1
        tool_payload = {
            "jsonrpc": "2.0",
            "id": call_id,
            "method": "tools/call",
            "params": {
                "name": BUNDLE_TOOL_NAME,
                "arguments": {
                    "domain_key": domain_key,
                    "project_id": pid,
                    "detail": "standard",
                    "evidence_per_record": 1,
                    "offset": offset,
                    "max_records": max_records,
                },
            },
        }
        raw, session_id = mcp_post(tool_payload, session_id)
        rpc_result = parse_sse_result(raw)
        text = extract_tool_text(rpc_result)

        try:
            bundle_data = json.loads(text)
        except json.JSONDecodeError:
            errors.append(f"{pid}/{domain_key}: MCP returned non-JSON: {text[:200]}")
            print("FAILED (non-JSON response)")
            break

        if "error" in bundle_data:
            errors.append(f"{pid}/{domain_key}: {bundle_data['error']}")
            print(f"FAILED ({bundle_data['error']})")
            break

        records = bundle_data.get("records", [])
        all_records.extend(records)

        pagination = bundle_data.get("_pagination", {})
        has_more = pagination.get("has_more", False)

        if has_more and records:
            offset += len(records)
        else:
            # Save the complete bundle with all pages merged
            bundle_data["records"] = all_records
            bundle_data["_pagination"] = {
                "total_records": len(all_records),
                "pages_fetched": page,
                "has_more": False,
            }

            with open(bundle_path, "w", encoding="utf-8") as fh:
                json.dump(bundle_data, fh, indent=2)

            # Count records: top-level records[] and/or records_by_category[]
            rbc = bundle_data.get("records_by_category", [])
            rbc_count = sum(len(g.get("records", [])) for g in rbc) if isinstance(rbc, list) else 0
            total = max(len(all_records), rbc_count)
            print(f"OK ({total} records, {page} page(s))")
            break

if errors:
    print(f"\nFATAL: {len(errors)} bundle(s) failed:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    sys.exit(1)

print(f"\nAll {len(fetch_list)} bundles saved to {bundle_dir}")
PYEOF
}

# ── validate ──────────────────────────────────────────────────────────────

cmd_validate() {
  local bundle_dir="" sections_path="" catalog_path=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --bundle-dir) bundle_dir="${2:-}";    [ -n "$bundle_dir" ]    || die "--bundle-dir requires a value"; shift 2 ;;
      --sections)   sections_path="${2:-}"; [ -n "$sections_path" ] || die "--sections requires a value";  shift 2 ;;
      --catalog)    catalog_path="${2:-}";  [ -n "$catalog_path" ]  || die "--catalog requires a value";   shift 2 ;;
      --help|-h)    usage; exit 0 ;;
      *)            die "Unknown argument for validate: $1" ;;
    esac
  done
  [ -n "$bundle_dir" ]    || die "validate requires --bundle-dir"
  [ -n "$sections_path" ] || die "validate requires --sections"
  [ -n "$catalog_path" ]  || die "validate requires --catalog"
  [ -d "$bundle_dir" ]    || die "bundle directory does not exist: $bundle_dir"
  [ -f "$sections_path" ] || die "sections.json not found: $sections_path"
  [ -f "$catalog_path" ]  || die "domain_catalog.json not found: $catalog_path"

  python3 - "$bundle_dir" "$sections_path" "$catalog_path" <<'PY'
import json, os, sys

bundle_dir, sections_path, catalog_path = sys.argv[1], sys.argv[2], sys.argv[3]

with open(sections_path, "r", encoding="utf-8") as fh:
    sections_data = json.load(fh)
with open(catalog_path, "r", encoding="utf-8") as fh:
    catalog = json.load(fh)

needed_domains: set[str] = set()
for section_key in sections_data.get("order", []):
    section = sections_data.get("sections", {}).get(section_key, {})
    for domain in section.get("preferred_domains", []):
        needed_domains.add(domain)

project_ids: list[str] = []
if "projects" in catalog:
    for proj in catalog["projects"]:
        project_ids.append(proj["project_id"])
elif "project_id" in catalog:
    project_ids.append(catalog["project_id"])

available: dict[str, set[str]] = {}
if "projects" in catalog:
    for proj in catalog["projects"]:
        pid = proj["project_id"]
        available[pid] = {d["domain_key"] for d in proj.get("domains", []) if d.get("domain_key")}
elif "domains" in catalog:
    pid = catalog["project_id"]
    available[pid] = {d["domain_key"] for d in catalog.get("domains", []) if d.get("domain_key")}

found = []
missing = []
for pid in project_ids:
    avail = available.get(pid, set())
    for domain_key in sorted(needed_domains):
        if domain_key not in avail:
            continue
        bundle_path = os.path.join(bundle_dir, pid, f"{domain_key}.json")
        if os.path.isfile(bundle_path) and os.path.getsize(bundle_path) > 0:
            found.append({"project_id": pid, "domain_key": domain_key, "path": bundle_path})
        else:
            missing.append({"project_id": pid, "domain_key": domain_key, "expected": bundle_path})

ok = len(missing) == 0
result = {"valid": ok, "found": len(found), "missing_count": len(missing)}
if missing:
    result["missing"] = missing

json.dump(result, sys.stdout, indent=2)
print()
sys.exit(0 if ok else 1)
PY
}

# ── dispatch ──────────────────────────────────────────────────────────────

main() {
  local command="${1:-}"
  [ -n "$command" ] || { usage; exit 1; }
  shift

  case "$command" in
    manifest)  cmd_manifest "$@" ;;
    fetch)     cmd_fetch "$@" ;;
    validate)  cmd_validate "$@" ;;
    --help|-h|help) usage ;;
    *)         die "Unknown command: $command" ;;
  esac
}

main "$@"
