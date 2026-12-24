"""Tests for source_code: TUI config endpoint, MCP responses, code attachment."""

import json

import pytest

import source_code
from source_code import (
    SourceCodeError,
    _response_message,
    attach_code,
    clip,
    load_endpoint,
    mcm_code_fetcher,
)


def _citations():
    return {
        "cite-a-0001": {"confidence": 0.9, "sources": [{"id": "p1"}, {"id": "p2"}]},
        "cite-b-0001": {"confidence": 0.5, "sources": [{"id": "p1"}]},
    }


def test_attach_code_sets_code_on_every_source_and_reports_missing():
    asked = []

    def fetch(ids):
        asked.append(list(ids))
        return {"p1": "void a() {}"}

    citations = _citations()
    assert attach_code(citations, fetch) == ["p2"]
    assert asked == [["p1", "p2"]]
    codes = [s["code"] for c in citations.values() for s in c["sources"]]
    assert codes == ["void a() {}", "", "void a() {}"]


def test_attach_code_without_citations_never_fetches():
    attach_code({}, lambda ids: pytest.fail("fetched"))


def test_clip_cuts_long_code_at_a_line_end():
    assert clip("ab\ncd\nef", limit=6) == "ab\ncd"
    assert clip("short", limit=6) == "short"


def test_endpoint_comes_from_the_tui_config_with_env_values(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_URL", "http://mcp:8000")
    monkeypatch.setenv("MCP_API_KEY", "k")
    config = tmp_path / "legacyleap.json"
    config.write_text(json.dumps({"mcp": {
        "off": {"type": "remote", "url": "http://x", "enabled": False},
        "legacyleap": {
            "type": "remote", "url": "{env:MCP_URL}/mcp",
            "headers": {"Authorization": "Bearer {env:MCP_API_KEY}"},
        },
    }}))
    endpoint = load_endpoint(config)
    assert endpoint.url == "http://mcp:8000/mcp/"
    assert endpoint.headers == {"Authorization": "Bearer k"}


def test_missing_mcp_server_is_an_error(tmp_path):
    config = tmp_path / "legacyleap.json"
    config.write_text(json.dumps({"mcp": {}}))
    with pytest.raises(SourceCodeError, match="no enabled remote MCP server"):
        load_endpoint(config)


def test_event_stream_response_is_parsed():
    body = 'event: message\ndata: {"jsonrpc": "2.0", "id": 2, "result": {"ok": true}}\n\n'
    assert _response_message(body, 2) == {"jsonrpc": "2.0", "id": 2, "result": {"ok": True}}


def test_fetcher_queries_part_code_by_id_in_batches(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, endpoint):
            pass

        def call_tool(self, name, arguments):
            calls.append((name, arguments["params"]["ids"]))
            return {"results": [{"id": i, "code": f"code {i}"} for i in arguments["params"]["ids"]]}

    monkeypatch.setattr(source_code, "McpClient", FakeClient)
    monkeypatch.setattr(source_code, "BATCH_SIZE", 2)
    fetch = mcm_code_fetcher(source_code.McpEndpoint(url="http://x/", headers={}))
    assert fetch(["a", "b", "c"]) == {"a": "code a", "b": "code b", "c": "code c"}
    assert calls == [("mcm_run_cypher_query", ["a", "b"]), ("mcm_run_cypher_query", ["c"])]


def _fetch_with(monkeypatch, answer):
    calls = []

    class FakeClient:
        def __init__(self, endpoint):
            pass

        def call_tool(self, name, arguments):
            ids = arguments["params"]["ids"]
            calls.append(ids)
            return {"results": answer(ids)}

    monkeypatch.setattr(source_code, "McpClient", FakeClient)
    return mcm_code_fetcher(source_code.McpEndpoint(url="http://x/", headers={})), calls


def test_truncated_reply_is_retried_in_halves(monkeypatch):
    def answer(ids):
        if len(ids) > 2:
            return [{"id": i} for i in ids]
        return [{"id": i, "code": f"code {i}"} for i in ids]

    fetch, calls = _fetch_with(monkeypatch, answer)
    assert fetch(["a", "b", "c", "d"]) == {i: f"code {i}" for i in "abcd"}
    assert calls == [["a", "b", "c", "d"], ["a", "b"], ["c", "d"]]


def test_null_code_is_a_part_without_code_not_a_truncation(monkeypatch):
    fetch, calls = _fetch_with(
        monkeypatch, lambda ids: [{"id": i, "code": None if i == "b" else "x"} for i in ids],
    )
    assert fetch(["a", "b"]) == {"a": "x"}
    assert calls == [["a", "b"]]


def test_a_single_part_without_its_code_column_fails(monkeypatch):
    fetch, _ = _fetch_with(monkeypatch, lambda ids: [{"id": i} for i in ids])
    with pytest.raises(SourceCodeError, match="without its code column"):
        fetch(["a", "b"])
