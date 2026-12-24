#!/usr/bin/env python3
"""
Merge extraction batch JSON into schema-valid domain items.json datasets.

Pass project_id and domain (one domain_key, or "all"). Reads
.legacyleap/extraction/output/<project_id>/<domain>/batches/*.json from the
session directory, writes items.json and index.json, and returns compact
counts only. Do not read batch files or write items.json yourself.

Usage:
    python3 scan_consolidate.py --project-id <id> [--domain <key|all>] [--output-dir <path>] [--workdir <path>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

CONFIDENCE_VALUES = {"observed", "inferred"}


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def read_file_safe(filepath: str) -> str | None:
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return f.read()
    except (FileNotFoundError, OSError):
        return None


def is_file(filepath: str) -> bool:
    return os.path.isfile(filepath)


def is_dir(filepath: str) -> bool:
    return os.path.isdir(filepath)


def list_dir_entries(directory: str) -> list[dict]:
    try:
        entries = []
        for name in os.listdir(directory):
            full = os.path.join(directory, name)
            entries.append({
                "name": name,
                "type": "directory" if os.path.isdir(full) else "file",
            })
        return entries
    except OSError:
        return []


def write_json(filepath: str, value: Any) -> None:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(_sort_keys(value), f, indent=2, ensure_ascii=False)
        f.write("\n")


def _sort_keys(value: Any) -> Any:
    if isinstance(value, list):
        return [_sort_keys(v) for v in value]
    if isinstance(value, dict):
        return {k: _sort_keys(v) for k, v in sorted(value.items())}
    return value


def decode_json(source: str) -> Any | None:
    try:
        return json.loads(source)
    except (json.JSONDecodeError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Domain config & registry
# ---------------------------------------------------------------------------

def default_output_root(workdir: str, project_id: str) -> str:
    return os.path.join(workdir, ".legacyleap", "extraction", "output", project_id)


def load_registry(workdir: str) -> dict:
    registry_path = os.path.join(
        workdir, ".legacyleap", "scripts", "leap-os", "extraction", "registry.json"
    )
    source = read_file_safe(registry_path)
    if source is None:
        return {"ok": False, "error": f"Extraction registry not found: {registry_path}"}
    parsed = decode_json(source)
    if not isinstance(parsed, dict):
        return {"ok": False, "error": f"Invalid registry JSON: {registry_path}"}
    return {"ok": True, "registry": parsed}


def domain_config(workdir: str, domains_cfg: dict, domain_key: str) -> dict:
    filepath = os.path.join(
        workdir, ".legacyleap", "scripts", "leap-os", "extraction", "domains", f"{domain_key}.json"
    )
    source = read_file_safe(filepath)
    if source is not None:
        parsed = decode_json(source)
        if isinstance(parsed, dict):
            return parsed

    cfg = domains_cfg.get(domain_key, {})
    if not isinstance(cfg, dict):
        cfg = {}
    categories = cfg.get("categories")
    if isinstance(categories, list) and categories and isinstance(categories[0], str):
        return {**cfg, "categories": [{"key": k, "name": k} for k in categories]}
    return cfg


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def _as_string_array(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value]
    return []


def _as_record_array(value: Any) -> list[dict]:
    if isinstance(value, list):
        return [v for v in value if isinstance(v, dict)]
    return []


def _first_str(raw: dict, *keys: str) -> str:
    for key in keys:
        text = str(raw.get(key, "") or "").strip()
        if text:
            return text
    return ""


def _title_from_key(item_key: str) -> str:
    parts = item_key.replace("_", "-").split("-")
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return item_key
    return " ".join(p[0].upper() + p[1:] for p in parts[1:])


def _normalize_confidence(value: Any, has_evidence: bool) -> str:
    text = str(value or "").strip().lower()
    if text in CONFIDENCE_VALUES:
        return text
    return "observed" if has_evidence else "inferred"


def _normalize_evidence(raw: Any) -> dict:
    value = raw if isinstance(raw, dict) else {}
    line = 0
    try:
        line = int(value.get("line_number", 0))
    except (ValueError, TypeError):
        pass
    return {
        "part_id": str(value.get("part_id", "") or "").strip(),
        "part_name": _first_str(value, "part_name", "name", "symbol_name"),
        "role": str(value.get("role", "") or "").strip(),
        "quote": str(value.get("quote", "") or "").strip(),
        "file_path": str(value.get("file_path", "") or "").strip(),
        "line_number": line if line >= 0 else 0,
        "enclosing_symbol": _first_str(value, "enclosing_symbol", "symbol", "enclosing"),
    }


def _normalize_item(raw: dict) -> dict:
    item_key = str(raw.get("item_key", "") or "").strip()
    category_key = _first_str(raw, "category_key", "category")
    raw_name = _first_str(raw, "item_name", "name", "title")
    item_name = raw_name or (_title_from_key(item_key) if item_key else "")
    statement = _first_str(raw, "statement", "description", "summary") or item_name
    evidence = [_normalize_evidence(e) for e in (raw.get("evidence") or []) if isinstance(e, (dict, type(None))) or True]
    return {
        "item_key": item_key,
        "item_name": item_name,
        "statement": statement,
        "category_key": category_key,
        "confidence": _normalize_confidence(raw.get("confidence"), len(evidence) > 0),
        "fields": raw.get("fields") if isinstance(raw.get("fields"), dict) else {},
        "evidence": evidence,
        "relationships": raw.get("relationships") if isinstance(raw.get("relationships"), list) else [],
    }


def parse_item(raw: dict) -> dict:
    normalized = _normalize_item(raw)
    evidence = [_normalize_evidence(e) for e in (raw.get("evidence") or []) if isinstance(e, dict)]
    relationships = []
    for entry in (normalized.get("relationships") or []):
        if isinstance(entry, dict):
            shared = entry.get("shared_part_ids", [])
            relationships.append({
                "kind": str(entry.get("kind", "")),
                "target_domain": str(entry.get("target_domain", "")),
                "target_key": str(entry.get("target_key", "")),
                "shared_part_ids": [str(s) for s in shared] if isinstance(shared, list) else [],
            })
    return {
        "item_key": normalized["item_key"],
        "item_name": normalized["item_name"],
        "statement": normalized["statement"],
        "category_key": normalized["category_key"],
        "confidence": normalized["confidence"],
        "fields": normalized["fields"],
        "evidence": evidence,
        "relationships": relationships,
    }


def parse_dataset(raw: Any) -> dict:
    value = raw if isinstance(raw, dict) else {}
    categories = []
    for entry in (value.get("categories") or []):
        if isinstance(entry, dict):
            item_keys = [str(k) for k in (entry.get("item_keys") or [])]
            categories.append({
                "category_key": str(entry.get("category_key", "")),
                "category_name": str(entry.get("category_name", "")),
                "item_count": int(entry.get("item_count", len(item_keys))),
                "item_keys": item_keys,
            })
    items = [parse_item(item) for item in (value.get("items") or []) if isinstance(item, dict)]
    rejected = [e for e in (value.get("rejected") or []) if isinstance(e, dict)]
    return {
        "schema_version": str(value.get("schema_version", "")),
        "project_id": str(value.get("project_id", "")),
        "domain_key": str(value.get("domain_key", "")),
        "dataset_key": str(value.get("dataset_key", "")),
        "item_type": str(value.get("item_type", "")),
        "categories": categories,
        "items": items,
        "rejected": rejected,
    }


def parse_batch(raw: dict) -> dict:
    return {
        "batch_id": str(raw.get("batch_id", "")),
        "project_id": str(raw.get("project_id", "")),
        "domain_key": str(raw.get("domain_key", "")),
        "items": [parse_item(item) for item in (raw.get("items") or []) if isinstance(item, dict)],
        "rejected": [e for e in (raw.get("rejected") or []) if isinstance(e, dict)],
    }


# ---------------------------------------------------------------------------
# Merge & build
# ---------------------------------------------------------------------------

def merge_items(items: list[dict]) -> list[dict]:
    by_key: dict[str, dict] = {}
    for item in items:
        key = item["item_key"]
        if key in by_key:
            by_key[key] = _merge_item(by_key[key], item)
        else:
            by_key[key] = item
    return sorted(by_key.values(), key=lambda x: x["item_key"])


def _merge_item(left: dict, right: dict) -> dict:
    if left["category_key"] != right["category_key"] or left["item_name"] != right["item_name"]:
        return left
    fields = {**left["fields"]}
    for k, v in right["fields"].items():
        if k not in fields or not fields[k]:
            fields[k] = v
    return {
        **left,
        "item_name": left["item_name"] or right["item_name"],
        "statement": left["statement"] or right["statement"],
        "confidence": left["confidence"] or right["confidence"],
        "fields": fields,
        "evidence": _merge_evidence(left["evidence"], right["evidence"]),
        "relationships": _merge_relationships(left["relationships"], right["relationships"]),
    }


def _merge_evidence(left: list[dict], right: list[dict]) -> list[dict]:
    seen: set[str] = set()
    merged: list[dict] = []
    for ev in left + right:
        key = f"{ev['part_id']}\0{ev['file_path']}\0{ev['quote']}\0{ev['line_number']}"
        if key in seen:
            continue
        seen.add(key)
        merged.append(ev)
    return sorted(
        merged,
        key=lambda e: (e["part_id"], e["file_path"], str(e["line_number"]), e["role"]),
    )


def _merge_relationships(left: list[dict], right: list[dict]) -> list[dict]:
    seen: set[str] = set()
    merged: list[dict] = []
    for rel in left + right:
        key = f"{rel['kind']}\0{rel['target_domain']}\0{rel['target_key']}\0{','.join(rel.get('shared_part_ids', []))}"
        if key in seen:
            continue
        seen.add(key)
        merged.append(rel)
    return sorted(merged, key=lambda r: (r["kind"], r["target_domain"], r["target_key"]))


def build_categories(items: list[dict], names: dict[str, str]) -> list[dict]:
    grouped: dict[str, list[str]] = {}
    for item in items:
        grouped.setdefault(item["category_key"], []).append(item["item_key"])
    result = []
    for category_key, item_keys in sorted(grouped.items()):
        ordered = sorted(item_keys)
        result.append({
            "category_key": category_key,
            "category_name": names.get(category_key, category_key),
            "item_count": len(ordered),
            "item_keys": ordered,
        })
    return result


def derive_relationships(
    items: list[dict],
    relates_to: list[dict],
    targets: dict[str, list[dict]],
) -> list[dict]:
    result = []
    for item in items:
        part_ids = {ev["part_id"] for ev in item["evidence"] if ev["part_id"]}
        relationships = list(item["relationships"])
        seen = {f"{r['kind']}\0{r['target_domain']}\0{r['target_key']}" for r in relationships}
        for rule in relates_to:
            target_domain = str(rule.get("target_domain", ""))
            kind = str(rule.get("kind", ""))
            if not target_domain or not kind:
                continue
            for target in targets.get(target_domain, []):
                shared = sorted(
                    pid
                    for pid in part_ids
                    if any(ev["part_id"] == pid for ev in target["evidence"])
                )
                if not shared:
                    continue
                key = f"{kind}\0{target_domain}\0{target['item_key']}"
                if key in seen:
                    continue
                seen.add(key)
                relationships.append({
                    "kind": kind,
                    "target_domain": target_domain,
                    "target_key": target["item_key"],
                    "shared_part_ids": shared,
                })
        result.append({**item, "relationships": relationships})
    return result


def sort_items(items: list[dict]) -> list[dict]:
    for item in items:
        item["evidence"] = sorted(
            item["evidence"],
            key=lambda e: (e["part_id"], e["file_path"], str(e["line_number"]), e["role"]),
        )
        item["relationships"] = sorted(
            item["relationships"],
            key=lambda r: (r["kind"], r["target_domain"], r["target_key"]),
        )
    return sorted(items, key=lambda x: x["item_key"])


def merge_rejected(batches: list[list[dict]]) -> list[dict]:
    seen: set[str] = set()
    merged: list[dict] = []
    for batch in batches:
        for entry in batch:
            key = f"{entry.get('candidate_id', '')}\0{entry.get('reason', '')}"
            if key in seen:
                continue
            seen.add(key)
            merged.append(entry)
    return sorted(merged, key=lambda e: (str(e.get("candidate_id", "")), str(e.get("reason", ""))))


def category_names(dcfg: dict) -> dict[str, str]:
    categories = dcfg.get("categories")
    if isinstance(categories, list) and categories and isinstance(categories[0], dict):
        return {str(e.get("key", "")): str(e.get("name", e.get("key", ""))) for e in categories if isinstance(e, dict)}
    return {k: k for k in _as_string_array(categories)}


def category_keys(dcfg: dict) -> set[str]:
    categories = dcfg.get("categories")
    if isinstance(categories, list) and categories and isinstance(categories[0], dict):
        return {str(e.get("key", "")) for e in categories if isinstance(e, dict)}
    return set(_as_string_array(categories))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_dataset(dataset: dict, dcfg: dict, project_id: str) -> list[str]:
    errors: list[str] = []
    if dataset["project_id"] != project_id:
        errors.append(f"dataset project_id {dataset['project_id']} does not match requested {project_id}")
    if not dataset["domain_key"]:
        errors.append("domain_key is required")

    allowed = category_keys(dcfg)
    key_prefix = str(dcfg.get("key_prefix", ""))
    key_pattern = re.compile(f"^{re.escape(key_prefix)}-[a-z0-9]+(?:-[a-z0-9]+)*$") if key_prefix else None
    evidence_roles = set(_as_string_array(dcfg.get("evidence_roles")))
    cats = {c["category_key"] for c in dataset["categories"]}
    seen: set[str] = set()

    for cat in dataset["categories"]:
        if allowed and cat["category_key"] not in allowed:
            errors.append(f"unknown category_key {cat['category_key']}")
        if cat["item_count"] != len(cat["item_keys"]):
            errors.append(
                f"category {cat['category_key']} item_count {cat['item_count']} != len(item_keys) {len(cat['item_keys'])}"
            )

    for item in dataset["items"]:
        if item["item_key"] in seen:
            errors.append(f"duplicate item_key {item['item_key']}")
        seen.add(item["item_key"])
        if key_pattern and not key_pattern.match(item["item_key"]):
            errors.append(f"item_key {item['item_key']} does not match prefix {key_prefix}")
        if not item["item_name"]:
            errors.append(f"item {item['item_key']} missing item_name")
        if not item["statement"]:
            errors.append(f"item {item['item_key']} missing statement")
        if item["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"item {item['item_key']} confidence {item['confidence']} must be observed|inferred")
        if allowed and item["category_key"] not in allowed:
            errors.append(f"item {item['item_key']} has unknown category {item['category_key']}")
        if dataset["categories"] and item["category_key"] not in cats:
            errors.append(f"item {item['item_key']} category missing from categories list")
        if not item["evidence"]:
            errors.append(f"item {item['item_key']} has no evidence")
        for ev in item["evidence"]:
            if not ev["part_id"]:
                errors.append(f"item {item['item_key']} evidence missing part_id")
            if not ev["part_name"]:
                errors.append(f"item {item['item_key']} evidence missing part_name")
            if not ev["enclosing_symbol"]:
                errors.append(f"item {item['item_key']} evidence missing enclosing_symbol")
            if evidence_roles and ev["role"] and ev["role"] not in evidence_roles:
                errors.append(f"item {item['item_key']} evidence role {ev['role']} not in domain roles")

    return errors


# ---------------------------------------------------------------------------
# Batch discovery
# ---------------------------------------------------------------------------

def discover_batch_files(output_root: str, domain_key: str) -> list[str]:
    directory = os.path.join(output_root, domain_key, "batches")
    if not is_dir(directory):
        return []
    entries = list_dir_entries(directory)
    return sorted(
        os.path.join(directory, e["name"])
        for e in entries
        if e["type"] == "file" and e["name"].endswith(".json") and e["name"] != "items.json"
    )


# ---------------------------------------------------------------------------
# Core consolidation
# ---------------------------------------------------------------------------

def consolidate_domain(
    project_id: str,
    workdir: str,
    output_root: str,
    domain_key: str,
    domains_cfg: dict,
) -> dict | None:
    batch_files = discover_batch_files(output_root, domain_key)
    legacy_path = os.path.join(output_root, domain_key, "batches", "items.json")
    has_legacy = is_file(legacy_path)

    if not batch_files and not has_legacy:
        return None

    dcfg = domain_config(workdir, domains_cfg, domain_key)
    dataset_path = os.path.join(output_root, domain_key, "items.json")

    if not batch_files and has_legacy:
        source = read_file_safe(legacy_path)
        dataset = parse_dataset(decode_json(source or "{}"))
        errors = validate_dataset(dataset, dcfg, project_id)
        if errors:
            raise ValueError(f"{domain_key}: {'; '.join(errors[:5])}")
        write_json(dataset_path, dataset)
        return {
            "domain_key": domain_key,
            "batches_read": 1,
            "items_written": len(dataset["items"]),
            "categories": len(dataset["categories"]),
            "rejected": len(dataset["rejected"]),
        }

    merged: list[dict] = []
    rejected_batches: list[list[dict]] = []
    for filepath in batch_files:
        source = read_file_safe(filepath)
        raw = decode_json(source or "")
        if not isinstance(raw, dict):
            raise ValueError(f"batch file must be a JSON object: {filepath}")
        parsed = parse_batch(raw)
        if parsed["project_id"] and parsed["project_id"] != project_id:
            raise ValueError(
                f"batch {os.path.basename(filepath)} project_id {parsed['project_id']} does not match {project_id}"
            )
        if parsed["domain_key"] and parsed["domain_key"] != domain_key:
            raise ValueError(
                f"batch {os.path.basename(filepath)} domain_key {parsed['domain_key']} does not match {domain_key}"
            )
        batch_id_expected = Path(filepath).stem
        if parsed["batch_id"] and parsed["batch_id"] != batch_id_expected:
            raise ValueError(
                f"batch {os.path.basename(filepath)} batch_id {parsed['batch_id']} must match filename stem"
            )
        merged.extend(parsed["items"])
        rejected_batches.append(parsed["rejected"])

    merged_items = sort_items(merge_items(merged))
    target_items = load_target_items(output_root, _as_record_array(dcfg.get("relates_to")))
    items = sort_items(derive_relationships(merged_items, _as_record_array(dcfg.get("relates_to")), target_items))
    categories = build_categories(items, category_names(dcfg))
    rejected = merge_rejected(rejected_batches)

    dataset = {
        "schema_version": "1.0",
        "project_id": project_id,
        "domain_key": domain_key,
        "dataset_key": str(dcfg.get("dataset_key", domain_key)),
        "item_type": str(dcfg.get("item_type", "")),
        "categories": categories,
        "items": items,
        "rejected": rejected,
    }

    errors = validate_dataset(dataset, dcfg, project_id)
    if errors:
        raise ValueError(f"{domain_key}: {'; '.join(errors[:5])}")

    write_json(dataset_path, dataset)
    return {
        "domain_key": domain_key,
        "batches_read": len(batch_files),
        "items_written": len(items),
        "categories": len(categories),
        "rejected": len(rejected),
    }


def load_target_items(output_root: str, relates_to: list[dict]) -> dict[str, list[dict]]:
    loaded: dict[str, list[dict]] = {}
    targets = sorted({str(rule.get("target_domain", "")) for rule in relates_to} - {""})
    for target_domain in targets:
        filepath = os.path.join(output_root, target_domain, "items.json")
        if not is_file(filepath):
            continue
        source = read_file_safe(filepath)
        loaded[target_domain] = parse_dataset(decode_json(source or "{}"))["items"]
    return loaded


def write_project_index(project_id: str, output_root: str, run_order: list[str]) -> str | None:
    entries: list[dict] = []
    for domain_key in run_order:
        dataset_path = os.path.join(output_root, domain_key, "items.json")
        if not is_file(dataset_path):
            continue
        source = read_file_safe(dataset_path)
        dataset = parse_dataset(decode_json(source or "{}"))
        entries.append({
            "domain_key": domain_key,
            "path": f"{domain_key}/items.json",
            "item_count": len(dataset["items"]),
            "category_count": len(dataset["categories"]),
        })
    if not entries:
        return None
    index_path = os.path.join(output_root, "index.json")
    write_json(index_path, {
        "project_id": project_id,
        "domains": sorted(entries, key=lambda e: str(e["domain_key"])),
    })
    return index_path


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def consolidate(workdir: str, project_id: str, domain: str = "all", output_dir: str | None = None) -> dict:
    """
    Consolidate extraction batches into domain datasets.

    Returns a result dict with project_id, success, domains, and optional error/index_path.
    """
    try:
        project_id = project_id.strip()
        domain = (domain or "all").strip().lower()
        loaded = load_registry(workdir)
        if not loaded["ok"]:
            return {"project_id": project_id, "success": False, "domains": [], "error": loaded["error"]}

        registry = loaded["registry"]
        run_order = _as_string_array(registry.get("run_order"))
        domains_cfg = registry.get("domains", {})
        if not isinstance(domains_cfg, dict):
            domains_cfg = {}

        if output_dir:
            output_root = output_dir if os.path.isabs(output_dir) else os.path.join(workdir, output_dir)
        else:
            output_root = default_output_root(workdir, project_id)

        if domain != "all" and domain not in domains_cfg and domain not in run_order:
            return {"project_id": project_id, "success": False, "domains": [], "error": f"Unknown domain_key: {domain}"}

        domain_keys = run_order if domain == "all" else [domain]
        result: dict = {"project_id": project_id, "success": True, "domains": []}

        for domain_key in domain_keys:
            stats = consolidate_domain(project_id, workdir, output_root, domain_key, domains_cfg)
            if stats:
                result["domains"].append(stats)

        index_path = write_project_index(project_id, output_root, run_order)
        if index_path:
            result["index_path"] = index_path

        return result

    except Exception as e:
        # Same text as the fsd-plugin, which reported String(error) of a JS Error.
        return {"project_id": project_id, "success": False, "domains": [], "error": f"Error: {e}"}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Merge extraction batch JSON into schema-valid domain items.json datasets."
    )
    parser.add_argument(
        "--project-id", required=True, help="Neo4j / extraction project id"
    )
    parser.add_argument(
        "--domain",
        default="all",
        help="Extraction domain key, or 'all' for registry run_order (default: all)",
    )
    parser.add_argument(
        "--output-dir",
        help="Override output root (default: .legacyleap/extraction/output/<project_id>)",
    )
    parser.add_argument(
        "--workdir",
        default=".",
        help="Working directory / project root (default: current directory)",
    )
    args = parser.parse_args()

    workdir = os.path.abspath(args.workdir)
    result = consolidate(workdir, args.project_id, args.domain, args.output_dir)
    print(json.dumps(result, indent=2))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
