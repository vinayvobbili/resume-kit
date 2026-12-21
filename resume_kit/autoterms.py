"""Confirmed keywords a posting asks for go on its version by themselves.

Only terms in terms.yaml (the person confirmed them) are ever added, and only when a model (else the patterns)
judges that the posting asks for one in its own sense (termjudge.py). A limited one (a personal project, coursework,
familiarity: termlimits.py) stays click-to-add. They go on the version's key skills line (terms.py): every one of the
posting's must-haves, then what it names most while the line has fewer than terms.CAP. A version keeps, as its own keys: `auto_terms` (added
by themselves), `removed_terms` (the person took them off: they stay off), `skip_terms` (what a tool such as jobwatch
says to leave off here: ignored or a real gap) and `must_terms` (what the posting requires).

A build that misses its page target or a fact check with them takes them off one at a time, the last on the line
first (`build_fitting`). A version applied with is never changed.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from . import boilerplate, termjudge, terms, versionfile
from .build import BuildError, BuildResult
from .content import content_dir, raw_version
from .termjudge import named

AUTO, REMOVED, SKIP, READ, MUST = "auto_terms", "removed_terms", "skip_terms", "read_terms", "must_terms"
SAID = "Keywords added by themselves: "
JUDGED: dict[str, str] = {}  # {version: who judged its keywords last, in this process} (termjudge.Verdict.by)
HELD: dict[str, dict[str, str]] = {}  # {version: {term: limit}} left off for its limit, as JUDGED
LEFT: dict[str, list[str]] = {}  # {version: terms asked for that the line had no room for}, as JUDGED
HELD_SAID = "Limited keywords left for you to add (`resume add-term`): "
LEFT_SAID = f"Keywords left off, the {terms.LABEL} line holds {terms.CAP}: "
SWITCH = "RESUME_KIT_AUTO_TERMS"  # "0" turns adding by itself off


def asked_by(version: str, content: Path | None = None) -> list[str]:
    """The confirmed terms the version's posting names outside its notices; [] when it has no posting."""
    content = content or content_dir()
    text = boilerplate.strip(terms.posting_text(version, content))
    return [t for t in terms.load(content) if named(text, t)] if text else []


def on(version: str, content: Path | None = None) -> list[str]:
    """The terms on the version that were added by themselves, in the line's order."""
    content = content or content_dir()
    auto = {terms.key(t) for t in terms.listed(version, AUTO, content)}
    return [t for t in terms.added(version, content) if terms.key(t) in auto]


def add(version: str, asked: list[str] | None = None, skip: list[str] | None = None,
        content: Path | None = None, must: list[str] | None = None) -> list[str]:
    """Put each confirmed term the posting asks for on the version's key skills line, unless its resume says it
    elsewhere, the person took it off, or it is to be skipped (`skip`); the line takes terms.CAP, the person's own
    adds counted first, and only a must-have goes past it. The terms judged are what the posting names outside its notices, those of `asked` (a tool's
    reading of the posting) and those already added by themselves. `must`: those a tool says the posting requires.
    None for asked, skip or must keeps what was said before. Returns the terms on the version added by themselves.
    $RESUME_KIT_AUTO_TERMS=0 turns it off: what was added by itself comes off. A version that still keeps its terms
    on other skills lines moves to the one line either way."""
    content = content or content_dir()
    for said in (JUDGED, HELD, LEFT):
        said.pop(version, None)
    if raw_version(version, content).get("applied"):
        return []
    if skip is not None:  # a term already on the version's skip list stays: the person may have put it there
        have = {terms.key(t) for t in skip}
        skip = [*skip, *(t for t in terms.listed(version, SKIP, content) if terms.key(t) not in have)]
    for name, value in ((SKIP, skip), (READ, asked), (MUST, must)):  # kept, so the next build judges the same
        if value is not None:
            terms.set_listed(version, name, value, content)
    terms.migrate(version, content)
    posting = terms.posting_text(version, content)
    current = on(version, content)
    mine = {terms.key(t) for t in current}
    own = [t for t in terms.added(version, content) if terms.key(t) not in mine]
    if os.environ.get(SWITCH) == "0" or not posting:
        terms.put(version, own, content)
        terms.set_listed(version, AUTO, [], content)
        return []
    asked = terms.listed(version, READ, content)
    off = {terms.key(t) for k in (REMOVED, SKIP) for t in terms.listed(version, k, content)}
    off |= {terms.key(t) for t in own}
    text = terms.elsewhere(version, content)
    wanted: dict[str, str] = {}
    for t in [*current, *asked_by(version, content), *asked]:
        hit = terms.find(t, content)
        if hit and (k := terms.key(hit[0])) not in off and k not in wanted and not named(text, hit[0]):
            wanted[k] = hit[0]
    verdict = termjudge.judge(sorted(wanted.values(), key=terms.key), posting, content, read=asked)
    JUDGED[version], HELD[version] = verdict.by, verdict.held
    have = {terms.key(t) for t in terms.listed(version, MUST, content)}
    terms.set_listed(version, MUST, [*terms.listed(version, MUST, content),
                                     *(t for t in verdict.must if terms.key(t) not in have)], content)
    ranked = terms.rank(version, verdict.asked, content)
    must = {terms.key(t) for t in terms.listed(version, MUST, content)}  # what the posting requires goes on, full or not
    required = [t for t in ranked if terms.key(t) in must]
    others = [t for t in ranked if terms.key(t) not in must]
    fit = max(0, terms.MAX - len(own))  # must-haves go past CAP, but not past MAX
    required, over = required[:fit], required[fit:]
    room = max(0, terms.CAP - len(own) - len(required))
    chosen, LEFT[version] = [*required, *others[:room]], [*over, *others[room:]]
    terms.put(version, terms.rank(version, [*own, *chosen], content), content)
    terms.set_listed(version, AUTO, chosen, content)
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
        versionfile.write_version(path, before)
    if error:
        raise error
    if left := on(version, content):
        result.notes.append(SAID + "; ".join(left))
    if held := HELD.get(version):
        result.notes.append(HELD_SAID + "; ".join(f"{t} ({why})" for t, why in held.items()))
    if over := LEFT.get(version):
        result.notes.append(LEFT_SAID + "; ".join(over))
    if (by := JUDGED.get(version, "")).startswith(termjudge.PATTERNS):
        result.notes.append(f"Keywords judged by {by}")
    return result
