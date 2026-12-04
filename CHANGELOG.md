# Changelog

## Unreleased

### Fixed

- `resume draft` failed with a `KeyError` when the version it extended was a sent one naming a project since removed from the profile.
- `resume draft` no longer picks a project's own line together with an "Also:" line that names it, which made the build fail its fact checks. A version that has both anyway is built with that project taken out of the "Also:" line, and the build says so.
- A drafted version's PDF name keeps acronyms in capitals: `..._Staff_AI_Engineer.pdf`, not `..._Staff_Ai_Engineer.pdf`. Each word is spelled as the version's title spells it, else a known acronym (AI, ML, SRE, QA, UI, API, AWS and the like) in capitals, else capitalized. Names already written to a version are left as they are.
- `resume build` no longer overwrites a good PDF and .docx with a build that spills past its page target. Builds render in a temp folder and are moved into place only once they hit the target; a spilled build is written as `<name>.spill.pdf` / `.spill.docx` beside the real files, exits non-zero with the page count and lines over, and leaves the files and the `copy_to` copies untouched.

### Added

- `resume score --context FILE`: facts the resume can't carry to the scorer, such as where you are based and your work authorization, are handed to shortlist-ai, which blinds the resume's own location and so listed "based in the United States" as missing.
- Keywords you confirmed: `terms.yaml` in the content folder lists the keywords true of you, each backed by the facts that show it in other words or by your own words, and a version shows them with `add_terms:`, appended to one of its skills lines (the one sharing the term's words, else one labelled or written as a list of tools, never tacked onto a sentence when a list is there). `resume add-term VERSION TERM --backed-by ID` (or `--said "..."`) confirms and adds one, `--dry-run` prints the line it would change, `--remove` takes it off; `resume terms` lists them; `resume plan-terms` answers tools in JSON; MCP `add_term` does the same. `resume check` fails a version that adds a term nobody confirmed.
- `education_lines:` in a version prints facts from the skills pool as lines of their own under the first education entry, for coursework that should not read as a work skill. A guardrail sees them as indented lines, so a rule can allow a statement there and nowhere else.
- Work done for an employer can no longer be filed under open source unnoticed: `resume check` and `resume build` fail a version whose open-source pick says "in-house" or names the employer of a role, and `resume draft` never picks one. Move the fact to the role's bullets, or list its id in `open_source.public` in `profile.yaml` if the work is public.
- `resume list --json` says whether each version sets its own headline or summary (`own_summary`). A fresh `resume draft` inherits both from its parent, so a tool that attaches the built PDF can label it a draft until someone tailors them.
- `resume score --json` (and MCP `score_version`) now also say which `version` was scored, the `postings` it was judged against and when (`scored_at`, local time with its offset), so a tool that keeps the result knows what it is.
- `resume build --allow-spill` (MCP `build_version`: `allow_spill`) replaces the files with a spilled build anyway, with a warning.
- The build a good one replaces is kept as `<name>.prev.pdf` / `.prev.docx` (one generation); a spilled build never replaces it.
- `resume build --no-copy` leaves each version's `copy_to` folders alone, so a trial build (`--all --out` into a scratch folder, to count which versions spill) never replaces the copy another tool reads, such as a fit scorer keyed to the file's bytes.
