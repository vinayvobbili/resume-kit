"""resume: build, check, compare, and score tailored resume versions, and render their cover letters."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
from datetime import date
from pathlib import Path

import yaml

from . import (
    apply,
    atsterms,
    autoterms,
    cover,
    draft,
    facts,
    folders,
    gaps,
    organize,
    pagefit,
    score,
    terms,
    trace,
    verify,
    wording,
)
from .build import BuildError, build, preview
from .content import (
    ContentError,
    content_dir,
    library,
    list_versions,
    load_profile,
    mark_applied,
    picked,
    raw_version,
    resolve,
)

OUT_HELP = "output directory (default: $RESUME_KIT_OUT, else the library in resume-kit.yaml, else ~/Downloads)"


def cmd_list(args) -> int:
    if args.json:  # for tools that keep a version's PDF (jobwatch finds the version that built a resume by its output)
        own = [(name, raw_version(name), wording.state(name)) for name in list_versions()]
        # own_summary: the headline and summary were written for this version (or reviewed for it), as `wording` says
        print(json.dumps([{"name": name, "title": v.get("title", ""), "output": v.get("output", ""),
                           "posting": v.get("posting", ""), "applied": str(v.get("applied") or ""),
                           "own_summary": w["ready"], "wording": w}
                          for name, v, w in own], indent=2, ensure_ascii=False))
        return 0
    print(f"content: {content_dir()}")
    for name in list_versions():
        v = raw_version(name)
        applied = f"  (applied {v['applied']})" if v.get("applied") else ""
        print(f"{name:<14} {v.get('title', '')}{applied}")
    return 0


def cmd_applied(args) -> int:
    day, new = mark_applied(args.version, args.on or date.today())
    if args.json:
        print(json.dumps({"version": args.version, "applied": day, "changed": new}))
    else:
        print(f"{args.version}: applied {day}" if new else f"{args.version}: already applied {day} (kept)")
    return 0


def cmd_show(args) -> int:
    print(resolve(args.version).text(), end="")
    return 0


def cmd_gaps(args) -> int:
    profile = load_profile()
    for b in profile["career_breaks"]:
        print(f"Shown as a career break: {b['dates']}" + (f" ({b['reason']})" if b["reason"] else ""))
    found = gaps.find(profile, least=args.months)
    if not found:
        print(f"No gap of {args.months} months or more between your jobs"
              + (" that a career break doesn't already show." if profile["career_breaks"] else "."))
        return 0
    for g in found:
        where = f"after {g.after}" + (f", before {g.before}" if g.before else ", to now")
        print(f"Gap: {g.dates()} ({g.months} months), {where}")
    print("\nTo show it plainly, add this to profile.yaml. Fill in only what is true, or leave it blank:\n")
    print(gaps.block(found), end="")
    return 0


def cmd_facts(args) -> int:
    chosen = picked(args.version) if args.version else {}
    for key, heading, items in library():
        if args.section and args.section not in (key, key.removeprefix("roles.")):
            continue
        print(f"{key}: {heading}")
        order = chosen.get(key, [])
        for i, text in items.items():
            mark = f"{order.index(i) + 1:>2}" if i in order else ("  " if not args.version else " -")
            text = " ".join(str(text).split())
            if args.width and len(text) > args.width:
                text = text[:args.width - 1] + "…"
            print(f"  {mark} {i}: {text}")
    return 0


def cmd_trace(args) -> int:
    if not args.versions and not args.text:
        sys.exit("resume trace: name a version, or pass --text FILE")
    flagged = 0
    runs = [(name, lambda n=name: trace.trace(resolve(n), least=args.least)) for name in args.versions]
    runs += [(str(p), lambda p=p: trace.trace_text(Path(p).read_text(), least=args.least)) for p in args.text]
    for name, run in runs:
        rows = run()
        hits = [r for r in rows if r.flagged]
        flagged += len(hits)
        print(f"{name}: {len(rows)} claims, {len(hits)} flagged")
        for r in hits if args.flagged else rows:
            mark = "!!" if r.flagged else "ok"
            print(f"  {mark} {r.covered:4.0%} [{r.where}] {r.claim}")
            print(f"       backed by: {', '.join(r.best) or 'nothing'}"
                  + (f"; in no fact: {', '.join(r.unbacked)}" if r.unbacked else ""))
    return 1 if flagged else 0


def cmd_diff(args) -> int:
    a, b = resolve(args.a).text().splitlines(), resolve(args.b).text().splitlines()
    sys.stdout.writelines(line + "\n" for line in difflib.unified_diff(a, b, args.a, args.b, lineterm="", n=0))
    return 0


def cmd_check(args) -> int:
    failed = skipped = 0
    for name in args.versions or list_versions():
        spec = resolve(name)
        problems = facts.check(spec, reuse=args.reuse)
        failed += bool(problems)
        skipped += bool(spec.meta.get("removed_ids")) and not args.reuse
        print(f"{name}: " + ("ok" if not problems else "\n  " + "\n  ".join(problems)))
    if skipped:
        print(f"{skipped} sent variants skipped for removed ids")
    return 1 if failed else 0


def cmd_build(args) -> int:
    names = list_versions() if args.all else args.versions
    if not names:
        print("name a version, or use --all", file=sys.stderr)
        return 2
    bad = 0
    for name in names:
        def make(name=name):
            return build(name, args.out, as_sent=args.as_sent, allow_spill=args.allow_spill, copy=not args.no_copy)

        try:
            result = make() if args.as_sent else autoterms.build_fitting(name, make)
        except BuildError as e:  # one version that can't be sent again doesn't stop the rest of --all
            print(f"error: {e}", file=sys.stderr)
            bad += 1
            continue
        print(result.summary(), file=sys.stderr if result.held_back else sys.stdout)
        if args.allow_spill and result.pages > result.target:
            print(f"warning: --allow-spill replaced {name}'s files with a build past its page target", file=sys.stderr)
        bad += not result.ok
        if args.preview:
            for img in preview(result.pdf):
                print(f"  preview: {img}")
    return 1 if bad else 0


def cmd_cover(args) -> int:
    result = cover.cover(args.letter, args.out, args.name, args.to, args.version)
    print(result.summary())
    if args.preview:
        for img in preview(result.pdf):
            print(f"  preview: {img}")
    return 0 if result.ok else 1


def cmd_organize(args) -> int:
    if args.undo:
        restored, problems = organize.undo(args.undo.expanduser())
        print("\n".join([f"restored {restored} files from {args.undo}", *(f"  {p}" for p in problems)]))
        return 1 if problems else 0
    content = content_dir()
    lib = folders.load(content)
    if not lib:
        raise ContentError(f"no library: set `library:` in {content / folders.CONFIG}")
    if not lib.root.is_dir():
        raise ContentError(f"{lib.root} is not a folder")
    try:
        dates = json.loads(args.dates.expanduser().read_text()) if args.dates else {}
        if not all(isinstance(d, str) and folders.DAY.fullmatch(d) for d in dates.values()):
            raise ValueError("every value must be a YYYY-MM-DD day")
    except (OSError, AttributeError, ValueError) as e:
        raise ContentError(f"--dates {args.dates}: {e}") from None
    plan = organize.build_plan(lib, min_age=args.min_age, skip=args.skip, dates=dates)
    print(organize.render(plan, applied=args.apply))
    if not args.apply:
        return 0
    log, moved, problems = organize.apply(plan)
    if log:
        print(f"moved {moved} files; undo log: {log}\nto put them back: resume organize --undo {log}")
    for p in problems:
        print(f"  not moved: {p}")
    return 1 if problems else 0


def cmd_draft(args) -> int:
    text = sys.stdin.read() if args.posting == "-" else Path(args.posting).expanduser().read_text()
    ats = atsterms.load(args.terms) if args.terms else None
    d = draft.draft(args.name, text, title=args.title, parent=args.parent, output=args.output, force=args.force,
                    ats_terms=ats)
    print(d.summary())  # keywords are judged and added at its build (autoterms.build_fitting): a model takes a while
    return 0


def cmd_auto_terms(args) -> int:
    """For tools: {asked, off, must} as JSON on stdin. asked: the confirmed terms the posting asks for (left out: the
    ones it names); off: terms to leave off this version; must: those the posting requires. Adds them and prints
    {added, judged_by, limited, left_off} (autoterms.py): judged_by is the model that judged them, or "patterns: <why
    no model did>"; limited is {term: its limit} for those asked for and left off because of it; left_off, those the
    key skills line had no room for."""
    try:
        said = json.loads(sys.stdin.read() or "{}")
        asked, off, must = said.get("asked"), said.get("off"), said.get("must")
    except (ValueError, AttributeError):
        raise ContentError("auto-terms reads a JSON object {asked, off, must} on stdin") from None
    added = autoterms.add(args.version, asked, off, must=must)
    print(json.dumps({"added": added, "judged_by": autoterms.JUDGED.get(args.version, ""),
                      "limited": autoterms.HELD.get(args.version, {}),
                      "left_off": autoterms.LEFT.get(args.version, [])}, ensure_ascii=False))
    return 0


def cmd_wording(args) -> int:
    """Show where a version's headline and summary come from; with --set, check and write new ones; with
    --reviewed, record that you read them and they fit."""
    names = list_versions() if args.all else [args.version] if args.version else []
    if not names:
        print("name a version, or use --all", file=sys.stderr)
        return 2
    if args.set and args.version:
        text = sys.stdin.read() if args.set == "-" else Path(args.set).expanduser().read_text(encoding="utf-8")
        headline, summary = wording.load_set(text)
        if args.check:
            problems, notes = wording.fit(args.version, headline, summary, strict=bool(args.by))
            row = {"version": args.version, "problems": problems, "notes": notes}
            print(json.dumps(row, indent=2, ensure_ascii=False) if args.json else "\n".join(problems + notes) or "passes")
            return 1 if problems else 0
        rows = [wording.set_wording(args.version, headline, summary, by=args.by or "")]
    elif args.reviewed and args.version:
        rows = [wording.review(args.version)]
    else:
        rows = [wording.state(n) for n in names]
        if args.titles and args.version:
            rows[0]["titles"] = wording.titles()
        if args.all and args.not_ready:
            rows = [r for r in rows if not r["ready"]]
    if args.json:
        print(json.dumps(rows if args.all else rows[0], indent=2, ensure_ascii=False))
    else:
        print("\n".join(wording.to_text(r, brief=args.brief) for r in rows))
    return 0


def cmd_fit_page(args) -> int:
    got = pagefit.fit_page(args.version, most=args.most)
    if args.json:
        print(json.dumps(got, indent=2, ensure_ascii=False))
    else:
        print(f"{got['version']}: {got['note']}"
              + (f"\n  added {', '.join(got['added'])}" if got["added"] else "")
              + (f"\n  took off {', '.join(got['removed'])}" if got["removed"] else ""))
    return 0 if got["pages"] <= got["target"] else 1


def cmd_verify(args) -> int:
    got = verify.verify(args.version, fix=args.fix, pdf=Path(args.pdf) if args.pdf else None, model=not args.no_model)
    print(json.dumps(got, indent=2, ensure_ascii=False) if args.json else verify.to_text(got))
    return 0


def cmd_score(args) -> int:
    data = score.score(args.version, [Path(p) for p in args.postings], backend=args.backend, context=args.context)
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else score.to_text(data, brief=args.brief),
          end="")
    return 1 if data.get("errors") else 0


def cmd_terms(args) -> int:
    found = terms.load()
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False, default=str))
        return 0
    for term, entry in found.items():
        backing = [f"backed by {', '.join(entry['backed_by'])}" if entry.get("backed_by") else "",
                   f"in your words: {entry['said']}" if entry.get("said") else "",
                   f"limit: {entry['limit']}" if entry.get("limit") else "",
                   "added by itself whatever its limit" if entry.get("auto") is True else ""]
        print(f"{term}: {'; '.join(b for b in backing if b)} ({entry.get('confirmed', '')})")
    return 0


def cmd_add_term(args) -> int:
    """Confirm terms (with --backed-by or --said) and show them on one of the version's skills lines."""
    if args.remove:
        rows = [{"term": t, "removed": terms.remove(args.version, t)} for t in args.terms]
    else:
        if (args.backed_by or args.said or args.limit) and not args.dry_run:
            for t in args.terms:
                terms.confirm(t, args.backed_by, args.said or "", limit=args.limit or "")
        act = terms.plan if args.dry_run else terms.add
        rows = [act(args.version, t, args.near or "") for t in args.terms]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    for r in rows:
        if "removed" in r:
            print(f"{r['term']}: {'taken off' if r['removed'] else 'was not on'} {args.version}")
        else:
            print(f"{r['term']} {'would go' if args.dry_run else 'goes'} on the {terms.LABEL} line:\n  {r['after']}")
            if note := r.get("note"):
                print(f"  note: {note}")
            if limit := args.limit or r.get("limit"):
                print(f"  limit: {limit} (the line prints the keyword alone; it is not added by itself)"
                      if (terms.find(r["term"]) or ("", {}))[1].get("auto") is not True else f"  limit: {limit}")
    return 0


def cmd_plan_terms(args) -> int:
    """For tools: [{term, near}] as JSON on stdin, what adding each would print, changing nothing."""
    try:
        asks = json.loads(sys.stdin.read() or "[]")
    except ValueError:
        raise ContentError("plan-terms reads a JSON list of {term, near} on stdin") from None
    rows = []
    for a in asks if isinstance(asks, list) else []:
        if not isinstance(a, dict) or not a.get("term"):
            continue
        try:
            rows.append(terms.plan(args.version, str(a["term"]), str(a.get("near") or "")))
        except ContentError as e:
            rows.append({"term": str(a["term"]), "error": str(e)})
    print(json.dumps(rows, indent=2, ensure_ascii=False))
    return 0


def cmd_answers(args) -> int:
    print(yaml.safe_dump(apply.answers(args.section), sort_keys=False, allow_unicode=True), end="")
    return 0


def cmd_ats(args) -> int:
    if not args.name:
        print("\n".join(apply.ats_names()))
        return 0
    pb = apply.ats_playbook(args.name)
    if not args.js:
        pb.pop("helpers")
    print(yaml.safe_dump(pb, sort_keys=False, allow_unicode=True, width=110), end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="resume", description=__doc__)
    p.add_argument("--content", help="content directory (default: $RESUME_KIT_CONTENT, then ~/.config/resume-kit/content)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("list", help="list resume versions")
    s.add_argument("--json", action="store_true", help="each version's name, title, output, posting and applied date")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="print a version as plain text")
    s.add_argument("version")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("applied", help="record the day you applied with a version (its `applied:`); a day already "
                       "there is kept")
    s.add_argument("version")
    s.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD", help="the day (default: today)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_applied)

    s = sub.add_parser("facts", help="every fact a version can pick, by id; with --version, its picks in order")
    s.add_argument("section", nargs="?", help="one section: skills, a role id, open_source or certs")
    s.add_argument("--version", help="number the facts this version picks, in its order; - marks the rest")
    s.add_argument("--width", type=int, default=0, help="cut each fact's text to this many characters")
    s.set_defaults(fn=cmd_facts)

    s = sub.add_parser("gaps", help="time between your jobs that no career break shows yet, with a profile.yaml "
                       "block for each (its dates filled in, the rest left to you)")
    s.add_argument("--months", type=int, default=6, help="the shortest gap to list (default: 6 months)")
    s.set_defaults(fn=cmd_gaps)

    s = sub.add_parser("trace", help="each claim in a version's headline and summary, with the fact that backs it; "
                       "flags claims no fact backs (exit 1 if any)")
    s.add_argument("versions", nargs="*")
    s.add_argument("--text", action="append", default=[], metavar="FILE", help="also trace the sentences of a "
                   "cover letter or message (repeatable); the greeting and signature are skipped")
    s.add_argument("--least", type=float, default=0.5, help="flag a claim when no one fact has this share of its "
                   "words (default 0.5)")
    s.add_argument("--flagged", action="store_true", help="list only the flagged claims")
    s.set_defaults(fn=cmd_trace)

    s = sub.add_parser("diff", help="compare two versions line by line")
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(fn=cmd_diff)

    s = sub.add_parser("check", help="run fact guardrails (default: every version)")
    s.add_argument("versions", nargs="*")
    s.add_argument("--reuse", action="store_true",
                   help="check versions already applied with against every rule, as `build` does before sending again")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("build", help="render .docx + .pdf and check the page target")
    s.add_argument("versions", nargs="*")
    s.add_argument("--all", action="store_true")
    s.add_argument("--out", type=Path, help=OUT_HELP)
    s.add_argument("--preview", action="store_true", help="also write page JPEGs")
    s.add_argument("--as-sent", action="store_true",
                   help="re-render a version already applied with as it was sent, without guardrails added since "
                        "(not a copy to send again)")
    s.add_argument("--allow-spill", action="store_true",
                   help="replace the real files with a build that spills past its page target (default: it is "
                        "written as <name>.spill.pdf beside them, which stay untouched, and the build fails). "
                        "The build it replaces is kept as <name>.prev.pdf either way")
    s.add_argument("--no-copy", action="store_true",
                   help="leave each version's copy_to folders and the library alone: a trial build (say, --all "
                        "--out into a scratch folder to count spills) never replaces a copy you or a tool reads")
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("cover", help="render a markdown cover letter to .docx + .pdf with the resume's letterhead; "
                       "refuses a claim a guardrail forbids (a sentence that denies it passes, and is printed), warns past one page")
    s.add_argument("letter", help="markdown file: paragraphs, optionally a first line '# Subject' and a greeting")
    s.add_argument("--name", help="output file name without extension (default: the letter's file name)")
    s.add_argument("--to", help="greeting: 'Dear <to>,' replaces the letter's own (default 'Dear Hiring Team,' "
                   "when the letter has none)")
    s.add_argument("--version", help="take the contact line from this resume version (it may hide or swap a link)")
    s.add_argument("--out", type=Path, help=OUT_HELP)
    s.add_argument("--preview", action="store_true", help="also write page JPEGs")
    s.set_defaults(fn=cmd_cover)

    s = sub.add_parser("organize", help="file what sits loose in the library into <company>/<day> folders (dry run "
                       "unless --apply); moves only, nothing deleted or overwritten")
    s.add_argument("--apply", action="store_true", help="move the files; without it, only print the plan")
    s.add_argument("--dates", type=Path, metavar="FILE",
                   help='JSON {sha256 of a file: "YYYY-MM-DD"}: the day exactly that file was sent, from your records')
    s.add_argument("--undo", type=Path, metavar="LOG", help="put back every file an undo log moved")
    s.add_argument("--min-age", type=float, default=organize.MIN_AGE, metavar="MINUTES",
                   help="leave files changed more recently (default %(default)s)")
    s.add_argument("--skip", action="append", default=[], metavar="PATTERN",
                   help="leave files whose name matches (repeatable)")
    s.set_defaults(fn=cmd_organize)

    s = sub.add_parser("draft", help="draft a tailored version from a job posting (facts ordered by relevance)")
    s.add_argument("name", help="new version name, e.g. acme-sre")
    s.add_argument("posting", help="posting text file, or - to read it from stdin")
    s.add_argument("--title", help="version title (default: the name)")
    s.add_argument("--from", dest="parent", help="version to extend (default: the closest one that shows every role, with dates)")
    s.add_argument("--output", help="output file stem")
    s.add_argument("--force", action="store_true", help="overwrite an existing version")
    s.add_argument("--terms", type=Path, metavar="FILE",
                   help="the posting's ATS terms as JSON (a list of terms, or `jobwatch ats KEY --format json`'s "
                        "result); default: read from the posting here")
    s.set_defaults(fn=cmd_draft)

    s = sub.add_parser("wording", help="where a version's headline and summary come from, and whether they were "
                       "written for its posting; --set checks and writes new ones, --reviewed records that they fit")
    s.add_argument("version", nargs="?")
    s.add_argument("--all", action="store_true", help="every version")
    s.add_argument("--set", metavar="FILE", help="{headline, summary} as JSON or YAML (- for stdin): checked against "
                   "your facts, then written to the version")
    s.add_argument("--by", help="the model that wrote them (held to every check: each claim traced to a fact, no "
                   "title or rank you never had); leave it out for your own words")
    s.add_argument("--check", action="store_true", help="with --set: say what fails, write nothing")
    s.add_argument("--reviewed", action="store_true", help="you read them as they are and they fit this job")
    s.add_argument("--titles", action="store_true", help="also list the titles a written headline may lead with")
    s.add_argument("--not-ready", action="store_true", help="with --all: only the versions that need a review")
    s.add_argument("--brief", action="store_true", help="one line per version: state, whose, applied, headline lead")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_wording)

    s = sub.add_parser("fit-page", help="fill a version's last page (or pull it back within its target) with the "
                       "confirmed facts most relevant to its posting; renders a few times")
    s.add_argument("version")
    s.add_argument("--most", type=int, default=pagefit.MOST_TRIES, help="most renders to try (a few seconds each)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_fit_page)

    s = sub.add_parser("verify", help="check a built version as a careful reader would: overstated claims, one fact "
                       "twice, a buried bullet, a repeated phrase, an unbacked Key skills term, page fill, certifications")
    s.add_argument("version")
    s.add_argument("--fix", action="store_true", help="put right what can be, in the version's own file (then build "
                   "it again)")
    s.add_argument("--pdf", help="the built PDF, to measure its pages and fill")
    s.add_argument("--no-model", action="store_true", help="only the checks that need no model")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("score", help="score a version against job postings with shortlist-ai")
    s.add_argument("version")
    s.add_argument("postings", nargs="*", help="posting files (.md/.txt/.pdf/.docx); default: the version's `posting:`")
    s.add_argument("--backend", default=os.environ.get("RESUME_KIT_BACKEND"),
                   help="agy or local (agy:<model> picks a model), or several in the order to try "
                        "(agy:model-a,agy:model-b,local: each that fails or is out of quota falls back to the "
                        "next). Default $RESUME_KIT_BACKEND, else the `scoring:` block of jobwatch.yaml in the "
                        "content dir, else agy then local. Free scorers only: the paid claude API is used only as "
                        "claude:<model> until YYYY-MM-DD, until that day (an API credit that ends), or as a monthly "
                        "credit in that jobwatch.yaml, which jobwatch caps and counts")
    s.add_argument("--context", metavar="FILE",
                   help="facts beyond the resume, one per line (where you are based, your work authorization), added to "
                        "what the scorer reads: shortlist-ai blinds the resume's own location")
    s.add_argument("--json", action="store_true", help="print shortlist's full JSON")
    s.add_argument("--brief", action="store_true",
                   help="print only the score, the gaps, and the requirements not fully met")
    s.set_defaults(fn=cmd_score)

    s = sub.add_parser("terms", help="the keywords you confirmed are true of you, and what backs each (terms.yaml)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_terms)

    s = sub.add_parser("add-term", help="show a confirmed keyword on a version's Key skills line; with "
                       "--backed-by or --said, confirm it first (only what you say is true of you)")
    s.add_argument("version")
    s.add_argument("terms", nargs="+", metavar="term")
    s.add_argument("--backed-by", action="append", default=[], metavar="ID",
                   help="a fact in profile.yaml that shows the term in other words (repeatable)")
    s.add_argument("--said", help="where and how the term is true of you, in your own words")
    s.add_argument("--limit", help="the term is true only in a limited way (\"personal project\", \"coursework "
                   "only\"): it is then never added by itself")
    s.add_argument("--near", help="a fact that backs it, for --dry-run of one not confirmed yet")
    s.add_argument("--dry-run", action="store_true", help="print the line it would change; change nothing")
    s.add_argument("--remove", action="store_true", help="take the term off the version (it stays confirmed)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_add_term)

    s = sub.add_parser("plan-terms", help="for tools: what adding each term would print (JSON [{term, near}] on "
                       "stdin), changing nothing")
    s.add_argument("version")
    s.set_defaults(fn=cmd_plan_terms)

    s = sub.add_parser("auto-terms", help="for tools: add the confirmed keywords a posting asks for (JSON "
                       "{asked, off, must} on stdin)")
    s.add_argument("version")
    s.set_defaults(fn=cmd_auto_terms)

    s = sub.add_parser("answers", help="standard application-form answers")
    s.add_argument("section", nargs="?")
    s.set_defaults(fn=cmd_answers)

    s = sub.add_parser("ats", help="quirks for an applicant tracking system (or list them)")
    s.add_argument("name", nargs="?", help="system name or a host, e.g. greenhouse, jobs.ashbyhq.com")
    s.add_argument("--js", action="store_true", help="include the JavaScript helpers")
    s.set_defaults(fn=cmd_ats)

    args = p.parse_args(argv)
    if args.content:
        os.environ["RESUME_KIT_CONTENT"] = args.content
    try:
        return args.fn(args)
    except (ContentError, BuildError, score.ScoreError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
