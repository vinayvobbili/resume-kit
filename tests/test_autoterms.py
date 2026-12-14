"""Confirmed keywords a posting asks for are added by themselves, and come off when the build can't take them.
The content is the bundled example and the postings are made up."""

from pathlib import Path

import pytest

from resume_kit import autoterms, terms
from resume_kit.build import BuildResult
from resume_kit.content import resolve


@pytest.fixture(autouse=True)
def _switched_on(monkeypatch):
    monkeypatch.setenv(autoterms.SWITCH, "1")


def test_off_by_default_and_takes_back_what_it_added(content, monkeypatch):
    _confirm("Haskell")
    _posting(content, "Haskell")
    assert autoterms.add("acme") == ["Haskell"]
    monkeypatch.delenv(autoterms.SWITCH)
    assert autoterms.add("acme") == [] and "Haskell" not in resolve("acme").text()


def _posting(content, text):
    (content / "postings").mkdir(exist_ok=True)
    (content / "postings" / "acme.md").write_text(text)
    variant = content / "variants" / "acme.yaml"
    lines = [x for x in variant.read_text().splitlines() if not x.startswith("posting:")]
    variant.write_text("\n".join([*lines, "posting: postings/acme.md"]) + "\n")


def _confirm(*names):
    for name in names:
        terms.confirm(name, said=f"used {name} in production work")


def test_only_confirmed_terms_the_posting_names_are_added_and_one_taken_off_stays_off(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "You will write Terraform modules and Erlang.")
    assert autoterms.add("acme") == ["Terraform modules"]  # Haskell isn't asked for, Erlang isn't confirmed
    assert "Terraform modules" in resolve("acme").text()
    assert terms.remove("acme", "terraform modules")
    assert autoterms.add("acme") == []
    terms.add("acme", "Terraform modules")  # the person's own add clears it, and isn't one added by itself
    assert autoterms.add("acme") == [] and "Terraform modules" in resolve("acme").text()


def test_a_tool_says_what_is_asked_and_what_stays_off(content):
    _confirm("Terraform modules", "Haskell")
    _posting(content, "Nothing by name.")
    assert autoterms.add("acme", asked=["Haskell", "Terraform modules"], skip=["Haskell"]) == ["Terraform modules"]
    assert autoterms.add("acme", asked=[], skip=["Terraform modules"]) == []
    assert "Terraform modules" not in resolve("acme").text()


def test_a_sent_version_is_left_alone(content):
    _confirm("Haskell")
    _posting(content, "Haskell")
    variant = content / "variants" / "acme.yaml"
    variant.write_text(variant.read_text() + "applied: 2026-01-02\n")
    assert autoterms.add("acme") == []


def test_a_build_that_spills_takes_the_last_term_off_and_builds_again(content, tmp_path):
    _confirm("Haskell", "Erlang")
    _posting(content, "Haskell and Erlang")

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
