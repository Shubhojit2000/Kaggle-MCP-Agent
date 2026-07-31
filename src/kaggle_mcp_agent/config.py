"""Configuration for the Kaggle MCP Agent.

All settings can be overridden via environment variables or a `.env` file.

Token resolution order (for the local stdio `kaggle-mcp-server`):
    1. KAGGLE_API_TOKEN   (primary; matches Kaggle's own setup instructions)
    2. KAGGLE_MCP_TOKEN   (alias)
    3. ~/.kaggle/access_token  (file fallback; matches Kaggle client convention)

Generate a token at https://www.kaggle.com/settings -> API -> Generate New Token
(it starts with "KGAT"). The SAME token works for the local stdio
kaggle-mcp-server, because it talks to Kaggle's private REST API on your
behalf - no OAuth dance required, unlike the remote https://www.kaggle.com/mcp
endpoint.

The path to the kaggle-mcp-server executable is resolved by local_mcp.py:
set KAGGLE_MCP_SERVER_EXE to override, otherwise it searches PATH and the
common per-user install locations.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass


# Token sources, in priority order.
_TOKEN_ENV_VARS = ("KAGGLE_API_TOKEN", "KAGGLE_MCP_TOKEN")
_TOKEN_FILE = Path.home() / ".kaggle" / "access_token"


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_token() -> str:
    """Resolve the Kaggle API token from env vars or the access_token file.

    Priority: KAGGLE_API_TOKEN -> KAGGLE_MCP_TOKEN -> ~/.kaggle/access_token.
    Returns "" if no source yields a non-empty token (require_token() then raises).
    """
    for name in _TOKEN_ENV_VARS:
        val = (os.getenv(name) or "").strip()
        if val:
            return val
    try:
        if _TOKEN_FILE.is_file():
            return _TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


@dataclass
class Settings:
    """Runtime configuration for the agent. All fields are env-driven."""

    kaggle_token: str = field(default_factory=_resolve_token)
    kaggle_username: str = field(default_factory=lambda: os.getenv("KAGGLE_USERNAME", ""))
    mcp_server_exe: str = field(
        default_factory=lambda: os.getenv("KAGGLE_MCP_SERVER_EXE", "")
    )
    poll_interval: float = field(
        default_factory=lambda: float(os.getenv("KAGGLE_POLL_INTERVAL", "15"))
    )
    poll_max_attempts: int = field(
        default_factory=lambda: int(os.getenv("KAGGLE_POLL_MAX_ATTEMPTS", "60"))
    )
    output_dir: str = field(default_factory=lambda: os.getenv("KAGGLE_OUTPUT_DIR", "outputs"))
    log_level: str = field(default_factory=lambda: os.getenv("KAGGLE_LOG_LEVEL", "INFO"))

    def require_token(self) -> str:
        if not self.kaggle_token:
            raise RuntimeError(
                "No Kaggle API token found. Generate one at "
                "https://www.kaggle.com/settings -> API -> Generate New Token "
                "(starts with 'KGAT'). Then provide it via one of:\n"
                "  1. KAGGLE_API_TOKEN in your .env    (recommended; see .env.example)\n"
                "  2. export KAGGLE_API_TOKEN=KGAT_...\n"
                f"  3. echo KGAT_... > {_TOKEN_FILE}    (Kaggle client convention)"
            )
        return self.kaggle_token
