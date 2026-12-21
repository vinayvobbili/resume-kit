# resume-kit guide

The details behind the [README](../README.md): the content folder, every option a version can set, drafting from a
posting, guardrails, scoring, the MCP server, and the ATS notes.

## Your content

Content lives **outside this repo**, so your personal data never ends up in it:

```sh
cp -R examples/content ~/my-resume-facts                # then replace the facts with yours
mkdir -p ~/.config/resume-kit && ln -s ~/my-resume-facts ~/.config/resume-kit/content
```

resume-kit looks for content in the `--content` flag, then `$RESUME_KIT_CONTENT`, then `~/.config/resume-kit/content`. If none of those exist, it falls back to the example and says so. Keep your content in its own private repo if you want history. Keep `answers.yaml` out of version control.

```
profile.yaml          every fact that can appear, keyed by id; `pages:` sets the page target
variants/<name>.yaml  one resume version: headline, summary, and which ids in what order
guardrails.yaml       forbidden claims and required facts, each with its reason
terms.yaml            keywords you confirmed are true of you, and what backs each (`resume add-term`)
postings/             saved job descriptions, for `resume score`
answers.yaml          your standard application-form answers (copy answers.example.yaml)
```

## Versions

A tailored version inherits the resume content it doesn't set. What belongs to one application (`title`, `output`, `posting`, `applied`, `notes`) is never inherited, so a version tailored from another doesn't pick up its posting or applied date:

```yaml
# variants/acme.yaml
extends: base
title: Acme Corp — Staff Detection Engineer
output: Alex_Rivera_Resume_Acme_Detection
posting: postings/acme-detection-engineer.md
headline: Staff Detection Engineer  •  Detection-as-Code, Threat Hunting & Incident Response
summary: >-
  ...
skills: [detection, cloud_security, engineering, appsec]
roles:
  northwind: [detection_as_code, ir_lead, iam_guardrails, paved_road]   # only the roles you change
drop: [iam_diff]                                                          # remove ids from any list (a role id drops the role)
undated: [contoso]                                                        # show these roles without dates
undated_education: true                                                   # leave graduation dates off (education `dates:`)
education_lines: [security_coursework]                                    # skills ids printed under the first school (never inherited)
hide_contact: [github.com]                                                # leave contact entries off that contain these
replace_contact: {alex.rivera@example.com: arivera@northwind.example}     # show another entry in one's place
waive: [github-link]                                                      # required guardrails this version skips (never a forbidden one)
copy_to: [~/.local/share/jobwatch/resume]                                 # folders a build also copies the PDF into (this version only)
company: Acme                                                             # its folder in the library, when the title and file name don't say
```

## A career break

Time away from work (caring for family, health, study, a move) reads best said plainly, with its dates, rather than
left as an unexplained gap. Add it to `profile.yaml` beside your roles:

```yaml
career_breaks:
- id: family_break
  dates: Mar 2022 – Present
  reason: Full-time caregiver for a family member     # optional, your own words
  activities:                                         # optional: only what you really did
    cloud_course: Completed an online course in cloud architecture
```

It prints in Professional Experience where its dates fall, as **Career Break | Full-time caregiver for a family
member** with its dates, and the activities as bullets. A break can't have a title or an employer: it is never shown
as a job, and resume-kit adds nothing you didn't write. Leave the reason and activities out and it shows only
"Career Break" and the dates, which is enough. Every version shows it; `drop: [family_break]` leaves it off one.

`resume gaps` lists the gaps of six months or more (`--months N` for another length) between your jobs, and since the
last one, that no break shows yet, with a block like the one above for each: the dates filled in, the rest left blank
for you.

## Drafting from a posting

To start a tailored version from a job posting, let resume-kit draft it:

```sh
resume draft acme-sre posting.md --title "Acme — Senior SRE"   # or: some-command | resume draft acme-sre -
```

The draft takes the shape of the existing version that reads most like the posting (how many skills, bullets and open-source items, its drops and page settings), so the page target holds, but it extends only the general version that one is built on (one with no `posting:`, such as `base`): what it took from the versions in between is written into its own file as plain values, and it resolves to exactly the same resume. So one resume per job is built from a general version and the fact library, never from another job's version: an edit or a keyword taken off one never changes another, and a redraft (`--force`) never takes its shape from a version built on itself. A version that leaves a role off or shows one without dates is never chosen on its own; pass `--from` to take its shape anyway.

Versions written before this may still extend another job's version. `resume chains` lists them (read only), and `resume flatten NAME [--dry-run]` rebuilds one on its general version the same way, refusing when the resume or where its headline and summary came from would change. `resume list` lists every version even when one has a broken `extends:` (a loop, or a missing version): that one comes with an `error` and a line on stderr. Every write to a version file takes one lock across processes and replaces the file in one step, and a file whose `extends:` would loop is refused. It picks and orders ids by how much of the posting's wording each fact shares, uses only one wording of a fact when the profile keeps several, and never picks a fact that a forbidden guardrail matches (a retired project, say). Nothing is reworded, so the guardrails still hold. The headline and summary are the only free text, and the parent's were often written for another employer's role, so the draft never keeps those: it starts from the closest general version's (one with no `posting:`, such as `base`) and records that in its `wording:` block. When you rewrite the summary, cover the last five years or so at a high level, in plain sentences that make the reader read on: lead with what you built recently (AI projects, where you have them), not job titles, and keep a short clause for the posting's own field. Years of experience stay; tool counts, case counts and percentages belong in the job bullets. It also lists posting terms that no fact mentions: possible gaps, or just different wording.

Two picks go to a model, the same chain that judges keywords, because shared wording gets them wrong: which skill lines the posting calls for (never more than the parent shows, fewer when the rest are about something else) and which bullets open each role (what you own there first). With no model to answer, skill lines go by wording, the latest role opens with the bullet your general version opens it with, and the draft says so.

The draft also reads the posting's ATS terms (must-haves count double) and prefers, for the slots the version already has, a fact whose own words print terms nothing picked shows yet; a fact much longer than the lines it would replace gets no such boost. It then reports the ATS percentage by relevance alone, after this step and with the Key skills line, which picked fact covers each term, and why each other term isn't (no fact prints it, a guardrail marks it a real gap, the page budget, or the line's cap of 8). Only the facts you already have are used. Give your own reading of the posting with `--terms FILE` (a JSON list of terms, or `jobwatch ats KEY --format json`'s result).

```sh
resume wording acme-sre                   # whose headline and summary these are, and whether they're ready to send
resume wording acme-sre --set new.yaml    # {headline, summary}: checked against your facts, then written
resume wording acme-sre --reviewed        # you read them and they fit this job
resume fit-page acme-sre                  # last page ends in blank space: add the most relevant confirmed facts
```

`--set` with `--by MODEL` is for wording a model wrote: every claim must trace to a fact (`resume trace`), the headline must lead with a title you held or already use, no rank word may appear that no fact or title shows, and they must be short enough to read at a glance (a headline of at most 100 characters and three parts, a summary of at most 500). Your own words (no `--by`) are refused only by a guardrail; a long one gets a note. A version stays "needs review" until its wording was written for it or you reviewed it; editing the text by hand makes it yours.

## Keywords you confirmed

A posting often asks for a word your facts show in other words: "fine-tuned a reranker" is machine learning, and an applicant tracking system's keyword search only finds the word itself. `terms.yaml` in the content folder lists the keywords you confirmed are true of you, each with what backs it: the ids of facts that show it (`backed_by`), or where and how it is true in your own words (`said`). A version shows them with `add_terms: [term, ...]`, on one skills line of their own ("Key skills: ..."), the first of its skills; every other line prints as written:

```sh
resume add-term acme "machine learning" --backed-by rerank_eval   # confirm it from a fact, and add it to acme
resume add-term acme Kubernetes --said "Ran the team's two Kubernetes clusters for two years"
resume add-term acme Kubernetes --dry-run                         # print the line it would change
resume add-term acme Kubernetes --remove                          # off the version again; it stays confirmed
resume add-term acme Rust --said "Wrote a small tool on weekends" --limit "personal project"
resume terms                                                      # what you confirmed, and what backs each
```

**A limited keyword is not added by itself.** A skills line prints only the keyword, so a limit on it would be lost. A term is limited when its entry has `limit: <short words>` (by hand, or `add-term --limit`), or else when the model reading your words and backing facts finds only a personal project or proof of concept, coursework, or familiarity, and no work fact that shows it (with no model, patterns decide, and lean to limited). `auto: true` on the entry overrides. You can still add it yourself, and `add-term`, `plan-terms` and `auto-terms` (`limited`) name the limit.

The line is in order: what the posting must have, then what it names most. A term the resume already says elsewhere isn't repeated. It holds 8: adding by itself never passes that, and your own add may, with a note. `add_terms` is the version's own, like `title`, and `resume check` fails a version that adds a term nobody confirmed. Build afterwards: the page target still holds. jobwatch's ATS check does this from a click, showing the fact and the new line first. A version that still keeps `add_terms` by skills line (`{id: [terms]}`) moves to the one line at its next build; one already applied with prints as it was sent.

**Confirmed keywords a posting asks for are added by themselves.** Each `resume build` of a version not yet applied with, puts on the confirmed keywords the version's posting asks for and its resume doesn't show (jobwatch also passes the ones its own reading of the posting found). Each is judged first: a model says whether the posting really asks for it in that sense, and whether it must have it. The model is the scoring chain's, in its order: Claude first while a credit is open (an entry with an `until` day ahead, or the monthly credit jobwatch's caps allow, whose spend goes in its ledger), then agy and local; a chain of free models stays free. With no model, the build says so and why (`Keywords judged by patterns: ...`; `resume auto-terms` prints it as `judged_by`), and a keyword the posting names is taken as asked for. Either way a word only the equal-opportunity, privacy or other legal notices name is never added ("gender identity" asks for no identity work). `RESUME_KIT_AUTO_TERMS=0` turns it off. The result says which (`Keywords added by themselves:`). One you take off (`--remove`) stays off that version, and one that would push the resume past its page target or fail a fact check comes off again. Nothing you haven't confirmed is ever added.

## Guardrails

`guardrails.yaml` lists claims that must never appear (with the reason) and facts that must. They're checked on every build, which also makes it safe to let an AI assistant write versions.

When you correct a fact, give its rule `since: <date>`: versions you applied with before then keep checking clean, since they record what you sent. Building one is a copy to send again, so `build` holds it to every rule (`resume check --reuse` shows what it would trip); `build --as-sent` re-renders the record as it was sent.

Without any rule, a version also fails when an open-source item it picks reads as work done for an employer: it says "in-house" or names the employer of one of your roles. Move that fact to the role's bullets. If the work is public all the same, list its id under `open_source.public` in `profile.yaml`.

## Links and the upstream heading

Two optional keys under `open_source` in `profile.yaml`:

```yaml
open_source:
  heading: Open Source
  upstream:                  # added to the heading only on a resume that shows one of these items
    heading: " & Upstream Contributions"
    items: [initech_patch]
  links:                     # words as printed in an item or the heading: where they go
    sigma-lint: https://example.com/sigma-lint
```

The linked words are underlined and clickable in the .docx and the PDF. The text itself stays plain, so fact checks, scoring and `resume show` never see a URL. Each phrase is linked where it first stands as whole words in a line. `resume draft` says when it leaves every upstream item off.

## Page target

The build fails unless the PDF hits its target (`pages:` in `profile.yaml`, or in a version), and it prints the text that spilled over, so you know what to trim. It also notes when a version is under its target or its last page is mostly blank.

A last page that ends short of full is filled by spacing, not content: the build spreads the spare room over the section and role gaps (up to +40%), then the paragraph and bullet gaps (up to +40%), then the line height (up to +10%), trying each stretch for real and never adding a page. Turn it off with `fill: false` in `profile.yaml` or a version, or `resume build --no-fill`.

A build that fails never replaces what a good build left. Each build renders in a hidden temp folder inside the output folder, and only a build that passes (fact checks, then the page target) is moved over `<output>.pdf` and `<output>.docx` and copied to the `copy_to` folders. One that spills past its target is written beside them as `<output>.spill.pdf` and `<output>.spill.docx` instead: the build exits non-zero and prints the page count and how many lines are over, and the real files and the `copy_to` copies stay as they were. `resume build NAME --allow-spill` (the MCP tool's `allow_spill`) replaces the real files with the spilled build anyway, and says so loudly. The build a good one replaces is kept as `<output>.prev.pdf` and `<output>.prev.docx`, one generation, so one bad rebuild can be undone by copying the `.prev` file back. A spilled build never replaces `.prev`, so it always holds the last build that hit its target; the next good build clears the `.spill` files. `copy_to` folders get no `.prev`. Cover letters are not covered by this: `resume cover` still writes straight to its output.

## The library: one folder per company

To keep every resume you build in one place, as `<library>/<Company>/<YYYY-MM-DD>/<files>`, add `resume-kit.yaml` to your content folder:

```yaml
library: ~/Documents/resumes
companies:                 # optional: leading words of a file name (or a folder) -> the folder to use
  initech labs: Initech
files:                     # optional: file name pattern -> folder, for names that say nothing
  "banner.*": _generic
```

- A build into the library (no `--out`, with `RESUME_KIT_OUT` unset or pointing there, or `--out` naming a company or day folder in it) lands in the company's folder for today. A build on a later day gets a new folder, so what you sent stays as it was. The build one replaces the same day is kept in that day's `_prev/`; on the day a version was applied with, the first file a rebuild replaces is also kept there as `<output>.applied.pdf`.
- A build into any other folder, such as a job tracker's temp folder, writes there as asked and is filed in the library too. `--no-copy` turns that off, for a trial build.
- A cover letter goes beside the resume it goes with, when that was built in the last week.
- The company is the version's `company:`, else read from its file name and title, reusing a folder that is already there. A general version (titled "Generic ...: ...", "Base resume" and the like) goes to `_generic`.

`resume organize` files what already sits loose there or straight in a company folder, moves `.prev` files into their day's `_prev/`, and merges a folder that spells a company another way (`initech_labs` beside `InitechLabs`). A file's day is the day a record says exactly that file was sent (`--dates FILE`, a JSON object from a file's SHA-256 to `YYYY-MM-DD`, for a tool that keeps what you submitted); else the day its version was applied with, if the file is no newer; else the day it was built. A `.docx` follows its `.pdf`, and a cover letter its resume. It prints the plan; `--apply` carries it out. Files are only moved: nothing is deleted or overwritten, and of two files that want one name the older goes to `_prev/` with its date. Files changed in the last 10 minutes wait (`--min-age`), `--skip PATTERN` leaves some out, and `resume organize --undo LOG` puts a run back from the log it wrote.

## CLI

```sh
resume list                         # versions, the content dir in use, and applied dates
resume show acme                    # plain text of a version
resume diff base acme               # what a version changes
resume facts northwind --version acme  # every fact id in a section, acme's picks numbered in order
resume trace acme                   # each headline and summary claim with the facts behind it; flags unbacked ones
resume trace --text letter.md       # the same for a cover letter or message (greeting and signature skipped)
resume draft acme-sre posting.md    # draft a tailored version from a posting
resume add-term acme Kubernetes --said "..."  # confirm a keyword in your words and show it on acme's skills
resume check                        # guardrails on every version
resume build acme --preview         # -> ~/Downloads/<output>.{docx,pdf}, or the library; page JPEGs go to ~/.cache/resume-kit/previews
resume organize                     # what would move into the library's company/day folders; --apply moves it
resume build --all --out /tmp/x     # RESUME_KIT_OUT also sets the default directory
resume build acme --allow-spill     # replace the files with a build past its page target (default: <output>.spill.pdf beside them)
resume cover acme-detection-engineer --name Alex_Rivera_Cover_Acme --to "Acme Detection Team"
                                    # a markdown letter -> <out>/Alex_Rivera_Cover_Acme.{docx,pdf}; see Cover letters
resume score acme                   # score against the version's posting (or pass posting files)
resume score acme --brief           # just the score, the gaps, and what isn't fully met
resume score acme --json            # everything as JSON, with the version, the postings and when it was scored (a tool can keep it)
resume score acme --backend agy:model-a,agy:model-b,local   # try each in order; one that fails or is out of quota falls to the next
resume answers eeo                  # standard form answers
resume ats jobs.ashbyhq.com --js    # quirks of the ATS behind a URL, with JS helpers
```

## Cover letters

`resume cover LETTER [--name OUT] [--to "Hiring Team"] [--version V] [--out DIR] [--preview]` renders a cover letter written as markdown to `.docx` and `.pdf` with the same letterhead (your name and contact line from `profile.yaml`), fonts and margins as `resume build`, so a letter and a resume sent together look like one set. Files go where `build` writes (`--out`, else `RESUME_KIT_OUT`, else the library, else `~/Downloads`; in the library, to the company's day folder with its resume, else today's), named `--name` or the letter's file name. `LETTER` is a path, or a name in the content directory's `letters/` (see `examples/content/letters/`).

A letter is plain paragraphs separated by blank lines:

- An optional first line `# Subject` becomes a bold subject line.
- A first paragraph that opens "Dear", "Hello" or "Hi" is the greeting. Without one the greeting is "Dear Hiring Team,"; `--to Globex` writes "Dear Globex," and replaces the letter's own.
- A last paragraph of only a closing ("Sincerely,") and your name is the sign-off; the name always comes from `profile.yaml`, and the closing defaults to "Sincerely,".
- `--version` takes the contact line from that resume version, for one that hides or swaps a link.

The letter is held to the `forbidden` rules in `guardrails.yaml` (the ones `resume check` runs on resumes), and nothing is rendered if a sentence claims one. Unlike a resume, a letter may name a forbidden term to deny it: a sentence with a cue such as "have not", "haven't", "never", "no hands-on", "without", "rather than", "instead of" or "not yet" passes, and the build prints it as `disclaimer, allowed: <rule id>: <sentence>` so you see what got through ("have not only run X" is no cue). `resume build` has no such leniency. The target is one page: it warns, with the text that spilled over, when the letter runs onto a second.

## Scoring

`resume score` builds the version and runs `shortlist jobs` on the PDF. shortlist-ai turns each posting into must-have and nice-to-have requirements, judges each one with quotes that it checks against the resume, and computes the score in code. `resume score` lists the must-haves a posting asks for that the resume doesn't show; a gap that matches a guardrail is labeled as a real gap, not a wording problem to paper over.

Real output for the bundled example (`resume --content examples/content score acme`, local backend):

```
Staff Detection Engineer: 79/100, must-haves 4/5
  Gaps (must-haves not fully met):
    - Production Kubernetes security experience
      real gap, don't add it; guardrail kubernetes: Only tutorial-level Kubernetes; nothing production.
  Requirements:
    ✅ years_experience (must-have) “Senior Security Engineer at Northwind Traders (5 yrs 6 mos, current role)”
    ✅ python (must-have) “Automated phishing triage with a Python and SOAR pipeline”
    ✅ sigma_or_siem_query (must-have) “Moved 300+ detections to detection-as-code: Sigma rules with unit tests ...”
    ✅ aws_security (must-have) “Designed organization-wide IAM guardrails (SCPs, permission boundaries) for 140 AWS accounts”
    ❌ kubernetes_security (must-have)
    ✅ giac_certifications (nice-to-have) “Certifications: AWS Certified Security – Specialty, GIAC Certified Incident Handler (GCIH)”
    🟡 open_source_tooling (nice-to-have) “Moved 300+ detections to detection-as-code”
```

A gap without a guardrail note usually means the experience is there but the resume doesn't show it clearly. That's worth a wording fix, backed by a fact in `profile.yaml`.

Install shortlist-ai separately (`pip install 'shortlist-ai[local]'`; drop `[local]` if you'll only use `--backend claude`), or point `RESUME_KIT_SHORTLIST` at its `shortlist` executable. `--backend local`, the default, runs an MLX model on Apple Silicon so the resume never leaves your machine. `--backend claude` uses the Anthropic API.

`resume score` itself uses free scorers (agy, then local) and never the paid `claude` backend: `claude` in a list of several backends is skipped with a notice, and `claude` alone is refused. The one opt-in is for an API credit that ends: write the entry with its last day, `claude:claude-sonnet-5-5 until 2026-12-20` (in `--backend`, `$RESUME_KIT_BACKEND` or the `fallback` of the `scoring:` block). Until that day (in New York time) it is tried first and the others follow; on that day and after, it is skipped with a notice like any claude entry, and alone it is refused. A date that isn't YYYY-MM-DD, or a missing model, counts as no date. resume-kit checks only the date: jobwatch keeps the spend caps (`jobwatch credit`). 
A credit that renews monthly (`claude:<model> monthly 11`, jobwatch's other form) needs [jobwatch](https://github.com/vinayvobbili/jobwatch), which keeps the caps and the spend ledger. With the entry in `scoring.fallback` of the content folder's `jobwatch.yaml`, a list that names Claude in any form is first put to `jobwatch resume-credit`: while the caps allow, the credit is tried first and the tokens it used go in jobwatch's ledger (`credit_spend` in the result says the cost). Otherwise Claude is left out with jobwatch's reason, the free scorers take over, and a later run asks again. If jobwatch can't be found or asked, Claude is left out too; set `RESUME_KIT_JOBWATCH` to its executable when it isn't on `PATH` or in `~/.local/bin`. Without such an entry in that file, a monthly entry is skipped with a notice.

## MCP server

```sh
claude mcp add resume-kit -s user -- /path/to/resume-kit/.venv/bin/resume-kit-mcp
```

The server has these tools:
- `list_versions`
- `show_version`
- `check_facts`
- `build_version` (optionally with preview images)
- `build_cover_letter`
- `score_version`
- `application_answers`
- `ats_playbook`

Its instructions tell the assistant never to add unconfirmed facts, and never to "close" a gap that a guardrail marks as real.

## Applicant tracking systems

`resume_kit/ats.yaml` collects quirks of Greenhouse, Ashby, Taleo, Workday, LinkedIn, and Eightfold, learned while filling in real applications. It also has JavaScript helpers for mapping an unfamiliar form's fields (labels, required flags, choices), setting React-controlled inputs and native selects, and listing required fields that are still empty. It's meant for an assistant filling in a form under your supervision, and its first rule is to stop before Submit.

## Tests

```sh
pytest -m "not render"   # fast: resolution, guardrails, scoring (with a fake shortlist), ATS lookup, MCP
pytest                   # also renders the examples and checks page targets and overflow reports
```

Tests only ever use the fictional example content.

`scripts/check` runs what CI runs (ruff, then pytest on Python 3.11 and 3.13); `git config core.hooksPath .githooks` makes it run before every push.

## Rebuilding the demo video

`scripts/demo/make-video --docs` rebuilds `docs/resume-kit-demo.mp4` and `docs/demo.gif`. See [scripts/demo/README.md](../scripts/demo/README.md).
