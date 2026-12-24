#!/usr/bin/env python3
"""
Ingest local application-domain items.json into Neo4j Domain* nodes and
Qdrant collection `{project_id}__domain_records`.

Pass project_id and domain (one domain_key, or "all"). Reads items.json written
by scan_consolidate (and consolidates first if only batches exist), then calls
source-code-fabric `mcm_extend_application_domains` itself, once per domain.
Graph ingest is required; domain vectors are best-effort. Prints ingest stats
only. Do not pass dataset JSON and do not call the fabric extend tool directly.

This replaces the LegacyLeap fsd-plugin tool, which made the same call through
the TUI's MCP connection. Outside that host the script connects on its own, over
MCP Streamable HTTP, to the server that exposes the tool:

1. --mcp-url (with optional repeatable --mcp-header "Name: value"), else
2. the HTTP servers in <workdir>/.mcp.json (Claude Code) and
   <workdir>/legacyleap.json (LegacyLeap/opencode), with ${VAR}, ${VAR:-default}
   and {env:VAR} references expanded from the environment.

Like the plugin, it fails with "mcm_extend_application_domains is not connected"
when no server exposes the tool, and refuses to guess when several do. The ingest
call has a 15-minute timeout.

Usage:
    python3 scan_extend.py --project-id <id> [--domain <key|all>] [--workdir <path>]
    python3 scan_extend.py ... --payloads-only   # print the payloads, call nothing
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from scan_consolidate import (  # noqa: E402
    _as_string_array,
    consolidate,
    decode_json,
    default_output_root,
    is_file,
    load_registry,
    read_file_safe,
)

EXTEND_TOOL = "mcm_extend_application_domains"
EXTEND_TIMEOUT_SECONDS = 15 * 60
LIST_TIMEOUT_SECONDS = 30
PROTOCOL_VERSION = "2025-06-18"
CLIENT_INFO = {"name": "leap-os-scan-extend", "version": "1.0"}

ExtendCall = Callable[[Dict[str, str]], str]


# ---------------------------------------------------------------------------
# Domain discovery (same rules as the fsd-plugin)
# ---------------------------------------------------------------------------

def needs_consolidation(output_root: str, domain_keys: List[str]) -> bool:
    """Check if any domain still has unmerged batch files."""
    for domain_key in domain_keys:
        if is_file(os.path.join(output_root, domain_key, "items.json")):
            continue
        batches_dir = os.path.join(output_root, domain_key, "batches")
        if not os.path.isdir(batches_dir):
            continue
        for name in os.listdir(batches_dir):
            if name.endswith(".json") and os.path.isfile(os.path.join(batches_dir, name)):
                return True
    return False


def discover_domain_files(output_root: str, domain: str, run_order: List[str]) -> List[dict]:
    """Find items.json files for the requested domain(s)."""
    keys = run_order if domain == "all" else [domain]
    found: List[dict] = []
    for domain_key in keys:
        filepath = os.path.join(output_root, domain_key, "items.json")
        if is_file(filepath):
            found.append({"domain_key": domain_key, "path": filepath})
    return found


def _stringify(value: Any) -> str:
    """JSON.stringify: compact, non-ASCII kept as is."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _failure(project_id: str, error: str, domains: Optional[list] = None) -> dict:
    return {"project_id": project_id, "success": False, "domains": domains or [], "error": error}


def prepare(workdir: str, project_id: str, domain: str = "all", output_dir: Optional[str] = None):
    """Return (payloads, None) or (None, failure result). Consolidates when only batches exist."""
    project_id = project_id.strip()
    domain = (domain or "all").strip().lower()
    loaded = load_registry(workdir)
    if not loaded["ok"]:
        return None, _failure(project_id, loaded["error"])

    registry = loaded["registry"]
    run_order = _as_string_array(registry.get("run_order"))
    domains_cfg = registry.get("domains") if isinstance(registry.get("domains"), dict) else {}
    gates = registry.get("gates") if isinstance(registry.get("gates"), dict) else {}
    extractor_version = str(registry.get("extractor_version") or "extract-application-domain-1.0")
    if output_dir:
        output_root = output_dir if os.path.isabs(output_dir) else os.path.join(workdir, output_dir)
    else:
        output_root = default_output_root(workdir, project_id)

    if domain != "all" and domain not in domains_cfg and domain not in run_order:
        return None, _failure(project_id, f"Unknown domain_key: {domain}")

    domain_keys = run_order if domain == "all" else [domain]
    if needs_consolidation(output_root, domain_keys):
        consolidated = consolidate(workdir, project_id, domain, output_dir)
        if not consolidated["success"]:
            return None, _failure(project_id, f"consolidation failed: {consolidated.get('error')}")

    files = discover_domain_files(output_root, domain, run_order)
    if not files:
        return None, _failure(
            project_id, "No items.json datasets found. Write batch files under batches/, then retry."
        )

    payloads = []
    for file_info in files:
        source = read_file_safe(file_info["path"])
        if source is None:
            return None, _failure(project_id, f"Missing dataset: {file_info['path']}")
        payloads.append({
            "domain_key": file_info["domain_key"],
            "arguments": {
                "project_id": project_id,
                "dataset_json": _stringify(decode_json(source)),
                "gates_json": _stringify(gates),
                "extractor_version": extractor_version,
            },
        })
    return payloads, None


def extend(
    workdir: str,
    project_id: str,
    domain: str = "all",
    output_dir: Optional[str] = None,
    call_extend: Optional[ExtendCall] = None,
    mcp_url: Optional[str] = None,
    mcp_headers: Optional[Dict[str, str]] = None,
) -> dict:
    """Consolidate if needed, then ingest every requested domain through call_extend.

    Without call_extend it connects to the MCP server exposing the extend tool.
    """
    try:
        payloads, failure = prepare(workdir, project_id, domain, output_dir)
        if failure:
            return failure
        project_id = project_id.strip()
        if call_extend is None:
            call_extend = connect(workdir, mcp_url, mcp_headers)
        domains: list = []
        for payload in payloads:
            text = call_extend(payload["arguments"])
            parsed = decode_json(text)
            if not isinstance(parsed, dict) or parsed.get("success") is False:
                error = str(parsed.get("error") or text) if isinstance(parsed, dict) else text
                return _failure(project_id, error, domains)
            if isinstance(parsed.get("domains"), list):
                domains.extend(parsed["domains"])
        return {"project_id": project_id, "success": True, "domains": domains}
    except Exception as error:  # noqa: BLE001 - report every failure as a result, like the plugin
        return _failure(project_id, f"Error: {error}")


# ---------------------------------------------------------------------------
# MCP Streamable HTTP client
# ---------------------------------------------------------------------------

class McpError(Exception):
    """The MCP server could not be reached or answered with an error."""


_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}|\{env:([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand_env(value: Any) -> Any:
    if isinstance(value, str):
        def substitute(match: "re.Match[str]") -> str:
            name = match.group(1) or match.group(3)
            default = match.group(2) if match.group(1) else match.group(4)
            return os.environ.get(name) or (default if default is not None else "")
        return _ENV_REF.sub(substitute, value)
    if isinstance(value, dict):
        return {key: expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expand_env(item) for item in value]
    return value


class McpHttpClient:
    """Minimal MCP client for the Streamable HTTP transport (JSON or SSE responses)."""

    def __init__(self, name: str, url: str, headers: Optional[Dict[str, str]] = None) -> None:
        self.name = name
        self.url = url
        self.headers = dict(headers or {})
        self.session_id: Optional[str] = None
        self._next_id = 0
        self._initialized = False

    def _post(self, message: dict, timeout: float) -> Optional[dict]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **self.headers,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self._initialized:
            headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
        request = urllib.request.Request(
            self.url, data=json.dumps(message).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    self.session_id = session
                if "id" not in message or response.status == 202:
                    return None
                body = response.read().decode("utf-8")
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise McpError(f"{self.name}: HTTP {error.code} {detail}".strip()) from error
        except (urllib.error.URLError, OSError) as error:
            raise McpError(f"{self.name}: cannot reach {self.url}: {error}") from error
        return self._response(body, content_type, message["id"])

    def _response(self, body: str, content_type: str, request_id: int) -> dict:
        messages: List[Any] = []
        if "text/event-stream" in content_type:
            data: List[str] = []
            for line in body.splitlines() + [""]:
                if line.startswith("data:"):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    messages.append(json.loads("\n".join(data)))
                    data = []
        else:
            parsed = json.loads(body) if body.strip() else None
            messages = parsed if isinstance(parsed, list) else [parsed]
        for message in messages:
            if isinstance(message, dict) and message.get("id") == request_id:
                if "error" in message:
                    raise McpError(f"{self.name}: {message['error'].get('message', message['error'])}")
                return message.get("result") or {}
        raise McpError(f"{self.name}: no response to request {request_id}")

    def request(self, method: str, params: dict, timeout: float = LIST_TIMEOUT_SECONDS) -> dict:
        if not self._initialized and method != "initialize":
            self.initialize()
        self._next_id += 1
        return self._post({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}, timeout)

    def initialize(self) -> None:
        self.request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        })
        self._initialized = True
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, LIST_TIMEOUT_SECONDS)

    def tool_names(self) -> List[str]:
        names: List[str] = []
        cursor: Optional[str] = None
        while True:
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            names += [tool.get("name") for tool in result.get("tools", []) if isinstance(tool, dict)]
            cursor = result.get("nextCursor")
            if not cursor:
                return names

    def call_tool(self, name: str, arguments: dict, timeout: float) -> str:
        """Call a tool and return its text content, as the fsd-plugin did."""
        result = self.request("tools/call", {"name": name, "arguments": arguments}, timeout)
        content = result.get("content") if isinstance(result, dict) else None
        texts = [
            str(item["text"])
            for item in (content if isinstance(content, list) else [])
            if isinstance(item, dict) and item.get("type") == "text" and "text" in item
        ]
        text = "\n".join(texts) or json.dumps(result)
        if isinstance(result, dict) and result.get("isError"):
            return json.dumps({"success": False, "error": text})
        return text


def configured_servers(workdir: str) -> List[Tuple[str, str, Dict[str, str]]]:
    """(name, url, headers) for every HTTP MCP server configured for this project."""
    servers: List[Tuple[str, str, Dict[str, str]]] = []
    seen = set()
    sources = [
        (os.path.join(workdir, ".mcp.json"), "mcpServers", {"http", "streamable-http"}),
        (os.path.join(workdir, "legacyleap.json"), "mcp", {"remote"}),
    ]
    for path, key, kinds in sources:
        config = decode_json(read_file_safe(path) or "")
        entries = config.get(key) if isinstance(config, dict) else None
        if not isinstance(entries, dict):
            continue
        for name, spec in entries.items():
            if not isinstance(spec, dict) or spec.get("enabled") is False or name in seen:
                continue
            kind = spec.get("type") or ("http" if spec.get("url") else "stdio")
            if kind not in kinds or not spec.get("url"):
                continue
            url = expand_env(spec["url"])
            headers = {k: v for k, v in expand_env(spec.get("headers") or {}).items() if v}
            if not re.match(r"^https?://[^/]", url):
                continue  # e.g. ${AI_GATEWAY_URL}/mcp with the variable unset
            seen.add(name)
            servers.append((name, url, headers))
    return servers


def exposed_name(tool_names: Iterable[str], wanted: str) -> Optional[str]:
    """The server's name for a tool: exactly `wanted`, or `wanted` behind a server prefix.

    MCP gateways namespace the tools they relay, so the LegacyLeap gateway publishes
    mcm_extend_application_domains as llpmcp-mcm_extend_application_domains.
    """
    names = list(tool_names)
    if wanted in names:
        return wanted
    prefixed = [name for name in names if re.fullmatch(rf".+[-_./]{re.escape(wanted)}", name)]
    return prefixed[0] if len(prefixed) == 1 else None


def connect(
    workdir: str,
    url: Optional[str] = None,
    headers: Optional[Dict[str, str]] = None,
) -> ExtendCall:
    """Return a function that calls mcm_extend_application_domains on the one server exposing it."""
    if url:
        candidates = [McpHttpClient("--mcp-url", url, headers)]
    else:
        candidates = [McpHttpClient(name, u, h) for name, u, h in configured_servers(workdir)]
    exposing: List[Tuple[McpHttpClient, str]] = []
    problems: List[str] = []
    for client in candidates:
        try:
            name = exposed_name(client.tool_names(), EXTEND_TOOL)
        except McpError as error:
            problems.append(str(error))
            continue
        if name:
            exposing.append((client, name))
    if not exposing:
        detail = f" ({'; '.join(problems)})" if problems else ""
        raise McpError(f"{EXTEND_TOOL} is not connected{detail}")
    if len(exposing) > 1:
        names = ", ".join(client.name for client, _ in exposing)
        raise McpError(f"{EXTEND_TOOL} is exposed by several MCP servers ({names}); pass --mcp-url")
    client, tool = exposing[0]
    return lambda arguments: client.call_tool(tool, arguments, EXTEND_TIMEOUT_SECONDS)


def _header(value: str) -> Tuple[str, str]:
    name, sep, content = value.partition(":")
    if not sep or not name.strip():
        raise argparse.ArgumentTypeError(f"expected 'Name: value', got {value!r}")
    return name.strip(), content.strip()


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=f"Ingest application-domain items.json through {EXTEND_TOOL}."
    )
    parser.add_argument("--project-id", required=True, help="Neo4j / extraction project id")
    parser.add_argument("--domain", default="all", help="Extraction domain key, or 'all' for registry run_order")
    parser.add_argument("--output-dir", help="Override output root (default: .legacyleap/extraction/output/<project_id>)")
    parser.add_argument("--workdir", default=".", help="Project root (default: current directory)")
    parser.add_argument("--mcp-url", help="MCP endpoint to use instead of the project's MCP configuration")
    parser.add_argument("--mcp-header", action="append", type=_header, default=[], metavar="'NAME: VALUE'",
                        help="Header for --mcp-url (repeatable), e.g. 'Authorization: Bearer ...'")
    parser.add_argument("--payloads-only", action="store_true",
                        help="Print the payloads that would be sent and call nothing (debugging)")
    args = parser.parse_args(list(argv) if argv is not None else None)

    workdir = os.path.abspath(args.workdir)
    if args.payloads_only:
        payloads, failure = prepare(workdir, args.project_id, args.domain, args.output_dir)
        print(json.dumps(failure or payloads, indent=2, ensure_ascii=False))
        return 1 if failure else 0

    result = extend(workdir, args.project_id, args.domain, args.output_dir,
                    mcp_url=args.mcp_url, mcp_headers=dict(args.mcp_header))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
