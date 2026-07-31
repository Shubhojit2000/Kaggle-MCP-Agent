r"""Minimal local stdio MCP client for the `kaggle-mcp-server`.

Talks to the community `kaggle-mcp-server` package over the process's stdin /
stdout (JSON-RPC 2.0). Each `call_tool` spawns the server, handshakes, calls
one tool, closes stdin, and reads all output. This avoids needing OAuth
against the remote https://www.kaggle.com/mcp endpoint - the same static
`KGAT_...` token that Kaggle's own API client uses works here because the
server talks to Kaggle's private REST API on your behalf.

The path to the `kaggle-mcp-server` executable is resolved in this order:

  1. `KAGGLE_MCP_SERVER_EXE` env var (full path to the .exe / binary)
  2. `kaggle-mcp-server` found on PATH (cross-platform)
  3. Common install locations:
       - Windows: %APPDATA%\Python\Python{ver}\Scripts\kaggle-mcp-server.exe
       - POSIX:   ~/.local/bin/kaggle-mcp-server

This file is intentionally small - no persistent session, no streaming.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any

PROTOCOL_VERSION = "2025-06-18"


def _candidate_paths() -> list[str]:
    """Build a list of candidate executable paths to probe (in order)."""
    paths: list[str] = []

    env_path = os.environ.get("KAGGLE_MCP_SERVER_EXE")
    if env_path:
        paths.append(env_path)

    on_path = shutil.which("kaggle-mcp-server")
    if on_path:
        paths.append(on_path)

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        for ver in ("Python312", "Python311", "Python310", "Python313"):
            candidate = os.path.join(
                appdata, "Python", ver, "Scripts", "kaggle-mcp-server.exe"
            )
            if candidate not in paths:
                paths.append(candidate)
    else:
        home = os.path.expanduser("~")
        for candidate in (
            os.path.join(home, ".local", "bin", "kaggle-mcp-server"),
            "/usr/local/bin/kaggle-mcp-server",
            "/usr/bin/kaggle-mcp-server",
        ):
            if candidate not in paths:
                paths.append(candidate)

    return paths


def _resolve_exe() -> str:
    """Return the first existing candidate path, or raise."""
    for p in _candidate_paths():
        if os.path.isfile(p) or shutil.which(p):
            return p
    raise FileNotFoundError(
        "kaggle-mcp-server executable not found. Either:\n"
        "  1. pip install --user kaggle-mcp-server, and ensure its Scripts/bin "
        "dir is on your PATH, OR\n"
        "  2. set KAGGLE_MCP_SERVER_EXE to the full path of the executable."
    )


class LocalMCP:
    """One-shot-per-call stdio MCP client.

    Each call_tool() spawns the server, handshakes, calls one tool, closes
    stdin, and reads all output. Costs ~1s of process startup per call,
    which is fine for small workflows.
    """

    def __init__(self, exe: str | None = None, env: dict | None = None) -> None:
        self.exe = exe or _resolve_exe()
        self.env = {**os.environ, **(env or {})}

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        proc = subprocess.Popen(
            [self.exe],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=self.env,
        )
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                        "clientInfo": {"name": "kaggle-mcp-agent-local", "version": "0.1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": name, "arguments": arguments or {}}},
        ]
        try:
            for req in requests:
                proc.stdin.write(json.dumps(req) + "\n")
                proc.stdin.flush()
            proc.stdin.close()
            out_text = proc.stdout.read()
            err_text = proc.stderr.read()
        finally:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

        result_obj = None
        for line in out_text.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and msg.get("id") == 2:
                result_obj = msg
                break

        if result_obj is None:
            raise RuntimeError(
                f"No JSON-RPC response for tools/call(id=2). stderr tail:\n"
                f"{err_text[-2000:]}"
            )

        if "error" in result_obj:
            err = result_obj["error"]
            raise RuntimeError(
                f"JSON-RPC error from {name}: {err.get('message')} "
                f"(code={err.get('code')} data={err.get('data')})"
            )

        result = result_obj.get("result", {})
        if isinstance(result, dict) and result.get("isError") is True:
            text = ""
            for block in result.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "text":
                    text += block.get("text", "")
            raise RuntimeError(f"MCP tool {name!r} failed: {text.strip()}")

        contents = result.get("content") or []
        parts: list[str] = []
        for block in contents:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts)
