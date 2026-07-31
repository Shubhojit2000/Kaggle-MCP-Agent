"""kagglesdk-direct notebook push (the v0.1 workaround for the MCP `kernel_push` slug bug).

The community `kaggle-mcp-server`'s `kernel_push` tool sets `new_title`,
`text`, `language`, `kernel_type`, `is_private` but NEVER sets `slug`. Without
`slug`, Kaggle's `SaveKernel` treats every push as creating a NEW notebook, so
pushing to an existing notebook returns `409 Conflict for url: SaveKernel`.

This module calls `kagglesdk`'s `KernelsApiClient.save_kernel` directly and sets
`req.slug = "{owner}/{kernel-slug}"`, which makes Kaggle create a new VERSION
of the existing notebook (v1 -> v2 -> ...) instead of trying to create a new
notebook with a duplicate title.

Verified working: pushed `shubhojitnaskar/mcpnotebook` from v1 -> v2 with two
edited code cells. Kaggle returned `{"versionNumber": 2, "kernelId": 127378269}`.

This is a deliberate, documented workaround; the clean long-term fix is to
patch the upstream `kaggle-mcp-server` to set `slug` in `kernel_push`.
"""
from __future__ import annotations

import os
from typing import Any


def save_notebook_version(
    *,
    slug: str,
    title: str,
    text: str,
    language: str = "python",
    kernel_type: str = "notebook",
    is_private: bool = True,
) -> dict[str, Any]:
    """Push a new VERSION of an existing notebook by setting `slug`.

    Args:
        slug: "{owner}/{kernel-slug}" of the notebook to update.
        title: Notebook title (must match the existing one).
        text: Notebook source - for kernel_type="notebook" this is the full
            .ipynb JSON; for "script" it's the raw .py source.
        language: "python" (default) or "r".
        kernel_type: "notebook" (default) or "script".
        is_private: keep notebook private (default True).

    Returns:
        Kaggle's save_kernel response dict, e.g.
        {"ref": "/code/owner/slug", "url": "...", "versionNumber": 2,
         "kernelId": 127378269}.

    Raises:
        ImportError: if `kagglesdk` is not installed.
        RuntimeError: if no KAGGLE_API_TOKEN / KAGGLE_USERNAME env var is set.
    """
    token = os.environ.get("KAGGLE_API_TOKEN") or os.environ.get("KAGGLE_MCP_TOKEN")
    if not token:
        raise RuntimeError(
            "KAGGLE_API_TOKEN (or KAGGLE_MCP_TOKEN) must be set in the "
            "environment for save_notebook_version()."
        )
    if not os.environ.get("KAGGLE_USERNAME"):
        owner = slug.split("/", 1)[0]
        os.environ["KAGGLE_USERNAME"] = owner

    from kagglesdk import KaggleClient  # type: ignore
    from kagglesdk.kernels.services.kernels_api_service import (  # type: ignore
        ApiSaveKernelRequest,
    )

    req = ApiSaveKernelRequest()
    req.slug = slug
    req.new_title = title
    req.text = text
    req.language = language
    req.kernel_type = kernel_type
    req.is_private = is_private

    client = KaggleClient()
    try:
        resp = client.kernels.kernels_api_client.save_kernel(req)
        return resp.to_dict()
    finally:
        try:
            client.close()
        except Exception:
            pass
