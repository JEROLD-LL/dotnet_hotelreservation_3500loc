"""Attach the MCM part code to every citation source.

The code is the part node's own ``code`` attribute, read by part id over the
MCP server the agents use (``mcm_run_cypher_query``); source files are never
read. The server comes from the TUI config, with ``{env:NAME}`` resolved.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

CODE_MAX_CHARS = 8000
BATCH_SIZE = 50
TIMEOUT_SECONDS = 120
CODE_QUERY = "MATCH (p:Part) WHERE p.id IN $ids RETURN p.id AS id, p.code AS code"
ENV_REF_RE = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")
PROTOCOL_VERSION = "2025-03-26"

CodeFetcher = Callable[[Sequence[str]], Dict[str, str]]


class SourceCodeError(RuntimeError):
    """The MCP server could not be reached or answered with an error."""


@dataclass(frozen=True)
class McpEndpoint:
    url: str
    headers: Mapping[str, str]


def _expand(value: str) -> str:
    return ENV_REF_RE.sub(lambda match: os.environ.get(match.group(1), ""), value)


def tui_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "legacyleap" / "legacyleap.json"


def load_endpoint(config_path: Optional[Path] = None) -> McpEndpoint:
    """The first enabled remote MCP server of the TUI config."""
    path = config_path or tui_config_path()
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceCodeError(f"cannot read the TUI config {path}: {exc}") from exc
    for server in (config.get("mcp") or {}).values():
        if server.get("type") == "remote" and server.get("enabled", True):
            url = _expand(str(server["url"])).rstrip("/") + "/"
            headers = {k: _expand(str(v)) for k, v in (server.get("headers") or {}).items()}
            return McpEndpoint(url=url, headers=headers)
    raise SourceCodeError(f"no enabled remote MCP server in {path}")


class McpClient:
    """Minimal streamable-HTTP MCP client: initialize once, then call tools."""

    def __init__(self, endpoint: McpEndpoint) -> None:
        self._endpoint = endpoint
        self._session: Optional[str] = None
        self._next_id = 0

    def _post(self, payload: Mapping[str, Any]) -> tuple:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self._endpoint.headers,
        }
        if self._session:
            headers["mcp-session-id"] = self._session
        request = urllib.request.Request(
            self._endpoint.url, data=json.dumps(payload).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                return response.headers, response.read().decode("utf-8")
        except OSError as exc:
            raise SourceCodeError(f"MCP request to {self._endpoint.url} failed: {exc}") from exc

    def _request(self, method: str, params: Mapping[str, Any]) -> Any:
        self._next_id += 1
        headers, body = self._post(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        )
        session = headers.get("mcp-session-id")
        if session:
            self._session = session
        message = _response_message(body, self._next_id)
        if "error" in message:
            raise SourceCodeError(f"MCP {method} failed: {message['error']}")
        return message.get("result")

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> Any:
        if self._session is None:
            self._request("initialize", {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "fsd-source-code", "version": "1"},
            })
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        result = self._request("tools/call", {"name": name, "arguments": dict(arguments)}) or {}
        text = "".join(
            item.get("text", "") for item in result.get("content", []) if isinstance(item, dict)
        )
        if result.get("isError"):
            raise SourceCodeError(f"MCP tool {name} failed: {text[:500]}")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise SourceCodeError(f"MCP tool {name} returned non-JSON: {text[:200]}") from exc


def _response_message(body: str, request_id: int) -> Dict[str, Any]:
    """The JSON-RPC message for ``request_id`` from a JSON or event-stream body."""
    candidates = [body]
    if "data:" in body:
        candidates = [
            line[len("data:"):].strip() for line in body.splitlines() if line.startswith("data:")
        ]
    for raw in candidates:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and message.get("id") == request_id:
            return message
    raise SourceCodeError(f"no MCP response for request {request_id}: {body[:200]}")


def mcm_code_fetcher(endpoint: Optional[McpEndpoint] = None) -> CodeFetcher:
    """Fetch ``{part id: code}`` in batches; parts without code are left out.

    The TUI config is read on the first fetch, so a document without
    citations never needs an MCP server.
    """

    def fetch(ids: Sequence[str]) -> Dict[str, str]:
        client = McpClient(endpoint or load_endpoint())
        codes: Dict[str, str] = {}
        for start in range(0, len(ids), BATCH_SIZE):
            codes.update(_fetch_batch(client, list(ids[start:start + BATCH_SIZE])))
        return codes

    return fetch


def _fetch_batch(client: McpClient, batch: List[str]) -> Dict[str, str]:
    """Codes of one batch, halving it while the server drops the ``code`` column.

    A large answer comes back with rows that carry only ``id``; that is a
    truncated reply, not parts without code (those return ``code: null``).
    """
    answer = client.call_tool(
        "mcm_run_cypher_query", {"query": CODE_QUERY, "params": {"ids": batch}}
    )
    rows = [row for row in answer.get("results") or [] if isinstance(row, dict)]
    if any("code" not in row for row in rows):
        if len(batch) == 1:
            raise SourceCodeError(f"MCP returned part {batch[0]} without its code column")
        half = len(batch) // 2
        return {**_fetch_batch(client, batch[:half]), **_fetch_batch(client, batch[half:])}
    return {str(row.get("id")): row["code"] for row in rows if isinstance(row.get("code"), str)}


def clip(code: str, limit: int = CODE_MAX_CHARS) -> str:
    """At most ``limit`` characters, cut at a line end."""
    if len(code) <= limit:
        return code
    head = code[:limit]
    cut = head.rfind("\n")
    return head[:cut] if cut > 0 else head


def attach_code(citations: Mapping[str, Any], fetch: CodeFetcher) -> List[str]:
    """Set ``code`` on every source; return the part ids that had no code."""
    sources = [s for c in citations.values() for s in c["sources"]]
    ids = sorted({s["id"] for s in sources})
    codes = fetch(ids) if ids else {}
    for source in sources:
        source["code"] = clip(codes.get(source["id"], ""))
    return [part_id for part_id in ids if part_id not in codes]
