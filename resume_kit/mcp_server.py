"""MCP server exposing resume-kit to Claude: versions, builds, guardrails, scoring, form answers."""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import apply, autoterms, cover, draft, facts, score, terms, wording
from .build import build, preview
from .content import ContentError, content_dir, raw_version, resolve
from .content import list_versions as _list_versions

server = MCPServer(
    "resume-kit",
    instructions=(
        "Tailored resume versions built from one fact library (a content directory; list_versions shows "
        "which). To tailor a resume for a job, call draft_version with the posting (or write variants/<name>.yaml "
        "that picks and orders ids from profile.yaml), tailor its headline and summary, then call build_version; it must hit its page target and pass "
        "check_facts. score_version shows what a screener sees missing. Never add a claim to profile.yaml "
        "that the candidate has not confirmed, and never close a gap that a guardrail marks as real."
    ),
)


@server.tool()
def list_versions() -> dict:
    """List resume versions with their title and applied date, and the content directory in use."""
    out = []
    for name in _list_versions():
        v = raw_version(name)
        out.append({"version": name, "title": v.get("title", ""), "applied": v.get("applied"),
                    "output": v.get("output"), "posting": v.get("posting")})
    return {"content": str(content_dir()), "versions": out}


@server.tool()
def show_version(version: str) -> str:
    """The resolved resume as plain text (what the PDF will say)."""
    return resolve(version).text()


@server.tool()
def check_facts(version: str | None = None, reuse: bool = False) -> dict:
    """Run the fact guardrails (forbidden claims, required facts) on one version or all of them. A version
    already applied with skips rules added after it was sent; reuse: check it as a copy to send again, against
    every rule (what build_version holds it to)."""
    names = [version] if version else _list_versions()
    return {n: facts.check(resolve(n), reuse=reuse) or "ok" for n in names}


@server.tool()
def build_version(version: str, out_dir: str | None = None, with_preview: bool = False,
                  as_sent: bool = False, allow_spill: bool = False) -> dict:
    """Render .docx and .pdf (default RESUME_KIT_OUT, else the library, else ~/Downloads; a library files each
    under <company>/<today>/), check the page target, report overflow.
    A build is a copy to send: a version already applied with must pass every guardrail, the ones added since it
    was sent too. as_sent: re-render it as it was sent instead (not to send again). A build past its page target
    does not replace the existing files: it comes back as <name>.spill.pdf (held_back true) and the files and
    copy_to copies stay as they were; allow_spill replaces them anyway. The build replaced is kept as <name>.prev.pdf."""
    def make():
        return build(version, Path(out_dir) if out_dir else None, as_sent=as_sent, allow_spill=allow_spill)

    r = make() if as_sent else autoterms.build_fitting(version, make)
    result = {"version": version, "pages": r.pages, "target_pages": r.target, "ok": r.ok,
              "last_page_fill": round(r.fill, 2), "docx": str(r.docx), "pdf": str(r.pdf)}
    if added := [n for n in r.notes if n.startswith(autoterms.SAID)]:
        result["added_keywords"] = added[0].removeprefix(autoterms.SAID).split("; ")
    if r.held_back:
        result.update(held_back=True, lines_over=r.lines_over)
    if r.previous:
        result["previous_pdf"] = str(r.previous)
    if r.filed:
        result["library_pdf"] = str(r.filed)
    if r.overflow:
        result["overflow_text"] = r.overflow
    if r.long_name:
        result["file_name_warning"] = r.long_name
    if with_preview:
        result["preview_images"] = [str(p) for p in preview(r.pdf)]
    return result


@server.tool()
def build_cover_letter(letter: str, name: str | None = None, to: str | None = None, version: str | None = None,
                       out_dir: str | None = None, with_preview: bool = False) -> dict:
    """Render a markdown cover letter (a file path, or a name in the content directory's letters/) to .docx and
    .pdf with the resume's letterhead and look, one page. It refuses a claim a forbidden guardrail matches, so a
    letter can't claim what a resume can't; a sentence that denies the term ("I have not run X in production")
    passes and comes back in `disclaimers`, to show the user. name: output file name without extension (default the letter's);
    to: the greeting's addressee (default "Hiring Team" when the letter has no greeting); version: take the
    contact line from that resume version."""
    r = cover.cover(letter, Path(out_dir) if out_dir else None, name, to, version)
    result = {"letter": letter, "pages": r.pages, "target_pages": r.target, "ok": r.ok, "docx": str(r.docx),
              "pdf": str(r.pdf)}
    if r.notes:
        result["disclaimers"] = r.notes
    if r.overflow:
        result["overflow_text"] = r.overflow
    if r.long_name:
        result["file_name_warning"] = r.long_name
    if with_preview:
        result["preview_images"] = [str(p) for p in preview(r.pdf)]
    return result


@server.tool()
def draft_version(name: str, posting_text: str, title: str | None = None, parent: str | None = None,
                  force: bool = False) -> dict:
    """Draft a tailored version for a job posting: saves the posting, takes the shape of the closest existing
    version (or `parent`; versions that leave a role off or undated are only used when named) but extends only
    the general version that one is built on (`extends`; `shape` names the closest), and picks and orders
    skill, bullet and open-source ids by relevance to the posting, keeping the shape's counts so the page
    target holds. A model, when one answers, keeps only the skill lines the posting calls for and puts
    each role's ownership bullets first. Ids a forbidden guardrail matches are never picked. Headline and
    summary start as a general version's (one written for no posting), never another job's: `wording` says
    whose they are. Rewrite them from confirmed facts only, short (a headline of one line: title and two
    focus areas; a summary of about four lines, under 500 characters). The summary covers what the person did
    over the last five years or so at a high level, in plain sentences that make the reader read on: lead with
    what they built recently (AI projects, where they have them), not job titles, and keep a short clause for
    the posting's own field. Years of experience stay; tool counts, case counts and percentages belong in the
    job bullets. Then check_facts, build_version and score_version."""
    d = draft.draft(name, posting_text, title=title, parent=parent, force=force)
    # confirmed keywords the posting asks for are judged and added at build_version (added_keywords there)
    return {"version": name, "file": str(d.path), "extends": d.parent, "shape": d.shape, "posting": str(d.posting),
            "changes": {k: {"parent": a, "draft": b} for k, (a, b) in d.changed.items()},
            "forbidden_ids": d.forbidden, "posting_terms_not_in_profile": d.missing_terms,
            "wording": wording.state(name), "summary": d.summary()}


@server.tool()
def score_version(version: str, postings: list[str] | None = None, backend: str | None = None) -> dict:
    """Score the built resume against job postings (file paths; default: the version's posting) with
    shortlist-ai, with free scorers only (the paid Claude API only as "claude:<model> until YYYY-MM-DD", before
    that day, or as a monthly credit in the content dir's jobwatch.yaml, which jobwatch caps and counts; the
    result's credit_spend says what it cost). backend: agy or local, or several in the
    order to try ("agy:model-a,agy:model-b,local"; one out of quota falls to the next); default
    $RESUME_KIT_BACKEND, else jobwatch.yaml's `scoring:` chain in the content dir, else agy then local. Returns per-job score, must-haves met, gaps, and per-requirement
    verdicts with quotes, plus which backend scored and why any before it failed. gap_notes marks gaps that a
    guardrail says are real, which must not be papered over."""
    return score.score(version, [Path(p) for p in postings] if postings else None,
                       backend=backend or os.environ.get("RESUME_KIT_BACKEND"))


@server.tool()
def add_term(version: str, term: str, backed_by: list[str] | None = None, said: str | None = None,
             near: str | None = None, remove: bool = False, limit: str | None = None) -> dict:
    """Show a keyword the candidate confirmed on a version's "Key skills" line (that version only; the other lines
    stay as written), then build_version. A term must be confirmed first, and this does it with exactly one of: backed_by, the ids of
    profile facts that show it in other words, which the candidate agreed support it; or said, the candidate's own
    words for where and how it is true of them, quoted as they gave it. Never write `said` yourself and never
    confirm a term the candidate didn't. near: a fact that backs it. A `note` in the result (the line is past its
    size, or the resume already says it) is for the candidate to hear.
    limit: a few words when the candidate says it is true only in a limited way ("personal project", "coursework
    only", "familiarity only"): it is then never added by itself. remove: take it off the version again (it stays
    confirmed). Returns the line before and after, and `limit` when the term has one: tell the candidate, since the
    line prints the keyword alone."""
    try:
        if remove:
            return {"term": term, "removed": terms.remove(version, term)}
        if backed_by or said or limit:
            terms.confirm(term, backed_by or [], said or "", limit=limit or "")
        return terms.add(version, term, near or "")
    except ContentError as e:
        raise ToolError(str(e)) from e


@server.tool()
def application_answers(section: str | None = None) -> dict:
    """Standard answers for application forms: contact, work_authorization, experience_years, screening,
    salary, defaults, eeo. Omit section for everything."""
    return apply.answers(section)


@server.tool()
def ats_playbook(system: str) -> dict:
    """Quirks, shared rules, and JavaScript helpers for an applicant tracking system
    (greenhouse, ashby, lever, taleo, workday, linkedin, eightfold, icims, avature) or a job-page host."""
    try:
        return apply.ats_playbook(system)
    except ContentError as e:
        raise ToolError(str(e)) from e  # an unexpected error reaches the client as a bare "Error executing tool"


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
