"""One answer from the Claude API (the Messages endpoint), for llm.py: the key from $ANTHROPIC_API_KEY, else the macOS
keychain item jobwatch's `scoring.keychain` names (score._claude_env). The key is never printed."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from . import score

URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
MAX_TOKENS = 2000


class ClaudeFailed(RuntimeError):
    pass


def _headers(content: Path) -> dict[str, str]:
    env = score._claude_env(content) or os.environ
    if key := env.get("ANTHROPIC_API_KEY"):
        auth = {"x-api-key": key}
    elif token := env.get("ANTHROPIC_AUTH_TOKEN"):
        auth = {"authorization": f"Bearer {token}"}
    else:
        raise ClaudeFailed("no Anthropic API key (ANTHROPIC_API_KEY, or the keychain item jobwatch's scoring.keychain "
                           "names)")
    return {"content-type": "application/json", "anthropic-version": VERSION, **auth}


def usage(raw: dict) -> dict[str, int]:
    """The reply's token counts as jobwatch's credit ledger names them."""
    return {"input_tokens": int(raw.get("input_tokens") or 0), "output_tokens": int(raw.get("output_tokens") or 0),
            "cache_write_tokens": int(raw.get("cache_creation_input_tokens") or 0),
            "cache_read_tokens": int(raw.get("cache_read_input_tokens") or 0)}


def body(system: str, user: str, model: str, effort: str = "", most: int = MAX_TOKENS) -> dict:
    """The request complete() sends (and a call book keeps, callbook.py)."""
    return {"model": model, "max_tokens": most, "system": system,
            "messages": [{"role": "user", "content": user}], **({"output_config": {"effort": effort}} if effort else {})}


def complete(system: str, user: str, model: str, content: Path, timeout: float,
             effort: str = "", most: int = MAX_TOKENS) -> tuple[str, dict[str, int]]:
    """(the answer's text, its token usage). ClaudeFailed for anything but an answer. `effort`: low, medium, high or
    max, sent as output_config.effort; "" sends none (the API's default). `most`: the answer's most tokens."""
    req = urllib.request.Request(URL, json.dumps(body(system, user, model, effort, most)).encode(), _headers(content))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read()).get("error", {}).get("message", "")
        except (ValueError, AttributeError, OSError):
            said = ""
        raise ClaudeFailed(f"Claude API {e.code}: {said[:200]}") from None
    except (OSError, ValueError) as e:
        raise ClaudeFailed(f"Claude API: {type(e).__name__}") from None
    text = "".join(b.get("text", "") for b in reply.get("content") or [] if isinstance(b, dict))
    return text, usage(reply.get("usage") or {})
