"""A posting's boilerplate: the privacy and legal notices, equal-opportunity and accommodation text, interview-process
notes and recruiting-scam warnings written to every applicant. None of it says what the job asks, so no keyword is
added by itself from it (autoterms.py): "gender identity" in an equal-opportunity notice asks for no identity work.
The same patterns as jobwatch's boilerplate.py, kept in step by hand.

It goes by the sentence, and by the section under a heading that names such a notice. Every pattern is worded as a
notice to the person applying ("your personal data", "our Privacy Notice", "applicants with disabilities"): a
requirement that names the same subject ("experience building privacy controls for personal data") stays.
"""

from __future__ import annotations

import re

_APPLICANT = r"(?:applicants?|candidates?|candidacy|appl(?:y|ying|ication)|interview\w*|hiring|recruit\w*)"
_NOTICE = r"(?:privacy|data protection)\s+(?:notice|policy|statement)"
_PROTECTED = (r"(?:race|colou?r|religion|creed|sex|sexual orientation|gender(?: identity| expression)?|national origin|"
              r"ancestry|disability|veteran|age|marital status|pregnancy|genetic information|citizenship)")

_SENTENCE = re.compile("|".join((
    # privacy notices
    rf"\b(?:see|read|review|view|visit|consult|refer to|check out)\b[^.]{{0,60}}\b{_NOTICE}\b",
    rf"\b{_NOTICE}\b[^.]{{0,80}}\b(?:here|for more (?:information|details)|to learn)\b",
    rf"\b(?:applicant|candidate|recruit\w*)\s+(?:data\s+)?{_NOTICE}\b",
    (r"\b(?:process|collect|use|handle|store|retain)\w*\s+(?:of\s+)?your\s+(?:personal\s+(?:data|information)|"
     r"application data)\b"),
    (rf"\bby\s+(?:applying|submitting (?:your|an|this) application)\b[^.]{{0,120}}\b(?:consent|agree|acknowledge|"
     rf"{_NOTICE})"),
    # equal opportunity, accommodation and other legal notices
    r"\bequal\s+(?:employment\s+)?opportunit(?:y|ies)\b[^.]{0,40}\b(?:employer|workplace|company)\b",
    r"\b(?:is|are)\s+an?\s+(?:EEO\b|equal[- ]opportunity\b|affirmative[- ]action\b)",
    (r"\b(?:without regard to|regardless of)\b[^.]{0,80}\b(?:race|colou?r|religion|gender|sexual orientation|"
     r"national origin|veteran)\b"),
    r"\b(?:protected veterans?|veteran status|VEVRAA)\b",
    rf"\b{_PROTECTED}\b(?:[^.]{{0,60}}\b{_PROTECTED}\b){{2}}",  # three protected classes in one sentence
    rf"\bdiscriminat\w*\b[^.]{{0,120}}\b{_PROTECTED}\b",
    rf"\breasonable\s+accommodations?\b.*\b{_APPLICANT}\b",
    rf"\b{_APPLICANT}\b.*\breasonable\s+accommodations?\b",
    (r"\bif\s+(?:you\s+(?:need|require)\b[^.]{0,40}\baccommodation|(?:a\s+)?(?:reasonable\s+)?accommodation is "
     r"(?:needed|required))"),
    rf"\b(?:Americans with Disabilities Act|Civil Rights Act)\b.*\b(?:{_APPLICANT}|it is the policy)\b",
    r"\b(?:participates? in|uses?)\s+E-?Verify\b|\bE-?Verify\s+(?:employer|participa\w+|program)\b",
    r"\b(?:consider|qualified)\w*\b[^.]{0,60}\b(?:arrest|conviction|criminal)\b[^.]{0,20}\b(?:records?|histor\w+)\b",
    r"\bFair Chance\b[^.]{0,40}\b(?:Act|Ordinance|Initiative|Law)\b",
    r"\baccording to\s+EEO\b",
    # how interviews go, and warnings about scams and agencies
    r"\bwe\s+use\b[^.]{0,80}\b(?:in|make)\s+our\s+(?:hiring|recruit\w+|interview(?:ing)?)\s+process\b",
    r"^\W*as part of\s+(?:our|the|[\w'’]+)\s+(?:interview(?:ing)?|hiring|recruit\w+|application)\s+process\b",
    rf"\b(?:candidates?|applicants?)\b[^.]{{0,80}}\bon[- ]camera\b|\bon[- ]camera\b[^.]{{0,80}}\b{_APPLICANT}\b",
    r"\b(?:recruit(?:ing|ment)|hiring|job)\s+(?:scams?|fraud)\b",
    r"\bunsolicited\s+(?:resumes?|CVs?|applications?|candidates?)\b",
    r"\bwe\s+(?:will\s+)?never\s+ask\b[^.]{0,60}\b(?:pay|payment|money|fee|bank)\b",
    # the pay-transparency paragraph: a list of states and towns, none of it asked for
    r"\b(?:pay|salary)\s+range\b.{0,160}\$\s?\d",
)), re.IGNORECASE)
# A heading (a short line with nothing after it) that opens a notice: what follows goes, up to the next heading.
_SECTION = re.compile(
    rf"^\W*(?:(?:our\s+)?(?:commitment to\s+)?equal\s+(?:employment\s+)?opportunity(?:\s+(?:employer|statement))?"
    rf"|EEOC?(?:\s+statement)?|(?:(?:applicant|candidate|job applicant)\s+)?{_NOTICE}(?:\s+for\s+(?:job\s+)?"
    r"(?:applicants|candidates))?|(?:(?:reasonable|disability)\s+)?accommodations?(?:\s+(?:statement|for applicants))?"
    r"|(?:(?:our|the)\s+)?(?:interview(?:ing)?|hiring|recruit(?:ing|ment))\s+process|e-?verify|fair chance[\w ]{0,30}"
    r"|(?:recruit(?:ing|ment)|hiring|job)\s+(?:scams?|fraud)[\w ]{0,30}|legal (?:notices?|disclaimers?)"
    r"|[\w ]{0,50}\b(?:collection|processing|use) of your personal (?:data|information))\W*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*•·▪◦‣–]|\d+[.)])\s*")
_END = re.compile(r"(?<=[.!?])\s+(?=[\"“(]?[A-Z])")


def _heading(line: str) -> bool:
    s = line.strip()
    return bool(s) and not _BULLET.match(s) and len(s) < 70 and len(s.split()) <= 8 and \
        (s.endswith(":") or s.isupper() or not re.search(r"[.,;!?]$", s))


def _split(description: str) -> tuple[str, list[str]]:
    """(the posting without its boilerplate, what was taken out)."""
    kept, gone, inside = [], [], False
    for line in description.splitlines():
        if not _BULLET.match(line) and _SECTION.match(line.strip().lstrip("# ")):  # however long that heading is
            inside = True
        elif _heading(line):
            inside = False
        if inside and line.strip():
            gone.append(line.strip())
            continue
        parts = _END.split(line)
        stay = [p for p in parts if not _SENTENCE.search(p)]
        if len(stay) == len(parts):
            kept.append(line)
            continue
        gone += [p.strip() for p in parts if _SENTENCE.search(p)]
        if stay:
            kept.append(" ".join(stay))
    return "\n".join(kept), gone


def strip(description: str) -> str:
    """The posting without its boilerplate; its other lines as they were."""
    return _split(description)[0]
