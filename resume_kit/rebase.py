"""One resume version per job, built from a general version and the fact library, never from another job's version.

A version once extended whichever version read closest to its posting, often one tailored for another employer, so
versions formed chains across unrelated jobs: an edit or a keyword taken off one changed every version below it, and
a redraft could pick a version below itself as its base, a loop that broke every resume. Now a version extends only
the general version its chain starts from (base and the like, see wording.general), and what it took from the
versions in between (their skill and bullet picks and counts, drops, undated roles, page settings) is written into
its own file as plain values. What it resolves to stays exactly the same: `onto_general` checks that before anything
is written, and gives up rather than change a resume.

`resume draft` rebases every draft this way; `resume flatten NAME` rebases a version already written; `resume
chains` lists the versions that still extend another job's version.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from . import versionfile, wording
from .content import LIST_KEYS, SCALAR_KEYS, ContentError, _read, chain, content_dir, list_versions, raw_version

ACCUMULATED = ("drop", "undated")  # a child's list adds to its parents'; the rest override


def _norm(raw: dict) -> dict:
    """What a merged version takes from its chain, for comparing: lists that only add up compared as sets. (Its own
    keys, such as title, output and wording, come from its own file either way.)"""
    out = {k: raw[k] for k in (*SCALAR_KEYS, *LIST_KEYS, "roles") if k in raw}
    for k in ACCUMULATED:
        out[k] = sorted(set(raw.get(k) or []))
    return out


def _headline_source(name: str, own: dict, content: Path) -> str:
    """The version whose own file sets the headline, for `own` as the version's file (wording.setter's answer)."""
    if own.get("headline") or own.get("summary"):
        return name
    return wording.setter(own["extends"], content) if own.get("extends") else name


def general_root(name: str, content: Path, own: dict | None = None) -> str | None:
    """The first general version in the version's `extends:` chain (not the version itself), or None."""
    return next((v for v in chain(name, content, own)[1:] if wording.is_general(v, content)), None)


def onto_general(name: str, own: dict, content: Path) -> dict | None:
    """`own` (the version's file as a dict) rewritten to extend the general version its chain starts from, with what
    it inherited from the versions in between written in; None when it already extends a general version, its chain
    has none, or the result would not resolve to exactly the same resume (and the same headline source)."""
    parent = own.get("extends")
    root = general_root(name, content, own) if parent else None
    if not root or root == parent:
        return None
    target, base = raw_version(name, content, own), raw_version(root, content)
    new: dict = {}
    for k, v in own.items():
        new[k] = root if k == "extends" else v
    for k in SCALAR_KEYS + LIST_KEYS:
        if k in target and (k in own or k not in base or base[k] != target[k]):
            new[k] = target[k]
    roles = {r: ids for r, ids in target["roles"].items()
             if r in (own.get("roles") or {}) or base["roles"].get(r) != ids}
    if roles:
        new["roles"] = roles
    for k in ACCUMULATED:
        extra = list(dict.fromkeys(i for i in target[k] if i not in base[k]))
        if extra or k in own:
            new[k] = extra
    # A headline inherited from another job's version stays marked as that job's (wording.state), not as written here
    setter = _headline_source(name, own, content)
    if setter != name and setter != root and "headline" in new and wording.KEY not in own:
        new[wording.KEY] = {"source": "inherited", "from": setter,
                            "digest": wording.digest(str(target["headline"]).strip(),
                                                     " ".join(str(target["summary"]).split()))}
    if _norm(raw_version(name, content, new)) != _norm(target):
        return None
    return new


def _dump(data: dict) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110)


def flatten(name: str, content: Path | None = None, dry_run: bool = False) -> dict:
    """Rebase a written version onto its general root: {version, from, to, keys (written into it), written}. Raises
    ContentError when there is nothing to do or it would change what the version resolves to."""
    content = content or content_dir()
    path = content / "variants" / f"{name}.yaml"
    with versionfile.locked(path.parent):
        own = _read(path)
        parent = own.get("extends")
        if not parent:
            raise ContentError(f"{name} extends nothing: nothing to flatten")
        if wording.is_general(parent, content):
            raise ContentError(f"{name} already extends a general version ({parent})")
        before_state = wording.state(name, content)
        new = onto_general(name, own, content)
        if new is None:
            raise ContentError(f"{name}: not flattened, its chain ({' -> '.join(chain(name, content))}) has no general "
                               "version to extend, or flattening would change the resume")
        keys = [k for k in new if k not in own or new[k] != own[k]]
        got = {"version": name, "from": parent, "to": new["extends"], "keys": keys, "written": False}
        if dry_run:
            return got
        old_text = path.read_text(encoding="utf-8")
        header = f"# Flattened by `resume flatten` from extends: {parent} (what it inherited is written in).\n"
        versionfile.write_version(path, header + _dump(new))
        after = wording.state(name, content)
        same = ("headline", "summary", "source", "from", "ready")
        if any(after.get(k) != before_state.get(k) for k in same):
            versionfile.write_version(path, old_text)
            raise ContentError(f"{name}: not flattened, its headline and summary would read as another source's")
    return {**got, "written": True}


def chains(content: Path | None = None) -> dict:
    """Which versions still extend another job's version: {versions, chained: [{name, chain}] longest first,
    broken: [{name, error}]}. Reads only."""
    content = content or content_dir()
    general: dict[str, bool] = {}

    def is_general(v: str) -> bool:
        if v not in general:
            general[v] = wording.is_general(v, content)
        return general[v]

    names = list_versions(content)
    chained, broken = [], []
    for v in names:
        try:
            links = chain(v, content)
        except ContentError as e:
            broken.append({"name": v, "error": str(e)})
            continue
        if len(links) > 1 and not is_general(links[1]):
            chained.append({"name": v, "chain": links})
    chained.sort(key=lambda c: (-len(c["chain"]), c["name"]))
    return {"versions": len(names), "chained": chained, "broken": broken}
