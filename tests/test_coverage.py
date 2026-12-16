"""A draft picks facts that print the posting's ATS terms, within the version's shape, never adding a claim.
The facts, the guardrail and the postings are made up."""

import yaml

from resume_kit import draft, terms
from resume_kit.atsterms import Term
from resume_kit.content import resolve

PROFILE = {
    "name": "Pat Example",
    "contact": ["pat@example.com"],
    "skills": {"s_lang": "Languages: Python, SQL", "s_sec": "Security: Sigma rules, incident handling"},
    "roles": [{"id": "initech", "title": "Engineer", "org": "Initech", "dates": "2020 - Present", "bullets": {
        "b_review": "Led quarterly design reviews with Umbrella's platform group, tracking every finding to closure",
        "b_runbook": "Wrote runbooks and onboarding guides for the on-call rotation, so new hires shipped in a week",
        "b_zephyr": "Built a Zephyr pipeline for the payments team, halving deploy time across six services",
        "b_mentor": "Mentored four engineers through promotion cycles and reviewed their designs each quarter",
        "b_kube": "Ran Kubernetes clusters for the payments team, including upgrades and capacity planning",
        "b_long": ("Rebuilt the Quillstream ingestion path end to end, from the collectors on every host through "
                   "the queues, the parsers and the storage tier, with replay tooling, dashboards, alerts and a "
                   "written migration plan that every team signed off before the cutover began"),
    }}],
    "education": [{"school": "State University", "degree": "BS in Computer Science", "dates": "2019"}],
}
BASE = {"title": "Base", "output": "pat", "headline": "Engineer", "summary": "Engineer at Initech.",
        "skills": ["s_lang", "s_sec"], "roles": {"initech": ["b_review", "b_runbook"]}}
RAILS = {"forbidden": [{"id": "kubernetes", "pattern": "Kubernetes", "why": "Coursework only."}]}
POSTING = "Globex wants design reviews, design reviews and runbooks for an on-call team. " * 3


def make(content, base=BASE):
    (content / "profile.yaml").write_text(yaml.safe_dump(PROFILE))
    (content / "guardrails.yaml").write_text(yaml.safe_dump(RAILS))
    for old in (content / "variants").glob("*.yaml"):
        old.unlink()
    (content / "variants" / "base.yaml").write_text(yaml.safe_dump(base))


def roles(name):
    return resolve(name).roles[0]["bullets"]


def test_a_bullet_that_prints_a_required_term_replaces_one_that_prints_none(content):
    make(content)
    must = [Term("Zephyr", "must"), Term("design reviews", "nice")]
    d = draft.draft("globex", POSTING, ats_terms=must, parent="base")
    assert any("Zephyr" in b for b in roles("globex"))
    assert d.coverage.covered["Zephyr"] == ["b_zephyr"]
    assert d.coverage.before < d.coverage.after
    assert d.coverage.swapped["roles.initech"] == ["b_zephyr"]
    assert "ATS terms" in d.summary() and "Zephyr <- b_zephyr" in d.summary()


def test_the_draft_keeps_the_versions_shape_and_skips_a_bullet_that_would_outgrow_it(content):
    make(content)
    d = draft.draft("globex", POSTING, ats_terms=[Term("Quillstream", "must"), Term("Zephyr", "must")], parent="base")
    assert len(roles("globex")) == len(BASE["roles"]["initech"]) and len(resolve("globex").skills) == 2
    assert "b_long" not in str(d.data)
    assert d.coverage.uncovered["Quillstream"].startswith("not picked: b_long")


def test_a_term_no_fact_prints_stays_uncovered_and_is_never_added(content):
    make(content)
    d = draft.draft("globex", POSTING, ats_terms=[Term("Zephyr", "must"), Term("Foobar Engine", "must")], parent="base")
    assert d.coverage.uncovered == {"Foobar Engine": "no fact prints it"}
    assert "Foobar" not in resolve("globex").text() and not terms.added("globex")


def test_a_guardrail_item_is_never_picked_and_its_term_is_a_gap(content):
    make(content)
    d = draft.draft("globex", POSTING, ats_terms=[Term("Kubernetes", "must"), Term("Zephyr", "must")], parent="base")
    assert "b_kube" not in str(d.data) and "Kubernetes" not in resolve("globex").text()
    assert d.coverage.uncovered["Kubernetes"] == "guardrail gap: kubernetes"
    assert "Kubernetes" not in d.coverage.line


def test_the_key_skills_line_holds_the_cap_and_names_what_did_not_fit(content):
    make(content)
    names = [f"Widget{n}" for n in range(terms.CAP + 3)]
    for name in names:
        terms.confirm(name, said=f"used {name} in production work")
    d = draft.draft("globex", POSTING, ats_terms=[Term("Zephyr", "must"), *map(Term, names)], parent="base")
    assert len(d.coverage.line) == terms.CAP and "Zephyr" not in d.coverage.line  # a picked bullet prints Zephyr
    over = [t for t, why in d.coverage.uncovered.items() if why.startswith("cap reached")]
    assert len(over) == 3 and set(over) | set(d.coverage.line) == set(names)


def test_a_must_have_goes_past_the_cap_and_only_the_others_are_held_to_it(content):
    make(content)
    names = [f"Widget{n}" for n in range(terms.CAP + 2)]
    for name in names:
        terms.confirm(name, said=f"used {name} in production work")
    terms.confirm("Extra", said="used Extra in production work")
    d = draft.draft("globex", POSTING, ats_terms=[*(Term(n, "must") for n in names), Term("Extra", "nice")],
                    parent="base")
    assert d.coverage.line == names and d.coverage.uncovered["Extra"].startswith("cap reached")


def test_a_reading_tools_pattern_counts_a_plural_the_term_does_not_name():
    from resume_kit.atsterms import _row, prints
    row = {"term": "Zephyr", "kind": "must", "pattern": r"(?<![\w+#.])Zephyrs?(?![\w+#])"}
    assert prints("Ran many Zephyrs daily", _row(row)) and not prints("Ran many Zephyrs daily", Term("Zephyr"))
