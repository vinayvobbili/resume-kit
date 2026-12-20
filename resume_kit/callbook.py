"""A call book: Claude calls answered later, in bulk, by the Message Batches API at half price (a tool's overnight
run, such as jobwatch's "Prepare several" and its nightly packets).

A tool sets $RESUME_KIT_CALL_BOOK to a folder. A Claude call (llm.py) whose request is in the book's answers is
answered from there at once; a new one is written to its asks and the run ends with exit code DEFERRED_EXIT, for the
tool to send the asks in a batch, keep the answers and run the command again. A call is known by a fingerprint of its
whole request, the same way jobwatch's callbook.py knows it, so the two share one book. Unset, nothing changes.

An answer from the book costs nothing new here: the tool puts the batch's cost in its ledger when it collects it.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

ENV = "RESUME_KIT_CALL_BOOK"
DEFERRED_EXIT = 75


def folder() -> Path | None:
    got = os.environ.get(ENV, "").strip()
    return Path(got) if got else None


def fingerprint(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def answer(params: dict) -> tuple[str, dict[str, int]] | None:
    """(text, usage) the book keeps for this very request, or None."""
    book = folder()
    if not book:
        return None
    try:
        got = json.loads((book / "answers" / f"{fingerprint(params)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    usage = got.get("usage") if isinstance(got.get("usage"), dict) else {}
    return str(got.get("text") or ""), {k: int(usage.get(k) or 0) for k in
                                        ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")}


def kept(name: str, make):
    """make()'s answer (plain data), kept in the book so a run repeated after its batch builds the very same request:
    for a choice that reads what may have changed meanwhile (other jobs of the batch writing their versions). The
    tool clears the book's `kept` when it starts a job anew. With no book, just make()."""
    book = folder()
    if not book:
        return make()
    path = book / "kept" / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    value = make()
    _write(path, value)
    return value


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".new", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def defer(params: dict) -> None:
    """Write the request to the book's asks and end the run for the batch to answer it."""
    book = folder()
    path = book / "asks" / f"{fingerprint(params)}.json"
    if not path.is_file():
        _write(path, {"params": params})
    raise SystemExit(DEFERRED_EXIT)
