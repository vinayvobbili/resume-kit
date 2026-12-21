"""Draft a tailored version from a job posting: confirmed facts only, ordered by relevance.

The draft takes the shape of the existing version that reads most like the posting
(how many bullets per role and open-source items it shows, so the page count holds) and
extends only the general version that one is built on, with that shape written into its own
file (rebase.py): no draft is built on another job's version, so editing one never changes
another, and a redraft never picks a version built on itself. It then
picks and orders ids by how much of the posting's wording each fact shares. Two picks
shared wording gets wrong are a model's (draftjudge.py): which skill lines the posting calls
for (no more than the parent shows, fewer when the rest are about something else) and which
bullets fill each role's slots, in order, never two that state one fact; the keyword coverage
step only fills slots the model left. With no model, the skill lines go by wording too and the latest role
opens with the bullet a general version opens it with. Nothing is written or reworded: every line
still comes from profile.yaml, so the guardrails hold. The headline and summary are never the
parent's when the parent was written for another posting: they start as the closest general
version's (one written for no posting, such as base), recorded in the draft's `wording:`
block, until they are tailored (wording.py).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import atsterms, callbook, coverage, draftjudge, opensource, rebase, versionfile, wording
from . import facts as guardrails
from . import terms as kit_terms
from .build import NAME_MAX
from .content import ContentError, content_dir, list_versions, load_profile, picked, raw_version, resolve
from .coverage import LONG, Cover

# How a tailored summary should read, said to whoever writes one.
SUMMARY_STYLE = ("The summary covers the last five years or so at a high level, in plain sentences that make the "
                 "reader read on. Lead with what you built recently (AI projects, where you have them), not job "
                 "titles, and keep a short clause for the posting's own field. Years of experience stay; tool "
                 "counts, case counts and percentages belong in the job bullets.")

# A word block reads better than a 100-item list literal.
_STOP = set("""
a about above across after all also an and any are as at be been being both but by can could do does
each either etc for from had has have having how if in into is it its may more most must no not of on
once one or other our out over own per same should so some such than that the their them then there these
they this those through to too under up us using very via was we were what when where which while who
will with within would you your years year experience strong ability skills work working team teams
including across plus preferred required requirements role job new engineer engineering senior staff lead
principal manager ideal candidate looking help build company customer office environment technical product
end-to-end http https www com opportunity benefit salary equal employer apply location based full time use
building make get well like want need day week month hour today every many part way people world
lunch stipend dental vision medical health insurance 401k pto vacation parental leave wellness perk equity
compensation bonus visa relocation hybrid onsite remote city state country office headquarter
new york san francisco seattle austin boston chicago denver london toronto montreal vancouver
""".split())  # noqa: SIM905


def _singular(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9+#./-]*[a-z0-9+#]|[a-z0-9]", text.lower())


def tokens(text: str) -> list[str]:
    """Lowercase terms, stopwords dropped, plurals folded ("logs" -> "log")."""
    return [_singular(t) for t in _words(text) if t not in _STOP and _singular(t) not in _STOP]


class Relevance:
    """How much of a posting's wording a fact shares, weighting rarer terms (among the facts) higher."""

    def __init__(self, posting: str, facts: dict[str, str]):
        self.posting = Counter(tokens(posting))
        self.spelling: dict[str, str] = {}  # folded term -> as the posting first wrote it
        for w in _words(posting):
            self.spelling.setdefault(_singular(w), w)
        docs = {i: set(tokens(t)) for i, t in facts.items()}
        n = max(len(docs), 1)
        df = Counter(t for d in docs.values() for t in d)
        self.idf = {t: math.log(1 + n / c) for t, c in df.items()}
        self.docs = docs

    def score(self, fact_id: str) -> float:
        """Shared, weighted terms, divided by the root of the fact's length so long bullets don't win on size."""
        terms = self.docs.get(fact_id, set())
        hits = sum(math.log(1 + self.posting[t]) * self.idf.get(t, 0) for t in terms if t in self.posting)
        return hits / math.sqrt(len(terms) or 1)

    def overlaps(self, a: str, b: str, threshold: float = 0.6) -> bool:
        """Two wordings of one fact: most of the shorter one's terms are in the longer one."""
        ta, tb = self.docs.get(a, set()), self.docs.get(b, set())
        return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) >= threshold

    def order(self, ids: list[str]) -> list[str]:
        """Most relevant first; ties keep the given order."""
        return sorted(ids, key=lambda i: -self.score(i))

    def missing_terms(self, top: int = 15, ignore: set[str] = frozenset()) -> list[str]:
        """Posting terms used at least twice that no fact mentions: possible gaps (or just different wording).

        `ignore` holds terms that can't be gaps, such as the company's name.
        """
        known = set(self.idf) | ignore
        return [self.spelling.get(t, t) for t, n in self.posting.most_common()
                if n >= 2 and t not in known and len(t) > 2][:top]


@dataclass
class Draft:
    name: str
    parent: str
    path: Path
    posting: Path
    data: dict
    missing_terms: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)  # profile ids a guardrail rules out
    changed: dict[str, tuple[list, list]] = field(default_factory=dict)  # section -> (parent's, draft's)
    coverage: coverage.Report | None = None  # which picked facts print the posting's ATS terms, and what is left
    judged: str = ""  # who picked the skill lines and the opening bullets, or why shared wording did
    upstream_off: str = ""  # the profile has upstream work and the draft shows none of it (opensource.py)
    shape: str = ""  # the version that read closest, whose shape (counts, drops) the draft took
    chained: dict = field(default_factory=dict)  # the file as it would read extending `shape` (the same resume)

    def summary(self) -> str:
        took = f", shaped like {self.shape}" if self.shape and self.shape != self.parent else ""
        out = [f"Drafted {self.path} (extends {self.parent}{took}); posting saved to {self.posting}"]
        for section, (before, after) in self.changed.items():
            added = [i for i in after if i not in before]
            dropped = [i for i in before if i not in after]
            note = "reordered" if not (added or dropped) else ", ".join(
                p for p in (f"added {added}" if added else "", f"dropped {dropped}" if dropped else "") if p)
            out.append(f"  {section}: {note}")
        if self.judged:
            out.append(f"  skill lines and opening bullets: {self.judged}")
        if self.upstream_off:
            out.append(f"  {self.upstream_off}")
        if self.forbidden:
            out.append(f"  never picked, a guardrail forbids: {', '.join(self.forbidden)}")
        out.append(f"  headline and summary: {wording.state(self.name, self.path.parent.parent)['why']} "
                   f"Tailor them with confirmed facts only (`resume wording` checks and records them). {SUMMARY_STYLE}")
        out += self.coverage.lines() if self.coverage else []
        if self.missing_terms:
            out.append(f"  posting terms no fact mentions (gaps, or different wording): {', '.join(self.missing_terms)}")
        return "\n".join(out)


# Spelled in capitals in a file name even when the title doesn't show them ("Ai" reads as a typo).
ACRONYMS = {"ai", "ml", "llm", "sre", "qa", "ui", "ux", "api", "aws", "gcp", "soc", "siem", "iam", "hr", "erp", "crm", "nlp", "cto", "cio", "ciso", "vp", "gis", "bi"}
_SPECIAL = {"devops": "DevOps", "devsecops": "DevSecOps", "mlops": "MLOps", "saas": "SaaS"}


def _word(w: str, title: str = "") -> str:
    """One word of a file name as the title spells it ("AI", "DevOps"), else a known acronym in capitals, else
    capitalized."""
    if spelled := re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", title, re.IGNORECASE):
        got = spelled.group(0)
        if got != got.lower():  # the title says how ("AI", "DevOps"); an all-lowercase one says nothing
            return got[0].upper() + got[1:]
    low = w.lower()
    return _SPECIAL.get(low) or (low.upper() if low in ACRONYMS else w.capitalize())


def _slug(name: str, title: str = "") -> str:
    return "_".join(_word(w, title) for w in re.split(r"[^A-Za-z0-9]+", name) if w)


def _output(person: str, name: str, title: str = "") -> str:
    """The PDF's file stem: the person's name, "Resume", then the version's words as the title spells them, dropping
    its last words until the file name fits what every application site takes (build.NAME_MAX)."""
    stem, words = f"{person.replace(' ', '_')}_Resume", _slug(name, title).split("_")
    while words and len(f"{stem}_{'_'.join(words)}.pdf") > NAME_MAX:
        words.pop()
    return "_".join([stem, *words])


def draft(name: str, posting_text: str, title: str | None = None, parent: str | None = None,
          output: str | None = None, content: Path | None = None, force: bool = False,
          ats_terms: list[atsterms.Term] | None = None) -> Draft:
    content = content or content_dir()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ContentError(f"version name {name!r}: use lowercase letters, digits and hyphens")
    path = content / "variants" / f"{name}.yaml"
    if path.exists() and not force:
        raise ContentError(f"{path} exists (pass force to overwrite)")
    if not posting_text.strip():
        raise ContentError("the posting is empty")

    profile = load_profile(content)
    facts: dict[str, str] = dict(profile["skills"])
    for role in profile["roles"]:
        facts.update(role["bullets"])
    facts.update(profile["open_source"]["items"])
    rel = Relevance(posting_text, facts)

    # A redraft never takes its shape from a version built on it: written over, that would loop (rebase.py).
    below = versionfile.descendants(content / "variants", name) if path.exists() else set()
    versions = [v for v in list_versions(content) if v != name and v not in below]

    def readable(v: str) -> str | None:
        try:
            return resolve(v, content).text()
        except ContentError:  # a version with a broken `extends:` is no shape to copy, and stops no draft
            return None

    def closest() -> str:
        texts = {v: t for v in versions if (t := readable(v)) is not None}
        if not texts:
            raise ContentError("no versions to extend; create variants/base.yaml first")
        post = Counter(tokens(posting_text))
        # The version whose resume text shares the most posting terms, per term it uses.
        def closeness(v: str) -> float:
            words = Counter(tokens(texts[v]))
            return sum(min(c, post[t]) for t, c in words.items() if t in post) / math.sqrt(sum(words.values()) or 1)
        # A version that leaves a role off, anything undated, or a contact entry hidden or replaced was cut for one
        # reader; only --from passes that on.
        role_ids = {r["id"] for r in profile["roles"]}
        def full_history(v: str) -> bool:
            raw = raw_version(v, content)
            return not (role_ids & set(raw["drop"]) or raw["undated"] or raw.get("undated_education")
                        or raw.get("hide_contact") or raw.get("replace_contact") or raw.get("titles"))
        return max([v for v in texts if full_history(v)] or list(texts), key=closeness)

    def extended() -> dict:
        if parent is not None and parent in below:
            raise ContentError(f"{parent!r} is built on {name!r} (it extends it): take the shape from another version")
        if parent is not None and parent not in versions:
            raise ContentError(f"unknown version {parent!r}")
        chosen = parent or closest()
        raw = raw_version(chosen, content)
        return {"parent": chosen, "base": {k: raw[k] for k in ("skills", "roles", "open_source", "drop") if k in raw}}

    # In a call book (a batch run) the draft is run again once its picks are answered, and other jobs' drafts may have
    # been written meanwhile: a parent picked again could change the picks request, to be paid for again.
    asked = hashlib.sha256(json.dumps([name, parent, posting_text, draftjudge.note_block()]).encode()).hexdigest()[:24]
    start = callbook.kept(f"draft-{asked}", extended)
    if start["parent"] in below:  # kept before this fix, from a version built on this one
        start = extended()
    parent, base = start["parent"], start["base"]

    changed: dict[str, tuple[list, list]] = {}
    data: dict = {"extends": parent, "title": title or name, "output": output or _output(profile["name"], name, title or "")}

    posting_path = content / "postings" / f"{name}.md"
    posting_path.parent.mkdir(parents=True, exist_ok=True)
    posting_path.write_text(posting_text.strip() + "\n", encoding="utf-8")
    data["posting"] = f"postings/{name}.md"
    # The parent is often a version tailored for another employer's role: its headline and summary were written for
    # that job. Start from a general version's instead (one written for no posting), and say so (wording.py).
    general = wording.closest_general(posting_text, content, exclude=name)
    if general and wording.setter(parent, content) != general:
        g = raw_version(general, content)
        data["headline"], data["summary"] = str(g["headline"]).strip(), " ".join(str(g["summary"]).split())
        data[wording.KEY] = {"source": "general", "from": general,
                             "digest": wording.digest(data["headline"], data["summary"])}

    # A fact a guardrail forbids (retired, or corrected since) would fail `resume check`, so it's never picked.
    rails = guardrails.load(content).forbidden
    forbidden = [i for i, text in facts.items() if any(r.find(text) for r in rails)]
    misfiled = set(guardrails.employer_work(profile))  # employer work filed as open source fails the check too
    dropped = set(base.get("drop", [])) | set(forbidden) | misfiled  # drops are inherited, so the draft can't use these ids
    top = max((rel.score(i) for i in facts), default=0) or 1
    skill_pick, leads, same, judged = _judged(posting_text, profile, base, dropped, general, content, rel)

    def alike(i: str, j: str) -> bool:
        """Two wordings of one fact: by shared words, or a model said so."""
        return rel.overlaps(i, j) or any(i in p and j in p for p in same)

    def select(cover: Cover | None) -> tuple[dict, dict[str, tuple[list, list]], dict[str, list[str]]]:
        """The picks by relevance alone (cover None), or with the coverage boost of the posting's terms."""
        used: list[str] = []  # everything picked so far, across sections
        picks: dict[str, list[str]] = {}
        moved: dict[str, tuple[list, list]] = {}

        def pick(section: str, current: list[str], pool: list[str], first: list[str] = (),
                 only: bool = False) -> list[str]:
            """`first`: ids that take the top places, in their order; `only`: nothing but those is picked."""
            # A sent parent may still name a project the profile has since dropped: it is a record there, not a pick here
            current = [i for i in current if i not in dropped and i in facts]
            # The parent's picks first, so ties keep its order; then the rest of the profile.
            pool = current + [i for i in pool if i not in current and i not in dropped]
            first = [i for i in first if i in pool]
            mean = sum(len(facts[i]) for i in current) / (len(current) or 1)
            chosen: list[str] = []
            ahead = list(first)
            left = [] if only else rel.order([i for i in pool if i not in first])
            while (ahead or left) and len(chosen) < len(current):
                # Relevance first; a fact that prints terms nothing picked shows yet gains, unless it would
                # outgrow the lines it competes with (the page budget).
                def value(i: str) -> float:
                    gain = cover.boost(i) if cover and len(facts[i]) <= LONG * mean else 0
                    return rel.score(i) / top + gain
                if ahead:
                    i = ahead.pop(0)
                else:
                    i = max(left, key=lambda j: (value(j), -left.index(j))) if cover else left[0]
                    left.remove(i)
                # Profiles keep alternate wordings of one fact (short and long, per audience): use one. A role's
                # opening bullet isn't dropped because a skill line says the same.
                if any(alike(i, j) for j in (chosen if i in first else used + chosen)):
                    continue
                # A project gets its own line or a place in the "Also:" line, never both (resume check fails it).
                if section == "open_source" and guardrails.named_twice([facts[j] for j in [*chosen, i]]):
                    continue
                chosen.append(i)
                if cover:
                    cover.take(i)
            chosen = [i for i in first if i in chosen] + rel.order([i for i in chosen if i not in first])
            used.extend(chosen)
            picks[section] = chosen
            if chosen != current:
                moved[section] = (current, chosen)
            return chosen

        skills = pick("skills", base.get("skills", []), list(profile["skills"]), skill_pick, only=bool(skill_pick))
        out: dict = {"skills": skills, "roles": {}}
        for role in profile["roles"]:
            current = base["roles"].get(role["id"], [])
            chosen = pick(f"roles.{role['id']}", current, list(role["bullets"]), leads.get(role["id"], []))
            if chosen != current:
                out["roles"][role["id"]] = chosen
        if base.get("open_source"):
            out["open_source"] = pick("open_source", base["open_source"], list(profile["open_source"]["items"]))
        return out, moved, picks

    # What the posting's ATS terms ask for (a tool's reading of it, else a plain one here), and which facts print them.
    ats_terms = ats_terms if ats_terms is not None else atsterms.extract(posting_text, facts, list(kit_terms.load(content)))
    cover = Cover(ats_terms, facts, rails)
    _, _, plain = select(None)
    out, changed, final = select(cover)
    data["skills"], data["roles"] = out["skills"], out["roles"]
    if "open_source" in out:
        data["open_source"] = out["open_source"]
    if not data["roles"]:
        del data["roles"]
    for section in ("skills", "open_source"):
        if section in data and data[section] == base.get(section):
            del data[section]

    # Extend the general version the shape's chain starts from, with what it took from the versions in between written
    # in: the same resume, built on no other job's version (rebase.py).
    shape, chained = parent, data
    data = rebase.onto_general(name, data, content) or data
    parent = data["extends"]
    took = f", shaped like {shape}" if shape != parent else ""
    header = (f"# Drafted by `resume draft` from postings/{name}.md, extending {parent}{took}.\n"
              "# Ids are ordered by relevance to the posting. headline and summary are not yet written for it\n"
              "# (see wording:): tailor them with confirmed facts (`resume wording`), then `resume build`.\n")
    versionfile.write_version(path, header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110))
    # The version's name and title usually name the company, which is never a gap.
    ignore = set(tokens(f"{name.replace('-', ' ')} {title or ''}"))
    # The coverage figures: the resume's own text with the facts each selection picks (nothing is built or written).
    after_text = resolve(name, content, added=False).text()
    flat = lambda picks: {i for ids in picks.values() for i in ids}
    now, was = flat(final), flat(plain)
    before_text = after_text
    for i in now - was:
        before_text = before_text.replace(facts[i], "")
    before_text += "\n" + "\n".join(facts[i] for i in was - now)
    swapped = {s: [i for i in ids if i not in plain.get(s, [])] for s, ids in final.items()}
    left_out = set(profile["skills"]) - set(skill_pick) if skill_pick else set()
    cov = coverage.report(ats_terms, cover, {i: facts[i] for i in now}, facts, before_text, after_text, content,
                          {s: ids for s, ids in swapped.items() if ids}, left_out)
    return Draft(name, parent, path, posting_path, data, missing_terms=rel.missing_terms(ignore=ignore),
                 forbidden=forbidden, changed=changed, coverage=cov, judged=judged,
                 upstream_off=opensource.left_off(profile["open_source"], picked(name, content)["open_source"]),
                 shape=shape, chained=chained)


MIN_SKILLS = 3  # a model that names fewer lines is topped up by shared wording: a skills section of one reads as broken


def _judged(posting: str, profile: dict, base: dict, dropped: set[str], general: str | None, content: Path,
            rel: Relevance) -> tuple[list[str], dict[str, list[str]], list[list[str]], str]:
    """(the skill lines to show, in order, or [] to go by wording; {role id: the bullets it shows, in order, or its
    opening one with no model}; pairs of ids that state one fact; who decided)."""
    skills = {i: str(t) for i, t in profile["skills"].items() if i not in dropped}
    roles = {r["id"]: {"title": r["title"], "slots": len(base["roles"][r["id"]]),
                       "bullets": {i: str(t) for i, t in r["bullets"].items() if i not in dropped}}
             for r in profile["roles"] if len(base["roles"].get(r["id"], [])) > 1}
    # With no model: the latest role opens as the closest general version (the person's own order) opens it.
    opens = raw_version(general, content)["roles"] if general else {}
    latest = profile["roles"][0]["id"]
    leads = {latest: opens.get(latest, [])[:1]}
    got, why = draftjudge.judge(posting, skills, roles, content)
    if got is None:
        return [], leads, [], f"picked by shared wording, check them: {why}"
    picked = list(got.skills)
    if picked:
        floor = min(MIN_SKILLS, len(base.get("skills", [])))
        picked += [i for i in rel.order(list(skills)) if i not in picked][:max(0, floor - len(picked))]
    return picked, {**leads, **got.lead}, got.same, f"judged by {got.by}"
