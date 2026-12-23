"""Load the fact library and resolve a resume version into a render-ready spec.

A content directory holds profile.yaml (every fact, keyed by id), variants/<name>.yaml
(one resume version each), and optionally guardrails.yaml, answers.yaml, and postings/.

A version may `extends:` another version and override any of: headline, summary,
skills, roles (per role id), open_source, certs, certs_inline, pages.
`drop:` removes ids from every list after overrides apply, and a role id there leaves
that role off entirely; `undated:` lists role ids shown without dates, and
`titles:` maps a role id to the title this version prints for it (an application that went out under an older one);
`undated_education: true` leaves the `dates` off every education entry (some employers ask
U.S. applicants to remove graduation dates). `education_lines:` lists skills ids printed as
lines of their own under the first education entry (coursework a posting asks about, which is
not a skill used at work). What identifies one application (title, output, posting, applied,
notes) is never inherited, and neither is `education_lines`: a version tailored from another
is a different application, not a copy of the first.

A draft extends only a general version (one written for no posting, such as base), with what it takes from the
closest version written into its own file (rebase.py), so an edit to one job's version never changes another's.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from . import opensource, versionfile

REPO = Path(__file__).resolve().parent.parent
USER_CONTENT = Path.home() / ".config" / "resume-kit" / "content"
_PACKAGED_EXAMPLES = Path(__file__).resolve().parent / "examples" / "content"  # where the wheel puts them
EXAMPLE_CONTENT = _PACKAGED_EXAMPLES if _PACKAGED_EXAMPLES.is_dir() else REPO / "examples" / "content"

LIST_KEYS = ("skills", "open_source", "certs")
# waive is inherited with hide_contact: a child of a version that hides its links leaves them off too
SCALAR_KEYS = ("headline", "summary", "certs_inline", "pages", "fill", "undated_education", "hide_contact", "waive",
               "replace_contact", "titles")
# this version's own; not inherited. copy_to: folders a build also copies the PDF into (another tool reads it there)
# add_terms: confirmed keywords on this version's key skills line (terms.py)
# wording: where the headline and summary came from (wording.py)
# company: the library folder its builds go in, when its title and file name don't say (folders.py)
OWN_KEYS = ("title", "output", "posting", "applied", "notes", "copy_to", "education_lines", "add_terms", "wording",
            "company", "auto_terms", "removed_terms", "skip_terms", "read_terms", "must_terms")


class ContentError(ValueError):
    pass


LINK = re.compile(r"(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?")


def is_link(item: str) -> bool:
    """A contact entry that is a URL or bare domain (github.com/name), not an email, phone or place."""
    return "@" not in item and LINK.fullmatch(item) is not None


def contact_line(contact: list[str]) -> str:
    """The letterhead's contact text, a resume's and a cover letter's both: the plain items on the first line
    and the links on a last line of their own, so like items group. Lines are joined with a newline."""
    links = [c for c in contact if is_link(c)]
    lines = ["  |  ".join(c for c in contact if not is_link(c)), "  |  ".join(links)]
    return "\n".join(line for line in lines if line)


def content_dir() -> Path:
    """RESUME_KIT_CONTENT, else ~/.config/resume-kit/content, else the bundled example."""
    if env := os.environ.get("RESUME_KIT_CONTENT"):
        return Path(env).expanduser().resolve()
    if (USER_CONTENT / "profile.yaml").exists():
        return USER_CONTENT
    print(f"resume-kit: using example content; point RESUME_KIT_CONTENT or {USER_CONTENT} at your own",
          file=sys.stderr)
    return EXAMPLE_CONTENT


@dataclass
class Spec:
    """A fully resolved resume: plain strings in render order."""

    name: str
    version: str
    title: str
    output: str
    headline: str
    contact: list[str]
    summary: str
    skills: list[str]
    roles: list[dict]
    open_source_heading: str
    open_source: list[str]
    education: list[dict]
    certs: list[str]
    certs_inline: bool = False
    pages: int = 2
    fill: bool = True  # spread a short last page's spare room over the spacing (fillpage.py)
    spacing: dict | None = None  # {gap, para, line} scale factors, set by fillpage for a trial or the final render
    posting: Path | None = None
    meta: dict = field(default_factory=dict)
    open_source_links: dict = field(default_factory=dict)  # {words as printed: URL}, for the renderer only

    def to_render_json(self) -> dict:
        return {
            "name": self.name,
            "headline": self.headline,
            "contact": contact_line(self.contact),
            "summary": self.summary,
            "skills": self.skills,
            "roles": self.roles,
            "open_source_heading": self.open_source_heading,
            "open_source": self.open_source,
            "open_source_links": self.open_source_links,
            "education": self.education,
            "certs": self.certs,
            "certs_inline": self.certs_inline,
            "spacing": self.spacing,
        }

    def text(self) -> str:
        """Plain-text rendering, used for diffs and guardrail checks."""
        out = [self.name, self.headline, contact_line(self.contact), "", "SUMMARY", self.summary, "", "CORE SKILLS"]
        out += [f"• {s}" for s in self.skills]
        out += ["", "PROFESSIONAL EXPERIENCE"]
        for r in self.roles:
            out.append(r["title"] + (f"  |  {r['org']}" if r["org"] else "") + (f"  —  {r['dates']}" if r["dates"] else ""))
            out += [f"• {b}" for b in r["bullets"]]
        if self.open_source:
            out += ["", self.open_source_heading.upper()]
            out += [f"• {s}" for s in self.open_source]
        out += ["", "EDUCATION"]
        for e in self.education:
            out.append(f"{e['school']} — {e['degree']}")
            if e.get("coursework"):
                out.append(f"  Relevant coursework: {e['coursework']}")
            out += [f"  {line}" for line in e.get("lines", [])]
        if self.certs:
            out += ["", "CERTIFICATIONS"]
            out += ["  •  ".join(self.certs)] if self.certs_inline else self.certs
        return "\n".join(out) + "\n"


def _read(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        raise ContentError(f"not found: {path}") from None


def set_own(path: Path, values: dict) -> None:
    """Replace top-level keys in a version file, leaving the rest of it (comments too) as it is: each key's block is
    taken out and the new values are added at the end; a value of None removes the key. Read and written under the
    content folder's lock, in one step (versionfile.py)."""
    with versionfile.locked(path.parent):
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        out, inside = [], False
        for line in lines:
            if any(line.startswith(f"{k}:") for k in values):
                inside = True
                continue
            if inside and (line.startswith((" ", "\t", "-")) or not line.strip()):
                continue
            inside = False
            out.append(line)
        text = "".join(out).rstrip("\n") + "\n"
        if keep := {k: v for k, v in values.items() if v is not None}:
            text += yaml.safe_dump(keep, sort_keys=False, allow_unicode=True, width=110)
        versionfile.write_version(path, text)


def mark_applied(name: str, on: date, content: Path | None = None) -> tuple[str, bool]:
    """Record the day a version was applied with, in its own file: (the day on record, whether this wrote it). A day
    already there stays: it says when the version was first sent."""
    path = (content or content_dir()) / "variants" / f"{name}.yaml"
    if had := _read(path).get("applied"):
        return str(had), False
    set_own(path, {"applied": on})
    return on.isoformat(), True


def load_profile(content: Path | None = None) -> dict:
    profile = _read((content or content_dir()) / "profile.yaml")
    profile.setdefault("open_source", {"heading": "Open Source", "items": {}})
    profile.setdefault("certs", {})
    seen: dict[str, str] = {}

    def claim(i: str, where: str) -> None:
        if i in seen:
            raise ContentError(f"duplicate id {i!r} in {where} (already in {seen[i]})")
        seen[i] = where

    for i in profile["skills"]:
        claim(i, "skills")
    for r in profile["roles"]:
        for i in r["bullets"]:
            claim(i, f"roles.{r['id']}")
    for i in profile["open_source"]["items"]:
        claim(i, "open_source")
    if wrong := opensource.problems(profile["open_source"]):
        raise ContentError("; ".join(wrong))
    for i in profile["certs"]:
        claim(i, "certs")
    from .gaps import breaks  # a career break: dated, its own words only, never a job (gaps.py)
    profile["career_breaks"] = breaks(profile)
    for b in profile["career_breaks"]:
        claim(b["id"], "career_breaks")
        for i in b["activities"]:
            claim(i, f"career_breaks.{b['id']}")
    return profile


def library(content: Path | None = None) -> list[tuple[str, str, dict[str, str]]]:
    """Every fact a version can pick, by section: (section key as a version names it, heading, {id: text})."""
    profile = load_profile(content)
    return [("skills", "Skills", profile["skills"]),
            *((f"roles.{r['id']}", f"{r['title']}, {r['org']} ({r['dates']})", r["bullets"])
              for r in profile["roles"]),
            ("open_source", profile["open_source"]["heading"], profile["open_source"]["items"]),
            ("certs", "Certifications", profile["certs"])]


def picked(version: str, content: Path | None = None) -> dict[str, list[str]]:
    """The ids a version picks in each section of library(), in its order (drops left out)."""
    v = raw_version(version, content)
    drop = set(v["drop"])
    out = {"skills": v.get("skills", []), "open_source": v.get("open_source", []), "certs": v.get("certs", []),
           **{f"roles.{r}": ids for r, ids in v["roles"].items()}}
    return {k: [i for i in ids if i not in drop] for k, ids in out.items()}


def list_versions(content: Path | None = None) -> list[str]:
    return sorted(p.stem for p in ((content or content_dir()) / "variants").glob("*.yaml"))


def chain(name: str, content: Path | None = None, own: dict | None = None) -> list[str]:
    """The version, then the version it extends, and so on. own: the version's file as it would be written."""
    variants = (content or content_dir()) / "variants"
    out, cur = [], name
    while cur:
        if cur in out:
            raise ContentError(f"extends cycle: {' -> '.join(out + [cur])}")
        out.append(cur)
        cur = (own if own is not None and cur == name else _read(variants / f"{cur}.yaml")).get("extends")
    return out


def raw_version(name: str, content: Path | None = None, own: dict | None = None) -> dict:
    """The version with its `extends:` chain merged, before ids are resolved. own: the version's own file as a dict,
    in place of the one on disk (what a rewrite would resolve to, before it is written)."""
    variants = (content or content_dir()) / "variants"
    files = {n: (own if own is not None and n == name else _read(variants / f"{n}.yaml"))
             for n in chain(name, content, own)}
    merged: dict = {"roles": {}, "drop": [], "undated": []}
    for n in reversed(list(files)):
        v = files[n]
        for k in SCALAR_KEYS + LIST_KEYS:
            if k in v:
                merged[k] = v[k]
        merged["roles"].update(v.get("roles", {}))
        merged["drop"] += v.get("drop", [])
        merged["undated"] += v.get("undated", [])
    merged.update({k: files[name][k] for k in OWN_KEYS if k in files[name]})
    merged["version"] = name
    return merged


def _education(entry: dict, undated: bool) -> dict:
    """One education entry with its degree line composed: degree, then dates unless hidden, then GPA."""
    degree = entry["degree"]
    if entry.get("dates") and not undated:
        degree += f", {entry['dates']}"
    if entry.get("gpa"):
        degree += f" (GPA {entry['gpa']})"
    return {k: v for k, v in entry.items() if k not in ("dates", "gpa", "start_year", "end_year")} | {"degree": degree}


def resolve(name: str, content: Path | None = None, added: bool = True) -> Spec:
    """The version's facts, ids turned into text. added: with its confirmed keywords (add_terms)."""
    content = content or content_dir()
    profile = load_profile(content)
    v = raw_version(name, content)
    if "output" not in v:
        raise ContentError(f"version {name!r} has no 'output' (every version names its own file)")
    for k in ("headline", "summary", "skills"):
        if k not in v:
            raise ContentError(f"version {name!r} has no {k!r} (set it, or extend a version that does)")
    drop = set(v["drop"])

    removed: list[str] = []

    def pick(ids: list[str], pool: dict, where: str) -> list[str]:
        missing = [i for i in ids if i not in pool]
        if missing and where == "open_source" and v.get("applied"):
            removed.extend(missing)  # a sent version is a record: an item dropped from the profile later isn't its error
            ids = [i for i in ids if i in pool]
            missing = []
        if missing:
            raise ContentError(f"{name}: unknown {where} id(s) {missing}; known: {sorted(pool)}")
        return [pool[i] for i in ids if i not in drop]

    roles = []
    for r in profile["roles"]:
        if r["id"] in drop:
            continue
        if r["id"] not in v["roles"]:
            raise ContentError(f"{name}: no bullet list for role {r['id']!r}")
        roles.append({"title": (v.get("titles") or {}).get(r["id"], r["title"]), "org": r["org"],
                      "dates": "" if r["id"] in v["undated"] else r["dates"],
                      "bullets": pick(v["roles"][r["id"]], r["bullets"], f"roles.{r['id']}")})
    unknown_roles = (set(v["roles"]) | set(v["undated"]) | set(v.get("titles") or {})) -{r["id"] for r in profile["roles"]}
    if unknown_roles:
        raise ContentError(f"{name}: unknown role id(s) {sorted(unknown_roles)}")
    if profile["career_breaks"]:  # shown where their dates fall, unless this version drops one (gaps.py)
        from .gaps import as_role, place
        roles = place(roles, [as_role(b, drop) for b in profile["career_breaks"] if b["id"] not in drop])
    hide = v.get("hide_contact", [])
    unmatched = [h for h in hide if not any(h in c for c in profile["contact"])]
    if unmatched:
        raise ContentError(f"{name}: hide_contact {unmatched} matches no contact entry; contact: {profile['contact']}")
    swap = v.get("replace_contact", {})  # {profile entry: what this version shows instead}, e.g. a work email
    unknown = [k for k in swap if k not in profile["contact"]]
    if unknown:
        raise ContentError(f"{name}: replace_contact {unknown} is no contact entry; contact: {profile['contact']}")

    education = [_education(e, bool(v.get("undated_education"))) for e in profile["education"]]
    if lines := pick(v.get("education_lines", []), profile["skills"], "education_lines"):
        education[0]["lines"] = lines
    skills = pick(v["skills"], profile["skills"], "skills")
    extra = v.get("add_terms") if added else None  # confirmed keywords this version shows (terms.py)
    if isinstance(extra, dict) and v.get("applied"):  # sent with them on their lines: a record, printed as it was
        from .terms import apply as with_terms
        skills = [with_terms(text, list(extra.get(i) or []))
                  for i, text in zip([i for i in v["skills"] if i not in drop], skills, strict=True)]
        extra = None

    spec = Spec(
        name=profile["name"],
        version=name,
        title=v.get("title", name),
        output=v["output"],
        headline=v["headline"],
        contact=[swap.get(c, c) for c in profile["contact"] if not any(h in c for h in hide)],
        summary=v["summary"],
        skills=skills,
        roles=roles,
        open_source_heading=opensource.heading(profile["open_source"],
                                               [i for i in v.get("open_source", []) if i not in drop]),
        open_source=pick(v.get("open_source", []), profile["open_source"]["items"], "open_source"),
        open_source_links=opensource.links(profile["open_source"]),
        education=education,
        certs=pick(v.get("certs", []), profile["certs"], "certs"),
        certs_inline=bool(v.get("certs_inline", False)),
        pages=int(v.get("pages", profile.get("pages", 2))),
        fill=bool(v.get("fill", profile.get("fill", True))),
        posting=content / v["posting"] if v.get("posting") else None,
        meta={k: v[k] for k in ("applied", "notes", "waive", "copy_to") if k in v}
        | ({"removed_ids": removed} if removed else {}),
    )
    if extra:  # on one line of their own, first; one the resume says elsewhere isn't repeated
        from . import terms
        flat = [t for ts in extra.values() for t in ts or []] if isinstance(extra, dict) else list(extra)
        text = spec.text()
        if row := terms.line([str(t) for t in dict.fromkeys(flat) if not terms.shown(text, str(t))]):
            spec.skills = [row, *spec.skills]
    return spec
