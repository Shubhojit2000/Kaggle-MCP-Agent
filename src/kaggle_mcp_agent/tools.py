"""Thin per-tool wrappers over the local stdio `kaggle-mcp-server`.

These are the wrappers that actually work in v0.1 - they use `local_mcp.LocalMCP`
to talk to the community `kaggle-mcp-server` package over stdio with a static
`KGAT_...` token. No OAuth required.

Tool name mapping (local server tool -> v0.1 workflow step):
    kernel_pull                -> step 1: read notebook source
    kernel_push               -> step 2: save notebook (triggers a run)
    kernel_session_status      -> step 3: monitor execution
    kernel_session_output      -> step 4: fetch logs + output files
    kernel_session_cancel      -> admin: cancel a run
    kernel_session_create      -> admin: start an interactive session
    kernels_list               -> search notebooks

Note: `kernel_push` from the community MCP server does NOT send the `slug`
field, so calling it to UPDATE an existing notebook returns `409 Conflict`.
To update an existing notebook, use `kaggle_mcp_agent.push.save_notebook_v2`
(kagglesdk-direct), which sets `req.slug`. See `push.py`.
"""
from __future__ import annotations

import json
import os
from typing import Any

from .local_mcp import LocalMCP


def _client() -> LocalMCP:
    token = (
        os.getenv("KAGGLE_API_TOKEN")
        or os.getenv("KAGGLE_MCP_TOKEN")
        or ""
    )
    if not token:
        raise RuntimeError(
            "KAGGLE_API_TOKEN (or KAGGLE_MCP_TOKEN) must be set for the local "
            "kaggle-mcp-server. Put it in your .env or export it."
        )
    return LocalMCP(env={"KAGGLE_API_TOKEN": token})


def _maybe_json(text: str) -> Any:
    """The local server returns text content blocks; some are JSON, some are
    pre-formatted strings. Try JSON first, fall back to raw text."""
    if not text:
        return None
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return text


def kernel_pull(user_name: str, kernel_slug: str) -> Any:
    """Read a notebook's source. Returns parsed JSON if the content is JSON,
    otherwise the raw text. Read-only - does NOT modify or run the notebook."""
    return _maybe_json(_client().call_tool("kernel_pull", {
        "user_name": user_name,
        "kernel_slug": kernel_slug,
    }))


def kernel_push(*, title: str, text: str, language: str = "python",
                kernel_type: str = "notebook", is_private: bool = True) -> Any:
    """Push/save a notebook to Kaggle. Saving triggers a top-to-bottom run.

    WARNING: this wrapper creates a NEW notebook (Kaggle's SaveKernel treats
    a request without `slug` as a create). If a notebook with the same title
    already exists in your account you will get `409 Conflict`. To UPDATE an
    existing notebook, use `kaggle_mcp_agent.push.save_notebook_v2` instead.
    """
    return _maybe_json(_client().call_tool("kernel_push", {
        "title": title,
        "text": text,
        "language": language,
        "kernel_type": kernel_type,
        "is_private": is_private,
    }))


def kernel_session_status(user_name: str, kernel_slug: str) -> Any:
    """Get the status of the latest kernel run session."""
    return _maybe_json(_client().call_tool("kernel_session_status", {
        "user_name": user_name,
        "kernel_slug": kernel_slug,
    }))


def kernel_session_output(user_name: str, kernel_slug: str) -> Any:
    """List output files and logs from a kernel session."""
    return _maybe_json(_client().call_tool("kernel_session_output", {
        "user_name": user_name,
        "kernel_slug": kernel_slug,
    }))


def kernel_session_cancel(user_name: str, kernel_slug: str) -> Any:
    """Cancel a running kernel session."""
    return _maybe_json(_client().call_tool("kernel_session_cancel", {
        "user_name": user_name,
        "kernel_slug": kernel_slug,
    }))


def kernel_session_create(user_name: str, kernel_slug: str) -> Any:
    """Create an interactive kernel session (long-running op)."""
    return _maybe_json(_client().call_tool("kernel_session_create", {
        "user_name": user_name,
        "kernel_slug": kernel_slug,
    }))


def kernels_list(*, search: str = "", sort_by: str = "", page: int = 1) -> Any:
    """Search and list Kaggle notebooks."""
    return _maybe_json(_client().call_tool("kernels_list", {
        "search": search, "sort_by": sort_by, "page": page,
    }))
