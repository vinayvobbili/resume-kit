"""Coverage-aware drafting: a fact that prints posting terms the draft doesn't show yet ranks higher.

The picker (draft.py) orders facts by how much of the posting's wording each shares. This adds, to that score, the
weight of the posting's ATS terms (atsterms.py) that the fact's own words print and no fact picked so far does. It
never writes or rewords anything: a term no fact prints stays uncovered, and one a guardrail marks as not true of
you (a rule that matches the term itself) is never counted or chased. The boost only reorders candidates for the
slots the version already has, so its shape (and page count) holds; a fact much longer than the lines it would
replace gets no boost.

The Key skills line carries only terms no picked fact prints, and only ones you confirmed (terms.yaml), up to terms.CAP.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import terms as kit_terms
from .atsterms import WEIGHT, Term, percent, prints, weight
from .facts import Rule

COVER_W = 4.0   # a fact printing every term's weight once would gain this much; relevance runs 0 to 1
LONG = 1.25     # a fact longer than this times the lines it competes with gets no boost (the page budget)


def gap_rule(term: Term, rails: tuple[Rule, ...]) -> tuple[str, Term]:
    """(the id of the guardrail rule that forbids every name of the term, else '', the term without the names a rule
    forbids): "AWS / Azure" loses AWS and is still answered by Azure, "Kubernetes" is a real gap."""
    hit = {n: r.id for n in term.names() for r in rails if r.find(n)}
    left = replace(term, off=(*term.off, *hit))
    return ("" if left.names() else next(iter(hit.values()), ""), left)


class Cover:
    """What each fact prints of the posting's usable terms, and which of them the picks so far show."""

    def __init__(self, terms: list[Term], facts: dict[str, str], rails: tuple[Rule, ...] = ()):
        read = [(t, *gap_rule(t, rails)) for t in terms]
        self.gaps = {t.term: g for t, g, _ in read if g}
        self.terms = [left for _, g, left in read if not g]
        self.total = weight(terms) or 1
        self.printed = {i: [t for t in self.terms if prints(text, t)] for i, text in facts.items()}
        self.shown: set[str] = set()

    def boost(self, fact: str) -> float:
        new = [t for t in self.printed.get(fact, []) if t.term not in self.shown]
        return COVER_W * weight(new) / self.total

    def take(self, fact: str) -> None:
        self.shown.update(t.term for t in self.printed.get(fact, []))


@dataclass
class Report:
    terms: list[Term]
    covered: dict[str, list[str]]       # term -> ids of the picked facts that print it
    uncovered: dict[str, str]           # term -> why
    line: list[str]                     # terms for the Key skills line: every must-have, then others up to terms.CAP
    before: int | None = None           # ATS % with the relevance-only picks
    after: int | None = None            # with the coverage-aware picks
    with_line: int | None = None        # and with the Key skills line
    swapped: dict[str, list[str]] = field(default_factory=dict)  # section -> ids the coverage step swapped in

    def lines(self) -> list[str]:
        if not self.terms:
            return []
        out = [(f"  ATS terms: {len(self.terms)} read from the posting; coverage {self.before}% by relevance alone, "
                f"{self.after}% after the coverage step, {self.with_line}% with the {kit_terms.LABEL} line")]
        for section, ids in self.swapped.items():
            out.append(f"  coverage swapped in ({section}): {', '.join(ids)}")
        if self.covered:
            out.append("  covered by: " + "; ".join(f"{t} <- {', '.join(ids)}" for t, ids in self.covered.items()))
        if self.line:
            out.append(f"  {kit_terms.LABEL} line (confirmed terms no picked fact prints): {', '.join(self.line)}")
        if self.uncovered:
            out.append("  uncovered: " + "; ".join(f"{t} ({why})" for t, why in self.uncovered.items()))
        return out


def report(terms: list[Term], cover: Cover, picked: dict[str, str], pool: dict[str, str], before_text: str,
           after_text: str, content, swapped: dict[str, list[str]], left_out: set[str] = frozenset()) -> Report:
    """Which picked fact covers each term, why each other term isn't, and the three coverage figures. `picked`:
    id -> text of every fact on the draft; `pool`: every fact; the texts are the resume's before and after;
    `left_out`: skill lines judged not to belong on this posting's resume."""
    covered = {t.term: [i for i, text in picked.items() if prints(text, t)] for t in cover.terms}
    covered = {t: ids for t, ids in covered.items() if ids}
    rest = [t for t in cover.terms if t.term not in covered]
    confirmed = [t for t in rest if kit_terms.find(t.term, content)]
    ranked = sorted(confirmed, key=lambda t: (-WEIGHT[t.kind], t.term.lower()))
    # The same rule as autoterms.add: must-haves pass the cap, up to MAX; the cap limits the rest.
    musts = [t.term for t in ranked if t.kind == "must"][:kit_terms.MAX]
    line = musts + [t.term for t in ranked if t.kind != "must"][:max(0, kit_terms.CAP - len(musts))]
    uncovered: dict[str, str] = {t: f"guardrail gap: {g}" for t, g in cover.gaps.items()}
    for t in rest:
        if t.term in line:
            continue
        if t in confirmed:
            uncovered[t.term] = f"cap reached: the {kit_terms.LABEL} line holds {kit_terms.CAP} (must-haves excepted)"
        elif ids := [i for i, text in pool.items() if prints(text, t)]:
            why = ("its skill line was judged off this posting" if all(i in left_out for i in ids)
                   else "the page budget has no room")
            uncovered[t.term] = f"not picked: {ids[0]} prints it, but {why}"
        else:
            uncovered[t.term] = "no fact prints it"
    with_line = f"{after_text}\n{kit_terms.line(line)}"
    return Report(terms, covered, uncovered, line, percent(before_text, terms), percent(after_text, terms),
                  percent(with_line, terms), swapped)
