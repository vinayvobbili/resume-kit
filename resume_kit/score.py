"""Score a built resume against job postings with shortlist-ai.

shortlist-ai (https://github.com/vinayvobbili/shortlist-ai) reads the PDF the way a
screener would: it turns each posting into requirements, judges each one with quotes
checked against the resume, and lists the must-haves the resume doesn't show. Each gap
is checked against the guardrails, so a gap you can't honestly close is labeled as one.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import facts
from .build import build
from .content import ContentError, content_dir, resolve

CACHE = Path(os.environ.get("RESUME_KIT_CACHE", Path.home() / ".cache" / "resume-kit"))
MARK = {"met": "✅", "partial": "🟡", "not_met": "❌"}
# Free scorers only, never shortlist-ai's paid `claude` (Anthropic API) backend: agy runs on the Antigravity
# subscription's quota, local is the shared on-device server. An entry is `backend` or `backend:model`.
BACKENDS = ("agy", "local")
try:
    from zoneinfo import ZoneInfo
    EASTERN = ZoneInfo("America/New_York")
except (ImportError, KeyError):  # no tz database (Windows without tzdata): a fixed offset, an hour off in summer at worst
    EASTERN = timezone(timedelta(hours=-5))
DEFAULT_CHAIN = ("agy:claude-sonnet-5-5-high", "agy:gemini-4-hydrogen-medium", "agy:gemini-4-argon-high", "local")
# jobwatch sets this on a `resume score` whose Claude step it chose and counts itself: don't ask it, or count, again
COUNTED_ENV = "RESUME_KIT_CREDIT_PLANNED"
JOBWATCH_ENV = "RESUME_KIT_JOBWATCH"  # jobwatch's executable, when it isn't on PATH or in ~/.local/bin
JOBWATCH_TIMEOUT = 120


class ScoreError(RuntimeError):
    pass


# [local] adds the on-device MLX backend, which is the default.
SHORTLIST_PIP = "shortlist-ai[local]"


def find_shortlist() -> str:
    exe = os.environ.get("RESUME_KIT_SHORTLIST") or shutil.which("shortlist")
    if not exe:
        raise ScoreError(f"shortlist-ai not found: pip install '{SHORTLIST_PIP}', or set "
                         "RESUME_KIT_SHORTLIST to its `shortlist` executable")
    return exe


def configured_chain(content: Path) -> list[str]:
    """The scoring chain from the content directory's jobwatch.yaml `scoring:` block (backend, model, fallback),
    else DEFAULT_CHAIN."""
    try:
        block = (yaml.safe_load((content / "jobwatch.yaml").read_text()) or {}).get("scoring") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        block = {}
    first = block.get("backend")
    if not first:
        return list(DEFAULT_CHAIN)
    if block.get("model") and ":" not in first:
        first = f"{first}:{block['model']}"
    return [first, *map(str, block.get("fallback") or [])]


def _split(entry: str) -> tuple[str, str | None]:
    name, _, model = split_until(entry)[0].partition(":")
    return name, model or None


_UNTIL = re.compile(r"\s+until\s+(\S+)\s*$")
_MONTHLY = re.compile(r"\s+monthly\s+\S+\s*$")  # jobwatch's other way to write a credit; read once "until" is off


def split_until(entry: str) -> tuple[str, str]:
    """An entry without its " until YYYY-MM-DD" (jobwatch's way to write a Claude API credit that ends), and that
    date as written ("" when it has none)."""
    m = _UNTIL.search(entry)
    return (entry[:m.start()].strip(), m[1]) if m else (entry.strip(), "")


def today_eastern(now: datetime | None = None) -> date:
    """The date in New York, where the credit's end is counted (`now` in any time zone; naive means UTC)."""
    now = now or datetime.now(UTC)
    return (now if now.tzinfo else now.replace(tzinfo=UTC)).astimezone(EASTERN).date()


def credit_open(entry: str, now: datetime | None = None) -> bool:
    """A claude entry with a valid `until` date that hasn't come yet in New York: the one way the paid backend is
    used. On the date itself and after, or with no date or one that isn't a date, it isn't."""
    bare, until = split_until(entry)
    if _split(bare)[0] != "claude" or not _split(bare)[1] or _MONTHLY.search(bare):
        return False
    try:
        return today_eastern(now) < date.fromisoformat(until)
    except ValueError:
        return False


def skip_reason(entry: str) -> str:
    """Why a claude entry in the chain isn't used: no `until` date, one that has come or isn't a date, or a credit
    that renews monthly (only jobwatch can count its spend against a cap)."""
    if _MONTHLY.search(split_until(entry)[0]):
        return ("a credit that renews monthly is spent only through jobwatch, which counts it against its caps: put "
                "the entry in scoring.fallback of the content folder's jobwatch.yaml, with jobwatch installed")
    if not split_until(entry)[1]:
        return ("the paid claude backend is never used for scoring; only \"claude:<model> until YYYY-MM-DD\" "
                "is, before that day")
    return "its credit window ended (or its date isn't one: YYYY-MM-DD), so the claude backend isn't used"


def monthly_credit(content: Path) -> bool:
    """Whether the content folder's jobwatch.yaml has a Claude credit that renews monthly in scoring.fallback."""
    try:
        listed = (yaml.safe_load((content / "jobwatch.yaml").read_text()) or {}).get("scoring", {}).get("fallback")
    except (OSError, yaml.YAMLError, AttributeError):
        return False
    return any(_split(str(e))[0] == "claude" and _MONTHLY.search(split_until(str(e))[0])
               for e in ([listed] if isinstance(listed, str) else listed or []))


def find_jobwatch() -> str | None:
    """jobwatch's executable: $RESUME_KIT_JOBWATCH, else on PATH, beside this Python, or in ~/.local/bin (an MCP
    server or a launchd job often has neither of the last two on PATH)."""
    beside = os.pathsep.join([str(Path(sys.executable).parent), str(Path.home() / ".local" / "bin")])
    return os.environ.get(JOBWATCH_ENV) or shutil.which("jobwatch") or shutil.which("jobwatch", path=beside)


def _jobwatch(content: Path, args: list[str], stdin: str | None = None) -> dict:
    """`jobwatch resume-credit ...` on the content folder's watchlist: its JSON answer."""
    exe = find_jobwatch()
    if not exe:
        raise ScoreError(f"jobwatch isn't installed here (or set {JOBWATCH_ENV} to its `jobwatch` executable)")
    try:
        proc = subprocess.run([exe, "-c", str(content.resolve() / "jobwatch.yaml"), "resume-credit", *args],
                              input=stdin, capture_output=True, text=True, timeout=JOBWATCH_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ScoreError(f"jobwatch couldn't be asked: {e}") from None
    if proc.returncode:
        if "invalid choice: 'resume-credit'" in proc.stderr:
            raise ScoreError("this jobwatch is too old to count what a resume score spends: update it")
        said = (proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}").splitlines()[-1]
        raise ScoreError(f"jobwatch couldn't be asked: {said[-300:]}")
    try:
        answer = json.loads(proc.stdout)
    except json.JSONDecodeError:
        answer = None
    if not isinstance(answer, dict):
        raise ScoreError("jobwatch's answer wasn't JSON: update it")
    return answer


def _through_jobwatch(content: Path, backends: list[str]) -> tuple[list[str], str, dict[str, str]]:
    """With a monthly credit, jobwatch says whether Claude may score now (its caps, pauses and ledger): (the chain to
    try, the credit entry whose spend to report to it, "" for none, and {entry left out: why}). Claude is in the chain
    only as that credit's step: when jobwatch can't be asked, or names none, it is left out."""
    claudes = [b for b in backends if _split(b)[0] == "claude"]
    try:
        plan = _jobwatch(content, ["plan", "--backend", ",".join(backends)])
    except ScoreError as e:
        return [b for b in backends if b not in claudes], "", {c: str(e) for c in claudes}
    chain = [b.strip() for b in str(plan.get("backend") or "").split(",") if b.strip()]
    entry = str(plan.get("credit") or "")
    left = {str(p["scorer"]): str(p["why"]) for p in plan.get("passed") or []}
    if not entry:
        chain = [b for b in chain if _split(b)[0] != "claude"]
        left = left or {c: "jobwatch named no credit it may spend" for c in claudes}
    return chain, entry, left


def _count(content: Path, entry: str, backend: str, data: dict) -> str:
    """Report a Claude run to jobwatch's ledger (`data`: shortlist's JSON, with its token usage): a line saying what it
    cost, or that it couldn't be counted."""
    try:
        said = _jobwatch(content, ["spend", "--entry", entry], json.dumps({**data, "backend": backend}))
    except ScoreError as e:
        return f"What Claude spent isn't in jobwatch's ledger: {e}"
    return str(said.get("spent") or "")


def keychain_item(content: Path) -> str:
    """The macOS keychain item holding the Anthropic API key: jobwatch.yaml's `scoring.keychain`, else "anthropic"."""
    try:
        block = (yaml.safe_load((content / "jobwatch.yaml").read_text()) or {}).get("scoring") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        block = {}
    return str(block.get("keychain") or "anthropic")


def _claude_env(content: Path) -> dict | None:
    """The environment for a claude run: as it is when ANTHROPIC_API_KEY is set, else with the key read from the
    macOS keychain (the way jobwatch scores), so the dated credit works from an MCP server or a launchd job that
    doesn't read the shell profile. None when there's nothing to add. The key is never printed."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or sys.platform != "darwin":
        return None
    try:
        proc = subprocess.run(["security", "find-generic-password", "-s", keychain_item(content), "-w"],
                              capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    key = proc.stdout.strip() if proc.returncode == 0 else ""
    return {**os.environ, "ANTHROPIC_API_KEY": key} if key else None


def _shortlist(backend: str, pdf: Path, postings: list[Path], context: Path | None = None,
               content: Path | None = None) -> dict:
    name, model = _split(backend)
    env = _claude_env(content or content_dir()) if name == "claude" else None
    # cwd=CACHE so shortlist's .shortlist-cache/ lands there and reruns reuse extractions.
    proc = subprocess.run([find_shortlist(), "jobs", str(pdf), *map(str, postings), "--format", "json",
                           "--backend", name, *(["--model", model] if model else []),
                           *(["--context", str(context)] if context else [])],
                          cwd=CACHE, capture_output=True, text=True, check=False, env=env)
    if proc.returncode:
        # With --format json shortlist can put its error on stdout and leave stderr empty: show whichever says why
        why = proc.stderr.strip() or proc.stdout.strip() or "(it said nothing)"
        raise ScoreError(f"shortlist failed ({proc.returncode}):\n{why[-2000:]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise ScoreError(f"shortlist returned non-JSON output:\n{proc.stdout[:500]}") from None


def score(version: str, postings: list[Path] | None = None, backend: str | None = None,
          content: Path | None = None, context: Path | None = None) -> dict:
    """context: a text file of facts beyond the resume, one per line (where you are based, your work authorization),
    that shortlist-ai adds to the profile the scorer reads: it blinds the resume's own location.
    With a monthly Claude credit in the content folder's jobwatch.yaml, a list that names Claude is put to jobwatch
    first (_through_jobwatch), and what Claude then uses goes in its ledger."""
    content = content or content_dir()
    context = Path(context).expanduser().resolve() if context else None
    if context and not context.is_file():
        raise ContentError(f"context file not found: {context}")
    spec = resolve(version, content)
    postings = [Path(p).expanduser().resolve() for p in postings] if postings else []
    if not postings:
        if not spec.posting:
            raise ContentError(f"no posting for {version!r}: pass one, or set `posting:` in the version")
        postings = [spec.posting.resolve()]  # shortlist runs from the cache dir
    for p in postings:
        if not p.exists():
            raise ContentError(f"posting not found: {p}")

    backends = [b.strip() for b in backend.split(",") if b.strip()] if backend else configured_chain(content)
    credit, left = "", {}  # jobwatch's credit entry to report spend on, and {entry it left out: why}
    if any(_split(b)[0] == "claude" for b in backends) and not os.environ.get(COUNTED_ENV) and monthly_credit(content):
        backends, credit, left = _through_jobwatch(content, backends)
        if not backends:
            raise ScoreError("no scorer to try. " + "; ".join(f"{b} skipped: {why}" for b, why in left.items()))
    # A shared list like RESUME_KIT_BACKEND=claude,agy,local may name the paid backend: skip it, don't fail. Only a
    # claude entry with an `until` date that hasn't come (an API credit that ends) is used: it goes first.
    skipped = [b for b in backends if _split(b)[0] == "claude" and not credit_open(b)] if len(backends) > 1 else []
    backends = [b for b in backends if b not in skipped] or backends
    backends = sorted(backends, key=lambda b: not credit_open(b))
    if not backends or any(_split(b)[0] not in BACKENDS and not credit_open(b) for b in backends):
        raise ScoreError(f"backend must be one of {', '.join(BACKENDS)} (agy:<model> picks a model), or several in "
                         f"the order to try (agy,local); the paid claude backend is never used, except as "
                         f"claude:<model> until YYYY-MM-DD while that day hasn't come. Got {backend!r}")
    CACHE.mkdir(parents=True, exist_ok=True)
    built = build(version, CACHE / "builds", content=content, copy=False)  # for scoring only: filed nowhere
    failed: dict[str, str] = {}
    empty: list[tuple[str, dict]] = []  # runs that answered with errors and no score
    spent: list[str] = []
    for b in backends:  # in order: one that fails (no key, out of quota) hands the job to the next
        b = split_until(b)[0]
        try:
            data = _shortlist(b, built.pdf, postings, context, content)
        except ScoreError as e:
            failed[b] = str(e)
            continue
        if credit and _split(b)[0] == "claude":  # at once: what was paid for counts even without a score
            spent.append(_count(content, credit, b, data))
        # shortlist exits 0 when every call failed (an account out of credit): that scorer failed too
        if data.get("matches") or not data.get("errors"):
            break
        failed[b] = "shortlist gave no score: " + "; ".join(f"{k}: {v}" for k, v in data["errors"].items())[-2000:]
        empty.append((b, data))
    else:
        paid = [(name, d) for name, d in empty if _split(name)[0] == "claude"]
        if not paid:
            raise ScoreError("\n".join(f"{b}: {why}" for b, why in failed.items()))
        b, data = paid[0]  # nothing scored: hand back Claude's answer, so a caller that counts its spend sees it
        del failed[b]
    # Claude runs that gave no score before another scorer answered, for a caller that keeps its own ledger
    if also := [{"backend": name, "usage": d["usage"]} for name, d in empty
                if name != b and _split(name)[0] == "claude" and d.get("usage")]:
        data["also_spent"] = also
    skipped = [*left, *skipped]
    data["backend"], data["failed_backends"], data["skipped_backends"] = b, failed, skipped
    # Why each was skipped, in the result itself: an MCP caller gets the JSON, never to_text's notices
    data["skipped_why"] = {s: left.get(s) or skip_reason(s) for s in skipped}
    if line := "; ".join(s for s in spent if s):
        data["credit_spend"] = line

    rails = facts.load(content)
    for m in data.get("matches", []):
        m["gap_notes"] = {g: [f"{r.id}: {r.why}" for r in rails.forbidden if r.find(g)] for g in m.get("gaps", [])}
    data["pdf"] = str(built.pdf)
    data["pages"] = built.pages
    # What a stored score needs to say what it was: the version, the postings it was judged against, and when
    data["version"] = version
    data["postings"] = [str(p) for p in postings]
    data["scored_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return data


def _why(why: str) -> str:
    """A failure on one line: its first ("shortlist failed (1):") and its last, where the reason is."""
    lines = [line.strip() for line in why.splitlines() if line.strip()] or ["(no reason given)"]
    return lines[0] if len(lines) == 1 else f"{lines[0]} {lines[-1]}"


def to_text(data: dict, brief: bool = False) -> str:
    """brief: only the score, the gaps, and the requirements not fully met (what's left to fix)."""
    by = f" with {data['backend']}" if data.get("backend") else ""
    out = [f"Scored {data['pdf']} ({data['pages']} page(s)){by}"]
    out += [f"⚠️  skipped {b}: {data.get('skipped_why', {}).get(b) or skip_reason(b)}"
            for b in data.get("skipped_backends", [])]
    out += [f"⚠️  {b} failed, so it fell back: {_why(why)}" for b, why in data.get("failed_backends", {}).items()]
    if data.get("credit_spend"):
        out.append(data["credit_spend"])
    out += [f"⚠️  resume flag: {f}" for f in data.get("flags", [])]
    for m in data.get("matches", []):
        out += ["", f"{m['job']['title']}: {m['score']:.0f}/100, must-haves {m['must_haves_met']}/{m['must_haves_total']}",
                f"  {m['summary']}"]
        if m["gaps"]:
            out.append("  Gaps (must-haves not fully met):")
            for g in m["gaps"]:
                notes = m["gap_notes"].get(g)
                out.append(f"    - {g}" + (f"\n      real gap, don't add it; guardrail {'; '.join(notes)}" if notes else ""))
        reqs = [r for r in m["requirements"] if not brief or r["verdict"] != "met"]
        if reqs:
            out.append("  Requirements not fully met:" if brief else "  Requirements:")
        for r in reqs:
            head = f"    {MARK[r['verdict']]} {r['requirement_id']} ({r['kind'].replace('_', '-')})"
            if r["evidence_verified"]:
                out.append(head + (f" “{r['evidence'][0]}”" if r["evidence"] else ""))
            else:
                out.append(head + " ⚠️ a quote was not found in the resume")
                # shortlist-ai >= 0.1.1 names the failing quotes; older versions only say one failed.
                missing = set(r.get("unverified_quotes", r["evidence"]))
                out += [f"        “{q}”" + ("  ← not found" if q in missing else "") for q in r["evidence"]]
    for job, err in data.get("errors", {}).items():
        out.append(f"\n{job}: failed: {err}")
    return "\n".join(out) + "\n"
