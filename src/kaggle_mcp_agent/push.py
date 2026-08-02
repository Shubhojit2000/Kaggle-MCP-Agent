"""kagglesdk-direct notebook push (the v1.0 helper).

This module calls `kagglesdk`'s `KernelsApiClient.save_kernel` directly instead
of going through the community `kaggle-mcp-server`'s `kernel_push` MCP tool.
Two reasons:

1. **The slug bug (still present in kaggle-mcp-server 0.2.0).** The community
   `kernel_push` tool sets `new_title`/`text`/`language`/`kernel_type`/
   `is_private` but NEVER sets `slug`. Without `slug`, Kaggle's `SaveKernel`
   treats every push as creating a NEW notebook, so pushing to an existing
   notebook returns `409 Conflict for url: SaveKernel`. Setting
   `req.slug = "{owner}/{kernel-slug}"` makes Kaggle create a new VERSION of the
   existing notebook (v1 -> v2 -> ...) instead. Verified up to v32.

2. **Fuller control.** The MCP `kernel_push` tool exposes none of the
   accelerator / internet / dataset fields. `ApiSaveKernelRequest` does, so
   going direct lets `save_notebook_version` expose them as first-class flags.

Verified behaviour (v1.0):
- Datasets: `dataset_data_sources=["owner/dataset-slug", ...]` attaches one or
  more datasets. Always mounts the LATEST version (see LIMITATION below).
- GPU: pass `machine_shape` (one of `MACHINE_SHAPES`). `enable_gpu` is set
  alongside for compatibility. `NvidiaTeslaT4` round-trips; the other GPU
  values are normalised by Kaggle to the generic `Gpu` and the scheduler picks
  the physical device (T4 or P100).
- Internet: `enable_internet=True|False` toggles reach (verified both ways +
  with a live urllib probe).
- Defensive cell: when the attached dataset is large (12GB+), the mount can
  race the kernel start on a batch save; wrap reads in `os.path.exists` +
  `time.sleep` polling (`mount_wait_cell_source`).

LIMITATION (dataset version pinning): `dataset_data_sources` accepts ONLY the
bare slug `owner/dataset-slug`; any version suffix (`/v2`, `/versions/2`, `@2`,
`/2`) is silently STRIPPED by Kaggle and the notebook always mounts the LATEST
version. A manual UI pin of a specific version does NOT survive a Save API
re-push that re-specifies the dataset (and omitting the dataset field DETACHES
it, so you must re-specify on every save). There is therefore NO programmatic
way to pin a dataset version via this API as of kagglesdk 0.1.x. Only
`model_data_sources` supports a `/{version-number}` suffix.
"""
from __future__ import annotations

import os
from typing import Any

# ---------------------------------------------------------------------------
# Accelerator / machine_shape constants
# ---------------------------------------------------------------------------
# Documented valid values for ApiSaveKernelRequest.machine_shape, taken from
# the kagglesdk docstring (kernels_api_service.py:2028-2032). Only
# NvidiaTeslaT4 is observed to round-trip exactly; the GPU/P100 values are
# normalised to the generic 'Gpu' by Kaggle and the physical device (T4 vs
# P100) is chosen by the scheduler.
class MACHINE_SHAPES:
    NONE = ""              # CPU only (clears the accelerator)
    GPU_T4 = "NvidiaTeslaT4"      # GPU T4 x2  (round-trips; observed -> Tesla T4)
    GPU_P100 = "NvidiaTeslaP100"  # GPU P100    (normalised to 'Gpu'; observed -> Tesla P100)
    TPU_V3_8 = "Tpu1VmV38"        # TPU v3-8    (not exercised in v1.0)


def save_notebook_version(
    *,
    slug: str,
    title: str,
    text: str,
    language: str = "python",
    kernel_type: str = "notebook",
    is_private: bool = True,
    dataset_data_sources: list[str] | None = None,
    model_data_sources: list[str] | None = None,
    competition_data_sources: list[str] | None = None,
    enable_internet: bool | None = None,
    machine_shape: str | None = None,
    enable_gpu: bool | None = None,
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

        dataset_data_sources: list of "owner/dataset-slug" to attach. ALWAYS
            mounts the LATEST version (version pinning is not supported by the
            Save API; see module docstring). REQUIRED on every save that wants
            datasets attached -- omitting it DETACHES existing datasets.
        model_data_sources: list of model refs (these DO support a
            "/{version-number}" suffix).
        competition_data_sources: list of competition slugs to attach.
        enable_internet: True to allow outbound network in the run.
        machine_shape: accelerator type (see MACHINE_SHAPES). "" or None = CPU.
            Pass MACHINE_SHAPES.GPU_T4 for a Tesla T4.
        enable_gpu: deprecated; auto-set from machine_shape if not given.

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

    if dataset_data_sources is not None:
        req.dataset_data_sources = list(dataset_data_sources)
    if model_data_sources is not None:
        req.model_data_sources = list(model_data_sources)
    if competition_data_sources is not None:
        req.competition_data_sources = list(competition_data_sources)
    if enable_internet is not None:
        req.enable_internet = bool(enable_internet)

    if machine_shape is not None:
        req.machine_shape = machine_shape
        if enable_gpu is None:
            enable_gpu = bool(machine_shape) and machine_shape != MACHINE_SHAPES.NONE
    if enable_gpu is not None:
        req.enable_gpu = bool(enable_gpu)

    client = KaggleClient()
    try:
        resp = client.kernels.kernels_api_client.save_kernel(req)
        return resp.to_dict()
    finally:
        try:
            client.close()
        except Exception:
            pass


def mount_wait_cell_source(path: str, *, seconds: int = 300, poll: int = 5,
                           label: str = "dataset") -> str:
    """Return the source of a defensive cell that waits for a mount to appear.

    Large datasets (e.g. 12GB ASR parquets) can race the kernel start on a
    batch save; without this cell, the read runs before the mount is ready and
    the run errors with FileNotFoundError. The returned cell polls
    `os.path.exists(path)` up to `seconds` seconds, then prints whether the
    mount became ready. Drop it in as the first cell before any dataset read.

    Example:
        cell = mount_wait_cell_source(
            "/kaggle/input/datasets/owner/waxalasr/file.parquet")
        # insert `cell` as cell 0 of the notebook, then push.
    """
    return (
        f"import os, time\n"
        f"for _ in range({max(1, seconds // max(1, poll))}):\n"
        f"    if os.path.exists({path!r}):\n"
        f"        break\n"
        f"    time.sleep({max(1, poll)})\n"
        f"print({label!r}, 'mount ready:', os.path.exists({path!r}))\n"
    )
