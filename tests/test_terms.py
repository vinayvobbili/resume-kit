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


def test_a_confirmed_term_goes_on_the_closest_skills_line_of_that_version_only(content):
    variant = content / "variants" / "acme.yaml"
    head = variant.read_text().splitlines()[0]
    terms.confirm("log analysis", backed_by=["soc_triage"])
    done = terms.add("acme", "log analysis", near="soc_triage")
    assert done["line"] == "detection" and done["after"].endswith(", Log analysis")
    assert "Log analysis" in resolve("acme").skills[0]
    assert not any("Log analysis" in s for s in resolve("base").skills)
    assert variant.read_text().splitlines()[0] == head  # the rest of the file is left as it was
    assert facts.check(resolve("acme")) == []

    assert terms.remove("acme", "Log Analysis")
    assert not any("Log analysis" in s for s in resolve("acme").skills)
    assert terms.find("log analysis")  # still true of the person


def test_a_tool_sharing_no_word_with_any_line_goes_on_a_list_of_tools_not_a_sentence(content):
    profile = content / "profile.yaml"
    profile.write_text(profile.read_text().replace(
        "'Application Security: Threat modeling, SAST/DAST in CI, dependency and secret scanning, secure code review'",
        "'Application Security: a deep understanding of how secure applications are designed and reviewed'"))
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text().replace("skills: [detection, cloud_security, engineering, appsec]",
                                                   "skills: [appsec, engineering]"))
    assert terms.choose_line("acme", "Rust") == "engineering"


def test_a_keyword_never_goes_on_a_coursework_line(content):
    profile = content / "profile.yaml"
    profile.write_text(profile.read_text().replace(
        "skills:\n", "skills:\n  study_coursework: 'Graduate coursework: Compilers, Databases, Networks'\n", 1))
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text().replace("skills: [detection, cloud_security, engineering, appsec]",
                                                   "skills: [study_coursework, appsec]"))
    assert terms.choose_line("acme", "Rust") == "appsec"
    assert terms.choose_line("acme", "Rust", near="study_coursework") == "appsec"


def test_check_fails_a_term_nobody_confirmed(content):
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "add_terms:\n  detection: [Kubernetes]\n")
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
