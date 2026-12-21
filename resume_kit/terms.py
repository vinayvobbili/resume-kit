"""Keywords the person confirmed are true of them, and the versions that show them.

A posting's keyword that a resume doesn't show is often true of the person in other words: "fine-tuned a reranker"
is machine learning. terms.yaml in the content directory lists the terms the person confirmed, each with what backs
it: the ids of the facts that show it (`backed_by`), or the person's own words (`said`). Only a person writes a term
there (`resume add-term`, or a tool acting on their click): nothing is inferred into it. `limit:` (short words) marks
one true only in a limited way, and `auto: true` lets it be added by itself anyway (termlimits.py).

A version shows confirmed terms with `add_terms: [term, ...]`, on one skills line of their own ("Key skills: ..."),
the first of its skills; every other line prints as written. They are in order: what the posting must have
(`must_terms`), then what it names most. A term the resume already says elsewhere isn't repeated. It is the
version's own, like `title`: a version drafted from it starts without them. `resume check` fails a version that adds a
term nobody confirmed.

Versions once kept `add_terms: {skills id: [term, ...]}`, appended to those lines: a sent one still prints so (it is a
record); any other moves to the one line at its next build (migrate).

    # terms.yaml
    terms:
      machine learning:
        backed_by: [rerank_eval]
        confirmed: 2026-03-02
      Kubernetes:
        said: Ran the team's three Kubernetes clusters for two years
        confirmed: 2026-03-02
      Rust:
        said: Wrote a small command-line tool on weekends
        limit: personal project
        confirmed: 2026-03-02
"""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

import yaml

from . import boilerplate, termlimits, versionfile
from .content import ContentError, content_dir, load_profile, raw_version, resolve

FILE = "terms.yaml"
KEY = "add_terms"
LABEL = "Key skills"
LINE = "key_skills"  # what a tool is told the line is
CAP = 8  # terms on the line: more reads as stuffing; by itself only a must-have passes it; own adds may
MAX = 10  # what must-haves may take the line to: a posting with many of them no longer grows it without end
MIN_SAID = 3  # words: "yes" is a click, not a fact in the person's words
HEADER = ("# Keywords you confirmed are true of you, each with what backs it: the ids of facts in profile.yaml that\n"
          "# show it in other words (backed_by), or your own words (said). resume-kit and jobwatch only add a term\n"
          "# here when you confirm it; a version shows one with add_terms (see `resume add-term`).\n")


def key(term: str) -> str:
    return " ".join(term.split()).lower()


def load(content: Path | None = None) -> dict[str, dict]:
    """{term as written: {backed_by, said, confirmed, limit, auto}} from terms.yaml; {} when there is none."""
    path = (content or content_dir()) / FILE
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    terms = data.get("terms") or {}
    if not isinstance(terms, dict):
        raise ContentError(f"{path}: `terms:` must map each term to what backs it")
    return {str(t): (v if isinstance(v, dict) else {}) for t, v in terms.items()}


def find(term: str, content: Path | None = None) -> tuple[str, dict] | None:
    """The confirmed entry for `term` (any case and spacing), or None."""
    return next(((t, v) for t, v in load(content).items() if key(t) == key(term)), None)


def _fact_ids(profile: dict) -> dict[str, str]:
    out = dict(profile["skills"])
    for role in profile["roles"]:
        out.update(role["bullets"])
    out.update(profile["open_source"]["items"])
    out.update(profile["certs"])
    out.update(profile.get("about") or {})  # facts only a summary uses back a keyword as well
    return {i: str(t) for i, t in out.items()}


def confirm(term: str, backed_by: list[str] | None = None, said: str = "", content: Path | None = None,
            limit: str = "") -> dict:
    """Record that `term` is true of the person, backed by these fact ids or their own words (at least one), and
    return its entry. An entry already there gains the new backing (and may gain a `limit` alone); nothing is ever
    removed."""
    content = content or content_dir()
    term = " ".join(term.split())
    said = " ".join(said.split())
    limit = " ".join(limit.split())
    backed_by = list(dict.fromkeys(backed_by or []))
    if not term:
        raise ContentError("name the term to confirm")
    if not backed_by and not said and not (limit and find(term, content)):
        raise ContentError(f"{term!r}: say what backs it, the ids of facts that show it (backed_by) or your own words "
                           "(said)")
    if said and len(said.split()) < MIN_SAID:
        raise ContentError(f"{term!r}: say where and how it is true of you, in a few words of your own")
    facts = _fact_ids(load_profile(content))
    if unknown := [i for i in backed_by if i not in facts]:
        raise ContentError(f"{term!r}: no fact with id(s) {unknown} in profile.yaml")
    terms = load(content)
    name, entry = find(term, content) or (term, {})
    entry = dict(entry)
    if backed_by:
        entry["backed_by"] = list(dict.fromkeys([*entry.get("backed_by", []), *backed_by]))
    if said:
        entry["said"] = said
    if limit:
        entry["limit"] = limit
    entry.setdefault("confirmed", date.today().isoformat())
    terms[name] = entry
    path = content / FILE
    tmp = path.with_suffix(f".yaml.{os.getpid()}.new")  # its own: two confirms at once never share one
    tmp.write_text(HEADER + yaml.safe_dump({"terms": terms}, sort_keys=False, allow_unicode=True, width=110),
                   encoding="utf-8")
    tmp.replace(path)
    return entry


def _by_line(version: str, content: Path) -> dict[str, list[str]] | None:
    """The old form, {skills id: [term, ...]}, when the version still keeps it."""
    raw = raw_version(version, content).get(KEY)
    return {str(k): [str(t) for t in (v or [])] for k, v in raw.items()} if isinstance(raw, dict) else None


def added(version: str, content: Path | None = None) -> list[str]:
    """The version's own add_terms, in order (either form)."""
    content = content or content_dir()
    if (old := _by_line(version, content)) is not None:
        return list({key(t): t for line in old.values() for t in line}.values())
    raw = raw_version(version, content).get(KEY) or []
    if not isinstance(raw, list):
        raise ContentError(f"{version}: {KEY} must be a list of terms")
    return [str(t) for t in raw]


def shown(text: str, term: str) -> bool:
    """The term is in the text as a whole word (any case)."""
    return re.search(rf"(?<![\w+#]){re.escape(term)}(?![\w+#])", text, re.IGNORECASE) is not None


def spelled(term: str) -> str:
    """The term as a skills list writes it: a lowercase first letter capitalized ("Machine learning")."""
    return term[:1].upper() + term[1:] if term[:1].islower() else term


def line(terms: list[str]) -> str:
    """The key skills line, "" for no terms."""
    return f"{LABEL}: " + ", ".join(spelled(t) for t in terms) if terms else ""


def apply(text: str, terms: list[str]) -> str:
    """A skills line of the old form with its terms appended (a sent version's record)."""
    extra = [spelled(t) for t in terms if not shown(text, t)]
    return ", ".join([text.rstrip().rstrip(".,;"), *extra]) if extra else text


def posting_text(version: str, content: Path) -> str:
    """The version's posting, "" when it has none."""
    posting = raw_version(version, content).get("posting")
    path = content / posting if posting else None
    return path.read_text(encoding="utf-8") if path and path.exists() else ""


def rank(version: str, terms: list[str], content: Path) -> list[str]:
    """The terms in the line's order: the posting's must-haves first, then what it names most; ties keep their order."""
    text = boilerplate.strip(posting_text(version, content))
    must = {key(t) for t in listed(version, "must_terms", content)}
    return sorted(terms, key=lambda t: (key(t) not in must, -termlimits.times(text, t)))


def elsewhere(version: str, content: Path) -> str:
    """The resume's text without the added terms."""
    return resolve(version, content, added=False).text()


def migrate(version: str, content: Path | None = None) -> None:
    """Move a version's old {skills id: [term, ...]} to the one line, the first CAP of them in its order. What doesn't
    fit, or the resume says elsewhere, is left off (still confirmed, so still available). A sent version is left."""
    content = content or content_dir()
    if _by_line(version, content) is None or raw_version(version, content).get("applied"):
        return
    text = elsewhere(version, content)
    kept = rank(version, [t for t in added(version, content) if not shown(text, t)], content)[:CAP]
    _write(version, kept, content)
    have = {key(t) for t in kept}
    set_listed(version, "auto_terms", [t for t in listed(version, "auto_terms", content) if key(t) in have], content)


def listed(version: str, name: str, content: Path | None = None) -> list[str]:
    """One of the version's own lists of terms (autoterms.py): auto_terms, removed_terms, skip_terms and the like."""
    return [str(t) for t in raw_version(version, content).get(name) or []]


def set_listed(version: str, name: str, value: list[str], content: Path | None = None) -> None:
    content = content or content_dir()
    if value != listed(version, name, content):
        _write(version, value, content, name)


def put(version: str, value: list[str], content: Path | None = None) -> None:
    """Write the version's key skills terms as they are (autoterms.py orders them)."""
    content = content or content_dir()
    if value != added(version, content) or _by_line(version, content) is not None:
        _write(version, value, content)


def _write(version: str, value: list[str], content: Path, name: str = KEY) -> None:
    """Replace one of the version file's own blocks, leaving the rest of the file (comments too) as it is."""
    path = content / "variants" / f"{version}.yaml"
    with versionfile.locked(path.parent):  # read and written in one turn: another tool's change in between isn't lost
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        out, inside = [], False
        for row in lines:
            if row.startswith(f"{name}:"):
                inside = True
                continue
            if inside and (row.startswith((" ", "\t", "-")) or not row.strip()):
                continue
            inside = False
            out.append(row)
        text = "".join(out)
        if value:
            text = text.rstrip("\n") + "\n" + yaml.safe_dump({name: value}, sort_keys=False, allow_unicode=True,
                                                             default_flow_style=None, width=110)
        versionfile.write_version(path, text)


def _with(version: str, term: str, content: Path) -> tuple[list[str], list[str]]:
    """(the line's terms now, and with `term`)."""
    now = added(version, content)
    after = now if any(key(t) == key(term) for t in now) else rank(version, [*now, term], content)
    return now, after


def plan(version: str, term: str, near: str = "", content: Path | None = None) -> dict:
    """What adding `term` would print, changing nothing: {term, line, before, after} of the key skills line; `limit`
    when the term has one (termlimits.py), which the line alone would not say; `note` when it would take the line past
    CAP, or the resume already says it. near: a fact that backs a term not confirmed yet."""
    content = content or content_dir()
    profile = load_profile(content)
    text = elsewhere(version, content)
    now, after = _with(version, term, content)
    done = {"term": term, "line": LINE, "before": line([t for t in now if not shown(text, t)]),
            "after": line([t for t in after if not shown(text, t)])}
    if shown(text, term):
        done["note"] = "the resume already says it, so it isn't repeated"
    elif len(after) > CAP and len(after) > len(now):
        done["note"] = f"{len(after)} on the {LABEL} line: past {CAP} it reads as stuffing"
    entry = (find(term, content) or (term, {"backed_by": [near] if near else []}))[1]
    if limit := termlimits.limit_of(term, entry, profile):
        done["limit"] = limit
    return done


def add(version: str, term: str, near: str = "", content: Path | None = None, auto: bool = False) -> dict:
    """Show a confirmed term on the version's key skills line (see plan). ContentError when nobody confirmed it.
    auto: added by itself (autoterms.py), else the person's own add, which also forgets that they once took it off."""
    content = content or content_dir()
    if not (hit := find(term, content)):
        raise ContentError(f"{term!r} is not confirmed: confirm it first, with the facts that show it or your own words")
    if raw_version(version, content).get("applied"):
        raise ContentError(f"{version} was applied with: it records what was sent, so it isn't changed")
    migrate(version, content)
    done = plan(version, hit[0], near, content)
    put(version, _with(version, hit[0], content)[1], content)
    mine = [t for t in listed(version, "auto_terms", content) if key(t) != key(hit[0])]
    set_listed(version, "auto_terms", [*mine, hit[0]] if auto else mine, content)
    if not auto:
        set_listed(version, "removed_terms",
                   [t for t in listed(version, "removed_terms", content) if key(t) != key(hit[0])], content)
    return done


def remove(version: str, term: str, content: Path | None = None) -> bool:
    """The person takes the term off the version (its confirmation stays: it is still true), and it stays off: it is
    not added by itself again. Whether it was there."""
    content = content or content_dir()
    if not drop(version, term, content):
        return False
    off = [t for t in listed(version, "removed_terms", content) if key(t) != key(term)]
    set_listed(version, "removed_terms", [*off, term], content)
    return True


def drop(version: str, term: str, content: Path | None = None) -> bool:
    """Take the term off the version. Whether it was there."""
    content = content or content_dir()
    migrate(version, content)
    now = added(version, content)
    left = [t for t in now if key(t) != key(term)]
    if left == now:
        return False
    put(version, left, content)
    return True


def problems(version: str, skills: list[str], content: Path | None = None) -> list[str]:
    """What a version's add_terms breaks: a term nobody confirmed, or (a sent version's old form) a line the version
    doesn't show."""
    content = content or content_dir()
    out = [f"{KEY}: {t!r} is not confirmed in {FILE}: only a term you confirmed is shown"
           for t in added(version, content) if not find(t, content)]
    for row, ts in (_by_line(version, content) or {}).items():
        if row not in skills:
            out.append(f"{KEY}: {row!r} is not one of this version's skills lines ({', '.join(ts)})")
    return out
