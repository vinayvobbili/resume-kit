"""Whether a confirmed keyword is limited: true of the person only as a personal project or proof of concept, as
coursework, or as familiarity. The key skills line prints the keyword alone, so the limit would be lost: a limited keyword
is never added by itself (autoterms.py). A person can still add it.

Where the limit comes from, first that says: the entry's own `limit:` in terms.yaml (set by hand or with
`resume add-term --limit`); what the model judge last said of the term's words and backing facts (termjudge.py, kept
in the cache, never written to terms.yaml); else the patterns here, which lean to calling it limited. `auto: true` on
the entry lets it be added by itself whatever its limit.
"""

from __future__ import annotations

import hashlib
import json
import re

from . import score

PERSONAL, POC, COURSE, FAMILIAR, CERT = ("personal project", "proof of concept", "coursework only", "familiarity only",
                                         "certification only")
# the fallback when no model judged: how words say something is limited
_MARKS = {
    PERSONAL: r"\b(?:personal|side|hobby|pet|weekend)[- ](?:project|use)s?\b|\bhome[- ]?lab\b|\bhobby\b|"
              r"\bin my (?:own|spare|free) time\b",
    POC: r"\bproofs?[- ]of[- ]concept\b|\bpocs?\b|\bprototyp\w*|\b(?:never|not)\b[^.;]{0,30}\bproduction\b",
    COURSE: r"\bcourse ?work\b|\b(?:online|university|college|training) (?:course|class)e?s?\b|\bboot ?camp\b|"
            r"\btutorials?\b|\b(?:took|completed|finished) [^.;]{0,30}\bcourses?\b",
    FAMILIAR: r"\bfamiliar(?:ity)?\b|\b(?:some|limited|brief|basic) (?:exposure|knowledge|understanding|experience)\b|"
              r"\bexposure to\b|^\s*exposure\b|\b(?:currently|still) learning\b|^\s*learning\s*:|\bself[- ]study|"
              r"\bstudying\b|\bdabbl\w+|\bbeginner\b|\bexperiment(?:ed|ing) with\b",
    CERT: r"\bcertification (?:study|only|prep)\b",
}
_NOT_WORK = {"personal or open-source project": PERSONAL, "certification": CERT}
WORK = "work"


def _loose(text: str) -> str:
    return " ".join(re.sub(r"[-–—_/]+", " ", text.lower()).split())


def times(text: str, term: str) -> int:
    """How often the text names the term: whole words, whatever its case, hyphens, or a plural on either side."""
    words = _loose(term).split()
    if not words:
        return 0
    last = words[-1]
    if len(last) > 3 and last.endswith("s") and not last.endswith(("ss", "is", "us")):
        last = last[:-1]
    body = r"\s".join([*map(re.escape, words[:-1]), re.escape(last)])
    return len(re.findall(rf"(?<![\w+#]){body}(?:e?s)?(?![\w+#])", _loose(text)))


def named(text: str, term: str) -> bool:
    """The text names the term (see times)."""
    return times(text, term) > 0


def marks(text: str) -> list[str]:
    """The kinds of limit the words state."""
    return [kind for kind, rx in _MARKS.items() if re.search(rx, text, re.IGNORECASE)]


def work(profile: dict) -> list[str]:
    """What was done at work: every role's bullets."""
    return [str(t) for role in profile["roles"] for t in role["bullets"].values()]


def backing(entry: dict, profile: dict) -> list[tuple[str, str]]:
    """[(where it is from, text)] of the facts that back the entry."""
    groups = [("skills line", profile["skills"]), *((WORK, r["bullets"]) for r in profile["roles"]),
              ("personal or open-source project", profile["open_source"]["items"]),
              ("certification", profile["certs"]), ("about", profile.get("about") or {})]
    facts = {i: (where, str(t)) for where, items in groups for i, t in items.items()}
    return [facts[i] for i in map(str, entry.get("backed_by") or []) if i in facts]


def by_pattern(term: str, entry: dict, profile: dict) -> str:
    """The term's limit as the patterns read it, "" for none: a work bullet naming it without a limit clears it, else
    a limit in the person's words, else (no backing work bullet) one in the backing facts, or backing that is only
    projects or certificates."""
    if any(named(t, term) and not marks(t) for t in work(profile)):
        return ""
    if said := marks(str(entry.get("said") or "")):
        return said[0]
    facts = backing(entry, profile)
    if any(where == WORK and not marks(t) for where, t in facts):
        return ""
    if found := [m for _, t in facts for m in marks(t)]:
        return found[0]
    if facts and all(where in _NOT_WORK for where, _ in facts):
        return _NOT_WORK[facts[0][0]]
    return ""


def _cache(term: str, entry: dict, profile: dict):
    text = json.dumps([" ".join(term.split()).lower(), str(entry.get("said") or ""), sorted(backing(entry, profile))])
    return score.CACHE / "term-limits" / f"{hashlib.sha256(text.encode()).hexdigest()[:24]}.txt"


def remember(term: str, entry: dict, profile: dict, limit: str) -> None:
    """Keep what a model judged of the term, for what only reads it (`add-term`, `plan-terms`)."""
    path = _cache(term, entry, profile)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(limit, encoding="utf-8")
    except OSError:
        pass  # the patterns answer until it is judged again


def limit_of(term: str, entry: dict, profile: dict) -> str:
    """The term's limit in a few words, "" when it has none."""
    if own := " ".join(str(entry.get("limit") or "").split()):
        return own
    try:
        return _cache(term, entry, profile).read_text(encoding="utf-8")
    except OSError:
        return by_pattern(term, entry, profile)
