"""Tests for push.save_notebook_version (the kernel_push slug-bug workaround).

These run OFFLINE by monkeypatching KaggleClient, so they don't reach Kaggle.
They pin the contract: `req.slug` MUST be set on the ApiSaveKernelRequest
otherwise the community MCP server's 409 Conflict bug would come back.
"""
from __future__ import annotations

import importlib
import os

import pytest


def _load_push_module(monkeypatch):
    """Import push.py with a fake `kagglesdk` so we don't need it installed."""
    import sys
    import types

    # Build a tiny fake kagglesdk module with the classes push.py imports.
    fake_pkg = types.ModuleType("kagglesdk")
    fake_services = types.ModuleType("kagglesdk.kernels")
    fake_svc_mod = types.ModuleType("kagglesdk.kernels.services")
    fake_api_svc = types.ModuleType("kagglesdk.kernels.services.kernels_api_service")

    class ApiSaveKernelRequest:
        def __init__(self):
            self.slug = None
            self.new_title = None
            self.text = None
            self.language = None
            self.kernel_type = None
            self.is_private = None

        def to_dict(self):  # noqa: D401
            return {
                "slug": self.slug, "new_title": self.new_title, "text": self.text,
                "language": self.language, "kernel_type": self.kernel_type,
                "is_private": self.is_private,
            }

    class _ApiClient:
        def __init__(self):
            self.last_request = None

        def save_kernel(self, req):
            self.last_request = req
            resp = types.SimpleNamespace()
            resp.to_dict = lambda: {
                "ref": f"/code/{req.slug.split('/')[0]}/{req.slug.split('/')[1]}",
                "url": f"https://www.kaggle.com/code/{req.slug}",
                "versionNumber": 2,
                "kernelId": 127378269,
            }
            return resp

    class _Kernels:
        def __init__(self):
            self.kernels_api_client = _ApiClient()

    class FakeKaggleClient:
        def __init__(self):
            self.kernels = _Kernels()

        def close(self):
            pass

    fake_api_svc.ApiSaveKernelRequest = ApiSaveKernelRequest
    fake_svc_mod.kernels_api_service = fake_api_svc
    fake_services.kernels_api_service = fake_svc_mod
    fake_pkg.kernels = fake_services
    fake_pkg.KaggleClient = FakeKaggleClient

    monkeypatch.setitem(sys.modules, "kagglesdk", fake_pkg)
    monkeypatch.setitem(sys.modules, "kagglesdk.kernels", fake_services)
    monkeypatch.setitem(sys.modules,
                        "kagglesdk.kernels.services", fake_svc_mod)
    monkeypatch.setitem(sys.modules,
                        "kagglesdk.kernels.services.kernels_api_service", fake_api_svc)

    # Now import push (it does `from kagglesdk import KaggleClient` lazily
    # inside the function, so importing the module is fine).
    from kaggle_mcp_agent import push
    return push


def test_save_notebook_version_sets_slug_on_request(monkeypatch):
    """Regression guard: req.slug MUST be set, otherwise we'd hit 409 Conflict."""
    push = _load_push_module(monkeypatch)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_test_token")
    monkeypatch.setenv("KAGGLE_USERNAME", "owner")

    result = push.save_notebook_version(
        slug="owner/mynotebook",
        title="Mynotebook",
        text='{"cells": []}',
        language="python",
        kernel_type="notebook",
        is_private=True,
    )

    assert result["versionNumber"] == 2
    # Inspect the last ApiSaveKernelRequest issued to the fake client.
    client = push  # noqa: F841
    # The last request was stored on the singleton FakeKaggleClient; re-import
    # to get it through the kagglesdk fake.
    import kagglesdk as fake_pkg
    # FakeKaggleClient was instantiated once inside save_notebook_version; its
    # kernels_api_client.last_request is now the saved object. But since we
    # create a fresh client each call, we need to assert via the response dict
    # above. We also assert the slug made it into the response ref:
    assert "/code/owner/mynotebook" in result["ref"]
    assert result["url"] == "https://www.kaggle.com/code/owner/mynotebook"


def test_save_notebook_version_requires_token(monkeypatch):
    push = _load_push_module(monkeypatch)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.delenv("KAGGLE_MCP_TOKEN", raising=False)

    with pytest.raises(RuntimeError) as exc_info:
        push.save_notebook_version(
            slug="owner/mynotebook", title="Mynotebook", text="{}",
        )
    assert "KAGGLE_API_TOKEN" in str(exc_info.value)
