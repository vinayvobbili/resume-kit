"""Writing a version file safely: one writer at a time, never half a file, never an `extends:` loop.

Every change to variants/<name>.yaml goes through `write_version`, inside `locked` when it reads the file first
(a read-modify-write): two tools changing versions at once (a Prepare, a night batch, a keyword added by hand) take
turns on one lock across processes, and a reader sees the old file or the new one, never a truncated one. A file
whose `extends:` would lead back to itself is refused before it is written, so one bad base can never break every
other version that reads the chain.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import yaml

try:
    import fcntl
except ImportError:  # no flock on this system: writes stay atomic, only the turn-taking is lost
    fcntl = None

_held = threading.local()


def lock_path(variants: Path) -> Path:
    """The lock for one content folder: in the temp folder, so the content folder (often a git repo) stays clean."""
    key = hashlib.sha256(str(variants.resolve()).encode()).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"resume-kit-{key}.lock"


@contextlib.contextmanager
def locked(variants: Path) -> Iterator[None]:
    """Hold the content folder's write lock: other processes wait their turn. Re-entrant within a thread."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    with open(lock_path(variants), "a") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_UN)


def write(path: Path, text: str) -> None:
    """Replace the file in one step (a temp file beside it, then a rename), keeping its permissions."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def extends_of(variants: Path, name: str) -> str | None:
    """The version a version's own file extends (None when it extends nothing or isn't there)."""
    try:
        data = yaml.safe_load((variants / f"{name}.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None
    return data.get("extends") if isinstance(data, dict) else None


def loop(variants: Path, name: str, parent: str | None) -> list[str]:
    """The chain `name -> parent -> ...` when it would come back to a version already in it, else []."""
    chain, cur = [name], parent
    while cur:
        if cur in chain:
            return chain + [cur]
        chain.append(cur)
        cur = extends_of(variants, cur)
    return []


def refuse_loop(variants: Path, name: str, parent: str | None) -> None:
    from .content import ContentError

    if found := loop(variants, name, parent):
        raise ContentError(f"{name} can't extend {parent}: the chain would loop ({' -> '.join(found)}). Extend a "
                           "general version (one written for no posting, such as base) instead")


def write_version(path: Path, text: str) -> None:
    """Write a version file atomically, refusing one whose `extends:` would loop back to it."""
    from .content import ContentError

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ContentError(f"{path.name}: would not be valid YAML ({e})") from None
    if isinstance(data, dict):
        refuse_loop(path.parent, path.stem, data.get("extends"))
    with locked(path.parent):
        write(path, text)


def descendants(variants: Path, name: str) -> set[str]:
    """Every version whose `extends:` chain passes through `name` (not `name` itself)."""
    parent = {p.stem: extends_of(variants, p.stem) for p in variants.glob("*.yaml")}
    out: set[str] = set()
    for v in parent:
        seen, cur = {v}, parent.get(v)
        while cur and cur not in seen:
            if cur == name:
                out.add(v)
                break
            seen.add(cur)
            cur = parent.get(cur)
    out.discard(name)
    return out
