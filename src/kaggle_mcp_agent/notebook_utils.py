"""Helpers for parsing and editing Kaggle notebooks.

A Kaggle "notebook" kernel returns its source in one of two shapes, both of
which the agent handles:

  1. A plain Python script (kernel_type == "script"). Text is the raw `.py`
     source; cells are synthesised as a single code cell.
  2. A Jupyter `.ipynb` document (kernel_type == "notebook"). The `blob.text`
     from `get_notebook_info` is a JSON string containing `cells`.

This module lets the agent edit cells uniformly regardless of the underlying
representation, then serialise them back to the same shape ready for
`save_notebook`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class Notebook:
    """A normalised view of a Kaggle notebook's source."""

    kernel_type: str  # "notebook" | "script"
    language: str
    title: str
    cells: list[dict] = field(default_factory=list)
    nbformat_minor: int = 5
    metadata: dict = field(default_factory=dict)

    # The text that must be passed back to `save_notebook`.
    def to_source_text(self) -> str:
        if self.kernel_type == "script":
            return "\n\n\n".join(_cell_source(c) for c in self.cells)
        # notebook
        doc = {
            "cells": _strip_outputs_keep_readonly(self.cells),
            "metadata": self.metadata or {},
            "nbformat": 4,
            "nbformat_minor": self.nbformat_minor,
        }
        return json.dumps(doc, indent=1, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_notebook_from_info(raw_blob_text: str, *, kernel_type: str, language: str, title: str) -> Notebook:
    """Build a `Notebook` from the `blob.text` returned by get_notebook_info."""
    text = (raw_blob_text or "").strip()
    if not text:
        logger.warning("Notebook blob.text is empty; starting from a blank notebook.")
        cells = [new_code_cell("")]
    elif kernel_type == "script" or not _looks_like_ipynb(text):
        cells = [new_code_cell(text)]
    else:
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as e:
            logger.warning("blob.text was not valid JSON (%s); treating as script.", e)
            cells = [new_code_cell(text)]
            kernel_type = "script"
        else:
            cells = doc.get("cells", [])
            if not isinstance(cells, list):
                cells = [new_code_cell(text)]
            # Normalise cell shape: source can be str or list[str].
            for c in cells:
                if isinstance(c.get("source"), list):
                    c["source"] = "".join(c["source"])
            return Notebook(
                kernel_type="notebook",
                language=language,
                title=title,
                cells=cells,
                nbformat_minor=int(doc.get("nbformat_minor", 5)),
                metadata=doc.get("metadata", {}) or {},
            )

    return Notebook(
        kernel_type=kernel_type or "notebook",
        language=language or "python",
        title=title,
        cells=cells,
    )


# --------------------------------------------------------------------------- #
# Inspection helpers
# --------------------------------------------------------------------------- #
def iter_code_cells(notebook: Notebook, *, include_index: bool = False):
    """Yield code cells (optionally with their absolute code-cell index)."""
    code_idx = 0
    for cell in notebook.cells:
        if cell.get("cell_type") == "code" or _is_script_cell(cell):
            if include_index:
                yield code_idx, cell
            else:
                yield cell
            code_idx += 1


def get_cell_source(cell: dict) -> str:
    src = cell.get("source", "")
    if isinstance(src, list):
        return "".join(src)
    return src or ""


def set_cell_source(cell: dict, source: str) -> None:
    cell["source"] = source


# --------------------------------------------------------------------------- #
# Editing helpers
# --------------------------------------------------------------------------- #
def set_code_cell(notebook: Notebook, code_cell_index: int, new_source: str) -> Notebook:
    """Replace the source of the Nth *code* cell with `new_source`."""
    idx = 0
    for cell in notebook.cells:
        if cell.get("cell_type") == "code" or _is_script_cell(cell):
            if idx == code_cell_index:
                set_cell_source(cell, new_source)
                return notebook
            idx += 1
    # Not found: append a new code cell at the end.
    notebook.cells.append(new_code_cell(new_source))
    return notebook


def insert_code_cell(notebook: Notebook, code_cell_index: int, source: str) -> Notebook:
    """Insert a new code cell *before* the given code-cell index (end if OOB)."""
    new = new_code_cell(source)
    code_idx = 0
    for i, cell in enumerate(notebook.cells):
        if cell.get("cell_type") == "code" or _is_script_cell(cell):
            if code_idx == code_cell_index:
                notebook.cells.insert(i, new)
                return notebook
            code_idx += 1
    notebook.cells.append(new)
    return notebook


def replace_all_matching(notebook: Notebook, needle: str, replacement: str) -> int:
    """Replace `needle` with `replacement` across all cell sources. Returns count."""
    count = 0
    for cell in notebook.cells:
        src = get_cell_source(cell)
        if needle in src:
            set_cell_source(cell, src.replace(needle, replacement))
            count += src.count(needle)
    return count


def count_code_cells(notebook: Notebook) -> int:
    return sum(1 for _ in iter_code_cells(notebook))


# --------------------------------------------------------------------------- #
# Notebook construction primitives
# --------------------------------------------------------------------------- #
def new_code_cell(source: str) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": source,
    }


def new_markdown_cell(source: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": source}


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
def _cell_source(cell: dict) -> str:
    src = cell.get("source", "")
    if isinstance(src, list):
        return "".join(src)
    return src or ""


def _is_script_cell(cell: dict) -> bool:
    """A loose check used for script-kind notebooks whose single cell may not
    carry `cell_type: code`."""
    return cell.get("cell_type") in (None, "code") and "source" in cell


def _strip_outputs_keep_readonly(cells: list[dict]) -> list[dict]:
    """Return cells with execution outputs cleared (we never push outputs)."""
    cleaned: list[dict] = []
    for cell in cells:
        if not isinstance(cell, dict):
            cleaned.append(cell)
            continue
        c = dict(cell)
        if c.get("cell_type") == "code":
            c["outputs"] = []
            c["execution_count"] = None
        cleaned.append(c)
    return cleaned


def _looks_like_ipynb(text: str) -> bool:
    if not text:
        return False
    stripped = text.lstrip()
    if not stripped.startswith("{"):
        return False
    try:
        doc = json.loads(stripped)
    except json.JSONDecodeError:
        return False
    return isinstance(doc, dict) and ("cells" in doc or "nbformat" in doc)
