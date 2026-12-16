"""A posting's ATS terms: the words a screener searches the resume for, each a must-have, a nice-to-have or just
mentioned (a must counts for twice a nice-to-have, as in jobwatch's `jobwatch ats`).

A tool that already read the posting passes its terms to `resume draft --terms FILE`: a JSON list of terms (strings or
{term, kind, aliases, pattern}), or what `jobwatch ats KEY --format json` prints (its found and missing lists). Without a
file the posting is read here, plainly: the terms in terms.yaml it names, the tools and acronyms it writes, and its
phrases that your facts also print, the requirement lines first.

A term is found in a text as a whole word, any case, as the ATS check matches it (`pattern`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import boilerplate, termlimits
from .content import ContentError

KINDS = ("must", "nice", "mentioned")
WEIGHT = {"must": 2, "nice": 1, "mentioned": 1}
MOST = 30  # terms read from one posting

_MUST = re.compile(r"requirement|qualification|must|you have|you.ll bring|you bring|looking for|minimum|basic|"
                   r"what we.re looking|who you are|responsibilit", re.IGNORECASE)
_NICE = re.compile(r"nice to have|preferred|bonus|a plus|good to have|desirable|ideal|extra", re.IGNORECASE)
_TOOLISH = re.compile(r"(?<![\w.])(?:[A-Z][A-Z0-9]{1,5}|[A-Za-z][A-Za-z0-9]*(?:\+\+|#)|[A-Z][a-z]+[A-Z][A-Za-z0-9]*"
                      r"|[A-Za-z][A-Za-z0-9]*\.(?:js|JS|NET))(?![\w+#])")
_LIST = re.compile(r"\s*(?:/|,|\band\b|\bor\b)\s*", re.IGNORECASE)  # "A and B", "A / B": any one answers it
# Capitalized or shouted words that are no tool.
_LOUD = {"us", "usa", "uk", "eu", "eeo", "hr", "it", "ok", "pto", "and", "the", "for", "our", "you", "we", "are", "not",
         "all", "new", "job", "full", "time", "pm", "am", "ceo", "cto", "cfo", "vp", "inc", "llc", "ltd", "etc", "faq",
         "url", "usd", "phd", "bs", "ms", "ba", "mba"}


@dataclass(frozen=True)
class Term:
    term: str
    kind: str = "mentioned"
    aliases: tuple[str, ...] = ()
    off: tuple[str, ...] = ()  # names a guardrail forbids (coverage.py): they answer nothing
    regex: str = ""            # the reading tool's own pattern (jobwatch's catalog: plurals, "K8s"); case-insensitive

    def names(self) -> list[str]:
        """What answers the term: its own words, its aliases, and, for a list ("RAG and vector search"), each item."""
        items = [p.strip() for p in _LIST.split(self.term) if len(p.strip()) > 1]
        names = dict.fromkeys([self.term, *self.aliases, *(items if len(items) > 1 else [])])
        return [n for n in names if n not in self.off]


def pattern(term: str) -> re.Pattern:
    """The term as a whole word, so "Go" doesn't match "Google" and "C" doesn't match "CI"."""
    return re.compile(rf"(?<![\w+#.]){re.escape(term)}(?![\w+#])", re.IGNORECASE)


def prints(text: str, term: Term) -> bool:
    """The text shows the term (or an alias) the way the ATS check matches it."""
    if term.regex and not term.off and _compiled(term.regex).search(text):  # a guardrail's `off` names bar it
        return True
    return any(pattern(n).search(text) for n in term.names())


def _compiled(regex: str) -> re.Pattern:
    try:
        return re.compile(regex, re.IGNORECASE)
    except re.error:
        return re.compile(r"(?!)")  # a pattern that can't be read answers nothing; the names still do


def weight(terms: list[Term]) -> int:
    return sum(WEIGHT[t.kind] for t in terms)


def percent(text: str, terms: list[Term]) -> int | None:
    """The share of the terms' weight the text shows, 0 to 100; None without terms."""
    total = weight(terms)
    return round(100 * weight([t for t in terms if prints(text, t)]) / total) if total else None


def _row(row: object) -> Term | None:
    if isinstance(row, str):
        return Term(row.strip()) if row.strip() else None
    if isinstance(row, dict) and str(row.get("term", "")).strip():
        kind = str(row.get("kind") or "mentioned")
        return Term(str(row["term"]).strip(), kind if kind in KINDS else "mentioned",
                    tuple(str(a) for a in row.get("aliases") or []), regex=str(row.get("pattern") or ""))
    return None


def load(path: Path) -> list[Term]:
    """Terms from a JSON file (see the module's docstring). ContentError when it isn't one."""
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ContentError(f"{path}: not a JSON file of terms ({e})") from None
    if isinstance(data, dict):  # `jobwatch ats --format json`: the terms it found and the ones it didn't
        data = [*(data.get("found") or []), *(data.get("missing") or [])]
    if not isinstance(data, list):
        raise ContentError(f"{path}: expected a JSON list of terms, or jobwatch ats's result")
    rows = [t for r in data if (t := _row(r))]
    if not rows:
        raise ContentError(f"{path}: no terms in it")
    return list({t.term.lower(): t for t in rows}.values())[:MOST]


def _kinds(text: str) -> list[tuple[str, str]]:
    """[(line, kind)] with the kind of the section each line sits in (a heading says it)."""
    out, mode = [], "mentioned"
    for line in text.splitlines():
        if boilerplate._heading(line):
            mode = "nice" if _NICE.search(line) else "must" if _MUST.search(line) else "mentioned"
        else:
            out.append((line, mode))
    return out


def extract(posting: str, facts: dict[str, str], confirmed: list[str] = ()) -> list[Term]:
    """The posting's terms read plainly: the confirmed terms it names, the tools and acronyms it writes, and its
    words and two-word phrases that some fact prints too; the requirement lines' first, then by how often."""
    from .draft import _STOP  # draft imports this module

    text = boilerplate.strip(posting)
    lines = _kinds(text)
    found: dict[str, tuple[str, int]] = {}  # lowercase term -> (as written, count)

    def see(term: str, count: int) -> None:
        found.setdefault(term.lower(), (term, count))

    for t in confirmed:
        if n := termlimits.times(text, t):
            see(t, n)
    for tool in _TOOLISH.findall(text):
        if tool.lower() not in _LOUD and tool.lower() not in _STOP:
            see(tool, len(pattern(tool).findall(text)))
    known = " ".join(facts.values()).lower()
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9+#./-]*[A-Za-z0-9+#]", text)]
    for size in (2, 1):
        for i in range(len(words) - size + 1):
            gram = words[i:i + size]
            if any(w.lower() in _STOP or len(w) < 3 for w in gram):
                continue
            phrase = " ".join(gram)
            if re.search(rf"(?<![\w]){re.escape(phrase.lower())}(?![\w])", known):
                see(phrase, len(pattern(phrase).findall(text)))
    # A phrase inside a longer found one ("learning" in "machine learning") is not a term of its own.
    longer = [t for t in found if " " in t]
    for t in [t for t in found if " " not in t and any(re.search(rf"\b{re.escape(t)}\b", g) for g in longer)]:
        del found[t]
    rows = []
    for term, _ in found.values():
        kinds = {kind for line, kind in lines if pattern(term).search(line)}
        rows.append(Term(term, "must" if "must" in kinds else "nice" if "nice" in kinds else "mentioned"))
    rows.sort(key=lambda t: (KINDS.index(t.kind), -found[t.term.lower()][1], t.term.lower()))
    return rows[:MOST]
