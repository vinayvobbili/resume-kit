"""The commands that list versions and their `extends:` chains: `resume list`, `resume chains`, `resume flatten`.

`list` never fails for every version because one can't be read (an `extends:` that loops or names a missing version):
it lists the rest, and the broken one with its own file's title and output and an `error`, and says so on stderr.
"""

from __future__ import annotations

import json
import sys

from . import rebase, wording
from .content import ContentError, _read, content_dir, list_versions, raw_version


def _entry(name: str) -> tuple[dict, str]:
    """(the version's row for `list --json`, the error that kept it from resolving or "")."""
    try:
        v, w = raw_version(name), wording.state(name)
        return {"name": name, "title": v.get("title", ""), "output": v.get("output", ""),
                "posting": v.get("posting", ""), "applied": str(v.get("applied") or ""),
                "own_summary": w["ready"], "wording": w}, ""
    except ContentError as e:
        try:
            own = _read(content_dir() / "variants" / f"{name}.yaml")
        except (ContentError, ValueError):
            own = {}
        own = own if isinstance(own, dict) else {}
        return {"name": name, "title": own.get("title", ""), "output": own.get("output", ""),
                "posting": own.get("posting", ""), "applied": str(own.get("applied") or ""),
                "own_summary": False, "error": str(e)}, str(e)


def _say_broken(broken: list[tuple[str, str]]) -> None:
    for name, error in broken:
        print(f"resume list: {name} can't be read ({error}); fix its `extends:` (`resume chains` shows every chain)",
              file=sys.stderr)


def cmd_list(args) -> int:
    rows = [(name, *_entry(name)) for name in list_versions()]
    broken = [(name, err) for name, _, err in rows if err]
    if args.json:  # for tools that keep a version's PDF (jobwatch finds the version that built a resume by its output)
        # own_summary: the headline and summary were written for this version (or reviewed for it), as `wording` says
        print(json.dumps([row for _, row, _ in rows], indent=2, ensure_ascii=False))
    else:
        print(f"content: {content_dir()}")
        for name, row, err in rows:
            applied = f"  (applied {row['applied']})" if row["applied"] else ""
            print(f"{name:<14} {row['title']}{applied}" + ("  [can't be read]" if err else ""))
    _say_broken(broken)
    return 0


def cmd_chains(args) -> int:
    got = rebase.chains()
    if args.json:
        print(json.dumps(got, indent=2, ensure_ascii=False))
        return 0
    print(f"{len(got['chained'])} of {got['versions']} versions extend another job's version "
          "(`resume flatten NAME` builds one on its general version instead)")
    for c in got["chained"]:
        print(f"  {' -> '.join(c['chain'])}")
    for b in got["broken"]:
        print(f"  can't be read: {b['name']}: {b['error']}")
    return 0


def cmd_flatten(args) -> int:
    got = rebase.flatten(args.version, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(got, ensure_ascii=False))
        return 0
    verb = "would extend" if args.dry_run else "now extends"
    print(f"{got['version']} {verb} {got['to']} (was {got['from']}); written into it: {', '.join(got['keys'])}. "
          "It resolves to the same resume.")
    return 0


def add_parsers(sub) -> None:
    s = sub.add_parser("list", help="list resume versions")
    s.add_argument("--json", action="store_true", help="each version's name, title, output, posting and applied date")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("chains", help="the versions that still extend another job's version (read only)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_chains)

    s = sub.add_parser("flatten", help="build a version on its general version (base and the like) instead of "
                       "another job's: what it inherited is written into its own file; refused if the resume would "
                       "change")
    s.add_argument("version")
    s.add_argument("--dry-run", action="store_true", help="say what would change, write nothing")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_flatten)
