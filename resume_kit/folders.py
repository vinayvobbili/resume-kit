"""The resume library: under one root, a folder per company and in it a folder per day, where every build is filed:
<library>/<Company>/<YYYY-MM-DD>/<files>, so what was sent on one day stays apart from a later rebuild.

The content directory turns it on with resume-kit.yaml:

    library: ~/Documents/resumes
    companies:              # optional: leading words of a file name (or a folder) -> the folder to use
      acme corp: Acme
    files:                  # optional: file name pattern -> folder, for files whose name says nothing
      "banner.*": _generic

A build into the library (its root, a company folder or a day in one) lands in the company's folder for today. A
build into any other folder (a tool's temp folder, say) is also filed there, unless copies are off (--no-copy). The
build a new one replaces the same day is kept in that day's _prev/. A cover letter goes beside the resume it goes
with, when that was built in the last week. A resume written for no company goes to _generic, by day too.

The company is, in order: the version's own `company:`; _generic for a version titled "Generic ...: ..." and the
like; a folder already in the library whose name starts the file name's words (so its spelling is reused); the
words the file name shares with the company in the version's title ("Company: Role"); the company of other versions
whose file names start with the same word; and last the first word of the file name.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from .content import ContentError, list_versions

CONFIG = "resume-kit.yaml"
PREV = "_prev"
GENERIC = "_generic"
# A name starting with one of these has no company in it, and a company taken from a title stops before one.
GENERIC_WORDS = frozenset({
    "ai", "ml", "llm", "detection", "security", "cybersecurity", "cyber", "engineer", "engineering", "senior", "sr",
    "staff", "principal", "lead", "manager", "director", "platform", "software", "data", "forward", "deployed", "fde",
    "soc", "soar", "ir", "general", "generic", "base"})
_KIND = frozenset({"resume", "cover", "letter", "coverletter"})
DAY = re.compile(r"\d{4}-\d\d-\d\d")  # a day folder's name
COVER_DAYS = 7  # a cover letter joins a resume built at most this many days before it


def today() -> str:
    return date.today().isoformat()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^A-Za-z0-9]+", text) if w]


def base_stem(filename: str) -> str:
    """A file's name without its extension and without the .prev, .spill, .applied or dated ending of a copy."""
    stem = Path(filename).stem
    return re.sub(r"(\.(prev|spill|applied)|\.(sent-)?\d{4}-\d\d-\d\d(-\d+)?)+$", "", stem)


def _title_company(title: str) -> list[str]:
    """The words of the company in a version's title: what stands before " — ", " - " or ": ", else all of it."""
    head = re.split(r"\s+[—–-]\s+|:\s+", title, maxsplit=1)[0]
    return _words(re.sub(r"\(.*?\)", " ", head))


def _generic_title(title: str) -> bool:
    words = [w.lower() for w in _title_company(title)]
    return bool(words) and (words in (["general"], ["base"], ["base", "resume"]) or words[-1] == "generic")


def is_cover(filename: str) -> bool:
    return any(w.lower() in ("cover", "coverletter") for w in _words(base_stem(filename)))


@dataclass
class Library:
    root: Path
    content: Path
    owner: str = ""                                           # the profile's name, which starts most file names
    companies: dict[str, str] = field(default_factory=dict)   # normalized leading words -> folder
    files: dict[str, str] = field(default_factory=dict)       # file name pattern -> folder
    _versions: dict[str, dict] | None = None

    # -- where things are

    def slot(self, folder: Path) -> str | None:
        """For a folder the library files into: "" for its root, the company for a company folder or a day in one.
        None for any other folder."""
        path, root = Path(folder).expanduser().resolve(), self.root.resolve()
        if not path.is_relative_to(root):
            return None
        parts = path.relative_to(root).parts
        if not parts:
            return ""
        company = parts[0]
        if company != GENERIC and company[0] in "._":
            return None
        return company if len(parts) == 1 or (len(parts) == 2 and DAY.fullmatch(parts[1])) else None

    def contains(self, folder: Path) -> bool:
        return Path(folder).expanduser().resolve().is_relative_to(self.root.resolve())

    def days(self, company: str) -> list[str]:
        """The company's day folders, oldest first."""
        folder = self.root / company
        return sorted(p.name for p in folder.iterdir() if p.is_dir() and DAY.fullmatch(p.name)) \
            if folder.is_dir() else []

    def cover_day(self, company: str, name: str, version: str | None = None) -> str:
        """The day folder a new cover letter belongs in: the latest recent one holding its resume, unless that one
        already has an earlier letter of this name; else today's."""
        now = today()
        version = version or self._version_of(name)
        output = self.versions().get(version, {}).get("output", "") if version else ""
        words = [w.lower() for w in self._after_owner(name) or []]
        for day in reversed(self.days(company)):
            if (date.fromisoformat(now) - date.fromisoformat(day)).days > COVER_DAYS:
                break
            there = [p for p in (self.root / company / day).glob("*.pdf") if not is_cover(p.name)]
            if any(p.stem == output or (words and [w.lower() for w in self._after_owner(p.stem) or []] == words)
                   for p in there):
                return day if day == now or not (self.root / company / day / f"{name}.pdf").exists() else now
        return now

    def folders(self) -> list[str]:
        """Company folders already there."""
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and p.name[0] not in "._")

    def canonical(self, name: str) -> str:
        """The folder a company called `name` belongs in: the configured one, else one already there under the same
        letters (the spelling with more capitals when there are two), else `name` with its words joined by _."""
        key = _norm(name)
        if key in self.companies:
            return self.companies[key]
        same = [f for f in self.folders() if _norm(f) == key]
        if same:
            return max(same, key=lambda f: (sum(c.isupper() for c in f), "_" in f, f))
        return "_".join(_words(name)) or GENERIC

    # -- what the versions say

    def versions(self) -> dict[str, dict]:
        if self._versions is None:
            self._versions = {}
            for name in list_versions(self.content):
                try:
                    data = yaml.safe_load((self.content / "variants" / f"{name}.yaml").read_text()) or {}
                except (OSError, yaml.YAMLError):
                    continue
                self._versions[name] = {k: str(data.get(k) or "") for k in ("title", "output", "company", "applied")}
        return self._versions

    def applied(self, stem: str) -> str:
        """The first day a version that writes this file was applied with, "" when none was."""
        days = [v["applied"][:10] for v in self.versions().values()
                if v["output"].lower() == stem.lower() and DAY.fullmatch(v["applied"][:10])]
        return min(days, default="")

    def cover_target(self, name: str) -> str | None:
        """The resume file stem a letter named `name` goes with, by the version it is named after or writes."""
        version = self._version_of(name)
        output = self.versions().get(version, {}).get("output", "") if version else ""
        return output if output and output.lower() != name.lower() else None

    def words(self, stem: str) -> list[str]:
        """What a file name says besides your name and "Resume"/"Cover Letter", lowercased."""
        return [w.lower() for w in self._after_owner(stem) or []]

    def _version_of(self, stem: str) -> str | None:
        """The version that writes this file: by its output name, else a letter named after the version."""
        low = stem.lower()
        by_output = [n for n, v in self.versions().items() if v["output"].lower() == low]
        return by_output[0] if by_output else next((n for n in self.versions() if n.lower() == low), None)

    def _after_owner(self, stem: str) -> list[str] | None:
        """The words after your name and "Resume"/"Cover Letter", or None when the name doesn't start with yours."""
        words, owner = _words(stem), [w.lower() for w in _words(self.owner)]
        if not owner or [w.lower() for w in words[:len(owner)]] != owner:
            return None
        rest = words[len(owner):]
        while rest and rest[0].lower() in _KIND:
            rest = rest[1:]
        while rest and rest[-1].lower() in _KIND:
            rest = rest[:-1]
        return rest

    def _listed(self, words: list[str]) -> str | None:
        """A configured or existing folder that the leading words name."""
        existing = {_norm(f) for f in self.folders()}
        for n in range(len(words), 0, -1):
            key = _norm("".join(words[:n]))
            if key in self.companies or key in existing:
                return self.canonical("_".join(words[:n]))
        return None

    def _from_title(self, words: list[str], title: str) -> str | None:
        """The leading words the file name shares with the title's company, spelled as the title does where it
        shows capitals."""
        shared = []
        for word, titled in zip(words, _title_company(title)):
            if word.lower() != titled.lower() or (shared and word.lower() in GENERIC_WORDS):
                break
            shared.append(titled if titled != titled.lower() else word)
        return self.canonical("_".join(shared)) if shared else None

    def _of_version(self, words: list[str], version: str) -> str | None:
        v = self.versions().get(version, {})
        if v.get("company"):
            return self.canonical(v["company"])
        if _generic_title(v.get("title", "")):
            return GENERIC
        return self._listed(words) or (self._from_title(words, v["title"]) if v.get("title") else None)

    def folder(self, filename: str, version: str | None = None) -> str | None:
        """The folder a file belongs in, or None for a name that is neither yours nor a version's."""
        name = Path(filename).name
        for pattern, folder in self.files.items():
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                return folder
        stem = base_stem(name)
        version = version or self._version_of(stem)
        words = self._after_owner(stem)
        if version:
            output = self.versions().get(version, {}).get("output", "")
            if words is None:  # a letter named after its version, or an output without your name
                own = self._after_owner(output) if output.lower() != stem.lower() else None
                words = own if own is not None else _words(stem)
            if found := self._of_version(words, version):
                return found
        if words is None:
            return None
        if listed := self._listed(words):
            return listed
        if not words or words[0].lower() in GENERIC_WORDS:
            return GENERIC
        return self._from_others(words) or self.canonical(words[0])

    def _from_others(self, words: list[str]) -> str | None:
        """The one folder the versions whose file names start with this word agree on (a cover letter's company)."""
        found = set()
        for name, v in self.versions().items():
            own = self._after_owner(v["output"])
            if own and own[0].lower() == words[0].lower() and (folder := self._of_version(own, name)):
                found.add(folder)
        return found.pop() if len(found) == 1 else None


def load(content: Path) -> Library | None:
    """The library the content directory's resume-kit.yaml sets up, or None."""
    path = content / CONFIG
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text()) or {}
        if not data.get("library"):
            return None
        companies = {_norm(str(k)): str(v) for k, v in (data.get("companies") or {}).items()}
        files = {str(k): str(v) for k, v in (data.get("files") or {}).items()}
        profile = content / "profile.yaml"
        owner = str((yaml.safe_load(profile.read_text()) or {}).get("name") or "") if profile.is_file() else ""
    except (AttributeError, yaml.YAMLError) as e:
        raise ContentError(f"{path}: {e}") from None
    return Library(Path(str(data["library"])).expanduser(), content, owner, companies, files)


def default_out(content: Path) -> Path:
    """Where a build goes without --out: $RESUME_KIT_OUT, else the library, else ~/Downloads."""
    if env := os.environ.get("RESUME_KIT_OUT"):
        return Path(env).expanduser()
    lib = load(content)
    return lib.root if lib else Path.home() / "Downloads"
