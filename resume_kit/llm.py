"""One text answer from a model, through the scoring chain of the content folder (score.configured_chain): agy:<model>
entries first, in their order, then `local`. Free models only, as for scoring: a claude entry is passed over.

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

from . import score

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
        raise NoModel(f"agy failed (exit {done.returncode})")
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
        raise NoModel(f"local: {type(e).__name__}") from None


def complete(system: str, user: str, content: Path) -> tuple[str, str]:
    """(the first answer from the chain, which entry gave it). NoModel when none answers. Tests replace this."""
    failed = []
    end = time.monotonic() + BUDGET
    for entry in score.configured_chain(content):
        name, model = score._split(entry)
        left = min(TIMEOUT, end - time.monotonic())
        if left < 20:
            failed.append(f"out of time before {entry}")
            break
        try:
            if name == "agy":
                text = _agy(f"{system}\n\n{user}", model, timeout=left)
            elif name == "local":
                text = _local(system, user, model, timeout=left)
            else:
                continue  # a paid claude entry
        except NoModel as e:
            failed.append(str(e))
            continue
        if text.strip():
            return text, entry
    raise NoModel("; ".join(failed) or "no free model in the chain")
