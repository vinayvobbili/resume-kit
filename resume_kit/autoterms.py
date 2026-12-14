"""Confirmed keywords a posting asks for go on its version by themselves.

Only terms in terms.yaml (the person confirmed them) are ever added, and only when a model (else the patterns)
judges that the posting asks for one in its own sense and names a skills line it reads on (termjudge.py). A version keeps, as its own keys:
`auto_terms` (added by themselves), `removed_terms` (the person took them off: they stay off) and `skip_terms`
(what a tool such as jobwatch says to leave off here: ignored or a real gap; replaced each time it says).

A build that misses its page target or a fact check with them takes them off one at a time, last added first
(`build_fitting`). A version applied with is never changed.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from . import boilerplate, termjudge, terms
from .build import BuildError, BuildResult
from .content import ContentError, content_dir, raw_version, resolve
from .termjudge import named

AUTO, REMOVED, SKIP, READ = "auto_terms", "removed_terms", "skip_terms", "read_terms"
SAID = "Keywords added by themselves: "
JUDGED: dict[str, str] = {}  # {version: who judged its keywords last, in this process} (termjudge.Verdict.by)
SWITCH = "RESUME_KIT_AUTO_TERMS"  # "0" turns adding by itself off


def _posting(version: str, content: Path) -> str:
    posting = raw_version(version, content).get("posting")
    path = content / posting if posting else None
    return path.read_text(encoding="utf-8") if path and path.exists() else ""


def asked_by(version: str, content: Path | None = None) -> list[str]:
    """The confirmed terms the version's posting names outside its notices; [] when it has no posting."""
    content = content or content_dir()
    text = boilerplate.strip(_posting(version, content))
    return [t for t in terms.load(content) if named(text, t)] if text else []


def on(version: str, content: Path | None = None) -> list[str]:
    """The terms on the version that were added by themselves."""
    content = content or content_dir()
    here = {terms.key(t) for line in terms.added(version, content).values() for t in line}
    return [t for t in terms.listed(version, AUTO, content) if terms.key(t) in here]


def add(version: str, asked: list[str] | None = None, skip: list[str] | None = None,
        content: Path | None = None) -> list[str]:
    """Put each confirmed term the posting asks for on the version, on the line it reads on (termjudge.py), unless
    its resume shows it already, the person took it off, or it is to be skipped (`skip`, kept in place of the last
    one; None keeps what is there). The terms judged are what the posting names outside its notices, those of
    `asked` (a tool's reading of the posting) and those already added by themselves, which come off again when they
    are judged not asked for or move to the line judged. Returns the terms on the version added by themselves.
    $RESUME_KIT_AUTO_TERMS=0 turns it off: what was added by itself comes off."""
    content = content or content_dir()
    JUDGED.pop(version, None)
    if raw_version(version, content).get("applied"):
        return []
    posting = _posting(version, content)
    if os.environ.get(SWITCH) == "0" or not posting:
        for t in on(version, content):
            terms.drop(version, t, content)
        terms.set_listed(version, AUTO, [], content)
        return []
    if skip is not None:
        terms.set_listed(version, SKIP, skip, content)
    if asked is not None:  # kept, so the build after it judges the same terms (and the model's answer is reused)
        terms.set_listed(version, READ, asked, content)
    asked = terms.listed(version, READ, content)
    off = {terms.key(t) for k in (REMOVED, SKIP) for t in terms.listed(version, k, content)}
    current = on(version, content)
    for t in current:  # skipped since it was added
        if terms.key(t) in off:
            terms.drop(version, t, content)
    current = [t for t in current if terms.key(t) not in off]
    now = {terms.key(t) for t in current}
    shown = resolve(version, content).text()
    wanted: dict[str, str] = {}
    for t in [*current, *asked_by(version, content), *asked]:
        hit = terms.find(t, content)
        if hit and (k := terms.key(hit[0])) not in off and k not in wanted and (k in now or not named(shown, hit[0])):
            wanted[k] = hit[0]
    verdict = termjudge.judge(version, sorted(wanted.values(), key=terms.key), posting, content, read=asked)
    JUDGED[version] = verdict.by
    lines = {terms.key(t): line for line, ts in terms.added(version, content).items() for t in ts}
    for k, t in wanted.items():
        line = verdict.lines.get(t)
        if k in now and line != lines.get(k):
            terms.drop(version, t, content)
            terms.set_listed(version, AUTO, [x for x in terms.listed(version, AUTO, content) if terms.key(x) != k],
                             content)
        if line and (k not in now or line != lines.get(k)):
            try:
                terms.add(version, t, line=line, content=content, auto=True)
            except ContentError:
                continue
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
    if (by := JUDGED.get(version, "")).startswith(termjudge.PATTERNS):
        result.notes.append(f"Keywords judged by {by}")
    return result
