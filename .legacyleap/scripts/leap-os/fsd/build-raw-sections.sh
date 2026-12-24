#!/usr/bin/env bash
set -euo pipefail

# Build Raw Sections — Deterministic Draft Assembly
#
# Mechanically assembles raw section drafts from pre-fetched domain bundles.
# For each FSD section, extracts the relevant domain records grouped by
# category, formats them as structured markdown with all fields, and writes
# one file per section. No LLM involved — pure deterministic formatting.
#
# Usage:
#   build-raw-sections.sh --sections <path> --catalog <path>
#                          --bundle-dir <dir> --raw-dir <dir>
#
# Inputs:
#   --sections    Path to sections.json (section order + preferred_domains)
#   --catalog     Path to domain_catalog.json (project IDs + technical_context)
#   --bundle-dir  Directory with pre-fetched bundles (<pid>/<domain>.json)
#   --raw-dir     Output directory for raw drafts (<section_key>.md)
#
# Output:
#   One <section_key>.md per section in --raw-dir, containing all domain
#   records relevant to that section, formatted as structured markdown.
#   Agents read these drafts and refine them into stakeholder prose.

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'USAGE'
Usage:
  build-raw-sections.sh --sections <path> --catalog <path>
                         --bundle-dir <dir> --raw-dir <dir>
USAGE
}

main() {
  local sections_path="" catalog_path="" bundle_dir="" raw_dir=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --sections)   sections_path="${2:-}"; [ -n "$sections_path" ] || die "--sections requires a value"; shift 2 ;;
      --catalog)    catalog_path="${2:-}";  [ -n "$catalog_path" ]  || die "--catalog requires a value";  shift 2 ;;
      --bundle-dir) bundle_dir="${2:-}";    [ -n "$bundle_dir" ]    || die "--bundle-dir requires a value"; shift 2 ;;
      --raw-dir)    raw_dir="${2:-}";       [ -n "$raw_dir" ]       || die "--raw-dir requires a value"; shift 2 ;;
      --help|-h)    usage; exit 0 ;;
      *)            die "Unknown argument: $1" ;;
    esac
  done
  [ -n "$sections_path" ] || die "requires --sections"
  [ -n "$catalog_path" ]  || die "requires --catalog"
  [ -n "$bundle_dir" ]    || die "requires --bundle-dir"
  [ -n "$raw_dir" ]       || die "requires --raw-dir"
  [ -f "$sections_path" ] || die "sections.json not found: $sections_path"
  [ -f "$catalog_path" ]  || die "domain_catalog.json not found: $catalog_path"
  [ -d "$bundle_dir" ]    || die "bundle directory does not exist: $bundle_dir"

  mkdir -p "$raw_dir"

  python3 - "$sections_path" "$catalog_path" "$bundle_dir" "$raw_dir" <<'PYEOF'
import json
import os
import sys

sections_path = sys.argv[1]
catalog_path  = sys.argv[2]
bundle_dir    = sys.argv[3]
raw_dir       = sys.argv[4]

with open(sections_path, "r", encoding="utf-8") as fh:
    sections_data = json.load(fh)
with open(catalog_path, "r", encoding="utf-8") as fh:
    catalog = json.load(fh)

# Resolve project IDs
project_ids: list[str] = []
if "projects" in catalog:
    for proj in catalog["projects"]:
        project_ids.append(proj["project_id"])
elif "project_id" in catalog:
    project_ids.append(catalog["project_id"])


def load_bundle(pid: str, domain_key: str) -> dict | None:
    """Load a pre-fetched bundle file. Returns None if missing."""
    path = os.path.join(bundle_dir, pid, f"{domain_key}.json")
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def get_all_records(bundle: dict) -> list[dict]:
    """Extract all records from a bundle (from records_by_category or records)."""
    records: list[dict] = []
    rbc = bundle.get("records_by_category", [])
    if isinstance(rbc, list):
        for cat in rbc:
            records.extend(cat.get("records", []))
    top = bundle.get("records", [])
    if top and not records:
        records = top
    return records


def format_fields(fields: dict) -> str:
    """Format a record's fields dict as indented key-value lines."""
    if not fields or not isinstance(fields, dict):
        return ""
    lines = []
    for k, v in sorted(fields.items()):
        if not v:
            continue
        val = str(v).strip()
        if len(val) > 300:
            val = val[:300] + "..."
        lines.append(f"- {k}: {val}")
    return "\n".join(lines)


def format_record(rec: dict) -> str:
    """Format one domain record as a markdown block."""
    name = rec.get("item_name", rec.get("item_key", "Unknown"))
    statement = rec.get("statement", "")
    confidence = rec.get("confidence", "")
    status = rec.get("fields", {}).get("status", "")
    fields = rec.get("fields", {})

    lines = [f"**{name}**"]
    if status and status != "live":
        lines.append(f"*Status: {status}*")
    if confidence:
        lines.append(f"*Confidence: {confidence}*")
    lines.append("")
    if statement:
        lines.append(statement)
        lines.append("")
    field_text = format_fields(fields)
    if field_text:
        lines.append(field_text)
        lines.append("")
    return "\n".join(lines)


def build_standard_raw(heading: str, domains: list[str], pids: list[str]) -> str:
    """Build a raw section draft by dumping records from preferred domains."""
    lines = [f"# {heading} (RAW DRAFT)", ""]

    for pid in pids:
        if len(pids) > 1:
            lines.append(f"## Project: {pid}")
            lines.append("")

        for domain_key in domains:
            bundle = load_bundle(pid, domain_key)
            if bundle is None:
                lines.append(f"*No bundle for domain `{domain_key}`*")
                lines.append("")
                continue

            rbc = bundle.get("records_by_category", [])
            if isinstance(rbc, list) and rbc:
                for cat in rbc:
                    cat_name = cat.get("category_name", cat.get("category_key", "Uncategorized"))
                    records = cat.get("records", [])
                    if not records:
                        continue
                    lines.append(f"### {cat_name} ({len(records)} records) — domain: {domain_key}")
                    lines.append("")
                    for rec in records:
                        lines.append(format_record(rec))
                        lines.append("---")
                        lines.append("")
            else:
                records = get_all_records(bundle)
                if records:
                    lines.append(f"### {domain_key} ({len(records)} records)")
                    lines.append("")
                    for rec in records:
                        lines.append(format_record(rec))
                        lines.append("---")
                        lines.append("")
                else:
                    lines.append(f"*No records in domain `{domain_key}`*")
                    lines.append("")

    return "\n".join(lines)


def build_summary_raw(domains: list[str], pids: list[str]) -> str:
    """Build raw draft for document_summary with technical context."""
    lines = ["# Document Summary (RAW DRAFT)", ""]

    tc = catalog.get("technical_context", {})
    if tc:
        lines.append("## Technical Context")
        lines.append(f"- system_type: {tc.get('system_type', 'Unknown')}")
        te = tc.get("type_evidence", [])
        if isinstance(te, list):
            for ev in te:
                lines.append(f"- evidence: {ev}")
        layers = tc.get("layers", [])
        if layers:
            lines.append("")
            lines.append("## Architecture Layers")
            for layer in layers:
                if isinstance(layer, dict):
                    lines.append(f"- {layer.get('name', '?')}: {layer.get('role', '')}")
                else:
                    lines.append(f"- {layer}")
        lines.append("")

    for pid in pids:
        for domain_key in domains:
            bundle = load_bundle(pid, domain_key)
            if not bundle:
                continue
            records = get_all_records(bundle)
            if records:
                lines.append(f"## {domain_key} records ({len(records)})")
                for rec in records:
                    name = rec.get("item_name", "?")
                    stmt = rec.get("statement", "")
                    preview = stmt[:200] + "..." if len(stmt) > 200 else stmt
                    lines.append(f"- **{name}**: {preview}")
                lines.append("")

    return "\n".join(lines)


def build_glossary_raw(domains: list[str], pids: list[str]) -> str:
    """Build raw draft for glossary section."""
    lines = ["# Glossary (RAW DRAFT)", ""]

    for pid in pids:
        for domain_key in domains:
            bundle = load_bundle(pid, domain_key)
            if not bundle:
                continue
            records = get_all_records(bundle)
            if records:
                lines.append(f"## Terms from {domain_key} ({len(records)} records)")
                lines.append("")
                for rec in records:
                    name = rec.get("item_name", "?")
                    stmt = rec.get("statement", "")
                    fields = rec.get("fields", {})
                    definition = fields.get("definition", "") if isinstance(fields, dict) else ""
                    text = definition or stmt
                    lines.append(f"**{name}**")
                    lines.append(text)
                    lines.append("")

    return "\n".join(lines)


def build_journeys_raw(domains: list[str], pids: list[str]) -> str:
    """Build raw draft for primary_user_journeys with flow_steps structure."""
    lines = ["# Primary User Journeys (RAW DRAFT)", ""]

    for pid in pids:
        actor_bundle = load_bundle(pid, "actor")
        actor_names: dict[str, str] = {}
        if actor_bundle:
            for rec in get_all_records(actor_bundle):
                actor_names[rec.get("item_key", "")] = rec.get("item_name", "")

        pf_bundle = load_bundle(pid, "process_flow")
        if not pf_bundle:
            lines.append("*No process_flow bundle available*")
            continue

        records = get_all_records(pf_bundle)
        for rec in records:
            name = rec.get("item_name", "?")
            fields = rec.get("fields", {})
            if not isinstance(fields, dict):
                fields = {}

            lines.append(f"## Journey: {name}")
            lines.append("")

            trigger = fields.get("trigger", "")
            actor_key = fields.get("actor_key", "")
            actor_name = actor_names.get(actor_key, actor_key) if actor_key else ""
            goal = fields.get("goal", "")
            outcome = fields.get("outcome", "")

            if actor_name:
                lines.append(f"- **User type**: {actor_name}")
            if trigger:
                lines.append(f"- **Trigger**: {trigger}")
            if goal:
                lines.append(f"- **Goal**: {goal}")
            if outcome:
                lines.append(f"- **Outcome**: {outcome}")
            lines.append("")

            stmt = rec.get("statement", "")
            if stmt:
                lines.append(stmt)
                lines.append("")

            flow_steps = fields.get("flow_steps", "")
            if flow_steps:
                lines.append("### Flow Steps")
                lines.append(str(flow_steps))
                lines.append("")

            decision_branches = fields.get("decision_branches", "")
            if decision_branches:
                lines.append("### Decision Branches")
                lines.append(str(decision_branches))
                lines.append("")

            alternate_paths = fields.get("alternate_paths", "")
            if alternate_paths:
                lines.append("### Alternate Paths")
                lines.append(str(alternate_paths))
                lines.append("")

            lines.append("---")
            lines.append("")

    return "\n".join(lines)


# ── main: build raw drafts for each section ──────────────────────────

order = sections_data.get("order", [])
sections = sections_data.get("sections", {})

print(f"Building raw drafts for {len(order)} sections across {len(project_ids)} project(s)")
print(f"  bundles: {bundle_dir}")
print(f"  output:  {raw_dir}")
print()

for section_key in order:
    section = sections.get(section_key, {})
    heading = section.get("heading", section_key)
    domains = section.get("preferred_domains", [])

    if section_key == "document_summary":
        content = build_summary_raw(domains, project_ids)
    elif section_key == "glossary":
        content = build_glossary_raw(domains, project_ids)
    elif section_key == "primary_user_journeys":
        content = build_journeys_raw(domains, project_ids)
    else:
        content = build_standard_raw(heading, domains, project_ids)

    raw_path = os.path.join(raw_dir, f"{section_key}.md")
    with open(raw_path, "w", encoding="utf-8") as fh:
        fh.write(content)

    record_count = content.count("\n**")
    print(f"  {section_key:45s} → {len(content):>6,d} chars  ({record_count} records)")

print(f"\nAll {len(order)} raw section drafts written to {raw_dir}")
PYEOF
}

main "$@"
