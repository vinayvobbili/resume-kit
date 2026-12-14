"""Confirmed keywords a posting asks for go on its version by themselves.

Only terms in terms.yaml (the person confirmed them) are ever added. A version keeps, as its own keys:
`auto_terms` (added by themselves), `removed_terms` (the person took them off: they stay off) and `skip_terms`
(what a tool such as jobwatch says to leave off here: ignored or a real gap; replaced each time it says).

A build that misses its page target or a fact check with them takes them off one at a time, last added first
(`build_fitting`). A version applied with is never changed.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path

from . import terms
from .build import BuildError, BuildResult
from .content import ContentError, content_dir, raw_version, resolve

AUTO, REMOVED, SKIP = "auto_terms", "removed_terms", "skip_terms"
SAID = "Keywords added by themselves: "
SWITCH = "RESUME_KIT_AUTO_TERMS"  # "1" turns adding by itself on


def _loose(text: str) -> str:
    return " ".join(re.sub(r"[-–—_]+", " ", text.lower()).split())


def named(text: str, term: str) -> bool:
    """The text names the term: a whole word, whatever its case, hyphens or a plural s."""
    return re.search(rf"(?<![\w+#]){re.escape(_loose(term))}(?:e?s)?(?![\w+#])", _loose(text)) is not None


def asked_by(version: str, content: Path | None = None) -> list[str]:
    """The confirmed terms the version's posting names; [] when it has no posting."""
    content = content or content_dir()
    posting = raw_version(version, content).get("posting")
    path = content / posting if posting else None
    if not path or not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    return [t for t in terms.load(content) if named(text, t)]


def on(version: str, content: Path | None = None) -> list[str]:
    """The terms on the version that were added by themselves."""
    content = content or content_dir()
    here = {terms.key(t) for line in terms.added(version, content).values() for t in line}
    return [t for t in terms.listed(version, AUTO, content) if terms.key(t) in here]


def add(version: str, asked: list[str] | None = None, skip: list[str] | None = None,
        content: Path | None = None) -> list[str]:
    """Put each confirmed term of `asked` (None: what the posting names) on the version, unless its resume shows
    it already, the person took it off, or it is to be skipped (`skip`, kept in place of the last one; None keeps
    what is there). Returns the terms on the version that were added by themselves."""
    content = content or content_dir()
    if raw_version(version, content).get("applied"):
        return []
    if os.environ.get(SWITCH) != "1":  # off until terms are judged per posting: take back what was added by itself
        for t in on(version, content):
            terms.drop(version, t, content)
        terms.set_listed(version, AUTO, [], content)
        return []
    if skip is not None:
        terms.set_listed(version, SKIP, skip, content)
    off = {terms.key(t) for k in (REMOVED, SKIP) for t in terms.listed(version, k, content)}
    for t in on(version, content):  # skipped since it was added
        if terms.key(t) in off:
            terms.drop(version, t, content)
    for t in asked_by(version, content) if asked is None else asked:
        hit = terms.find(t, content)
        if not hit or terms.key(hit[0]) in off or named(resolve(version, content).text(), hit[0]):
            continue
        try:
            terms.add(version, hit[0], content=content, auto=True)
        except ContentError:
            continue  # no skills line can take it
    return on(version, content)


def build_fitting(version: str, make: Callable[[], BuildResult], content: Path | None = None) -> BuildResult:
    """Add what the posting asks for, then build with `make`: while the build misses its page target or a fact check,
    the last term added by itself comes off and it is built again. A build that fails without any of them was not
    their doing: they go back on."""
    content = content or content_dir()
    added = add(version, content=content)
    path = content / "variants" / f"{version}.yaml"
    before = path.read_text(encoding="utf-8") if added else ""
    spilled: list[BuildResult] = []
    while True:
        error, result = None, None
        try:
            result = make()
        except BuildError as e:
            error = e
        fits = result is not None and result.pages <= result.target
        left = on(version, content) if added else []
        if fits or not left:
            break
        if result is not None and result.held_back:
            spilled.append(result)
        terms.drop(version, left[-1], content)
    if fits:  # the files of the tries that were too long go
        for old in spilled:
            for file in (old.pdf, old.docx, old.filed):
                if file and file.name.endswith((".spill.pdf", ".spill.docx")):
                    file.unlink(missing_ok=True)
    elif added:
        path.write_text(before, encoding="utf-8")
    if error:
        raise error
    if left := on(version, content):
        result.notes.append(SAID + "; ".join(left))
    return result
