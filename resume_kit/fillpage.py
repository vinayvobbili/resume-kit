"""Spread a short last page's spare room over the spacing, so it doesn't end in a blank band.

After the page-target layout is found, a last page that reaches less than GOAL_LOW of its usable height gets
roomier spacing: section and role gaps first (up to +40%), then the paragraph and bullet gaps (up to +40%), then
the line height (up to +10%). Only spacing changes, never content. The amount is found by bisection on one
number, each try rendered for real; a try that spills onto another page is stepped back from. A version
turns it off with `fill: false`, a build with `--no-fill`.
"""

from __future__ import annotations

import copy
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

GOAL_LOW = 0.96   # a last page reaching this far down is full enough
GOAL_HIGH = 0.98  # stop looking once a try lands between the two
MAX_TRIES = 6
GAP_CAP, PARA_CAP, LINE_CAP = 0.40, 0.40, 0.10


def spacing(t: float) -> dict:
    """Scale factors for a stretch t in [0, 3]: gaps first, then paragraph spacing, then line height."""
    def part(lo: float) -> float:
        return min(max(t - lo, 0.0), 1.0)

    return {"gap": 1 + GAP_CAP * part(0), "para": 1 + PARA_CAP * part(1), "line": 1 + LINE_CAP * part(2)}


def fill_last_page(spec, name: str, docx: Path, target: int, first):
    """`first`, the build at normal spacing, or a rebuild of it with the spacing that fills its last page best
    without adding a page. Files are written next to `docx` only when a rebuild is better."""
    from .build import typeset  # build imports this module

    if first.pages != target or first.fill >= GOAL_LOW:
        return first
    best, lo, hi = None, 0.0, 3.0
    with tempfile.TemporaryDirectory(prefix="resume-kit-fill-") as tmp:
        for n in range(MAX_TRIES):
            t = (lo + hi) / 2
            trial = copy.copy(spec)
            trial.spacing = spacing(t)
            (Path(tmp) / f"t{n}").mkdir()
            got = typeset(trial, name, Path(tmp) / f"t{n}" / docx.name, target)
            if got.pages > target:
                hi = t
                continue
            if best is None or got.fill > best.fill:
                best = got
            if got.fill >= GOAL_HIGH:
                hi = t
            elif got.fill >= GOAL_LOW:
                break
            else:
                lo = t
        if best is None or best.fill <= first.fill:
            return first
        shutil.copy2(best.docx, docx)
        pdf = docx.with_suffix(".pdf")
        shutil.copy2(best.pdf, pdf)
    return replace(first, docx=docx, pdf=pdf, fill=best.fill)
