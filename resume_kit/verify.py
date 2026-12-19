"""`resume verify`: check a tailored version the way a careful reader would before it is sent, and put right what can be.

A build passes the fact guardrails and its page target and can still read badly: a summary claim that says more than
the fact behind it, the same fact twice, the most relevant work buried at the bottom of a role, one phrase printed in
three lines, a Key skills term whose fact says something else. This checks the version as it is now:

- with a model (verifyjudge.py, one call, kept by the text it read): the headline and summary's claims, same-fact
  pairs, each role's order and clear swaps, Key skills terms no fact supports;
- without one (verifychecks.py): near-identical lines, repeated runs of words, Key skills terms backed only by a
  hyphenated word, the certifications, and with `pdf` the page count and how full the last page is.

With `fix` (never on a version already applied with) it changes the version's own file: drops the later of two lines
that say one fact, swaps and reorders bullets as judged, swaps a skill line for another wording of it (same label)
that doesn't repeat a phrase, takes an unbacked term off the Key skills line (still confirmed: say so), puts back a
left-off certification, and writes a summary the model put right, only over wording a model wrote (never yours, never
one you approved), through `resume wording`'s checks. Nothing is added that isn't a fact in profile.yaml. Everything
else is said plainly, as open. A changed version needs a rebuild; the caller builds it (and can verify again with
`model=False` to measure the new pages).

Returns {version, applied, changed, by, items: [{check, state (ok, fixed, open, skipped), say, and for a claim the
words it quoted (`quote`), so a cover letter that repeats them can be caught}]}.
"""

from __future__ import annotations

from pathlib import Path

from . import facts as guardrails
from . import terms as kit_terms
from . import verifychecks as vc
from . import verifyjudge, wording
from .build import FULL
from .content import ContentError, _read, content_dir, load_profile, picked, raw_version, resolve, set_own

SHORT = 70  # characters of a line quoted in a finding


def _cut(text: str) -> str:
    text = " ".join(text.split())
    return f"“{text if len(text) <= SHORT else text[:SHORT].rsplit(' ', 1)[0] + '…'}”"


class _Version:
    """The version's picks and texts, and its own file to write them back to."""

    def __init__(self, name: str, content: Path):
        self.name, self.content = name, content
        self.profile = load_profile(content)
        self.titles = {r["id"]: r["title"] for r in self.profile["roles"]}
        self.texts = {i: str(t) for i, t in self.profile["skills"].items()} | \
            {i: str(t) for r in self.profile["roles"] for i, t in r["bullets"].items()} | \
            {i: str(t) for i, t in self.profile["open_source"]["items"].items()} | \
            {i: str(t) for i, t in self.profile["certs"].items()}
        rails = guardrails.load(content).forbidden
        self.banned = set(raw_version(name, content)["drop"]) | {i for i, t in self.texts.items()
                                                                 if any(r.find(t) for r in rails)}
        self.picks = picked(name, content)
        self.edits: dict[str, list[str]] = {}

    def ids(self, section: str) -> list[str]:
        return self.edits.get(section, self.picks.get(section, []))

    def put(self, section: str, ids: list[str]) -> None:
        self.edits[section] = ids

    def section_of(self, i: str) -> str:
        return next((s for s in self.picks if i in self.ids(s)), "")

    def save(self) -> None:
        if not self.edits:
            return
        path = self.content / "variants" / f"{self.name}.yaml"
        own = _read(path)
        values: dict = {}
        roles = {k.removeprefix("roles."): v for k, v in self.edits.items() if k.startswith("roles.")}
        if roles:
            values["roles"] = {**(own.get("roles") or {}), **roles}
        for k in ("skills", "certs"):
            if k in self.edits:
                values[k] = self.edits[k]
        set_own(path, values)

    def page(self) -> dict:
        spec = resolve(self.name, self.content)
        shown = {i for ids in self.picks.values() for i in ids}
        line = next((s for s in spec.skills if s.startswith(f"{kit_terms.LABEL}:")), "")
        roles = {}
        for r in self.profile["roles"]:
            ids = self.ids(f"roles.{r['id']}")
            if not ids:
                continue
            roles[r["id"]] = {"title": r["title"], "shown": {i: self.texts[i] for i in ids},
                              "not_shown": {i: str(t) for i, t in r["bullets"].items()
                                            if i not in shown and i not in self.banned}}
        other = {i: str(t) for sec in (self.profile["skills"], self.profile["open_source"]["items"])
                 for i, t in sec.items() if i not in shown and i not in self.banned}
        about = self.profile.get("about")
        return {"headline": spec.headline, "summary": spec.summary, "key_skills": line,
                "skills": {i: self.texts[i] for i in self.ids("skills")}, "roles": roles,
                "open_source": {i: self.texts[i] for i in self.ids("open_source")},
                "other_facts": other | ({"about": " ".join(str(about).split())} if about else {})}


def _model(v: _Version, fix: bool, posting: str, items: list[dict]) -> tuple[str, list[str]]:
    """The model's findings as items, fixed where `fix`; (who judged, terms it found unsupported)."""
    page = v.page()
    got, why = verifyjudge.judge(page, posting, v.content)
    if got is None:
        items.append({"check": "model", "state": "skipped", "say": "No model answered, so the summary's claims, lines "
                      f"that say one fact in other words, and each role's order were not checked: {why}."})
        return "", []
    by = got.by
    _claims(v, got, fix, items)
    for s in got.same:
        sec = v.section_of(s["drop"])
        if fix and sec:
            v.put(sec, [i for i in v.ids(sec) if i != s["drop"]])
        items.append({"check": "same", "state": "fixed" if fix else "open",
                      "say": f"{'Took off' if fix else 'Says one fact twice:'} {_cut(v.texts[s['drop']])}: it says what "
                             f"{_cut(v.texts[s['keep']])} says."})
    for s in got.swap:
        sec = f"roles.{s['role']}"
        ids = v.ids(sec)
        if s["out"] not in ids or s["in"] in ids:
            continue
        if fix:
            v.put(sec, [s["in"] if i == s["out"] else i for i in ids])
        items.append({"check": "relevance", "state": "fixed" if fix else "open",
                      "say": f"{'Swapped' if fix else 'Swap'} {_cut(v.texts[s['out']])} for {_cut(v.texts[s['in']])}"
                             + (f": {s['why']}" if s["why"] else ".")})
    if not got.same and not got.swap:
        items.append({"check": "relevance", "state": "ok",
                      "say": f"No two lines say one fact, and no bullet this posting needs was left off for a weaker "
                             f"one (judged by {by})."})
    moved = []
    for rid, order in got.order.items():
        sec, ids = f"roles.{rid}", v.ids(f"roles.{rid}")
        new = [i for i in order if i in ids] + [i for i in ids if i not in order]
        if new != ids and new[:3] != ids[:3]:
            moved.append(rid)
            if fix:
                v.put(sec, new)
            items.append({"check": "order", "state": "fixed" if fix else "open",
                          "say": f"{'Reordered' if fix else 'Reorder'} {v.titles[rid]}: it {'now ' if fix else 'should '}"
                                 f"open{'s' if fix else ''} with {_cut(v.texts[new[0]])}."})
    if not moved:
        items.append({"check": "order", "state": "ok",
                      "say": f"Each role opens with what this posting asks for most (judged by {by})."})
    for t in got.terms:
        items.append({"check": "terms", "state": "open",
                      "say": f"Key skills: “{t['term']}” isn't supported as written by your facts"
                             + (f" ({t['why']})" if t["why"] else "") + ". Take it off in the keyword pass if so."})
    return by, [t["term"] for t in got.terms]


def _claims(v: _Version, got: verifyjudge.Judged, fix: bool, items: list[dict]) -> None:
    if not got.claims:
        items.append({"check": "claims", "state": "ok",
                      "say": f"The headline and summary say nothing your facts don't (judged by {got.by})."})
        return
    now = wording.state(v.name, v.content)
    why_not = ""  # why a fix wasn't made
    if fix and (now["source"] != "model" or now["reviewed"]):
        why_not = "the wording is yours or you approved it, so it was left as it is"
    elif fix and not got.rewrite:
        why_not = "the model gave no corrected wording"
    elif fix:
        try:
            wording.set_wording(v.name, got.rewrite["headline"], got.rewrite["summary"], by=f"{got.by}, checked",
                                content=v.content)
        except ContentError as e:
            why_not = f"its corrected wording failed the fact checks: {' '.join(str(e).split())[:200]}"
    after = wording.state(v.name, v.content)
    left = " ".join(f"{after['headline']} {after['summary']}".split()).lower()
    for c in got.claims:
        done = fix and not why_not and c["says"].lower() not in left
        say = f"the summary said “{c['says']}”; your facts say {c['facts_say'].rstrip('.') or 'less'}."
        items.append({"check": "claims", "state": "fixed" if done else "open", "quote": c["says"],  # for a letter
                      "say": f"Put right: {say}" if done else f"Overstated: {say} Edit it"
                             + (f" ({why_not})." if why_not else ".")})


def _mechanical(v: _Version, fix: bool, model_terms: list[str], items: list[dict]) -> None:
    dups = vc.duplicates({s: v.ids(s) for s in v.picks}, v.texts)
    for sec, keep, drop in dups:
        if fix:
            v.put(sec, [i for i in v.ids(sec) if i != drop])
        items.append({"check": "duplicates", "state": "fixed" if fix else "open",
                      "say": f"{'Took off' if fix else 'Repeats:'} {_cut(v.texts[drop])}: nearly the same words as "
                             f"{_cut(v.texts[keep])}."})
    if not dups:
        items.append({"check": "duplicates", "state": "ok", "say": "No two lines share most of their words."})
    _repeats(v, fix, items)
    spec = resolve(v.name, v.content)
    bad = vc.unbacked_terms(v.name, spec, v.texts, v.content)
    told = {t.lower() for t, _, _ in bad}  # the model's finding on the same term says it once, here, with the fix
    items[:] = [i for i in items if not (i["check"] == "terms" and any(f"“{t}”" in i["say"].lower() for t in told))]
    for term, ids, said in bad:
        if fix:
            kit_terms.remove(v.name, term, v.content)
        items.append({"check": "terms", "state": "fixed" if fix else "open",
                      "say": f"{'Took' if fix else 'Take'} “{term}” off the Key skills line: the fact behind it "
                             f"({', '.join(ids)}) says “{said}”, not “{term}”. It is still confirmed in "
                             f"{kit_terms.FILE}: take it out there so it isn't added again."})
    if not bad and not model_terms:
        items.append({"check": "terms", "state": "ok", "say": "Every Key skills term is backed by a fact that says it."})
    off, _ = vc.missing_certs(spec, v.profile)
    if off and fix:
        v.put("certs", [*v.ids("certs"), *off])
    items.append({"check": "certs", "state": ("fixed" if fix else "open") if off else "ok",
                  "say": f"{'Put back' if fix else 'Left off'}: {', '.join(v.texts[i] for i in off)}." if off else
                  f"All {len(v.profile['certs'])} certifications are on the version."})


def _repeats(v: _Version, fix: bool, items: list[dict]) -> None:
    spec = resolve(v.name, v.content)
    lines = {"summary": spec.summary} | {i: v.texts[i] for s in v.picks if s == "skills" or s.startswith("roles.")
                                         for i in v.ids(s)}
    found = vc.repeats(lines)
    for phrase, where in found:
        swapped = []
        for i in [k for k in where if k in v.ids("skills")]:
            if len(where) - len(swapped) < vc.REPEAT_LINES:
                break
            label = v.texts[i].split(":", 1)[0].strip().lower()
            alt = next((j for j, t in v.profile["skills"].items() if j not in v.ids("skills") and j not in v.banned
                        and str(t).split(":", 1)[0].strip().lower() == label and not vc.prints(str(t), phrase)), None)
            if alt and fix:
                v.put("skills", [alt if k == i else k for k in v.ids("skills")])
                swapped.append((i, alt))
        state = "fixed" if swapped and len(where) - len(swapped) < vc.REPEAT_LINES else "open"
        say = f"“{phrase}” is printed in {len(where)} lines"
        say += (f": swapped the {v.texts[swapped[0][0]].split(':', 1)[0].strip()} line for its wording without it."
                if state == "fixed" else ". Drop it from one of them (a shorter wording of a skills line in "
                "profile.yaml, under the same label, is picked by itself next time).")
        items.append({"check": "repeats", "state": state, "say": say})
    if not found:
        items.append({"check": "repeats", "state": "ok", "say": "No phrase is printed in three or more lines."})


def _pages(name: str, content: Path, pdf: Path, items: list[dict]) -> None:
    spec = resolve(name, content)
    target = spec.pages
    n, fill = vc.pages(pdf)
    if n != target:
        items.append({"check": "pages", "state": "open", "say": f"{n} page(s), target {target}."})
    else:
        items.append({"check": "pages", "state": "ok" if fill >= FULL else "open",
                      "say": f"{n} page(s), the last {fill:.0%} full" + ("." if fill >= FULL else
                             f": under {FULL:.0%}, it ends in blank space.")})
    _, unseen = vc.missing_certs(spec, load_profile(content), vc.pdf_text(pdf))
    if unseen:
        items.append({"check": "certs", "state": "open", "say": f"Not in the PDF's text: {', '.join(unseen)}."})


def verify(name: str, content: Path | None = None, fix: bool = False, pdf: Path | None = None,
           model: bool = True) -> dict:
    content = content or content_dir()
    raw = raw_version(name, content)
    applied = bool(raw.get("applied"))
    fix = fix and not applied
    v = _Version(name, content)
    posting = (content / raw["posting"]).read_text(encoding="utf-8") if raw.get("posting") \
        and (content / raw["posting"]).is_file() else ""
    items: list[dict] = []
    by, model_terms = "", []
    if model and posting:
        by, model_terms = _model(v, fix, posting, items)
    elif model:
        items.append({"check": "model", "state": "skipped",
                      "say": "The version has no posting, so nothing was judged against one."})
    _mechanical(v, fix, model_terms, items)
    changed = bool(v.edits) or any(i["state"] == "fixed" for i in items)
    v.save()
    if pdf and not changed:
        _pages(name, content, Path(pdf), items)
    elif pdf:
        items.append({"check": "pages", "state": "skipped", "say": "The version changed: build it again to measure "
                      "its pages."})
    return {"version": name, "applied": applied, "changed": changed, "by": by, "items": items}


def to_text(got: dict) -> str:
    mark = {"ok": "ok", "fixed": "fixed", "open": "OPEN", "skipped": "skipped"}
    return "\n".join([f"{got['version']}: " + ("changed: build it again" if got["changed"] else "unchanged")]
                     + [f"  {mark[i['state']]:7} [{i['check']}] {i['say']}" for i in got["items"]])
