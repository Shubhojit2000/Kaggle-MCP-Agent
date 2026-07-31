"""Pytest config: make `src/kaggle_mcp_agent` importable as `kaggle_mcp_agent`.

We use the `src` layout in this package; pytest discovers tests without
installing the package, so we add `src/` to sys.path here.
"""
import os
import sys

_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
