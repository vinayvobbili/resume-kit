"""`resume organize`: file what already sits in the library into <Company>/<YYYY-MM-DD>/ folders.

Loose files at the top and files straight in a company folder move into that company's folder for their day, earlier
builds (<name>.prev.*) into the _prev/ of the day their resume went to, and a folder that spells a company another way
is emptied into the company's folder. A file's day is, in order: the day a record says exactly that file was sent
(--dates); the day its version was applied with, if the file is no newer than that; else the day it was built (its
modification time). A .docx follows its .pdf, and a cover letter the resume of the same job. What is already in a
day folder stays there. Files are only moved: nothing is deleted or overwritten. When two files want one name, the
newer keeps it and the older goes to _prev/ with its date. Nothing moves without --apply, and every move is written
to an undo log.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .folders import DAY, GENERIC, PREV, Library, base_stem, is_cover

LOG_DIR = ".organize-log"
MIN_AGE = 10  # minutes: a file changed more recently may still be building
NEAR = 3      # days: a cover letter no resume names goes with one built this close to it


@dataclass
class Move:
    src: Path
    dst: Path
    why: str


@dataclass
class Plan:
    root: Path
    moves: list[Move] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)  # would move, but not now
    left: list[Path] = field(default_factory=list)                 # a name that says nothing
    emptied: list[Path] = field(default_factory=list)              # merged folders, removed once empty


def _visible(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if not p.name.startswith((".", "~$")))


@dataclass
class _File:
    src: Path
    company: str
    home: Path      # the folder it was built in: its own, or the one holding its _prev/
    why: str
    day: str = ""   # the day folder it goes to
    keep: Path | None = None  # its place inside the company folder, when that is already settled

    @property
    def stem(self) -> str:
        return base_stem(self.src.name)

    @property
    def earlier(self) -> bool:
        return ".prev." in self.src.name or self.src.parent.name == PREV


def _built(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def _collect(lib: Library, plan: Plan) -> tuple[list[_File], list[_File]]:
    """(files out of place, files already in a day folder)."""
    wanted, placed = [], []
    for name in [*lib.folders(), GENERIC]:
        folder = lib.root / name
        if not folder.is_dir():
            continue
        company = name if name == GENERIC else lib.canonical(name)
        merged = company != name
        if merged:
            plan.emptied.append(folder)
        elif (folder / PREV).is_dir():
            plan.emptied.append(folder / PREV)
        for path in sorted(folder.rglob("*")):
            parts = path.relative_to(folder).parts
            if not path.is_file() or path.is_symlink() or any(p.startswith((".", "~$")) for p in parts):
                continue
            why = f"{name} is {company}" if merged else "in the company folder"
            if len(parts) == 1 or (len(parts) == 2 and parts[0] == PREV):
                wanted.append(_File(path, company, folder, why))
            elif DAY.fullmatch(parts[0]):
                day = parts[0]
                if len(parts) == 2 and ".prev." in path.name:
                    wanted.append(_File(path, company, path.parent, "earlier build", day, Path(day, PREV, path.name)))
                elif merged:
                    wanted.append(_File(path, company, path.parent, why, day, Path(*parts)))
                elif len(parts) == 2:
                    placed.append(_File(path, company, path.parent, "", day))
            elif merged:
                wanted.append(_File(path, company, path.parent, why, keep=Path(*parts)))
    for path in _visible(lib.root):
        if not path.is_file() or path.is_symlink():
            continue
        company = lib.folder(path.name)
        if company is None:
            plan.left.append(path)
        else:
            wanted.append(_File(path, company, lib.root, "loose file"))
    return wanted, placed


def _date(lib: Library, wanted: list[_File], placed: list[_File], dates: dict[str, str]) -> None:
    """Give every file out of place the day folder it goes to."""
    builds: dict[tuple, list[_File]] = {}  # a .pdf and its .docx, as one folder holds them
    for f in wanted:
        if f.keep is None and not f.earlier:
            builds.setdefault((f.company, f.home, f.stem.lower()), []).append(f)
    letters, resumes = [], [(f.company, f.stem, f.day) for f in placed if not is_cover(f.stem)]
    for files in builds.values():
        lead = max(files, key=lambda f: (f.src.suffix.lower() == ".pdf" and ".spill." not in f.src.name,
                                         f.src.stat().st_mtime))
        sent = ""
        if dates:
            sent = next((d for f in files if (d := dates.get(hashlib.sha256(f.src.read_bytes()).hexdigest()))), "")
        applied, built = lib.applied(lead.stem), _built(lead.src)
        if sent:
            day, why = sent, "sent that day"
        elif applied and built <= applied:
            day, why = applied, "applied that day"
        else:
            day, why = built, "built that day"
        for f in files:
            f.day, f.why = day, f"{f.why}; {why}"
        letter = is_cover(lead.stem) or lib.cover_target(lead.stem) is not None
        if letter and not sent:
            letters.append(files)
        elif not letter:
            resumes.append((lead.company, lead.stem, day))
    for files in letters:
        lead = files[0]
        target, words = (lib.cover_target(lead.stem) or "").lower(), lib.words(lead.stem)
        own = date.fromisoformat(lead.day)

        def apart(day: str, own: date = own) -> int:
            return abs((date.fromisoformat(day) - own).days)

        theirs = [(stem, day) for company, stem, day in resumes if company == lead.company]
        match = [day for stem, day in theirs if stem.lower() == target or (words and lib.words(stem) == words)]
        match = match or [day for _, day in theirs if apart(day) <= NEAR]
        if match:
            day = min(match, key=apart)
            for f in files:
                f.day, f.why = day, f.why if day == f.day else f"{f.why.split(';')[0]}; goes with its resume"
    for f in wanted:
        if f.keep is not None or not f.earlier:
            continue
        mine = [(home, files[0].day) for (company, home, stem), files in builds.items()
                if company == f.company and stem == f.stem.lower()]
        here = [day for home, day in mine if home == f.home]
        filed = [p.day for p in placed if p.company == f.company and p.stem.lower() == f.stem.lower()]
        f.day = max(here or [day for _, day in mine] or filed or [_built(f.src)])
        f.why = f"{f.why}; earlier build"


def build_plan(lib: Library, min_age: float = MIN_AGE, skip: list[str] | None = None,
               now: float | None = None, dates: dict[str, str] | None = None) -> Plan:
    """`dates`: {sha256 of a file's bytes: the day it was sent}, a record another tool keeps."""
    plan = Plan(lib.root)
    wanted, placed = _collect(lib, plan)
    _date(lib, wanted, placed, dates or {})
    now = time.time() if now is None else now

    def group(f: _File) -> tuple[str, str]:
        return f.company, f.stem.lower()

    held: dict[tuple[str, str], str] = {}  # a .docx, its .pdf and their earlier builds move together or not at all
    for f in wanted:
        if any(fnmatch.fnmatch(f.src.name, pattern) for pattern in skip or []):
            held[group(f)] = "left out with --skip"
        elif now - f.src.stat().st_mtime < min_age * 60:
            held[group(f)] = f"it or another version of it changed in the last {min_age:g} minutes"
    targets: dict[Path, list[tuple[Path, str]]] = {}
    for f in wanted:
        if reason := held.get(group(f)):
            plan.skipped.append((f.src, reason))
            continue
        inside = f.keep or (Path(f.day, PREV, f.src.name) if f.earlier else Path(f.day, f.src.name))
        targets.setdefault(lib.root / f.company / inside, []).append((f.src, f.why))

    taken: set[str] = set()  # lowercased: the disk may not tell Acme from acme

    def free(path: Path) -> bool:
        return str(path).lower() not in taken and not os.path.lexists(path)

    def older_name(dst: Path, src: Path) -> Path:
        folder = dst.parent if dst.parent.name == PREV else dst.parent / PREV
        day = _built(src)
        name, n = folder / f"{dst.stem}.{day}{dst.suffix}", 2
        while not free(name):
            name, n = folder / f"{dst.stem}.{day}-{n}{dst.suffix}", n + 1
        taken.add(str(name).lower())
        return name

    for dst, incoming in sorted(targets.items()):
        there = dst.exists()
        files = incoming + ([(dst, "an older file of the same name")] if there else [])
        files.sort(key=lambda f: f[0].stat().st_mtime, reverse=True)
        newest = files[0][0]
        for src, why in files[1:]:
            aside = Move(src, older_name(dst, src), why if src == dst else f"{why}; a newer file has this name")
            # the file standing at dst steps aside before the newer one arrives
            plan.moves.insert(len(plan.moves), aside)
        if newest != dst:
            plan.moves.append(Move(newest, dst, files[0][1]))
        taken.add(str(dst).lower())
    return plan


def apply(plan: Plan, now: datetime | None = None) -> tuple[Path | None, int, list[str]]:
    """Do the plan; (the undo log, files moved, problems). The log is rewritten after every move."""
    if not plan.moves:
        return None, 0, []
    now = now or datetime.now()
    log = plan.root / LOG_DIR / f"{now:%Y%m%d-%H%M%S}.json"
    log.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while log.exists():
        log, n = log.with_name(f"{now:%Y%m%d-%H%M%S}-{n}.json"), n + 1
    entries: list[dict] = []
    created: list[str] = []
    removed: list[str] = []
    problems: list[str] = []

    def save():
        log.write_text(json.dumps({"root": str(plan.root), "moves": entries, "created_dirs": created,
                                   "removed_dirs": removed}, indent=1), encoding="utf-8")

    for m in plan.moves:
        try:
            if os.path.lexists(m.dst):
                problems.append(f"{m.src}: {m.dst} already exists, left in place")
                continue
            missing = [d for d in (m.dst.parent, *m.dst.parent.parents) if not d.exists()]
            for d in reversed(missing):
                d.mkdir()
                created.append(str(d))
            os.rename(m.src, m.dst)
            entries.append({"from": str(m.src), "to": str(m.dst)})
            save()
        except OSError as e:
            problems.append(f"{m.src}: {e}")
    for folder in plan.emptied:
        for d in [*sorted((p for p in folder.rglob("*") if p.is_dir()), reverse=True), folder]:
            try:
                d.rmdir()  # only when nothing is left in it
                removed.append(str(d))
            except OSError:
                pass
    save()
    return log, len(entries), problems


def undo(log: Path) -> tuple[int, list[str]]:
    """Put back every file a log moved, newest move first; (files restored, problems)."""
    data = json.loads(log.read_text(encoding="utf-8"))
    for d in reversed(data.get("removed_dirs", [])):
        Path(d).mkdir(parents=True, exist_ok=True)
    restored, problems = 0, []
    for e in reversed(data["moves"]):
        src, dst = Path(e["from"]), Path(e["to"])
        if not os.path.lexists(dst):
            problems.append(f"{dst}: not there any more")
        elif os.path.lexists(src):
            problems.append(f"{src}: something is already there")
        else:
            src.parent.mkdir(parents=True, exist_ok=True)
            os.rename(dst, src)
            restored += 1
    for d in reversed(data.get("created_dirs", [])):
        try:
            os.rmdir(d)
        except OSError:
            pass
    return restored, problems


def render(plan: Plan, applied: bool = False) -> str:
    def rel(p: Path) -> str:
        return str(p.relative_to(plan.root))

    head = "applied" if applied else "plan (dry run: nothing has moved; add --apply)"
    out = [f"resume organize {head}: {plan.root}",
           f"{len(plan.moves)} to move, {len(plan.skipped)} skipped for now, {len(plan.left)} left alone"]
    out += [f"  {rel(m.src)} -> {rel(m.dst)}  ({m.why})" for m in plan.moves]
    out += [f"  skipped: {rel(p)}  ({why})" for p, why in plan.skipped]
    out += [f"  left alone: {rel(p)}  (its name says nothing; `files:` in resume-kit.yaml can place it)"
            for p in plan.left]
    return "\n".join(out)
