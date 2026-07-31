"""Tests for notebook_utils parsing/editing/serialising round-trip."""
from __future__ import annotations

import json

from kaggle_mcp_agent.notebook_utils import (
    Notebook,
    load_notebook_from_info,
    iter_code_cells,
    get_cell_source,
    set_code_cell,
    insert_code_cell,
    count_code_cells,
)


def _sample_ipynb(cells_sources: list[str]) -> str:
    cells = [
        {"cell_type": "code", "source": s, "metadata": {"trusted": True},
         "outputs": [], "execution_count": None}
        for s in cells_sources
    ]
    doc = {
        "metadata": {"kernelspec": {"name": "python3", "language": "python", "display_name": "Python 3"}},
        "nbformat_minor": 4, "nbformat": 4,
        "cells": cells,
    }
    return json.dumps(doc)


def test_parse_and_count_cells():
    src = _sample_ipynb(["print(1)", "print(2)"])
    nb = load_notebook_from_info(src, kernel_type="notebook", language="python", title="t")
    assert nb.kernel_type == "notebook"
    assert count_code_cells(nb) == 2


def test_replace_code_cell_preserves_other_cells():
    src = _sample_ipynb(["print(1)", "print(2)"])
    nb = load_notebook_from_info(src, kernel_type="notebook", language="python", title="t")
    set_code_cell(nb, 0, "print('edited')")
    cells = [get_cell_source(c) for c in iter_code_cells(nb)]
    assert cells == ["print('edited')", "print(2)"]


def test_insert_code_cell_adds_new_cell():
    src = _sample_ipynb(["print(1)"])
    nb = load_notebook_from_info(src, kernel_type="notebook", language="python", title="t")
    insert_code_cell(nb, 1, "print(2)")
    cells = [get_cell_source(c) for c in iter_code_cells(nb)]
    assert cells == ["print(1)", "print(2)"]
    assert count_code_cells(nb) == 2


def test_to_source_text_roundtrip_is_valid_ipynb():
    src = _sample_ipynb(["print(1)", "print(2)"])
    nb = load_notebook_from_info(src, kernel_type="notebook", language="python", title="t")
    set_code_cell(nb, 1, "print('two')")
    new_src = nb.to_source_text()
    doc = json.loads(new_src)
    assert doc["nbformat"] == 4
    assert len(doc["cells"]) == 2
    code_sources = [c["source"] for c in doc["cells"] if c["cell_type"] == "code"]
    assert "print('two')" in "".join(code_sources)


def test_script_kernel_single_cell():
    nb = load_notebook_from_info(
        "print('hello')", kernel_type="script", language="python", title="s"
    )
    assert count_code_cells(nb) == 1
    new_src = nb.to_source_text()
    assert "print('hello')" in new_src
