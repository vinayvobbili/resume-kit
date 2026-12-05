"""`resume organize`: file what already sits in the library into its company folders.

Loose files at the top move into <Company>/, earlier builds (<name>.prev.*) into <Company>/_prev/, and a folder that
spells a company another way is emptied into the company's folder. Files are only moved: nothing is deleted or
overwritten. When two files want one name, the newer keeps it and the older goes to _prev/ with its date. Nothing
moves without --apply, and every move is written to an undo log.
"""

from __future__ import annotations

import fnmatch
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .folders import PREV, Library, base_stem

LOG_DIR = ".organize-log"
MIN_AGE = 10  # minutes: a file changed more recently may still be building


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


def _wanted(lib: Library, plan: Plan) -> list[tuple[Path, Path, str]]:
    """(file, where it belongs, why) for everything out of place."""
    out = []
    merged = set()
    for name in lib.folders():
        target = lib.canonical(name)
        if target == name:
            continue
        merged.add(name)
        folder = lib.root / name
        plan.emptied.append(folder)
        for path in sorted(folder.rglob("*")):
            if path.is_file() and not path.name.startswith("."):
                out.append((path, lib.root / target / path.relative_to(folder), f"{name} is {target}"))
    for path in _visible(lib.root):
        if not path.is_file() or path.is_symlink():
            continue
        folder = lib.folder(path.name)
        if folder is None:
            plan.left.append(path)
            continue
        sub = lib.root / folder / PREV if ".prev." in path.name else lib.root / folder
        out.append((path, sub / path.name, "loose file"))
    for name in lib.folders() + ["_generic"]:
        folder = lib.root / name
        if name in merged or not folder.is_dir():
            continue
        out += [(p, folder / PREV / p.name, "earlier build") for p in _visible(folder)
                if p.is_file() and ".prev." in p.name]
    return out


def build_plan(lib: Library, min_age: float = MIN_AGE, skip: list[str] | None = None,
               now: float | None = None) -> Plan:
    plan = Plan(lib.root)
    wanted = _wanted(lib, plan)
    now = time.time() if now is None else now

    def group(path: Path) -> tuple[Path, str]:
        return path.parent, base_stem(path.name).lower()

    held: dict[tuple[Path, str], str] = {}  # a .docx, its .pdf and their earlier builds move together or not at all
    for src, _, _ in wanted:
        if any(fnmatch.fnmatch(src.name, pattern) for pattern in skip or []):
            held[group(src)] = "left out with --skip"
        elif now - src.stat().st_mtime < min_age * 60:
            held[group(src)] = f"it or another version of it changed in the last {min_age:g} minutes"
    targets: dict[Path, list[tuple[Path, str]]] = {}
    for src, dst, why in wanted:
        if reason := held.get(group(src)):
            plan.skipped.append((src, reason))
        else:
            targets.setdefault(dst, []).append((src, why))

    taken: set[str] = set()  # lowercased: the disk may not tell Acme from acme

    def free(path: Path) -> bool:
        return str(path).lower() not in taken and not os.path.lexists(path)

    def older_name(dst: Path, src: Path) -> Path:
        folder = dst.parent if dst.parent.name == PREV else dst.parent / PREV
        day = datetime.fromtimestamp(src.stat().st_mtime).strftime("%Y-%m-%d")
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
