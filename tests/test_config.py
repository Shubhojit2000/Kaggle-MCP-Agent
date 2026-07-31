"""Tests for the config token-resolution fallback chain.

Priority: KAGGLE_API_TOKEN -> KAGGLE_MCP_TOKEN -> ~/.kaggle/access_token -> raise.
"""
from __future__ import annotations

import importlib
import os
import sys

import pytest

# Make the package's config module importable standalone (it has no package
# relative imports of its own, so we can load it directly from the src tree).
PKG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src", "kaggle_mcp_agent"))
if PKG_DIR not in sys.path:
    sys.path.insert(0, PKG_DIR)


def test_token_resolution_priority(monkeypatch, tmp_path):
    """Token resolution order: KAGGLE_API_TOKEN > KAGGLE_MCP_TOKEN > file > raise."""
    # Prevent python-dotenv from re-loading .env during reloads.
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)

    import config as config_mod

    fake_file = tmp_path / "access_token"
    monkeypatch.setattr(config_mod, "_TOKEN_FILE", fake_file)

    def fresh_token() -> str:
        # Re-instantiate Settings so default_factory re-runs against env.
        s = config_mod.Settings()
        return s.require_token()

    try:
        # 1. KAGGLE_API_TOKEN wins.
        monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_primary_wins")
        monkeypatch.setenv("KAGGLE_MCP_TOKEN", "KGAT_alias_ignored")
        fake_file.write_text("KGAT_file_ignored", encoding="utf-8")
        assert fresh_token() == "KGAT_primary_wins"

        # 2. KAGGLE_MCP_TOKEN used when primary unset.
        monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
        monkeypatch.setenv("KAGGLE_MCP_TOKEN", "KGAT_alias_wins")
        fake_file.write_text("KGAT_file_ignored", encoding="utf-8")
        assert fresh_token() == "KGAT_alias_wins"

        # 3. File fallback used when both env vars unset.
        monkeypatch.delenv("KAGGLE_MCP_TOKEN", raising=False)
        fake_file.write_text("KGAT_file_wins", encoding="utf-8")
        assert fresh_token() == "KGAT_file_wins"

        # 4. No source -> RuntimeError pointing at the settings page.
        monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
        monkeypatch.delenv("KAGGLE_MCP_TOKEN", raising=False)
        if fake_file.exists():
            fake_file.unlink()
        with pytest.raises(RuntimeError) as exc_info:
            fresh_token()
        msg = str(exc_info.value)
        assert "https://www.kaggle.com/settings" in msg
        assert "KAGGLE_API_TOKEN" in msg
        assert "access_token" in msg
        assert "KGAT" in msg
    finally:
        monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
        monkeypatch.delenv("KAGGLE_MCP_TOKEN", raising=False)
        if "config" in sys.modules:
            importlib.reload(sys.modules["config"])
