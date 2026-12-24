"""Deterministic facts extracted from the MCM for application_metadata.json."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

_HTTP_VERB_PATH_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE|HEAD)\s+(/\S*)", re.I)


def _ident(part: dict, key: str) -> str:
    return ((part.get("identity") or {}).get(key) or "").strip()


def _cog(part: dict, key: str) -> Any:
    return (part.get("cognitive") or {}).get(key)


def _boundary(part: dict, key: str) -> str:
    return ((part.get("boundary") or {}).get(key) or "").strip()


def _file_path(part: dict) -> str:
    return _ident(part, "file_path") or _ident(part, "repository") or ""


def _language_type(lang: str, kind: str) -> str:
    lang_l = (lang or "").lower()
    kind_l = (kind or "").lower()
    if kind_l in {"form", "page", "component"} or lang_l in {"javascript", "typescript", "html", "css", "tsx", "jsx"}:
        return "frontend"
    if kind_l in {"configuration", "sql"} or lang_l in {"sql"}:
        return "database"
    if kind_l == "api" or kind_l in {"class", "library", "method"}:
        return "backend"
    return "other"


def _parse_api_from_deps(part: dict) -> tuple[str | None, str | None, str]:
    """Return (method, path, description) from external_dependencies when possible."""
    desc = (_cog(part, "intent") or _cog(part, "behavior") or _ident(part, "name") or "").strip()
    raw = _cog(part, "external_dependencies")
    entries: list = []
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, str) and raw.strip():
        entries = [{"description": raw}]
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            text = str(entry).strip()
            m = _HTTP_VERB_PATH_RE.match(text)
            if m:
                return m.group(1).upper(), m.group(2), desc or text
            continue
        dep_type = (entry.get("dependency_type") or entry.get("type") or "").upper()
        target = (entry.get("target") or entry.get("name") or entry.get("description") or "").strip()
        if dep_type == "API" or _HTTP_VERB_PATH_RE.match(target):
            m = _HTTP_VERB_PATH_RE.match(target)
            if m:
                return m.group(1).upper(), m.group(2), desc or target
            if target.startswith("/"):
                return "GET", target, desc or target
        if dep_type in {"DATABASE", "THIRD_PARTY", "CLOUD_SERVICE", "LIBRARY"} and target:
            continue
    return None, None, desc


def _integration_points(parts: list[dict]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        raw = _cog(p, "external_dependencies")
        entries: list = raw if isinstance(raw, list) else []
        if isinstance(raw, str) and raw.strip():
            entries = [{"description": raw}]
        for entry in entries:
            if isinstance(entry, dict):
                dep_type = (entry.get("dependency_type") or entry.get("type") or "EXTERNAL").upper()
                target = (entry.get("target") or entry.get("name") or entry.get("description") or "").strip()
                if not target:
                    continue
                label = f"{dep_type}: {target}" if dep_type else target
            else:
                label = str(entry).strip()
            key = label.lower()
            if key and key not in seen:
                seen.add(key)
                out.append(label)
    return sorted(out)


def _unique_files(parts: list[dict]) -> set[str]:
    files: set[str] = set()
    for p in parts:
        fp = _file_path(p)
        if fp:
            files.add(fp)
    return files


def build_baseline(mcm) -> dict:
    """Build a partial ApplicationAnalysisResult dict from an MCM instance."""
    parts = mcm.parts
    meta = mcm.metadata or {}
    app_name = meta.get("project_name") or meta.get("name") or "Unknown Application"

    unique_files = _unique_files(parts)
    total_files = len(unique_files) or len(parts)

    lang_file_counts: Counter[str] = Counter()
    for p in parts:
        lang = _ident(p, "language") or "unknown"
        lang_file_counts[lang] += 1

    languages = []
    for lang, count in lang_file_counts.most_common():
        sample_kind = next((_ident(p, "kind") or p.get("kind") for p in parts if (_ident(p, "language") or "unknown") == lang), "")
        pct = round(100.0 * count / max(len(parts), 1), 2)
        languages.append(
            {
                "language": lang,
                "language_type": _language_type(lang, sample_kind),
                "file_count": count,
                "percentage": pct,
            }
        )

    layer_parts: dict[str, list[dict]] = defaultdict(list)
    for p in parts:
        layer = _boundary(p, "architecture_layer") or "Unclassified"
        layer_parts[layer].append(p)

    layer_analysis = []
    for layer, group in sorted(layer_parts.items(), key=lambda x: (-len(x[1]), x[0])):
        components = sorted(
            {
                _ident(p, "qualified_name") or _ident(p, "name")
                for p in group
                if _ident(p, "qualified_name") or _ident(p, "name")
            }
        )[:50]
        file_paths = {_file_path(p) for p in group if _file_path(p)}
        layer_analysis.append(
            {
                "layer_name": layer,
                "file_count": len(file_paths) or len(group),
                "components": components,
                "patterns": [],
            }
        )

    domain_parts: dict[str, list[dict]] = defaultdict(list)
    for p in parts:
        domain = _boundary(p, "domain") or "General"
        domain_parts[domain].append(p)

    domains = []
    for domain_name, group in sorted(domain_parts.items(), key=lambda x: (-len(x[1]), x[0])):
        comp_names = sorted(
            {
                _ident(p, "qualified_name") or _ident(p, "name")
                for p in group
                if (_ident(p, "kind") or p.get("kind")) in {"Class", "Form", "API", "Library", "Controller", "Page"}
            }
        )[:30]
        domains.append(
            {
                "domain_name": domain_name,
                "subdomains": [],
                "business_capabilities": [],
                "components": comp_names,
            }
        )

    api_contracts: list[dict] = []
    seen_paths: set[tuple[str, str]] = set()
    for p in parts:
        kind = (_ident(p, "kind") or p.get("kind") or "").upper()
        method, path, desc = _parse_api_from_deps(p)
        is_api_kind = kind == "API"
        if not path and is_api_kind:
            name = _ident(p, "name") or _ident(p, "qualified_name")
            path = f"/api/{name}" if name else "/api/unknown"
            method = method or "GET"
        if not path:
            continue
        method = method or "GET"
        method = method or "GET"
        key = (method, path)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        if not desc:
            desc = (_cog(p, "intent") or _cog(p, "behavior") or path)[:500]
        api_contracts.append({"path": path, "method": method, "description": desc})

    api_contracts.sort(key=lambda c: (c["path"], str(c["method"])))

    components = []
    for domain_name, group in list(sorted(domain_parts.items(), key=lambda x: -len(x[1])))[:25]:
        lead = group[0]
        components.append(
            {
                "name": domain_name,
                "type": "domain_module",
                "responsibility": (_cog(lead, "intent") or "")[:300] or None,
                "dependencies": [],
                "interfaces": [],
            }
        )

    kind_counts = Counter((_ident(p, "kind") or p.get("kind") or "Unknown") for p in parts)
    files_meta = [
        {
            "filename": "meta_cognitive_model.json",
            "type": "scan_artifact",
            "description": "Meta Cognitive Model produced by LegacyLeap scan; ground truth for structure and behavior.",
        }
    ]
    for kind, count in kind_counts.most_common(8):
        files_meta.append(
            {
                "filename": f"mcm_parts_{kind.lower()}.summary",
                "type": str(kind),
                "description": f"Summary metadata for {count} MCM parts classified as {kind}.",
            }
        )

    major_components = []
    for domain_name, group in list(sorted(domain_parts.items(), key=lambda x: -len(x[1])))[:12]:
        sample_files = sorted({_file_path(p) for p in group if _file_path(p)})[:15]
        sub = sorted(
            {
                _ident(p, "name")
                for p in group
                if (_ident(p, "kind") or p.get("kind")) in {"Class", "Form", "API"}
            }
        )[:20]
        major_components.append(
            {
                "name": domain_name,
                "sub_components": sub,
                "files": sample_files,
                "business_function": None,
            }
        )

    integrations = _integration_points(parts)
    rel_count = len(getattr(mcm, "out_calls", {}) or {})

    return {
        "application_name": app_name,
        "description": None,
        "files": files_meta,
        "api_contracts": api_contracts,
        "business_objectives": [],
        "business_context": None,
        "integration_points": integrations,
        "architectural_patterns": {
            "primary_architecture": None,
            "layer_analysis": layer_analysis,
            "architectural_style": None,
            "compliance_score": None,
            "dependency_flow": None,
        },
        "design_patterns": {
            "identified_patterns": [],
            "pattern_coverage": None,
            "pattern_consistency": None,
        },
        "technology_stack": {
            "languages": languages,
            "frameworks": [],
            "integration_points": integrations[:20],
            "technology_cohesion": None,
        },
        "component_architecture": {
            "components": components,
            "coupling_analysis": None,
            "cohesion_score": None,
        },
        "business_domain": {
            "domains": domains,
            "business_rules": [],
            "domain_boundaries": [],
        },
        "application_mindmap": {
            "mindmap": None,
            "structure": {"major_components": major_components},
        },
        "business_use_cases": [],
        "flow_diagrams": {
            "system_architecture": None,
            "data_flow": None,
            "component_dependencies": None,
            "business_process": None,
            "integration_flow": None,
        },
        "_baseline_stats": {
            "part_count": len(parts),
            "unique_source_files": len(unique_files),
            "relationship_call_sites": rel_count,
            "domain_count": len(domain_parts),
            "api_contract_count": len(api_contracts),
        },
    }
