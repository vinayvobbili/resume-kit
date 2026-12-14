"""A text answer goes down the scoring chain: Claude first while its credit is open, a claude entry with no open
credit passed over with the reason, then agy and local in order."""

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

    def claude(system, user, model, content, timeout):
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


def test_no_model_answering_says_why(content):
    (content / "jobwatch.yaml").write_text("scoring:\n  backend: claude:some-model\n  fallback: [local]\n")
    with pytest.raises(llm.NoModel, match=r"claude:some-model: .*never used.*local: no model in tests"):
        llm.complete("sys", "user", content)
