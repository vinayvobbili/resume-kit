"""A model picks the skill lines a posting calls for and the bullets that open each role; long wording a model wrote
is refused, a person's own only noted. The facts, the postings and the model's answers are made up."""

import json

import pytest
import yaml

from resume_kit import draft, llm, score, wording
from resume_kit.content import ContentError, resolve

PROFILE = {
    "name": "Pat Example",
    "contact": ["pat@example.com"],
    "skills": {"s_ai": "AI: agents and retrieval", "s_course": "Coursework: security, design and development",
               "s_data": "Data: pipelines and SQL", "s_appsec": "Application security: design reviews"},
    "roles": [{"id": "initech", "title": "Engineer", "org": "Initech", "dates": "2020 - Present", "bullets": {
        "b_lead": "Own the assistant platform and set its roadmap",
        "b_collab": "Lead collaboration on security design and development across teams",
        "b_demo": "Run security design demos for development leadership",
    }}],
    "education": [{"school": "State University", "degree": "BS in Computer Science", "dates": "2019"}],
}
BASE = {"title": "Base", "output": "pat", "headline": "Engineer", "summary": "Engineer at Initech.",
        "skills": ["s_course", "s_appsec", "s_ai", "s_data"], "roles": {"initech": ["b_lead", "b_collab", "b_demo"]}}
POSTING = "Globex builds agents. Security design and development with every team, security design reviews. " * 3


@pytest.fixture
def made(content, tmp_path, monkeypatch):
    (content / "profile.yaml").write_text(yaml.safe_dump(PROFILE))
    (content / "guardrails.yaml").write_text("forbidden: []\n")
    for old in (content / "variants").glob("*.yaml"):
        old.unlink()
    (content / "variants" / "base.yaml").write_text(yaml.safe_dump(BASE))
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    return content


def stand_in(monkeypatch, reply: dict) -> list[str]:
    asked: list[str] = []

    def complete(system, user, content, budget=0, **_kw):
        asked.append(user)
        return json.dumps(reply), "fake:model"
    monkeypatch.setattr(llm, "complete", complete)
    return asked


def test_a_draft_keeps_only_the_judged_skill_lines_and_opens_with_the_judged_bullet(made, monkeypatch):
    asked = stand_in(monkeypatch, {"skills": ["s_ai", "s_data", "s_course_not_offered"],
                                   "lead": {"initech": ["b_lead"]}})
    d = draft.draft("globex", POSTING, parent="base")
    spec = resolve("globex")
    # two judged, topped up to three by wording; the fourth slot the parent had stays empty
    assert [s.split(":")[0] for s in spec.skills][:2] == ["AI", "Data"] and len(spec.skills) == 3
    assert spec.roles[0]["bullets"][0].startswith("Own the assistant platform")
    assert "judged by fake:model" in d.summary()
    draft.draft("globex", POSTING, parent="base", force=True)
    assert len(asked) == 1  # kept by the text it was given


def test_the_model_orders_every_slot_and_one_fact_is_shown_once(made, monkeypatch):
    # 12/18: the model picked only a role's first three bullets; wording filled the rest, and a keyword-printing
    # bullet pushed the posting's main work off the page, next to a second wording of a bullet already shown
    stand_in(monkeypatch, {"skills": ["s_ai"], "lead": {"initech": ["b_demo", "b_lead", "b_collab"]},
                           "same": [["b_lead", "b_collab"]]})
    draft.draft("globex", POSTING, parent="base")
    shown = [b.split()[0] for b in resolve("globex").roles[0]["bullets"]]
    assert shown == ["Run", "Own"]


def test_with_no_model_a_role_still_opens_as_the_general_version_opens_it(made):
    d = draft.draft("globex", POSTING, parent="base")
    assert resolve("globex").roles[0]["bullets"][0].startswith("Own the assistant platform")
    assert len(resolve("globex").skills) == 4 and "picked by shared wording" in d.summary()


def test_long_wording_is_refused_from_a_model_and_only_noted_from_the_person(made):
    draft.draft("globex", POSTING, parent="base")
    headline = "Engineer  •  Agents  •  Retrieval  •  Data Pipelines"
    summary = "Engineer at Initech. " * 30
    with pytest.raises(ContentError) as e:
        wording.set_wording("globex", headline, summary, by="fake:model")
    assert "4 parts" in str(e.value) and "over about four lines" in str(e.value)
    got = wording.set_wording("globex", headline + "  •  " + "x" * 200, summary)
    assert got["source"] == "person" and got["headline"].startswith(headline)
    assert any("would wrap" in n for n in got["notes"]) and any("four lines" in n for n in got["notes"])
