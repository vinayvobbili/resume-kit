"""A call book: a tool's overnight run gets each Claude answer from its batch. A call the book has an answer for is
answered from it without the API; a new one is written to the book's asks and the run ends with the deferred exit
code. A redraft's note goes into the picks request."""

import json

import pytest
import yaml

from resume_kit import callbook, claudeapi, draft, draftjudge, llm

CHAIN = "scoring:\n  backend: agy:model-a\n  fallback: ['claude:claude-test until 2999-01-01', local]\n"


@pytest.fixture
def book(content, monkeypatch, tmp_path):
    (content / "jobwatch.yaml").write_text(CHAIN)
    folder = tmp_path / "book"
    monkeypatch.setenv(callbook.ENV, str(folder))
    monkeypatch.setattr(claudeapi, "complete", lambda *a, **k: pytest.fail("the API must not be called"))
    return folder


def test_a_new_call_is_written_to_the_asks_and_ends_the_run(content, book):
    with pytest.raises(SystemExit) as stop:
        llm.complete("sys", "user", content)
    assert stop.value.code == callbook.DEFERRED_EXIT
    asked = [json.loads(p.read_text())["params"] for p in (book / "asks").glob("*.json")]
    assert asked == [claudeapi.body("sys", "user", "claude-test")]


def test_an_answered_call_comes_from_the_book_and_is_logged_as_a_batch(content, book, monkeypatch, tmp_path):
    request = claudeapi.body("sys", "user", "claude-test")
    (book / "answers").mkdir(parents=True)
    (book / "answers" / f"{callbook.fingerprint(request)}.json").write_text(
        json.dumps({"text": "kept answer", "usage": {"input_tokens": 7, "output_tokens": 3}}))
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("RESUME_KIT_CALL_LOG", str(log))
    text, by = llm.complete("sys", "user", content, what="Step")
    assert text == "kept answer" and by.startswith("claude:claude-test")
    row = json.loads(log.read_text().splitlines()[-1])
    assert row["batch"] is True and row["usage"]["input_tokens"] == 7


def test_a_replayed_draft_asks_the_same_picks_though_another_version_appeared(content, book):
    # A batch of two jobs: the other job's draft was written between rounds, became the closest parent, and the picks
    # were asked (and paid for) again
    posting = "Globex needs someone to run incident response and write detections in Python. " * 3

    def run():
        with pytest.raises(SystemExit):
            draft.draft("globex", posting)

    run()
    other = yaml.safe_load((content / "variants" / "base.yaml").read_text())
    other["roles"] = {k: v[:2] for k, v in other["roles"].items()}
    other |= {"summary": posting, "output": "other"}
    (content / "variants" / "other.yaml").write_text(yaml.safe_dump(other))
    run()
    assert len(list((book / "asks").glob("*.json"))) == 1


def test_a_redraft_note_goes_into_the_picks_request(monkeypatch):
    assert draftjudge.note_block() == ""
    monkeypatch.setenv(draftjudge.NOTE_ENV, "  lead with   the platform work ")
    said = draftjudge.note_block()
    assert "<note>\nlead with the platform work\n</note>" in said and "nothing new" in said
