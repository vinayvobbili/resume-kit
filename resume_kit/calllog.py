"""What each model call of a run was, for the tool that ran resume-kit to show ("How this was made").

A tool sets $RESUME_KIT_CALL_LOG to a file; every model call llm.py makes, and every answer a judge took from its
cache instead, adds one JSON line to it: {what (the step: "Bullet and skill picks"), route (claude, agy or local),
model, effort, usage (the API's token counts, Claude only), cached, failed (why that model gave no answer: the next
one was tried)}. Nothing is written when the variable is unset, and a file that can't be written never stops a run.
Prices are the tool's to apply: resume-kit keeps none.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ENV = "RESUME_KIT_CALL_LOG"
EFFORT_ENV = "RESUME_KIT_EFFORT"  # the effort sent to the Claude API, when the tool set one
FIRST_ENV = "RESUME_KIT_MODEL"    # the chain entry a tool wants tried first (claude, agy:<model>, local)
EFFORTS = ("low", "medium", "high", "max")


def effort() -> str:
    """The effort to send with a Claude call: $RESUME_KIT_EFFORT when it is one the API takes, else "" (its default)."""
    e = os.environ.get(EFFORT_ENV, "").strip().lower()
    return e if e in EFFORTS else ""


def note(what: str, route: str = "", model: str = "", **more) -> None:
    path = os.environ.get(ENV)
    if not path:
        return
    row = {"what": what, "route": route, "model": model or "", **{k: v for k, v in more.items() if v not in (None, "")}}
    try:
        with Path(path).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def cached(what: str, by: str) -> None:
    """An answer a judge kept from an earlier call: no new call, no new cost."""
    route, _, model = by.partition(":")
    note(what, route, (model.split() or [""])[0], cached=True)  # "claude-x until 2027-01-19 ($0.05 ...)": the id
