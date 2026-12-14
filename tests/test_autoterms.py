"""Confirmed keywords a posting asks for are added by themselves, only where they are asked for and read true, and
come off when the build can't take them. The content is the bundled example and the postings are made up."""

import json
import shutil
from pathlib import Path

import pytest

from resume_kit import autoterms, llm, score, terms
from resume_kit.build import BuildResult
from resume_kit.content import resolve

EEO = ("Globex is an equal opportunity employer. All qualified applicants will receive consideration without regard "
       "to race, color, religion, sex, sexual orientation, gender identity, national origin or veteran status.")


def _posting(content, text):
    (content / "postings").mkdir(exist_ok=True)
    (content / "postings" / "acme.md").write_text(text)
    variant = content / "variants" / "acme.yaml"
    lines = [x for x in variant.read_text().splitlines() if not x.startswith("posting:")]
    variant.write_text("\n".join([*lines, "posting: postings/acme.md"]) + "\n")


def _confirm(*names):
    for name in names:
        terms.confirm(name, said=f"used {name} in production work")


@pytest.fixture
def model(monkeypatch, tmp_path):
    """Stand in for the model: it answers with `verdict` ({term: line or None}) and records what it was asked."""
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    said = {"verdict": {}, "asked": []}

    def complete(system, user, content):
        asked = json.loads(user.split("\n\n<posting>", 1)[0])["keywords"]
        said["asked"].append(asked)
        rows = [{"term": t, "asked": said["verdict"].get(t) is not None, "line": said["verdict"].get(t)}
                for t in asked]
        return json.dumps({"terms": rows}), "agy:test"
    monkeypatch.setattr(llm, "complete", complete)
    return said


def test_only_confirmed_terms_the_posting_names_are_added_and_one_taken_off_stays_off(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "You will write Terraform modules and Erlang.")
    assert autoterms.add("acme") == ["Terraform modules"]  # Haskell isn't asked for, Erlang isn't confirmed
    assert "Terraform modules" in resolve("acme").text()
    assert terms.remove("acme", "terraform modules")
    assert autoterms.add("acme") == []
    terms.add("acme", "Terraform modules")  # the person's own add clears it, and isn't one added by itself
    assert autoterms.add("acme") == [] and "Terraform modules" in resolve("acme").text()


def test_a_word_only_the_equal_opportunity_notice_names_is_never_added(content, model):
    _confirm("Terraform modules", "identity")
    _posting(content, "You will write Terraform modules.\n\n" + EEO)
    model["verdict"] = {"Terraform modules": "engineering", "identity": "engineering"}
    assert autoterms.add("acme", asked=["identity"]) == ["Terraform modules"]
    assert model["asked"] == [["Terraform modules"]]  # the model is never even asked about it


def test_the_model_decides_what_is_asked_for_and_the_line(content, model):
    _confirm("Terraform modules", "feedback loops")
    _posting(content, "You will write Terraform modules. We welcome feedback loops from every team.")
    model["verdict"] = {"Terraform modules": "cloud_security"}
    assert autoterms.add("acme") == ["Terraform modules"]
    assert terms.added("acme") == {"cloud_security": ["Terraform modules"]}
    model["verdict"] = {"Terraform modules": "engineering"}  # judged again, its answer changed: it moves
    shutil.rmtree(score.CACHE)
    assert autoterms.add("acme") == ["Terraform modules"] and terms.added("acme") == {"engineering": ["Terraform modules"]}
    model["verdict"] = {"Terraform modules": "no_such_line"}  # a line that isn't one: it comes off
    shutil.rmtree(score.CACHE)
    assert autoterms.add("acme") == [] and terms.added("acme") == {}


def test_no_keyword_goes_on_a_line_written_as_a_sentence(content):
    profile = content / "profile.yaml"
    profile.write_text(profile.read_text().replace(
        "skills:\n", "skills:\n  prose: 'Programming: expertise in at least one programming language, Python'\n", 1))
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text().replace("skills: [detection, cloud_security, engineering, appsec]",
                                                   "skills: [prose, appsec]"))
    assert terms.claim_line("Programming: expertise in at least one programming language, Python")
    assert not terms.claim_line("Engineering: Python, Go, SQL, Terraform, GitHub Actions")
    _confirm("Python profiling")
    _posting(content, "Python profiling of hot paths.")
    assert autoterms.add("acme") == []
    assert terms.choose_line("acme", "Python profiling") == "appsec"  # a person's own add avoids it too


def test_with_no_model_a_named_term_lands_on_a_tools_line_and_the_build_says_patterns_judged(content, tmp_path):
    _confirm("distributed systems", "identity")
    _posting(content, "You will design distributed systems.\n\n" + EEO)
    assert autoterms.add("acme") == ["distributed systems"]
    assert terms.added("acme") == {"engineering": ["distributed systems"]}
    pdf = tmp_path / "cv.pdf"
    result = autoterms.build_fitting("acme", lambda: BuildResult("acme", pdf.with_suffix(".docx"), pdf, 1, 1, "", 0.9))
    assert result.notes[-1].startswith("Keywords judged by patterns: no model answered")


def test_a_list_with_one_longer_item_is_still_a_list():
    assert not terms.claim_line("AI: LLM agents, retrieval-augmented generation over internal wiki pages, evals")


def test_a_tool_says_what_is_asked_and_what_stays_off(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "Terraform modules, some Haskell.")
    assert autoterms.add("acme", asked=["Haskell", "Terraform modules"], skip=["Haskell"]) == ["Terraform modules"]
    assert autoterms.add("acme", asked=[], skip=["Terraform modules"]) == ["Haskell"]  # the skip list is replaced
    assert "Terraform modules" not in resolve("acme").text()


def test_turned_off_takes_back_what_it_added(content, monkeypatch):
    _confirm("Terraform modules")
    _posting(content, "Terraform modules")
    assert autoterms.add("acme") == ["Terraform modules"]
    monkeypatch.setenv(autoterms.SWITCH, "0")
    assert autoterms.add("acme") == [] and "Terraform modules" not in resolve("acme").text()


def test_a_sent_version_is_left_alone(content):
    _confirm("Haskell")
    _posting(content, "Haskell")
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "applied: 2026-01-02\n")
    assert autoterms.add("acme") == []


def test_a_build_that_spills_takes_the_last_term_off_and_builds_again(content, tmp_path, model):
    _confirm("Haskell", "Erlang")
    _posting(content, "Haskell and Erlang")
    model["verdict"] = {"Haskell": "engineering", "Erlang": "engineering"}

    def make(room=1):
        pages = 2 if len(autoterms.on("acme")) > room else 1
        stem = tmp_path / ("cv.spill" if pages > 1 else "cv")
        stem.with_suffix(".spill.pdf" if pages > 1 else ".pdf").write_bytes(b"%PDF")
        pdf = Path(f"{stem}.pdf")
        return BuildResult("acme", pdf.with_suffix(".docx"), pdf, pages, 1, "", 0.95, held_back=pages > 1)

    result = autoterms.build_fitting("acme", make)
    assert autoterms.on("acme") == ["Haskell"] and result.notes == [autoterms.SAID + "Haskell"]
    assert not (tmp_path / "cv.spill.pdf").exists()
    # too long with none of them on: not their doing, so they stay
    result = autoterms.build_fitting("acme", lambda: make(room=-1))
    assert result.pages == 2 and autoterms.on("acme") == ["Haskell", "Erlang"]


def test_a_keyword_never_goes_after_a_time_or_an_employer(content):
    profile = content / "profile.yaml"
    profile.write_text(profile.read_text().replace(
        "skills:\n", "skills:\n  span: 'Python, Go and SQL across 15 years of software engineering'\n"
                     "  dated: 'Operations: on call, incident review (platform teams, 2014 to 2020)'\n", 1))
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text().replace("skills: [detection, cloud_security, engineering, appsec]",
                                                   "skills: [span, dated, appsec]"))
    assert terms.choose_line("acme", "Python profiling", near="span") == "appsec"
    assert terms.choose_line("acme", "incident command", near="dated") == "appsec"
