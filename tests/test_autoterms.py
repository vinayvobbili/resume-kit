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
    """Stand in for the model: it asks for the terms in `verdict` ({term: must-have}) and records what it was asked."""
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    said = {"verdict": {}, "asked": []}

    def complete(system, user, content, **_kw):
        asked = json.loads(user.split("\n\n<posting>", 1)[0])["keywords"]
        said["asked"].append(asked)
        rows = [{"term": t, "asked": t in said["verdict"], "must": said["verdict"].get(t, False)} for t in asked]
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
    model["verdict"] = {"Terraform modules": False, "identity": False}
    assert autoterms.add("acme", asked=["identity"]) == ["Terraform modules"]
    assert model["asked"] == [["Terraform modules"]]  # the model is never even asked about it


def test_the_model_decides_what_is_asked_for(content, model):
    _confirm("Terraform modules", "feedback loops")
    _posting(content, "You will write Terraform modules. We welcome feedback loops from every team.")
    model["verdict"] = {"Terraform modules": False}
    assert autoterms.add("acme") == ["Terraform modules"]
    model["verdict"] = {}  # judged again, its answer changed: it comes off
    shutil.rmtree(score.CACHE)
    assert autoterms.add("acme") == [] and terms.added("acme") == []


def test_a_must_have_goes_on_a_line_the_persons_own_adds_have_filled(content, model):
    names = [f"tool{c}" for c in "abcdefghij"]
    _confirm(*names)
    _posting(content, " ".join(names))
    model["verdict"] = {n: n in ("tooli", "toolj") for n in names}
    for name in names[: terms.CAP]:
        terms.add("acme", name)
    assert autoterms.add("acme") == ["tooli", "toolj"] and autoterms.LEFT["acme"] == []


def test_the_line_takes_must_haves_first_then_what_is_named_most_and_keeps_to_its_size(content, model):
    names = [f"tool{c}" for c in "abcdefghij"]
    _confirm(*names)
    _posting(content, "toolj toolj " + " ".join(names))
    model["verdict"] = {n: n == "tooli" for n in names}
    got = autoterms.add("acme", must=["toolh"])
    assert got[:3] == ["toolh", "tooli", "toolj"] and len(got) == terms.CAP and len(autoterms.LEFT["acme"]) == 2
    assert resolve("acme").skills[0].startswith("Key skills: Toolh, Tooli, Toolj")
    terms.add("acme", autoterms.LEFT["acme"][0])  # the person's own counts first: one fewer by itself
    assert len(autoterms.add("acme")) == terms.CAP - 1 and len(terms.added("acme")) == terms.CAP


def test_must_haves_pass_the_cap_but_the_line_never_passes_max(content, model):
    names = [f"tool{c}" for c in "abcdefghijkl"]
    _confirm(*names)
    _posting(content, " ".join(names))
    model["verdict"] = dict.fromkeys(names, True)
    got = autoterms.add("acme", must=names)
    assert len(got) == terms.MAX == len(terms.added("acme")) and len(autoterms.LEFT["acme"]) == 2


def test_with_no_model_a_named_term_is_added_and_the_build_says_patterns_judged(content, tmp_path):
    _confirm("distributed systems", "identity")
    _posting(content, "You will design distributed systems.\n\n" + EEO)
    assert autoterms.add("acme") == ["distributed systems"]
    pdf = tmp_path / "cv.pdf"
    result = autoterms.build_fitting("acme", lambda: BuildResult("acme", pdf.with_suffix(".docx"), pdf, 1, 1, "", 0.9))
    assert result.notes[-1].startswith("Keywords judged by patterns: no model answered")


def test_a_tool_says_what_is_asked_and_what_stays_off(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "Terraform modules, some Haskell.")
    assert autoterms.add("acme", asked=["Haskell", "Terraform modules"], skip=["Haskell"]) == ["Terraform modules"]
    assert autoterms.add("acme", asked=[], skip=["Terraform modules"]) == []  # earlier skips stay: Haskell too
    assert "Terraform modules" not in resolve("acme").text()


def test_a_skip_the_person_wrote_survives_a_tools_next_run(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "Terraform modules, some Haskell.")
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "skip_terms: [Haskell]\n")
    assert autoterms.add("acme", asked=["Haskell", "Terraform modules"], skip=[]) == ["Terraform modules"]
    assert autoterms.add("acme", asked=["Haskell", "Terraform modules"], skip=["Other"]) == ["Terraform modules"]
    assert set(terms.listed("acme", autoterms.SKIP, content)) == {"Haskell", "Other"}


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
    model["verdict"] = {"Haskell": False, "Erlang": False}

    def make(room=1):
        pages = 2 if len(autoterms.on("acme")) > room else 1
        stem = tmp_path / ("cv.spill" if pages > 1 else "cv")
        stem.with_suffix(".spill.pdf" if pages > 1 else ".pdf").write_bytes(b"%PDF")
        pdf = Path(f"{stem}.pdf")
        return BuildResult("acme", pdf.with_suffix(".docx"), pdf, pages, 1, "", 0.95, held_back=pages > 1)

    result = autoterms.build_fitting("acme", make)
    assert autoterms.on("acme") == ["Erlang"] and result.notes == [autoterms.SAID + "Erlang"]
    assert not (tmp_path / "cv.spill.pdf").exists()
    # too long with none of them on: not their doing, so they stay
    result = autoterms.build_fitting("acme", lambda: make(room=-1))
    assert result.pages == 2 and autoterms.on("acme") == ["Erlang", "Haskell"]
