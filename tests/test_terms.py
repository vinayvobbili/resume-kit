import pytest

from resume_kit import facts, terms
from resume_kit.cli import main
from resume_kit.content import ContentError, resolve


def test_a_term_needs_the_persons_backing(content):
    with pytest.raises(ContentError, match="what backs it"):
        terms.confirm("log analysis")
    with pytest.raises(ContentError, match="your own"):
        terms.confirm("Kubernetes", said="yes")
    with pytest.raises(ContentError, match="no fact"):
        terms.confirm("log analysis", backed_by=["no_such_fact"])
    with pytest.raises(ContentError, match="not confirmed"):
        terms.add("acme", "log analysis")
    assert terms.load() == {}


def test_a_confirmed_term_goes_on_a_key_skills_line_of_that_version_only(content):
    variant = content / "variants" / "acme.yaml"
    head = variant.read_text().splitlines()[0]
    written = resolve("acme").skills
    terms.confirm("log analysis", backed_by=["soc_triage"])
    done = terms.add("acme", "log analysis", near="soc_triage")
    assert done["after"] == "Key skills: Log analysis"
    assert resolve("acme").skills == ["Key skills: Log analysis", *written]  # every other line prints as written
    assert not any("Log analysis" in s for s in resolve("base").skills)
    assert variant.read_text().splitlines()[0] == head  # the rest of the file is left as it was
    assert facts.check(resolve("acme")) == []

    assert terms.remove("acme", "Log Analysis")
    assert resolve("acme").skills == written
    assert terms.find("log analysis")  # still true of the person


def test_old_lines_move_to_one_in_the_postings_order_and_what_does_not_fit_is_left_off(content):
    names = [f"tool{c}" for c in "abcdefghij"]
    for name in names:
        terms.confirm(name, said=f"used {name} in production work")
    (content / "postings").mkdir(exist_ok=True)
    (content / "postings" / "acme.md").write_text("tooli tooli toolj " + " ".join(names))
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "posting: postings/acme.md\nmust_terms: [toolh]\n"
                       f"add_terms:\n  detection: [{', '.join(names)}]\n")
    written = resolve("acme", added=False).skills
    terms.migrate("acme")
    assert terms.added("acme") == ["toolh", "tooli", "toolj", "toola", "toolb", "toolc", "toold", "toole"]
    assert resolve("acme").skills[1:] == written
    done = terms.add("acme", "toolf")  # a person's own add may pass the cap, and is told
    assert len(terms.added("acme")) == 9 and "past 8" in done["note"]


def test_a_sent_version_keeps_the_lines_it_was_sent_with(content):
    terms.confirm("Kubernetes", said="ran clusters in production")
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "applied: 2026-01-02\nadd_terms:\n  detection: [Kubernetes]\n")
    terms.migrate("acme")
    assert resolve("acme").skills[0].endswith(", Kubernetes")


def test_check_fails_a_term_nobody_confirmed(content):
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "add_terms: [Kubernetes]\n")
    assert any("not confirmed" in p for p in facts.check(resolve("acme")))


def test_cli_confirms_in_the_persons_words_and_a_dry_run_changes_nothing(content, capsys):
    variant = content / "variants" / "acme.yaml"
    before = variant.read_text()
    assert main(["add-term", "acme", "Kubernetes", "--said", "Ran the team's two Kubernetes clusters",
                 "--dry-run", "--json"]) == 0
    assert variant.read_text() == before and terms.load() == {}
    assert main(["add-term", "acme", "Kubernetes", "--said", "Ran the team's two Kubernetes clusters"]) == 0
    assert terms.find("kubernetes")[1]["said"].startswith("Ran the team's")
    assert "Kubernetes" in "".join(resolve("acme").skills)
