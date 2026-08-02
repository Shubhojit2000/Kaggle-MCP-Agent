"""Command-line entrypoint for the Kaggle MCP Agent.

Usage:
    python -m kaggle_mcp_agent.run pull owner/kernel-slug
    python -m kaggle_mcp_agent.run edit owner/kernel-slug --edits edits.json
    python -m kaggle_mcp_agent.run full owner/kernel-slug --edits edits.json
    python -m kaggle_mcp_agent.run status owner/kernel-slug

Workflow (`full`):
    1. kernel_pull (read the notebook source)
    2. Apply edits (notebook_utils edit helpers)
    3. save_notebook_version (push v2 - sets slug, works around the
       community MCP server's kernel_push 409 Conflict bug)
    4. Poll kernel_session_status until terminal
    5. kernel_session_output to fetch logs + output files
    6. Print a JSON summary to stdout
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from . import tools
from .notebook_utils import (
    Notebook,
    load_notebook_from_info,
    iter_code_cells,
    get_cell_source,
    set_code_cell,
    insert_code_cell,
    count_code_cells,
)
from .push import save_notebook_version, MACHINE_SHAPES

logger = logging.getLogger("kaggle_mcp_agent.cli")

TERMINAL_STATUSES = {"COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED", "NEW_SCRIPT"}


def _split_slug(slug: str) -> tuple[str, str]:
    if not slug or "/" not in slug:
        raise ValueError(
            f"Invalid notebook slug {slug!r}: expected '{{owner}}/{{kernel-slug}}'."
        )
    parts = slug.split("/")
    return parts[0], parts[1]


def _parse_kernel_pull(raw: Any) -> Notebook:
    """kernel_pull returns a string like
    "Metadata: {...}\n\nSource:\n{ipynb-json}". Extract the JSON source."""
    if not isinstance(raw, str):
        raise RuntimeError(f"Unexpected kernel_pull result type: {type(raw).__name__}")
    sep = "\n\nSource:\n"
    idx = raw.find(sep)
    if idx < 0:
        raise RuntimeError("Could not find 'Source:' separator in kernel_pull output.")
    source_json = raw[idx + len(sep):].strip()
    metadata_str = raw[:idx].replace("Metadata: ", "").strip()
    try:
        meta = eval(metadata_str) if metadata_str else {}
    except Exception:
        meta = {}
    return load_notebook_from_info(
        source_json,
        kernel_type=meta.get("kernelType") or "notebook",
        language=meta.get("language") or "python",
        title=meta.get("title") or "",
    )


def _apply_edits(nb: Notebook, edits: list[dict]) -> None:
    for edit in edits:
        op = edit.get("op")
        if op == "replace_code_cell":
            set_code_cell(nb, int(edit["index"]), edit["source"])
        elif op == "insert_code_cell":
            insert_code_cell(nb, int(edit["index"]), edit["source"])
        else:
            logger.warning("Skipping unknown edit op %r in edit %r", op, edit)


def _load_edits(path: str) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"--edits file not found: {path}")
    raw = p.read_text(encoding="utf-8-sig")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"--edits file is not valid JSON: {e}") from e
    if isinstance(data, dict) and "edits" in data:
        data = data["edits"]
    if not isinstance(data, list):
        raise ValueError(
            f"--edits file must contain a JSON list; got {type(data).__name__}"
        )
    return data


def cmd_pull(args: argparse.Namespace) -> int:
    user, kslug = _split_slug(args.slug)
    raw = tools.kernel_pull(user, kslug)
    print(raw if isinstance(raw, str) else json.dumps(raw, indent=2))
    return 0


def cmd_list_cells(args: argparse.Namespace) -> int:
    user, kslug = _split_slug(args.slug)
    raw = tools.kernel_pull(user, kslug)
    nb = _parse_kernel_pull(raw)
    cells = [get_cell_source(c) for c in iter_code_cells(nb)]
    print(f"# {args.slug}: {len(cells)} code cells")
    for i, src in enumerate(cells):
        print(f"\n{'=' * 70}\n# code cell #{i}\n{'=' * 70}\n{src}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    user, kslug = _split_slug(args.slug)
    res = tools.kernel_session_status(user, kslug)
    print(json.dumps(res, indent=2, default=str) if not isinstance(res, str) else res)
    return 0


def cmd_full(args: argparse.Namespace) -> int:
    user, kslug = _split_slug(args.slug)
    slug = args.slug

    edits = _load_edits(args.edits) if args.edits else []

    print(f"=== 1. Reading {slug} ===")
    raw = tools.kernel_pull(user, kslug)
    nb = _parse_kernel_pull(raw)
    title = nb.title or args.title or kslug
    n_before = count_code_cells(nb)
    print(f"Pulled: {n_before} code cells, title='{title}'")

    if edits:
        print(f"\n=== 2. Applying {len(edits)} edit(s) ===")
        _apply_edits(nb, edits)
        print(f"After edits: {count_code_cells(nb)} code cells")

    new_text = nb.to_source_text()
    if args.dry_run:
        print("\n[dry-run] Would-save payload size: "
              f"{len(new_text)} chars. No network write performed.")
        return 0

    print("\n=== 3. Pushing new version (kagglesdk-direct, slug set) ===")
    save_res = save_notebook_version(
        slug=slug,
        title=title,
        text=new_text,
        language=nb.language or "python",
        kernel_type=nb.kernel_type or "notebook",
        is_private=not args.public,
        dataset_data_sources=args.dataset,
        model_data_sources=args.model,
        competition_data_sources=args.competition,
        enable_internet=args.internet,
        machine_shape=args.gpu,
    )
    print(json.dumps(save_res, indent=2, default=str))
    version_number = save_res.get("versionNumber") or save_res.get("version_number")

    print("\n=== 4. Polling session status ===")
    start = time.monotonic()
    final_status = "UNKNOWN"
    for attempt in range(1, args.max_attempts + 1):
        time.sleep(args.poll_interval)
        s = tools.kernel_session_status(user, kslug)
        status_str = s if isinstance(s, str) else (
            s.get("structuredContent", {}).get("result", "")
            or s.get("result", "")
            or str(s)
        )
        status_str = status_str.replace("**Status**: ", "").strip()
        final_status = status_str or final_status
        print(f"[poll {attempt}] status={final_status} "
              f"elapsed={time.monotonic() - start:.0f}s")
        if final_status in TERMINAL_STATUSES:
            break

    print("\n=== 5. Fetching session output ===")
    out = tools.kernel_session_output(user, kslug)
    print(out if isinstance(out, str) else json.dumps(out, indent=2, default=str))

    print("\n=== Summary ===")
    print(json.dumps({
        "notebook_slug": slug,
        "version_number": version_number,
        "final_status": final_status,
        "elapsed_seconds": round(time.monotonic() - start, 1),
    }, indent=2))

    if final_status == "COMPLETE":
        return 0
    if final_status == "ERROR":
        return 2
    return 3


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m kaggle_mcp_agent.run",
        description="Kaggle MCP Agent - drive a Kaggle notebook via a local stdio MCP server.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_slug(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--slug", required=True,
                        help="{owner}/{kernel-slug} of the target notebook.")

    sp = sub.add_parser("pull", help="Read and print the notebook source (no edits).")
    add_slug(sp)
    sp.set_defaults(func=cmd_pull)

    sp = sub.add_parser("list-cells", help="Print the notebook's code cells and exit.")
    add_slug(sp)
    sp.set_defaults(func=cmd_list_cells)

    sp = sub.add_parser("status", help="Print the latest kernel session status.")
    add_slug(sp)
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("full", help="Run the full open -> edit -> save -> monitor flow.")
    add_slug(sp)
    sp.add_argument("--edits", metavar="PATH", default=None,
                    help="Path to a JSON file containing a list of edit dicts.")
    sp.add_argument("--title", default=None,
                    help="Override notebook title on save (default: keep existing).")
    sp.add_argument("--public", action="store_true",
                    help="Make the saved notebook public (default: private).")
    sp.add_argument("--dataset",action="append", metavar="OWNER/DATASET-SLUG", default=None,
                    help="Attach a dataset (always mounts LATEST version; can repeat).")
    sp.add_argument("--model", action="append", metavar="OWNER/MODEL/.../VERSION", default=None,
                    help="Attach a model source (supports a /{version} suffix; can repeat).")
    sp.add_argument("--competition", action="append", metavar="COMPETITION-SLUG", default=None,
                    help="Attach a competition source (can repeat).")
    sp.add_argument("--internet", dest="internet", action="store_true", default=None,
                    help="Enable outbound internet for the run.")
    sp.add_argument("--no-internet", dest="internet", action="store_false",
                    help="Disable internet for the run.")
    sp.add_argument("--gpu", metavar="SHAPE", default=None,
                    help=("Accelerator machine_shape. Use one of "
                          f"{sorted(v for v in vars(MACHINE_SHAPES).values() if not v.startswith('_'))} "
                          "or omit for CPU. 'NvidiaTeslaT4' -> Tesla T4; "
                          "'NvidiaTeslaP100' is normalised to generic 'Gpu'."))
    sp.add_argument("--dry-run", action="store_true",
                    help="Apply edits locally but do NOT save or run.")
    sp.add_argument("--poll-interval", type=float, default=15.0, metavar="SEC",
                    help="Seconds between status polls (default 15).")
    sp.add_argument("--max-attempts", type=int, default=60, metavar="N",
                    help="Maximum number of polls before giving up (default 60).")
    sp.add_argument("-v", "--verbose", action="count", default=0,
                    help="Increase logging verbosity. -v=INFO, -vv=DEBUG.")
    sp.set_defaults(func=cmd_full)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    base = max(logging.WARNING - 10 * getattr(args, "verbose", 0), logging.DEBUG)
    logging.basicConfig(level=base, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")

    try:
        return args.func(args)
    except (FileNotFoundError, ValueError) as e:
        logger.error("Input error: %s", e)
        return 5
    except RuntimeError as e:
        logger.error("Runtime error: %s", e)
        return 4
    except Exception as e:  # noqa: BLE001
        logger.exception("Unhandled error: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
