"""Guardrails: claims that must never appear on a resume, and facts that must.

Rules live in the content directory's guardrails.yaml, each with the reason it exists,
so a failing check explains itself. `build` refuses to render a version that trips one.
A rule with `since: YYYY-MM-DD` (a fact corrected that day) skips versions applied before
then: they record what was sent, so they keep checking clean. Building one is another matter:
a build is a copy about to be sent, so it's held to every rule (`reuse`), unless it's asked
to re-render the record as it was sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .content import ContentError, Spec, content_dir, load_profile, picked


@dataclass(frozen=True)
class Rule:
    id: str
    pattern: str
    why: str
    case_sensitive: bool = False
    since: str = ""

    def find(self, text: str) -> list[str]:
        flags = 0 if self.case_sensitive else re.IGNORECASE
        return [m.group(0) for m in re.finditer(self.pattern, text, flags=flags)]

    def applies(self, applied: str = "") -> bool:
        return not (self.since and applied and applied < self.since)


@dataclass(frozen=True)
class Guardrails:
    forbidden: tuple[Rule, ...] = ()
    required: tuple[Rule, ...] = ()

    def violations(self, text: str, applied: str = "", waive: tuple[str, ...] = ()) -> list[str]:
        """What `text` breaks; `applied` (YYYY-MM-DD) skips rules added after that version was sent, and
        `waive` names required rules this version leaves out on purpose (a forbidden rule is never waived)."""
        forbidden = [r for r in self.forbidden if r.applies(applied)]
        required = [r for r in self.required if r.applies(applied) and r.id not in waive]
        problems = [f"waive: {w!r} is not a required rule" for w in waive if w not in {r.id for r in self.required}]
        problems += [f"{r.id}: found {r.find(text)[:3]} ({r.why})" for r in forbidden if r.find(text)]
        problems += [f"{r.id}: missing ({r.why})" for r in required if not r.find(text)]
        return problems


def load(content: Path | None = None) -> Guardrails:
    path = (content or content_dir()) / "guardrails.yaml"
    if not path.exists():
        return Guardrails()
    data = yaml.safe_load(path.read_text()) or {}

    def rules(key: str) -> tuple[Rule, ...]:
        out = []
        for r in data.get(key, []):
            try:
                re.compile(r["pattern"])
                out.append(Rule(r["id"], r["pattern"], r["why"], bool(r.get("case_sensitive", False)),
                                str(r.get("since", ""))))
            except (KeyError, re.error) as e:
                raise ContentError(f"{path}: bad {key} rule {r.get('id', r)!r}: {e}") from None
        return tuple(out)

    return Guardrails(rules("forbidden"), rules("required"))


def _own_lines(open_source: list[str]) -> list[str]:
    """The projects that lead a line of their own ("name: ..." or "name (...): ...")."""
    return [m.group(1) for item in open_source if not item.startswith("Also:")
            if (m := re.match(r"([\w][\w.-]*)\s*[:(]", item))]


def named_twice(open_source: list[str]) -> list[str]:
    """Projects with a line of their own that an "Also:" line names again (a screener reads it as padding)."""
    also = " ".join(item for item in open_source if item.startswith("Also:"))
    return [f"named twice: {p} has its own line and is in the Also: line too" for p in _own_lines(open_source)
            if re.search(rf"(?<![\w-]){re.escape(p)}(?![\w-])", also, re.IGNORECASE)]


def _entries(text: str) -> list[str]:
    """An "Also:" line's entries: split at the commas outside parentheses."""
    out, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += {"(": 1, ")": -1}.get(c, 0)
        if c == "," and depth <= 0:
            out.append(text[start:i])
            start = i + 1
    return [e.strip() for e in [*out, text[start:]] if e.strip()]


def trim_also(open_source: list[str]) -> tuple[list[str], list[str]]:
    """The lines with each project that has a line of its own taken out of the "Also:" line (a line left with
    no entries goes too), and a note for each one taken out. Entries are only removed, never reworded. A project
    that another entry merely mentions is left for named_twice to report."""
    own = {p.lower() for p in _own_lines(open_source)}
    lines, notes = [], []
    for item in open_source:
        if not item.startswith("Also:"):
            lines.append(item)
            continue
        entries = _entries(item.removeprefix("Also:"))
        names = [m.group(0) if (m := re.match(r"[\w][\w.-]*", e)) else "" for e in entries]
        keep = [e for e, n in zip(entries, names, strict=True) if n.lower() not in own]
        if len(keep) == len(entries):
            lines.append(item)
            continue
        notes += [f"left {n} out of the Also: line: it has a line of its own" for n in names if n.lower() in own]
        if keep:
            lines.append("Also: " + ", ".join(keep))
    return lines, notes


def employer_work(profile: dict) -> dict[str, str]:
    """Open-source items that read as work done for an employer, which would print under the wrong heading: each
    id with what gave it away ("in-house", or the name of a role's employer). An id listed in
    `open_source.public` is confirmed public work and is left alone."""
    names = set()
    for role in profile["roles"]:
        head = role["org"].split(",")[0]  # "Globex Corporation (GC), Boulder, CO": the name, and the short one
        names |= {n.strip() for n in (re.sub(r"\([^)]*\)", "", head), *re.findall(r"\(([^)]*)\)", head))}
    patterns = [r"(?i:\bin[- ]house\b)", *(rf"(?<![\w-]){re.escape(n)}(?![\w-])" for n in sorted(names) if n)]
    public = set(profile["open_source"].get("public", []))
    return {i: m.group(0) for i, text in profile["open_source"]["items"].items() if i not in public
            if (m := re.search("|".join(patterns), text))}


def misfiled(spec: Spec, content: Path | None = None) -> list[str]:
    """The employer work a version picks as open source."""
    flagged = employer_work(load_profile(content))
    return [f"employer work under {spec.open_source_heading!r}: {i} says {flagged[i]!r}; move it to that role's "
            "bullets in profile.yaml, or list the id in open_source.public if the work is public"
            for i in picked(spec.version, content)["open_source"] if i in flagged]


def check(spec: Spec, content: Path | None = None, reuse: bool = False) -> list[str]:
    """What a version breaks. A version already applied with skips rules added after it was sent, unless
    `reuse`: it's about to be sent again, so every rule holds (a project named twice and employer work filed
    as open source included)."""
    applied = "" if reuse else str(spec.meta.get("applied", ""))
    problems = load(content).violations(spec.text(), applied, tuple(spec.meta.get("waive", [])))
    if reuse and spec.meta.get("removed_ids"):
        problems.append(f"unknown open_source id(s) {spec.meta['removed_ids']}: removed from the profile since it was sent")
    if applied:
        return problems
    from . import terms  # a keyword a version shows must be one the person confirmed
    problems += terms.problems(spec.version, picked(spec.version, content)["skills"], content)
    return problems + named_twice(spec.open_source) + misfiled(spec, content)
