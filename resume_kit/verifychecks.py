"""The checks of `resume verify` that need no model: what is mechanical about a built resume.

- duplicates: two skill lines, or two bullets of one role, that share most of their words (two wordings of one fact).
- repeats: one run of words (a parenthetical list, a phrase) printed in three or more lines of the page.
- terms: a Key skills term whose only backing is a fact that says it inside another word ("Kafka-compatible" backs
  "Kafka-compatible gateway", not "Kafka"), with nothing in the person's own words behind it.
- pages: the page count against the target, and how full the last page is (build.FULL).
- certs: every certification in profile.yaml on the version, and in the PDF's text when there is one.

Each returns what it found; verify.py says what it means and verifyfix.py puts right what can be.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import build
from . import terms as kit_terms
from .content import Spec
from .draft import _STOP, tokens

SAME = 0.6         # share of the shorter line's terms: two wordings of one fact (draft.Relevance.overlaps)
RUN = 4            # words in a repeated run
RUN_TERMS = 3      # of them, words that carry meaning (not stopwords)
REPEAT_LINES = 3   # lines that print one run before it reads as padding


def same_fact(a: str, b: str) -> bool:
    ta, tb = set(tokens(a)), set(tokens(b))
    return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) >= SAME


def duplicates(sections: dict[str, list[str]], texts: dict[str, str]) -> list[tuple[str, str, str]]:
    """[(section, the id kept, the later id that repeats it)] within the skills and within each role."""
    out = []
    for section, ids in sections.items():
        if section != "skills" and not section.startswith("roles."):
            continue
        for n, later in enumerate(ids):
            if first := next((i for i in ids[:n] if same_fact(texts[i], texts[later])), None):
                out.append((section, first, later))
    return out


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _grams(text: str) -> set[tuple[str, ...]]:
    w = _words(text)
    return {g for g in (tuple(w[i:i + RUN]) for i in range(len(w) - RUN + 1))
            if sum(t not in _STOP for t in g) >= RUN_TERMS}


def quote(text: str, words: tuple[str, ...]) -> str:
    """The words as the line prints them (case, hyphens and commas), or joined by spaces when not found."""
    m = re.search(r"\W+".join(re.escape(w) for w in words), text, re.IGNORECASE)
    return m.group(0) if m else " ".join(words)


def _longest(run: tuple[str, ...], grams: set[tuple[str, ...]], text: str) -> tuple[str, ...]:
    """The run grown to the longest stretch of the line that its group's grams cover."""
    w = _words(text)
    for i in range(len(w) - RUN + 1):
        if tuple(w[i:i + RUN]) == run:
            j = i + RUN
            while j < len(w) and tuple(w[j - RUN + 1:j + 1]) in grams:
                j += 1
            return tuple(w[i:j])
    return run


def repeats(lines: dict[str, str]) -> list[tuple[str, list[str]]]:
    """[(the repeated words as the first line prints them, the line keys that print them)], in page order."""
    grams = {k: _grams(t) for k, t in lines.items()}
    where: dict[tuple[str, ...], list[str]] = {}
    for k, gs in grams.items():
        for g in gs:
            where.setdefault(g, []).append(k)
    groups: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
    for g, ks in where.items():
        if len(ks) >= REPEAT_LINES:
            groups.setdefault(tuple(ks), set()).add(g)
    out = []
    for ks, gs in groups.items():
        first = lines[ks[0]]
        w = _words(first)
        start = min((i for i in range(len(w) - RUN + 1) if tuple(w[i:i + RUN]) in gs), default=0)
        run = _longest(tuple(w[start:start + RUN]), gs, first)
        out.append((quote(first, run), list(ks)))
    return out


def prints(text: str, phrase: str) -> bool:
    """The line prints the phrase's words in a row, whatever the punctuation between them."""
    return bool(re.search(r"\W+".join(re.escape(w) for w in _words(phrase)), text, re.IGNORECASE))


def _alone(text: str, term: str) -> bool:
    """The term as a word of its own: not the front or back of a hyphenated word ("Kafka-compatible")."""
    return re.search(rf"(?<![\w+#.-]){re.escape(term)}(?![\w+#]|-\w)", text, re.IGNORECASE) is not None


def glued(text: str, term: str) -> str:
    """The hyphenated word the term is only part of in the text ("Kafka-compatible"), or ""."""
    m = re.search(rf"[\w+#.]*\w-{re.escape(term)}(?![\w+#])|(?<![\w+#.-]){re.escape(term)}-\w[\w+#.-]*", text,
                  re.IGNORECASE)
    return m.group(0) if m else ""


def unbacked_terms(version: str, spec: Spec, texts: dict[str, str], content: Path) -> list[tuple[str, list[str], str]]:
    """[(term, its backing ids, the word its facts say instead)] for Key skills terms the page prints whose facts say
    them only inside another word, with nothing in the person's own words behind them."""
    line = next((s for s in spec.skills if s.startswith(f"{kit_terms.LABEL}:")), "")
    out = []
    for term in kit_terms.added(version, content):
        hit = kit_terms.find(term, content)
        if not line or not kit_terms.shown(line, kit_terms.spelled(term)) or not hit or hit[1].get("said"):
            continue
        ids = [i for i in hit[1].get("backed_by") or [] if i in texts]
        if ids and not any(_alone(texts[i], hit[0]) for i in ids) and (said := next(
                (g for i in ids if (g := glued(texts[i], hit[0]))), "")):
            out.append((hit[0], ids, said))
    return out


def pages(pdf: Path) -> tuple[int, float]:
    n = build.page_count(pdf)
    return n, build.last_page_fill(pdf, n)


def pdf_text(pdf: Path) -> str:
    return build.page_text(pdf, 1, build.page_count(pdf))


def missing_certs(spec: Spec, profile: dict, text: str = "") -> tuple[list[str], list[str]]:
    """(profile cert ids the version leaves off, cert lines the PDF's text doesn't show)."""
    off = [i for i, t in profile["certs"].items() if t not in spec.certs]
    flat = " ".join(text.split()).lower()
    unseen = [c for c in spec.certs if text and " ".join(c.split()).lower() not in flat]
    return off, unseen
