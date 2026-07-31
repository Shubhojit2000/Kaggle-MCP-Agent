"""Tests for LocalMCP.call_tool MCP-application-error handling.

The local stdio server signals tool-level failures by returning a normal
JSON-RPC `result` envelope with `result.isError: true` and the human-readable
error in `content[].text`. `LocalMCP.call_tool` MUST raise on this.

These tests run offline by faking the stdio server's stdout (no real
kaggle-mcp-server process is spawned).
"""
from __future__ import annotations

import io
import json
from typing import Iterable

import pytest

from kaggle_mcp_agent.local_mcp import LocalMCP


class _FakeProc:
    def __init__(self, stdout_lines: list[str], stderr_text: str = "") -> None:
        self.stdout = io.StringIO("\n".join(stdout_lines) + "\n")
        self.stderr = io.StringIO(stderr_text)
        self._stdin = io.StringIO()

    @property
    def stdin(self):  # type: ignore[no-untyped-def]
        return self._stdin

    @stdin.setter
    def stdin(self, value):  # type: ignore[no-untyped-def]
        # Allow the client to close it without error.
        pass

    def wait(self, timeout=None):  # type: ignore[no-untyped-def]
        return 0

    def kill(self) -> None:
        pass


def _make_client(stdout_lines: list[str]) -> LocalMCP:
    """Build a LocalMCP whose subprocess.Popen returns a _FakeProc emitting
    the given stdout lines."""
    c = LocalMCP(exe="fake.exe", env={})

    def fake_popen(cmd, **kwargs):  # type: ignore[no-untyped-def]
        return _FakeProc(stdout_lines)
    # Patch at the module's subprocess binding.
    import kaggle_mcp_agent.local_mcp as lm
    lm.subprocess.Popen = fake_popen  # type: ignore[attr-defined]
    return c


def _envelopes(toolid: int, result: dict) -> list[str]:
    """Build the three JSON-RPC lines for initialize + notify + tools/call."""
    return [
        json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "serverInfo": {"name": "kaggle", "version": "test"}}}),
        json.dumps({"jsonrpc": "2.0", "id": toolid, "result": result}),
    ]


def test_call_tool_raises_on_is_error_true():
    """LocalMCP.call_tool MUST raise when result.isError == true (MCP-spec)."""
    bad_result = {"content": [{"type": "text",
                                "text": "Error executing tool kernel_pull: 404"}],
                  "isError": True}
    client = _make_client(_envelopes(2, bad_result))

    with pytest.raises(RuntimeError) as exc_info:
        client.call_tool("kernel_pull", {"user_name": "x", "kernel_slug": "y"})
    assert "kernel_pull" in str(exc_info.value)
    assert "404" in str(exc_info.value)


def test_call_tool_returns_text_on_normal_result():
    """A normal (no isError) result returns the text content joined."""
    good_result = {"content": [{"type": "text", "text": "**Status**: COMPLETE"}]}
    client = _make_client(_envelopes(2, good_result))
    text = client.call_tool("kernel_session_status", {"user_name": "x", "kernel_slug": "y"})
    assert text == "**Status**: COMPLETE"


def test_call_tool_raises_on_jsonrpc_error_level():
    """A protocol-level JSON-RPC error (not tool-level) MUST raise too."""
    err_envelope = {"jsonrpc": "2.0", "id": 2,
                    "error": {"code": -32601, "message": "Method not found"}}
    client = _make_client([
        json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "serverInfo": {"name": "kaggle", "version": "test"}}}),
        json.dumps(err_envelope),
    ])
    with pytest.raises(RuntimeError) as exc_info:
        client.call_tool("kernel_pull", {})
    assert "Method not found" in str(exc_info.value)


def test_call_tool_raises_when_no_id2_response():
    """If the server gives no response matching our tools/call id, raise."""
    client = _make_client([
        json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "serverInfo": {"name": "kaggle", "version": "test"}}}),
        # No id=2 line at all.
    ])
    with pytest.raises(RuntimeError) as exc_info:
        client.call_tool("kernel_pull", {})
    assert "No JSON-RPC response for tools/call" in str(exc_info.value)
