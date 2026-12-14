"""Keywords the person confirmed are true of them, and the versions that show them.

A posting's keyword that a resume doesn't show is often true of the person in other words: "fine-tuned a reranker"
is machine learning. terms.yaml in the content directory lists the terms the person confirmed, each with what backs
it: the ids of the facts that show it (`backed_by`), or the person's own words (`said`). Only a person writes a term
there (`resume add-term`, or a tool acting on their click): nothing is inferred into it.

A version shows confirmed terms with `add_terms:` ({skills id: [term, ...]}): each is appended to that skills line
of this version only, never to the shared fact. It is the version's own, like `title`: a version drafted from it
starts without them. `resume check` fails a version that adds a term nobody confirmed, or adds to a skills line the
version doesn't show.

    # terms.yaml
    terms:
      machine learning:
        backed_by: [rerank_eval]
        confirmed: 2026-03-02
      Kubernetes:
        said: Ran the team's three Kubernetes clusters for two years
        confirmed: 2026-03-02
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from .content import ContentError, content_dir, load_profile, raw_version
from .draft import tokens

FILE = "terms.yaml"
KEY = "add_terms"
MIN_SAID = 3  # words: "yes" is a click, not a fact in the person's words
LIST_ITEM_WORDS = 3
_TOOL_LABEL = re.compile(r"\b(?:programming|languages?|frameworks?|stack|tools?|technolog(?:y|ies)|platforms?)\b",
                         re.IGNORECASE)
# a line that lists what was studied: a keyword tacked onto it would claim it was taught, not done at work
_STUDY_LABEL = re.compile(r"\b(?:coursework|courses|education)\b", re.IGNORECASE)
HEADER = ("# Keywords you confirmed are true of you, each with what backs it: the ids of facts in profile.yaml that\n"
          "# show it in other words (backed_by), or your own words (said). resume-kit and jobwatch only add a term\n"
          "# here when you confirm it; a version shows one with add_terms (see `resume add-term`).\n")


def key(term: str) -> str:
    return " ".join(term.split()).lower()


def load(content: Path | None = None) -> dict[str, dict]:
    """{term as written: {backed_by, said, confirmed}} from terms.yaml; {} when there is none."""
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


def confirm(term: str, backed_by: list[str] | None = None, said: str = "", content: Path | None = None) -> dict:
    """Record that `term` is true of the person, backed by these fact ids or their own words (at least one), and
    return its entry. An entry already there gains the new backing; nothing is ever removed."""
    content = content or content_dir()
    term = " ".join(term.split())
    said = " ".join(said.split())
    backed_by = list(dict.fromkeys(backed_by or []))
    if not term:
        raise ContentError("name the term to confirm")
    if not backed_by and not said:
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
    entry.setdefault("confirmed", date.today().isoformat())
    terms[name] = entry
    path = content / FILE
    tmp = path.with_suffix(".yaml.new")
    tmp.write_text(HEADER + yaml.safe_dump({"terms": terms}, sort_keys=False, allow_unicode=True, width=110),
                   encoding="utf-8")
    tmp.replace(path)
    return entry


def added(version: str, content: Path | None = None) -> dict[str, list[str]]:
    """The version's own add_terms: {skills id: [term, ...]}."""
    raw = raw_version(version, content).get(KEY) or {}
    if not isinstance(raw, dict):
        raise ContentError(f"{version}: {KEY} must map a skills id to a list of terms")
    return {str(k): [str(t) for t in (v or [])] for k, v in raw.items()}


def shown(text: str, term: str) -> bool:
    """The term is in the line as a whole word (any case)."""
    return re.search(rf"(?<![\w+#]){re.escape(term)}(?![\w+#])", text, re.IGNORECASE) is not None


def spelled(term: str) -> str:
    """The term as a skills list writes it: a lowercase first letter capitalized ("Machine learning")."""
    return term[:1].upper() + term[1:] if term[:1].islower() else term


def apply(skill_id: str, text: str, terms: list[str]) -> str:
    """A skills line with the terms appended (one it already shows is left out)."""
    extra = [spelled(t) for t in terms if not shown(text, t)]
    return ", ".join([text.rstrip().rstrip(".,;"), *extra]) if extra else text


def _tool_label(text: str) -> bool:
    """A skills line whose label names tools ("Programming: ...", "Languages & Frameworks: ...")."""
    return bool(_TOOL_LABEL.search(text.split(":", 1)[0])) if ":" in text else False


def _item_words(text: str) -> float:
    """The mean words per comma-separated item after the label: LIST_ITEM_WORDS or fewer is a list of tools ("Python,
    Go, SQL"), where a keyword reads as one more item; more is a sentence it would be tacked onto."""
    items = [x for x in text.split(":", 1)[-1].split(",") if x.strip()]
    return sum(len(x.split()) for x in items) / len(items) if items else 99.0


def _study_line(skill_id: str, text: str) -> bool:
    """A skills line of coursework or schooling, by its id or its label."""
    label = text.split(":", 1)[0] if ":" in text else ""
    return any(_STUDY_LABEL.search(x) for x in (skill_id.replace("_", " "), label))


_SPAN = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+\+?[- ]years?\b|\byears (?:of|in)\b", re.IGNORECASE)


def _qualified(text: str, orgs: list[str]) -> bool:
    """A line ending in a time or an employer ("... across 15 years of software engineering", "(... 2014 to 2020)",
    "... at Initech"): a keyword appended after it would claim that span, or that employer, for itself."""
    text = text.rstrip().rstrip(".;")
    last = re.search(r"\([^()]*\)$", text)
    tail = last.group(0) if last else text.rsplit(",", 1)[-1]
    if _SPAN.search(tail):
        return True
    return any(re.search(rf"(?:\(|\b(?:at|for|with)\s+){re.escape(o)}\b", tail, re.IGNORECASE) for o in orgs)


CLAIM_ITEM_WORDS = 5
# how a sentence about oneself opens ("expertise in", "experience with", "proficient in", "at least one")
_CLAIM_OPENING = re.compile(r"^(?:(?:deep|strong|broad|hands-on|solid)\s+)?(?:expert(?:ise)?|experience[d]?|"
                            r"proficien(?:t|cy)|knowledge|familiar(?:ity)?|ability|able to|skilled)\b|\bat least\b",
                            re.IGNORECASE)


def claim_line(text: str) -> bool:
    """A skills line written as a sentence, not a list ("Programming: expertise in at least one programming language,
    Python"): its first item opens like a sentence about oneself, or most of its items are long. A keyword appended to
    it reads as part of that claim, so none is added to it by itself. A list with one longer item is still a list."""
    items = [x.strip() for x in re.split(r"[,;]", text.split(":", 1)[-1]) if x.strip()]
    if not items:
        return False
    long = sum(len(x.split()) > CLAIM_ITEM_WORDS for x in items)
    return bool(_CLAIM_OPENING.search(items[0])) or long * 2 > len(items)


def open_lines(version: str, content: Path | None = None) -> dict[str, str]:
    """{skills id: text} of the version's skills lines a keyword may go on: none of coursework or schooling, and none
    ending in a time or an employer."""
    content = content or content_dir()
    raw = raw_version(version, content)
    profile = load_profile(content)
    orgs = [o for r in profile["roles"] if (o := str(r.get("org") or "").split(",")[0].strip())]
    return {i: str(profile["skills"].get(i, "")) for i in raw.get("skills", []) if i not in set(raw["drop"])
            and not _study_line(i, str(profile["skills"].get(i, "")))
            and not _qualified(str(profile["skills"].get(i, "")), orgs)}


def choose_line(version: str, term: str, near: str = "", content: Path | None = None) -> str:
    """The skills line of the version a term goes on: the fact that backs it when that is one of the version's
    skills lines, else a list rather than a sentence, then the line that shares the most words with the term, then a
    line labelled for tools, then the one most like a list of tools, then the one sharing the most words with the
    backing fact, else the first."""
    content = content or content_dir()
    profile = load_profile(content)
    picks = list(open_lines(version, content))
    if not picks:
        raise ContentError(f"{version} shows no skills line to add {term!r} to")
    if near in picks:
        return near
    own, fact = set(tokens(term)), set(tokens(_fact_ids(profile).get(near, "")))

    def rank(i: str) -> tuple:
        text = profile["skills"][i]
        line = set(tokens(text))
        return not claim_line(text), len(own & line), _tool_label(text), _item_words(text) <= LIST_ITEM_WORDS, \
            len(fact & line), -picks.index(i)
    return max(picks, key=rank)


def listed(version: str, name: str, content: Path | None = None) -> list[str]:
    """One of the version's own lists of terms (autoterms.py): auto_terms, removed_terms or skip_terms."""
    return [str(t) for t in raw_version(version, content).get(name) or []]


def set_listed(version: str, name: str, value: list[str], content: Path | None = None) -> None:
    content = content or content_dir()
    if value != listed(version, name, content):
        _write(version, value, content, name)


def _write(version: str, value: dict | list, content: Path, name: str = KEY) -> None:
    """Replace one of the version file's own blocks, leaving the rest of the file (comments too) as it is."""
    path = content / "variants" / f"{version}.yaml"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    out, inside = [], False
    for line in lines:
        if line.startswith(f"{name}:"):
            inside = True
            continue
        if inside and (line.startswith((" ", "\t", "-")) or not line.strip()):
            continue
        inside = False
        out.append(line)
    text = "".join(out)
    if value:
        text = text.rstrip("\n") + "\n" + yaml.safe_dump({name: value}, sort_keys=False, allow_unicode=True,
                                                         default_flow_style=None, width=110)
    path.write_text(text, encoding="utf-8")


def plan(version: str, term: str, near: str = "", line: str = "", content: Path | None = None) -> dict:
    """What adding `term` would print, changing nothing: {term, line (skills id), before, after}."""
    content = content or content_dir()
    profile = load_profile(content)
    line = line or choose_line(version, term, near, content)
    if line not in profile["skills"]:
        raise ContentError(f"{line!r} is no skills id in profile.yaml")
    have = added(version, content).get(line, [])
    before = apply(line, profile["skills"][line], have)
    return {"term": term, "line": line, "before": before, "after": apply(line, before, [term])}


def add(version: str, term: str, near: str = "", line: str = "", content: Path | None = None,
        auto: bool = False) -> dict:
    """Show a confirmed term on one of the version's skills lines (see plan). ContentError when nobody confirmed it.
    auto: added by itself (autoterms.py), else the person's own add, which also forgets that they once took it off."""
    content = content or content_dir()
    if not (hit := find(term, content)):
        raise ContentError(f"{term!r} is not confirmed: confirm it first, with the facts that show it or your own words")
    done = plan(version, hit[0], near, line, content)
    if raw_version(version, content).get("applied"):
        raise ContentError(f"{version} was applied with: it records what was sent, so it isn't changed")
    now = added(version, content)
    if not any(key(t) == key(hit[0]) for line_ in now.values() for t in line_):
        now.setdefault(done["line"], []).append(hit[0])
    _write(version, now, content)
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
    """Take the term off the version's lines. Whether it was there."""
    content = content or content_dir()
    now = added(version, content)
    left = {k: [t for t in v if key(t) != key(term)] for k, v in now.items()}
    left = {k: v for k, v in left.items() if v}
    if left == now:
        return False
    _write(version, left, content)
    return True


def problems(version: str, skills: list[str], content: Path | None = None) -> list[str]:
    """What a version's add_terms breaks: a term nobody confirmed, or a line the version doesn't show."""
    out = []
    for line, terms in added(version, content).items():
        if line not in skills:
            out.append(f"{KEY}: {line!r} is not one of this version's skills lines ({', '.join(terms)})")
        out += [f"{KEY}: {t!r} is not confirmed in {FILE}: only a term you confirmed is shown"
                for t in terms if not find(t, content)]
    return out
