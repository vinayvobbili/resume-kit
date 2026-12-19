"""`resume verify` catches what a build passes and a careful reader doesn't: an overstated summary, one fact twice, the
main work buried, a phrase printed in three lines, a Key skills term its fact only says inside another word, a
certification left off. The facts, the posting and the model's answers are made up."""

import json

import pytest
import yaml

from resume_kit import llm, score, terms, verify, wording
from resume_kit.cli import main
from resume_kit.content import picked, resolve

RULES = "staged rollouts, feature flags and on-call runbooks"
PROFILE = {
    "name": "Pat Example",
    "contact": ["pat@example.com"],
    "skills": {"s_ai": f"Delivery: a nightly build bot with lint rules, templates, {RULES}",
               "s_ai_short": "Delivery: a nightly build bot with lint rules, templates and smoke tests",
               "s_gov": f"Release governance: change boards, service catalogs, vendor reviews, {RULES}",
               "s_data": "Data: pipelines and SQL"},
    "roles": [{"id": "initech", "title": "Engineer", "org": "Initech", "dates": "2020 - Present", "bullets": {
        "b_wiki": "Kept the team wiki tidy",
        "b_platform": "Lead the billing platform: four services over 30+ partners, its roadmap and standards",
        "b_mcp": f"Built deploy tooling with {RULES}",
        "b_partner": "Partner with finance teams to find work to automate",
        "b_embedded": "Work embedded with finance teams, automating their work from prototype to production",
        "b_wiki_again": "Kept the team wiki tidy and current",
        "b_proxy": "Run a Kafka-compatible gateway in front of the event bus",
    }}],
    "certs": {"c_widget": "Certified Widget Handler"},
    "education": [{"school": "State University", "degree": "BS in Computer Science", "dates": "2019"}],
}
BASE = {"title": "Base", "output": "pat", "headline": "Engineer", "summary": "Engineer at Initech.",
        "skills": ["s_ai", "s_gov", "s_data"], "certs": [],
        "roles": {"initech": ["b_wiki", "b_mcp", "b_partner", "b_embedded", "b_platform", "b_wiki_again"]}}
HEADLINE = "Engineer • Billing"
SUMMARY = "Engineer at Initech who shipped four services across 30+ banks and leads the billing platform."
POSTING = "Globex wants an embedded engineer to lead a billing platform on Kafka and work inside finance teams. " * 3
JUDGED = {"claims": [{"says": "four services across 30+ banks", "facts_say": "four services over 30+ partners"}],
          "rewrite": {"headline": HEADLINE, "summary": SUMMARY.replace("across 30+ banks", "over 30+ partners")},
          "same": [{"keep": "b_embedded", "drop": "b_partner"}],
          "order": {"initech": ["b_platform", "b_embedded", "b_mcp"]}, "swap": [],
          "terms": [{"term": "Kafka", "why": "only a Kafka-compatible gateway"}]}


@pytest.fixture
def made(content, tmp_path, monkeypatch):
    (content / "profile.yaml").write_text(yaml.safe_dump(PROFILE, sort_keys=False))
    (content / "guardrails.yaml").write_text("forbidden: []\n")
    for old in (content / "variants").glob("*.yaml"):
        old.unlink()
    (content / "variants" / "base.yaml").write_text(yaml.safe_dump(BASE))
    (content / "postings").mkdir(exist_ok=True)
    (content / "postings" / "globex.md").write_text(POSTING)
    (content / "variants" / "globex.yaml").write_text(
        "extends: base\ntitle: Globex\noutput: pat-globex\nposting: postings/globex.md\nadd_terms: [Kafka]\n")
    terms.confirm("Kafka", backed_by=["b_proxy"])  # as a keyword pass that read "Kafka-compatible" would
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    return content


def stand_in(monkeypatch, reply: dict) -> list[str]:
    asked: list[str] = []

    def complete(system, user, content, budget=0, **_kw):
        asked.append(user)
        return json.dumps(reply), "fake:model"
    monkeypatch.setattr(llm, "complete", complete)
    return asked


def test_fix_puts_right_what_a_review_of_a_weak_tailored_resume_found(made, monkeypatch):
    wording.set_wording("globex", HEADLINE, SUMMARY, by="fake:writer")
    assert resolve("globex").skills[0] == "Key skills: Kafka"
    asked = stand_in(monkeypatch, JUDGED)
    got = verify.verify("globex", fix=True)
    states = {(i["check"], i["state"]) for i in got["items"]}
    assert got["changed"] and ("model", "skipped") not in states
    roles = picked("globex")["roles.initech"]
    assert roles[0] == "b_platform"                                   # the main work opens the role
    assert "b_partner" not in roles and "b_wiki_again" not in roles   # one fact once
    assert "s_ai_short" in picked("globex")["skills"]                 # the phrase is printed twice, not three times
    spec = resolve("globex")
    assert "30+ partners" in spec.summary and "banks" not in spec.summary
    assert not any("Kafka" in s for s in spec.skills) and terms.find("Kafka")  # off the page, still confirmed
    assert spec.certs == ["Certified Widget Handler"]
    assert sum("Kafka" in i["say"] for i in got["items"]) == 1        # said once, not by both checks

    again = verify.verify("globex", model=False)
    assert not again["changed"] and all(i["state"] == "ok" for i in again["items"]), again["items"]
    verify.verify("globex")
    assert len(asked) == 2  # the changed page is asked about once; the same page again is kept


def test_your_own_summary_is_never_rewritten_only_flagged(made, monkeypatch, capsys):
    wording.set_wording("globex", HEADLINE, SUMMARY)  # the person's own words
    stand_in(monkeypatch, JUDGED)
    assert main(["verify", "globex", "--fix", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    claim = next(i for i in got["items"] if i["check"] == "claims")
    assert claim["state"] == "open" and "the wording is yours" in claim["say"]
    assert "30+ banks" in resolve("globex").summary


def test_with_no_model_the_judged_checks_say_they_were_not_done(made):
    got = verify.verify("globex")
    assert got["items"][0]["check"] == "model" and got["items"][0]["state"] == "skipped"
    assert {i["check"] for i in got["items"] if i["state"] == "open"} >= {"duplicates", "repeats", "terms", "certs"}, \
        got["items"]
