"""Generate a Jupyter notebook for every lab script in modules/ and capstone/.

Each lab is written once as a plain Python script in "percent" format:

    # %% [markdown]
    # # A heading
    # Some prose.

    # %%
    print("a code cell")

This tool converts each script into a sibling .ipynb with the same content, so the
plain .py and the notebook never drift apart. Run it after editing any lab:

    python tools/build_notebooks.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CELL_MARKER = re.compile(r"^# %%(?P<md> \[markdown\])?\s*$")


def split_cells(source: str) -> list[tuple[str, list[str]]]:
    cells: list[tuple[str, list[str]]] = []
    kind, lines = None, []
    for line in source.splitlines():
        match = CELL_MARKER.match(line)
        if match:
            if kind is not None:
                cells.append((kind, lines))
            kind, lines = ("markdown" if match.group("md") else "code"), []
            continue
        if kind is None:
            # Content before the first marker (module docstring / shebang) is skipped.
            continue
        lines.append(line)
    if kind is not None:
        cells.append((kind, lines))
    return cells


def strip_blank_edges(lines: list[str]) -> list[str]:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def to_notebook(script: Path) -> dict:
    nb_cells = []
    for kind, lines in split_cells(script.read_text()):
        lines = strip_blank_edges(lines)
        if not lines:
            continue
        if kind == "markdown":
            lines = [re.sub(r"^# ?", "", line) for line in lines]
        text = "\n".join(lines)
        source = [line + "\n" for line in text.split("\n")]
        source[-1] = source[-1].rstrip("\n")
        cell = {"cell_type": kind, "metadata": {}, "source": source}
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        nb_cells.append(cell)
    return {
        "cells": nb_cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def main() -> int:
    scripts = sorted(
        p
        for folder in ("modules", "capstone")
        for p in (ROOT / folder).rglob("*.py")
        if "# %%" in p.read_text()
    )
    for script in scripts:
        notebook = script.with_suffix(".ipynb")
        notebook.write_text(json.dumps(to_notebook(script), indent=1) + "\n")
        print(f"wrote {notebook.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
