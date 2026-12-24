"""Neo4j backend for feature_facts — fetches MCM data from a running Neo4j instance
and returns a fully-initialised MCM object via MCM.from_dict().

Called by __main__.load() when NEO4J_PROJECT_ID is set in the environment.
Raises Neo4jMCMError on any failure so the caller can fall back to JSON gracefully.

Property mapping mirrors leap-core's Neo4jGraphRepositoryMcmRead._layers_from_flat_props()
so the normalised dicts are byte-identical in shape to meta_cognitive_model.json parts.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


class Neo4jMCMError(Exception):
    """Raised when Neo4j data cannot be loaded; triggers JSON fallback in __main__."""


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def load(
    project_id: str,
    uri: str = "bolt://localhost:7687",
    auth: tuple = ("neo4j", ""),
    database: str = "neo4j",
    profile: str = "auto",
):
    """Fetch the MCM for *project_id* from Neo4j and return an MCM instance.

    Raises ``Neo4jMCMError`` on connection failure, missing project, or MCM
    validation errors so ``__main__.load()`` can transparently fall back to JSON.
    """
    try:
        from neo4j import GraphDatabase  # type: ignore[import]
    except ImportError:
        raise Neo4jMCMError(
            "neo4j Python driver not installed — run: pip install neo4j\n"
            "Falling back to JSON backend."
        )

    from mcm import MCM, MCMError, _part_sort_key  # noqa: PLC0415 (local import — keeps neo4j optional)

    driver = GraphDatabase.driver(uri, auth=auth)
    try:
        with driver.session(database=database) as session:
            part_rows = list(session.run(
                "MATCH (n:Part {projectId: $pid}) RETURN n",
                pid=project_id,
            ))
            rel_rows = list(session.run(
                "MATCH (a:Part {projectId: $pid})-[r:CALLS]->(b:Part {projectId: $pid})"
                " RETURN a.id AS a, b.id AS b",
                pid=project_id,
            ))
    except Exception as exc:
        raise Neo4jMCMError(_query_error_message(exc, auth, uri, database)) from exc
    finally:
        driver.close()

    if not part_rows:
        raise Neo4jMCMError(
            f"No Part nodes found for projectId={project_id!r} in Neo4j database "
            f"{database!r} at {uri}.\n"
            "Discover available projectIds with:\n"
            "  MATCH (p:Part) RETURN DISTINCT p.projectId, count(p) ORDER BY count(p) DESC"
        )

    # Sort in Python with the same keys the JSON path uses (mcm._part_sort_key, and the
    # CALLS order in MCM._setup). Cypher ORDER BY cannot do this: it ignores the
    # source_location fallback that _part_sort_key uses for file_path, and string/int
    # collation differs. Sorting here also keeps the fingerprint independent of row order.
    parts = sorted((_normalize(dict(r["n"])) for r in part_rows), key=_part_sort_key)
    rels = sorted(
        ({"type": "CALLS", "from": r["a"], "to": r["b"]} for r in rel_rows),
        key=lambda r: (str(r["from"]), str(r["to"])),
    )

    # Fingerprint covers content, not just ids, so re-enrichment marks specs stale.
    sha = hashlib.sha256(json.dumps(
        {"parts": parts, "relationships": rels},
        sort_keys=True, ensure_ascii=False, default=str,
    ).encode()).hexdigest()

    raw = {
        "nodes": {"parts": parts},
        "relationships": rels,
        "_sha256": sha,
        "_source": f"neo4j://{uri}/{database}?project={project_id}",
    }

    try:
        return MCM.from_dict(raw, profile)
    except MCMError as exc:
        raise Neo4jMCMError(str(exc)) from exc


def _query_error_message(exc: Exception, auth: tuple, uri: str, database: str) -> str:
    """Explain a failed query; an empty password is the usual cause of an auth rejection."""
    password = auth[1] if auth and len(auth) > 1 else ""
    if "auth" in type(exc).__name__.lower() and not password:
        user = auth[0] if auth else "neo4j"
        return (
            f"Neo4j rejected the login for user {user!r} at {uri} because no password was given. "
            "Set NEO4J_PASSWORD (preferred) or pass --neo4j-password. "
            "Servers started with auth disabled accept an empty password, so check that too."
        )
    return f"Neo4j query failed: {exc}"


# ---------------------------------------------------------------------------
# Normalisation helpers — mirrors _mcm_read.py from leap-core
# ---------------------------------------------------------------------------

def _normalize(props: dict) -> dict:
    """Convert a flat Neo4j Part node property dict to the nested MCM v1.0 shape.

    Two paths (matching leap-core's _part_node_to_mcm_dict):
      A) Nodes that carry ``identity_layer`` JSON blob (older-format nodes)
         → decoded and remapped via _from_blobs().
      B) Standard flat-property nodes → _from_flat().
    """
    if props.get("identity_layer"):
        return _from_blobs(props)
    return _from_flat(props)


def _endpoint_flag(props: dict) -> dict:
    """``{"is_endpoint": bool}`` from the node's ``is_endpoint`` property, or ``{}`` when it has none.

    The parser sets this flag (leap-core writes the same nodes to ``endpoints_qualified_names.json``);
    ``roadmap.mcm_endpoint_qns`` reads it when that file is absent. Neo4j stores a boolean; the strings
    "true"/"false" are accepted too. Anything else is dropped, so a part never gets a guessed flag. The key
    is omitted when the property is missing, so parts without it keep the same shape and snapshot hash.
    """
    value = props.get("is_endpoint")
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        value = value.strip().lower() == "true"
    return {"is_endpoint": value} if isinstance(value, bool) else {}


def _from_flat(props: dict) -> dict:
    """Rebuild nested MCM layer dicts from flat Neo4j properties.

    Mirrors leap-core Neo4jGraphRepositoryMcmRead._layers_from_flat_props(), and also carries the parser's
    ``is_endpoint`` flag (see ``_endpoint_flag``), which leap-core's JSON read-back currently drops.
    """
    sp = _parse_json(props.get("semantic_profile"))  # JSON string → dict or None
    fp = (
        props.get("file_path")
        or props.get("filepath")
        or _source_loc_path(props.get("source_location"))
    )
    metrics: dict[str, Any] = {}
    for key in ("loc", "cyclomatic_complexity", "method_count"):
        if props.get(key) is not None:
            metrics[key] = props[key]

    return {
        "id": props.get("id"),
        "kind": props.get("kind"),
        "parent_id": props.get("parent_id"),
        "identity": {
            "name": props.get("name"),
            "qualified_name": props.get("qualified_name") or props.get("name"),
            "language": props.get("language"),
            "file_path": fp,
            "repository": props.get("repository"),
            "line_start": props.get("line_start"),
            "line_end": props.get("line_end"),
        },
        "structural": {
            "ast_type": props.get("ast_type"),
            "metrics": metrics or None,
        },
        "cognitive": {
            "intent": props.get("intent"),
            "behavior": props.get("behavior"),
            "external_dependencies": props.get("external_dependencies"),
            "semantic_profile": sp if sp else None,
            "functional_context": props.get("functional_context"),
            "technical_context": props.get("technical_context"),
        },
        "boundary": {
            "security_zone": props.get("security_zone"),
            "architecture_layer": props.get("architecture_layer"),
            "domain": props.get("domain"),
            "deployment_unit": props.get("deployment_unit"),
        },
        **_endpoint_flag(props),
    }


def _from_blobs(props: dict) -> dict:
    """Decode MCM layer JSON blobs for older-format nodes.

    Mirrors leap-core's _part_node_to_mcm_dict() blob-decode path.
    Falls back to flat-property normalisation for any missing layer.
    """
    flat = _from_flat(props)  # compute flat as baseline

    identity = _decode_blob(props.get("identity_layer"))
    structural = _decode_blob(props.get("structural_layer"))
    cognitive = _decode_blob(props.get("cognitive_layer"))
    boundary = _decode_blob(props.get("boundary_layer"))

    # Decode semantic_profile inside the cognitive blob if present
    if isinstance(cognitive.get("semantic_profile"), str):
        cognitive["semantic_profile"] = _parse_json(cognitive["semantic_profile"])

    return {
        "id": props.get("id"),
        "kind": props.get("kind"),
        "parent_id": props.get("parent_id"),
        "identity": identity or flat["identity"],
        "structural": structural or flat["structural"],
        "cognitive": cognitive or flat["cognitive"],
        "boundary": boundary or flat["boundary"],
        **_endpoint_flag(props),
    }


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------

def _decode_blob(value: Any) -> dict:
    """Decode a Neo4j property that may be a JSON string or already a dict."""
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            return decoded if isinstance(decoded, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def _parse_json(value: Any):
    """Parse a JSON string to a Python object; return None on failure."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None
    return None


def _source_loc_path(source_location: Any) -> str | None:
    """Extract file_path from the source_location JSON string (some nodes carry the path only here)."""
    if not source_location:
        return None
    parsed = _parse_json(source_location)
    if isinstance(parsed, dict):
        return parsed.get("file_path") or parsed.get("filepath")
    return None
