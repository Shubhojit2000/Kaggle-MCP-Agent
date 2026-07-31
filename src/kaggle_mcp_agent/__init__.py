"""Kaggle MCP Agent - drive Kaggle notebooks end-to-end via a local stdio MCP server.

Workflow: open -> edit -> save -> run -> monitor -> fetch logs -> summarise.

Primary auth path: community `kaggle-mcp-server` (stdio) + a static `KGAT_...`
Kaggle API token. No OAuth required.

Submodules:
    tools        - per-tool wrappers over the local stdio MCP server
                   (kernel_pull, kernel_session_status, kernel_session_output, ...)
    push         - kagglesdk-direct save_notebook_version() that sets `slug`,
                   working around the MCP `kernel_push` 409 Conflict bug
    local_mcp    - the underlying minimal stdio MCP JSON-RPC client
    notebook_utils - parse / edit / re-serialise .ipynb and script sources
"""
from __future__ import annotations

__version__ = "0.1.0"

from . import notebook_utils, tools, push  # noqa: F401

__all__ = [
    "tools",
    "push",
    "notebook_utils",
    "__version__",
]
