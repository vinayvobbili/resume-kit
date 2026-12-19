"""A text answer goes down the scoring chain: Claude first while its credit is open, a claude entry with no open
credit passed over with the reason, then agy and local in order."""

import json

import pytest

from resume_kit import claudeapi, llm


@pytest.fixture
def tried(monkeypatch):
    seen = []

    def agy(prompt, model, timeout):
        seen.append(("agy", model))
        raise llm.NoModel("agy's quota")

    def local(system, user, model, timeout):
        seen.append(("local", model))
        return '{"terms": []}'

    def claude(system, user, model, content, timeout, **_kw):
        seen.append(("claude", model))
        return '{"terms": ["c"]}', {"input_tokens": 10, "output_tokens": 5}
    monkeypatch.setattr(llm, "_agy", agy)
    monkeypatch.setattr(llm, "_local", local)
    monkeypatch.setattr(claudeapi, "complete", claude)
    return seen


def test_a_claude_entry_without_an_open_credit_is_passed_over_and_the_chain_goes_on(content, tried):
    (content / "jobwatch.yaml").write_text("scoring:\n  backend: claude:some-model\n  fallback: [agy:model-a, local]\n")
    assert llm.complete("sys", "user", content) == ('{"terms": []}', "local")
    assert tried == [("agy", "model-a"), ("local", None)]


def test_claude_with_an_open_credit_goes_first(content, tried):
    (content / "jobwatch.yaml").write_text(
        "scoring:\n  backend: agy:model-a\n  fallback: ['claude:claude-test until 2999-01-01', local]\n")
    text, by = llm.complete("sys", "user", content)
    assert text == '{"terms": ["c"]}' and by.startswith("claude:claude-test") and tried == [("claude", "claude-test")]


def test_a_tool_picks_the_first_model_and_its_effort_and_reads_back_each_call(content, monkeypatch, tmp_path):
    (content / "jobwatch.yaml").write_text(
        "scoring:\n  backend: agy:model-a\n  fallback: ['claude:claude-test until 2999-01-01', local]\n")
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("RESUME_KIT_CALL_LOG", str(log))
    monkeypatch.setenv("RESUME_KIT_MODEL", "local")
    monkeypatch.setenv("RESUME_KIT_EFFORT", "medium")
    sent = {}

    def claude(system, user, model, content, timeout, effort="", most=0):
        sent.update(effort=effort)
        return "{}", {"input_tokens": 10, "output_tokens": 5}
    monkeypatch.setattr(claudeapi, "complete", claude)
    monkeypatch.setattr(llm, "_local", lambda *a, **k: (_ for _ in ()).throw(llm.NoModel("server down")))
    assert llm.complete("sys", "user", content, what="Step")[1].startswith("claude:claude-test")
    rows = [json.loads(x) for x in log.read_text().splitlines()]
    assert sent == {"effort": "medium"}
    assert [(r["route"], r.get("failed"), r.get("effort")) for r in rows] == [
        ("local", "server down", None), ("claude", None, "medium")]
    assert rows[1]["usage"]["output_tokens"] == 5 and rows[1]["what"] == "Step"


def test_no_model_answering_says_why(content):
    (content / "jobwatch.yaml").write_text("scoring:\n  backend: claude:some-model\n  fallback: [local]\n")
    with pytest.raises(llm.NoModel, match=r"claude:some-model: .*never used.*local: no model in tests"):
        llm.complete("sys", "user", content)
