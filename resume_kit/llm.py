"""One text answer from a model, through the scoring chain of the content folder (score.configured_chain), in its
order. A claude entry is the Claude API (claudeapi.py) and is used the way `resume score` uses it: only as a credit
still open (an `until` day ahead, or the monthly credit jobwatch's caps allow, its spend put in jobwatch's ledger),
and then first. A chain of free models only stays free.

agy is called with nothing of yours in reach, as jobwatch's agytext.py calls it: in an empty temporary directory,
nothing on its input, and every tool denied for this one session (commands, files, links, MCP servers), so it can
only read the prompt and answer. `local` is the shared on-device server's OpenAI-style chat endpoint
($RESUME_KIT_LOCAL_URL, else http://127.0.0.1:8010/v1).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import callbook, calllog, claudeapi, score

TIMEOUT = 90  # seconds per model
BUDGET = 150  # seconds for the whole chain: a build waits on it (jobwatch gives a build 300)
ACTIONS = ("command", "unsandboxed", "read_file", "write_file", "read_url", "execute_url", "mcp")
SETTINGS = {"permissions": {"allow": [], "deny": [f"{a}(*)" for a in ACTIONS]}, "enableTerminalSandbox": True}
KEEP_BACK = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
LOCAL_URL = "http://127.0.0.1:8010/v1"


class NoModel(RuntimeError):
    """No model answered: the caller falls back to its patterns."""


def _agy(prompt: str, model: str | None, timeout: float = TIMEOUT) -> str:
    exe = shutil.which("agy") or str(Path.home() / ".local" / "bin" / "agy")
    if not Path(exe).is_file():
        raise NoModel("agy isn't installed")
    env = {k: v for k, v in os.environ.items() if k not in KEEP_BACK}
    argv = [exe, "-p", prompt, "--output-format", "json", *(["--model", model] if model else []), "--sandbox",
            "--disable-slash-commands", "--settings", json.dumps(SETTINGS),
            "--print-timeout", f"{max(int(timeout) - 10, 10)}s"]
    with tempfile.TemporaryDirectory(prefix="resume-kit-agy-") as empty:
        try:
            done = subprocess.run(argv, cwd=empty, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise NoModel(f"agy: {type(e).__name__}") from None
    try:
        reply = json.loads(done.stdout or "")
    except ValueError:
        reply = None
    if done.returncode or not isinstance(reply, dict) or reply.get("status") != "SUCCESS":
        said = (reply.get("response") or reply.get("error")) if isinstance(reply, dict) else ""
        detail = " ".join(str(said or done.stderr or done.stdout or "no output").replace(prompt, "(the prompt)")
                          .split())[:200]
        raise NoModel(f"agy failed (exit {done.returncode}): {detail}")
    return str(reply.get("response") or "")


def _local(system: str, user: str, model: str | None, timeout: float = TIMEOUT) -> str:
    url = os.environ.get("RESUME_KIT_LOCAL_URL", LOCAL_URL).rstrip("/") + "/chat/completions"
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0, **({"model": model} if model else {})}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return str(json.loads(r.read())["choices"][0]["message"]["content"] or "")
    except (OSError, urllib.error.URLError, ValueError, KeyError, IndexError, TypeError) as e:
        raise NoModel(f"{type(e).__name__}: {str(e)[:120]}") from None


def chain(content: Path) -> tuple[list[str], str, dict[str, str]]:
    """(the entries to try in order, the monthly credit entry whose spend jobwatch counts or "", {entry left out:
    why}), the way `resume score` decides: a claude entry is used only as an API credit still open (one with an
    `until` day ahead, or the monthly credit jobwatch says its caps allow), and then it goes first."""
    entries = score.configured_chain(content)
    credit, left = "", {}
    if any(score._split(e)[0] == "claude" for e in entries) and not os.environ.get(score.COUNTED_ENV) \
            and score.monthly_credit(content):
        entries, credit, left = score._through_jobwatch(content, entries)
    for e in entries:
        if score._split(e)[0] == "claude" and not score.credit_open(e):
            left[e] = left.get(e) or score.skip_reason(e)
    entries = sorted([e for e in entries if e not in left], key=lambda e: not score.credit_open(e))
    return first(entries, os.environ.get(calllog.FIRST_ENV, "")), credit, left


def first(entries: list[str], wanted: str) -> list[str]:
    """The entries with the one a tool asked for ($RESUME_KIT_MODEL: "claude", "agy:<model>" or "local") moved to the
    front; as they were when none matches (a claude credit that isn't open is never added)."""
    name, _, model = wanted.strip().partition(":")
    hit = next((e for e in entries if score._split(e)[0] == name and (not model or score._split(e)[1] == model)), None)
    return [hit, *[e for e in entries if e != hit]] if hit else entries


def _claude(system: str, user: str, entry: str, credit: str, content: Path, timeout: float,
            what: str = "", most: int = claudeapi.MAX_TOKENS) -> tuple[str, str]:
    """(Claude's answer, a line on what it spent when it is the monthly credit jobwatch counts, else "")."""
    model = score._split(entry)[1] or ""
    if callbook.folder():  # a tool's overnight run: the answer comes from its batch (callbook.py)
        request = claudeapi.body(system, user, model, calllog.effort(), most)
        if (got := callbook.answer(request)) is None:
            callbook.defer(request)  # ends the run for the batch to answer
        text, used = got
        calllog.note(what, "claude", model, effort=calllog.effort() or "default", usage=used, batch=True)
        return text, ""  # its cost goes in the tool's ledger when the batch is collected
    try:
        text, used = claudeapi.complete(system, user, model, content, timeout, effort=calllog.effort(), most=most)
    except claudeapi.ClaudeFailed as e:
        raise NoModel(str(e)) from None
    calllog.note(what, "claude", model, effort=calllog.effort() or "default", usage=used)
    spent = score._count(content, credit, score.split_until(entry)[0], {"usage": used}) if credit else ""
    return text, spent


def _effort(name: str, model: str | None) -> str:
    """The effort a call ran at, as far as it is known: agy's model id carries it ("...-high"), local has none."""
    if name == "agy":
        tail = (model or "").rsplit("-", 1)[-1]
        return f"{tail} (in the model id)" if tail in calllog.EFFORTS else "the model's own"
    return "none" if name == "local" else ""


def complete(system: str, user: str, content: Path, budget: float = BUDGET, what: str = "",
             most: int = claudeapi.MAX_TOKENS) -> tuple[str, str]:
    """(the first answer from the chain, which entry gave it). NoModel, saying why each failed, when none answers.
    `budget`: the seconds the whole chain may take. `what`: the step, for the call log (calllog.py). `most`: the
    answer's most tokens, where the route takes a limit (the Claude API)."""
    entries, credit, left = chain(content)
    failed = [f"{e}: {why}" for e, why in left.items()]
    for e, why in left.items():
        calllog.note(what, score._split(e)[0], score._split(e)[1] or "", failed=f"not used: {why}")
    end = time.monotonic() + budget
    for entry in entries:
        entry = score.split_until(entry)[0] if score._split(entry)[0] != "claude" else entry
        name, model = score._split(entry)
        wait = min(TIMEOUT, end - time.monotonic())
        if wait < 20:
            failed.append(f"out of time before {entry}")
            break
        try:
            if name == "claude":
                text, spent = _claude(system, user, entry, credit, content, wait, what, most)
                entry += f" ({spent})" if spent else ""
            elif name == "agy":
                text = _agy(f"{system}\n\n{user}", model, timeout=wait)
            elif name == "local":
                text = _local(system, user, model, timeout=wait)
            else:
                failed.append(f"{entry}: not a model resume-kit knows")
                continue
        except NoModel as e:
            failed.append(f"{entry}: {e}")
            calllog.note(what, name, model or "", failed=str(e)[:200])
            continue
        if name != "claude":
            calllog.note(what, name, model or "", effort=_effort(name, model))
        if text.strip():
            return text, entry
        failed.append(f"{entry}: answered with nothing")
    raise NoModel("; ".join(failed) or "no model in the scoring chain")
