"""Fit a version to its page target with confirmed facts: `resume fit-page`.

A build that ends in blank space ("page 2 is 76% full") or spills onto a page past the target needs a hand to pick
facts again. This does it the way `resume draft` picks them: by how much of the version's posting each fact shares
(draft.Relevance). Short of a full last page, it adds the most relevant role bullet the version doesn't show yet,
one at a time, keeping one only when the page still holds, until the last page is full (build.FULL) or nothing more
fits. Past the target, it takes off the least relevant bullet (never one of a role's first two) until it fits. Each try is
rendered for real, so a few seconds each; nothing is written until the end, and then only the version's own
`roles:` lists change. Every line still comes from profile.yaml, never a fact a guardrail forbids, never a second
wording of a fact already shown. A version already applied with is a record and is left alone.
"""

from __future__ import annotations

import copy
import tempfile
from pathlib import Path

from . import facts as guardrails
from .build import FULL, typeset
from .content import ContentError, _read, content_dir, load_profile, picked, raw_version, resolve, set_own
from .draft import Relevance

MOST_TRIES = 8   # renders, a few seconds each
KEEP_PER_ROLE = 2


def _trial(spec, roles: dict[str, list[str]], profile: dict, folder: Path, n: int) -> tuple[int, float]:
    trial = copy.copy(spec)
    by_id = {r["id"]: r for r in profile["roles"]}
    jobs = [r for r in spec.roles if not r.get("break")]  # a career break keeps its place and its own lines
    redone = {id(shown): {**shown, "bullets": [by_id[rid]["bullets"][i] for i in roles[rid]]}
              for rid, shown in zip(roles, jobs, strict=True)}  # both in the profile's order
    trial.roles = [redone.get(id(r), r) for r in spec.roles]
    result = typeset(trial, spec.version, folder / f"try{n}.docx", spec.pages)
    return result.pages, result.fill


def fit_page(name: str, content: Path | None = None, most: int = MOST_TRIES) -> dict:
    """{version, added, removed, pages, target, fill, full, changed, note}: see the module. ContentError for an
    applied version or one with no posting to pick by."""
    content = content or content_dir()
    own = _read(content / "variants" / f"{name}.yaml")
    if own.get("applied"):
        raise ContentError(f"{name} was applied with on {own['applied']}: it is a record of what was sent")
    spec = resolve(name, content)
    spec.open_source, _ = guardrails.trim_also(spec.open_source)  # as build renders it
    if not spec.posting or not spec.posting.is_file():
        raise ContentError(f"{name} has no posting to pick facts by (set `posting:`)")
    profile = load_profile(content)
    raw = raw_version(name, content)
    drop = set(raw["drop"])
    shown_roles = [r["id"] for r in profile["roles"] if r["id"] not in drop]
    picks = picked(name, content)
    roles = {rid: list(picks.get(f"roles.{rid}", [])) for rid in shown_roles}
    texts = {i: str(t) for r in profile["roles"] for i, t in r["bullets"].items()}
    every = dict(texts) | {i: str(t) for i, t in profile["skills"].items()}
    rel = Relevance(spec.posting.read_text(encoding="utf-8"), every)
    rails = guardrails.load(content).forbidden
    shown = {i for ids in picks.values() for i in ids}
    banned = drop | {i for i, t in texts.items() if any(r.find(t) for r in rails)}
    added, removed = [], []
    with tempfile.TemporaryDirectory(prefix="resume-kit-fit-") as tmp:
        folder, n = Path(tmp), 0
        pages, fill = _trial(spec, roles, profile, folder, n)
        while pages > spec.pages and n < most:  # past the target: the least relevant bullet goes
            # never one of the bullets a role opens with, however few words it shares with the posting
            pool = [(rid, i) for rid, ids in roles.items() for i in ids[KEEP_PER_ROLE:]]
            if not pool:
                break
            rid, i = min(pool, key=lambda p: rel.score(p[1]))
            roles[rid].remove(i)
            removed.append(i)
            n += 1
            pages, fill = _trial(spec, roles, profile, folder, n)
        candidates = sorted(((r["id"], i) for r in profile["roles"] if r["id"] in roles for i in r["bullets"]
                             if i not in shown and i not in banned and i not in removed),
                            key=lambda p: -rel.score(p[1]))
        while pages <= spec.pages and (pages < spec.pages or fill < FULL) and candidates and n < most:
            rid, i = candidates.pop(0)
            if any(rel.overlaps(i, j) for ids in roles.values() for j in ids):
                continue  # another wording of a fact already shown
            n += 1
            tried = {**roles, rid: roles[rid] + [i]}
            got = _trial(spec, tried, profile, folder, n)
            if got[0] > spec.pages:
                continue  # too long for what's left: a shorter one may fit
            roles, (pages, fill) = tried, got
            added.append(i)
    changed = bool(added or removed)
    if changed and pages <= spec.pages:
        mine = dict(own.get("roles") or {})
        mine.update({rid: ids for rid, ids in roles.items() if ids != picks.get(f"roles.{rid}", [])})
        set_own(content / "variants" / f"{name}.yaml", {"roles": mine})
    full = pages == spec.pages and fill >= FULL
    note = ("fits its page target, last page full" if full else
            f"{pages} page(s), target {spec.pages}, still spills: drop a bullet or shorten the summary"
            if pages > spec.pages else
            f"page {pages} is {fill:.0%} full: no more confirmed facts fit (add facts to profile.yaml, or a skills "
            "or open-source line)")
    return {"version": name, "added": added, "removed": removed, "pages": pages, "target": spec.pages,
            "fill": round(fill, 2), "full": full, "changed": changed and pages <= spec.pages, "note": note}
