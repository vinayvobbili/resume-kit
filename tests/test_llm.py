"""A text answer goes down the free models of the scoring chain; a paid claude entry is passed over."""

import pytest

from resume_kit import llm


def test_the_chain_falls_to_the_next_and_skips_claude(content, monkeypatch):
    (content / "jobwatch.yaml").write_text("scoring:\n  backend: claude:some-model\n  fallback: [agy:model-a, local]\n")
    tried = []

    def agy(prompt, model, timeout):
        tried.append(("agy", model))
        raise llm.NoModel("agy's quota")

    def local(system, user, model, timeout):
        tried.append(("local", model))
        return '{"terms": []}'
    monkeypatch.setattr(llm, "_agy", agy)
    monkeypatch.setattr(llm, "_local", local)
    assert llm.complete("sys", "user", content) == ('{"terms": []}', "local")
    assert tried == [("agy", "model-a"), ("local", None)]


def test_no_model_answering_says_so(content):
    with pytest.raises(llm.NoModel):
        llm.complete("sys", "user", content)
