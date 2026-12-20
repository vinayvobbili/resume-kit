"""Where a version's headline and summary come from, and whether they fit its posting.

The headline and summary are the only free text on a resume: every other line is a fact picked from profile.yaml.
`resume draft` used to leave them as the parent version's, and the parent is the version that reads most like the
posting, which is often one tailored for another employer's different role: its headline and summary then went out
under this job's name. Now a draft starts from a general version's wording (one written for no posting, such as
base.yaml: the closest such one to the posting), and records that in the version's own `wording:` block, with a
fingerprint of the text it wrote:

    wording:
      source: general        # general: copied from `from`; model: written for this posting by `by`; person
      from: base
      digest: 3f2a9c01d4be   # of the headline and summary as written; a later edit by hand makes them the person's
      reviewed: 2026-03-02   # the person read them and said they fit this job

`state` reads that back: `ready` is true when the wording was written for this posting (by the person, or by a model
and checked) or the person reviewed it; otherwise `why` says plainly whose wording it is. `fit` checks a proposed
headline and summary against the confirmed facts before `set` writes it: the fact guardrails, each claim traced to a
fact (resume trace), no seniority word nobody's facts or titles show, and a headline that leads with a title the
person has held or already uses. `wording:` is the version's own: a version drafted from this one starts without it.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
from datetime import date
from pathlib import Path

import yaml

from . import facts, trace
from .content import ContentError, _read, content_dir, list_versions, load_profile, raw_version, resolve, set_own

KEY = "wording"
SOURCES = ("general", "model", "person", "inherited")
# What keeps the top of the page readable (10 pt across 7.5 inches). Wording a model wrote is held to these; a
# person's own gets a note.
HEADLINE_MAX = 100   # characters: one line, with room for capitals
HEADLINE_PARTS = 3   # the title and two focus areas
SUMMARY_MAX = 500    # characters: about four lines
# Words that claim a rank or a title. A written headline or summary may use one only when a fact or a title shows it.
SENIORITY = ("staff", "principal", "senior", "lead", "head", "director", "vp", "chief", "manager", "architect",
             "distinguished", "fellow", "executive", "founder", "cto", "ciso")
_PARTS = re.compile(r"\s*[•|]\s*")


def digest(headline: str, summary: str) -> str:
    text = " ".join(str(headline or "").split()) + "\n" + " ".join(str(summary or "").split())
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _own(name: str, content: Path) -> dict:
    return _read(content / "variants" / f"{name}.yaml")


def setter(name: str, content: Path) -> str:
    """The version in the `extends:` chain whose own file sets the headline (the version itself first)."""
    cur, seen = name, set()
    while cur and cur not in seen:
        seen.add(cur)
        own = _own(cur, content)
        if own.get("headline") or own.get("summary"):
            return cur
        cur = own.get("extends")
    return name


def general(content: Path | None = None, exclude: str = "") -> list[str]:
    """Versions written for no posting and never sent (base.yaml and the like), whose headline is their own: where
    neutral wording comes from. One that inherits it carries the wording of the version it extends, maybe a job's."""
    content = content or content_dir()
    return [v for v in list_versions(content) if v != exclude and is_general(v, content)]


def is_general(name: str, content: Path) -> bool:
    """See `general`. A version that can't be read (a broken `extends:`) is not one, and stops no other."""
    try:
        if setter(name, content) != name:
            return False
        raw = raw_version(name, content)
    except ContentError:
        return False
    return not raw.get("posting") and not raw.get("applied") and bool(raw.get("headline") and raw.get("summary"))


def titles(content: Path | None = None) -> list[str]:
    """The titles a written headline may lead with: each role's title in profile.yaml, and the first part of each
    general version's headline (the person wrote those)."""
    content = content or content_dir()
    out = [str(r["title"]).strip() for r in load_profile(content)["roles"]]
    for v in general(content):
        out.append(_PARTS.split(str(raw_version(v, content)["headline"]).strip())[0].strip())
    seen, keep = set(), []
    for t in out:
        if t and t.lower() not in seen:
            seen.add(t.lower())
            keep.append(t)
    return keep


def state(name: str, content: Path | None = None) -> dict:
    """{version, headline, summary, source, from, from_title, by, reviewed, ready, applied, why} of a version's
    headline and summary. source: person (its own file sets them and no tool wrote them), model, general (copied from
    a version written for no posting) or inherited (through `extends:`, from a version written for another posting)."""
    content = content or content_dir()
    raw, own = raw_version(name, content), _own(name, content)
    meta = own.get(KEY) if isinstance(own.get(KEY), dict) else {}
    headline, summary = str(raw.get("headline") or ""), str(raw.get("summary") or "")
    now = digest(headline, summary)
    same = meta.get("digest") == now
    by = ""
    if own.get("headline") or own.get("summary"):
        source, origin = (meta.get("source"), meta.get("from") or "") if same and meta.get("source") in SOURCES \
            else ("person", "")
        if source == "inherited":  # a copy a tool wrote of an ancestor's text
            source = "general" if origin and not raw_version(origin, content).get("posting") else "inherited"
        by = str(meta.get("by") or "") if source == "model" else ""
    else:
        origin = setter(name, content)
        source = "general" if origin == name or not raw_version(origin, content).get("posting") else "inherited"
    try:
        from_title = str(raw_version(origin, content).get("title") or origin) if origin else ""
    except ContentError:  # the version it was copied from is gone
        from_title = origin
    reviewed = str(meta.get("reviewed") or "") if same else ""
    ready = source in ("person", "model") or bool(reviewed)
    if reviewed:
        why = f"You read them and said they fit this job ({reviewed})."
    elif source == "person":
        why = "Written or edited for this version by you."
    elif source == "model":
        why = f"Written for this posting{f' by {by}' if by else ''} from your confirmed facts, and checked against them."
    elif source == "general":
        why = (f"Your general resume's ({from_title}), not written for this posting: read them, then approve or edit "
               "them before you send it.")
    else:
        why = (f"Written for another job, {from_title} ({origin}), and inherited unchanged: read them, then approve or "
               "edit them before you send it.")
    return {"version": name, "headline": headline, "summary": summary, "source": source, "from": origin,
            "from_title": from_title, "by": by, "reviewed": reviewed, "ready": ready,
            "applied": str(raw.get("applied") or ""), "why": why}


def _with(spec, headline: str, summary: str):
    return dataclasses.replace(spec, headline=headline, summary=summary)


def _profile_text(content: Path) -> str:
    return " ".join(text for _, text in trace._strings(load_profile(content), "")).lower()


def too_long(headline: str, summary: str) -> list[str]:
    """What makes the top of the page busy: a headline past one line or three parts, a summary past four lines."""
    out = []
    if len(headline) > HEADLINE_MAX:
        out.append(f"the headline is {len(headline)} characters and would wrap; keep it under {HEADLINE_MAX}")
    if (n := len([p for p in _PARTS.split(headline) if p])) > HEADLINE_PARTS:
        out.append(f"the headline has {n} parts; keep it to {HEADLINE_PARTS} (the title and "
                   f"{HEADLINE_PARTS - 1} focus areas)")
    if len(summary) > SUMMARY_MAX:
        out.append(f"the summary is {len(summary)} characters, over about four lines; keep it under {SUMMARY_MAX}")
    return out


def fit(name: str, headline: str, summary: str, content: Path | None = None, strict: bool = True) -> tuple[list, list]:
    """(problems, notes) of a proposed headline and summary for a version. Problems: what a fact guardrail forbids
    (or misses) that the current wording didn't, an empty text, and with `strict` (wording a model wrote) a headline
    or summary too long for the page (too_long), a claim no fact backs, a rank word no fact or title shows, or a
    headline that leads with a title the person never held or used (see `titles`). Without `strict` (the person's own
    words) those come back as notes to look at."""
    content = content or content_dir()
    headline, summary = " ".join(str(headline or "").split()), " ".join(str(summary or "").split())
    problems: list[str] = []
    if not headline or not summary:
        return ["both a headline and a summary are needed"], []
    spec = resolve(name, content)
    before = set(facts.check(spec, content))
    problems += [p for p in facts.check(_with(spec, headline, summary), content) if p not in before]
    notes: list[str] = too_long(headline, summary)
    allowed = titles(content)
    lead = _PARTS.split(headline)[0].strip()
    if lead.lower() not in {t.lower() for t in allowed}:
        notes.append(f"the headline leads with {lead!r}, which is no title you held or already use "
                     f"({'; '.join(allowed)})")
    known = _profile_text(content) + " " + " ".join(allowed).lower()
    text = f"{headline} {summary}".lower()
    for word in SENIORITY:
        if re.search(rf"\b{word}\b", text) and not re.search(rf"\b{word}\b", known):
            notes.append(f"{word!r} claims a rank no fact or title of yours shows")
    for t in trace.trace_claims(trace.claims(_with(spec, headline, summary)), content):
        if t.flagged:
            notes.append(f"no fact backs [{t.where}] {t.claim!r}"
                         + (f" (in no fact: {', '.join(t.unbacked)})" if t.unbacked else ""))
    return (problems + notes, []) if strict else (problems, notes)


def _writable(name: str, content: Path) -> dict:
    own = _own(name, content)
    if own.get("applied"):
        raise ContentError(f"{name} was applied with on {own['applied']}: it is a record of what was sent, so its "
                           "headline and summary stay as they are")
    return own


def set_wording(name: str, headline: str, summary: str, by: str = "", content: Path | None = None) -> dict:
    """Write a checked headline and summary into the version's own file (see `fit`): `by` names the model that wrote
    them; empty means the person did (their own words: only the guardrails can refuse them). ContentError with the
    problems when they don't pass. Returns {**state, notes}."""
    content = content or content_dir()
    _writable(name, content)
    # the headline keeps its spacing ("Title  •  Focus" is set that way on purpose); the summary is one paragraph
    headline, summary = " ".join(str(headline or "").splitlines()).strip(), " ".join(str(summary or "").split())
    problems, notes = fit(name, headline, summary, content, strict=bool(by))
    if problems:
        raise ContentError("the headline and summary don't pass:\n  " + "\n  ".join(problems))
    meta = {"source": "model", "by": by, "digest": digest(headline, summary)} if by else None
    set_own(content / "variants" / f"{name}.yaml", {"headline": headline, "summary": summary, KEY: meta})
    return {**state(name, content), "notes": notes}


def review(name: str, content: Path | None = None, today: date | None = None) -> dict:
    """Record that the person read the version's headline and summary as they are now and said they fit the job."""
    content = content or content_dir()
    own = _writable(name, content)
    now = state(name, content)
    meta = dict(own.get(KEY) or {}) if isinstance(own.get(KEY), dict) else {}
    meta.update(source=now["source"], **({"from": now["from"]} if now["from"] else {}),
                digest=digest(now["headline"], now["summary"]), reviewed=(today or date.today()).isoformat())
    set_own(content / "variants" / f"{name}.yaml", {KEY: meta})
    return state(name, content)


def closest_general(posting: str, content: Path, exclude: str = "") -> str | None:
    """The general version (see `general`) whose headline and summary share the most of the posting's terms; base on a
    tie, and None when there is none."""
    from .draft import tokens

    post = set(tokens(posting))
    rails = facts.load(content).forbidden
    # one whose wording a guardrail added since now forbids would fail the draft's build
    options = [v for v in general(content, exclude) if not any(
        r.find(f"{raw_version(v, content)['headline']}\n{raw_version(v, content)['summary']}") for r in rails)]

    def overlap(v: str) -> tuple:
        raw = raw_version(v, content)
        words = set(tokens(f"{raw['headline']} {raw['summary']}"))
        return (len(words & post) / (len(words) or 1) ** 0.5, v == "base")
    return max(options, key=overlap) if options else None


def to_text(s: dict, brief: bool = False) -> str:
    """A version's state for the terminal; brief: one line (what, whose, applied when), the headline's lead."""
    mark = "ready" if s["ready"] else "needs review"
    origin = f", from {s['from']}" if s["from"] else ""
    if brief:
        sent = f", applied {s['applied']}" if s.get("applied") else ""
        return f"{s['version']}: {mark} ({s['source']}{origin}{sent}): {s['headline'].split('  ')[0]}"
    out = [f"{s['version']}: {mark} ({s['source']}{origin})", f"  {s['why']}", f"  headline: {s['headline']}",
           f"  summary: {s['summary']}"]
    out += [f"  note: {n}" for n in s.get("notes", [])]
    return "\n".join(out)


def load_set(text: str) -> tuple[str, str]:
    """{headline, summary} from JSON or YAML text."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ContentError(f"not JSON or YAML: {e}") from None
    if not isinstance(data, dict) or not data.get("headline") or not data.get("summary"):
        raise ContentError("give {headline, summary}")
    return str(data["headline"]), str(data["summary"])
