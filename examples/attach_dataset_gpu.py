"""v1.0 example: push a notebook with a dataset attached + GPU T4 + internet ON.

This is the pattern verified across the v6/v7/v10/v32 pushes of
shubhojitnaskar/mcpnotebook. It is the canonical recipe for running a real
data workload on Kaggle via MCP without touching the web UI.

Prerequisites:
  - pip install kaggle-mcp-agent kagglesdk
  - env: KAGGLE_API_TOKEN=KGAT_your_token ; KAGGLE_USERNAME=your_username

Run (from repo root, after `pip install -e .`):
  python examples/attach_dataset_gpu.py
"""
import json
import os

from kaggle_mcp_agent import save_notebook_version, MACHINE_SHAPES, mount_wait_cell_source

USER = os.environ["KAGGLE_USERNAME"]
SLUG = "mcpnotebook"
DATASET = f"{USER}/googlewaxal"          # always mounts the LATEST version
# ASR_DATASET only has v1, so attaching by slug effectively pins v1.
ASR_DATASET = f"{USER}/waxalasr"


def main() -> None:
    # 1. Build a defensive first cell: wait for the 12GB ASR mount to appear.
    wait_cell = mount_wait_cell_source(
        "/kaggle/input/datasets/%s/waxalasr/WAXALNLP_ASR/data/ASR/lug/lug-train-00000.parquet"
        % USER,
        seconds=300, poll=5, label="asr",
    )

    # 2. Build the analysis cell.
    analysis_cell = (
        "import os, pandas as pd, pyarrow.parquet as pq\n"
        "asr = '/kaggle/input/datasets/%s/waxalasr/WAXALNLP_ASR/data/ASR'\n"
        "print('langs:', os.listdir(asr))\n"
        "pf = pq.read_table(f'{asr}/lug/lug-train-00000.parquet')\n"
        "print('lug train rows:', pf.num_rows, 'cols:', pf.column_names)\n"
        "gw = pd.read_csv('/kaggle/input/googlewaxal/Train.csv', on_bad_lines='skip')\n"
        "print('Train.csv shape:', gw.shape, gw.columns.tolist())\n"
        "print(gw.head(2))\n"
    ) % {"USER": USER}

    # 3. Serialise to .ipynb JSON.
    nb = {
        "metadata": {
            "kernelspec": {"language": "python", "display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12.13"},
            "kaggle": {"accelerator": MACHINE_SHAPES.GPU_T4, "isGpuEnabled": True,
                       "isInternetEnabled": True,
                       "dataSources": [DATASET, ASR_DATASET],
                       "language": "python", "sourceType": "notebook"},
        },
        "nbformat_minor": 4, "nbformat": 4,
        "cells": [
            {"cell_type": "code", "source": wait_cell,
             "metadata": {"trusted": True}, "outputs": [], "execution_count": None},
            {"cell_type": "code", "source": analysis_cell,
             "metadata": {"trusted": True}, "outputs": [], "execution_count": None},
        ],
    }

    # 4. Push as a new version with datasets, GPU T4, and internet ON.
    res = save_notebook_version(
        slug=f"{USER}/{SLUG}",
        title="MCPNOTEBOOK",
        text=json.dumps(nb, indent=1, ensure_ascii=False),
        dataset_data_sources=[DATASET, ASR_DATASET],   # REQUIRED: keeps them attached
        enable_internet=True,
        machine_shape=MACHINE_SHAPES.GPU_T4,          # -> Tesla T4
    )
    print("Pushed version:", res)


if __name__ == "__main__":
    main()
