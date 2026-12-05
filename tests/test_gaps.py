"""Career breaks: shown plainly, placed by their dates, never dressed up as a job (resume_kit/gaps.py)."""

import shutil
from datetime import date

import pytest
import yaml

from resume_kit import cli, gaps
from resume_kit.build import build, page_text
from resume_kit.content import ContentError, load_profile, resolve

TODAY = date(2026, 6, 15)


def edit_profile(content, change):
    path = content / "profile.yaml"
    profile = yaml.safe_load(path.read_text())
    change(profile)
    path.write_text(yaml.safe_dump(profile, allow_unicode=True, sort_keys=False))


def later_start(profile, dates="Sep 2022 – Present"):
    """The example's newer job starts later, leaving time away after the older one ends (Feb 2021)."""
    profile["roles"][0]["dates"] = dates


BREAK = {"id": "family_break", "dates": "Mar 2021 – Aug 2022", "reason": "Full-time caregiver for a family member",
         "activities": {"cloud_course": "Completed an online course in cloud architecture"}}


@pytest.mark.parametrize("text, start, end, ongoing", [
    ("Mar 2021 – Present", (2021, 3), (2026, 6), True),
    ("Jun 2017 - Feb 2021", (2017, 6), (2021, 2), False),
    ("September 2019 to January 2020", (2019, 9), (2020, 1), False),
    ("03/2019 – 11/2020", (2019, 3), (2020, 11), False),
    ("2017 – 2019", (2017, 1), (2019, 12), False),
    ("2017", (2017, 1), (2017, 1), False),
])
def test_span_reads_the_usual_date_styles(text, start, end, ongoing):
    assert gaps.span(text, TODAY) == gaps.Span(start, end, ongoing)


def test_span_gives_none_for_dates_it_cannot_read():
    assert gaps.span("a while ago", TODAY) is None


def test_finds_the_gap_between_jobs_and_a_break_covers_it(content):
    edit_profile(content, later_start)
    [gap] = gaps.find(load_profile(), today=TODAY)
    assert (gap.start, gap.end, gap.months) == ((2021, 3), (2022, 8), 18)
    assert gap.dates() == "Mar 2021 – Aug 2022"
    assert "Contoso Bank" in gap.after and "Northwind" in gap.before
    edit_profile(content, lambda p: p.update(career_breaks=[BREAK]))
    assert gaps.find(load_profile(), today=TODAY) == []


def test_a_short_gap_or_back_to_back_jobs_are_not_gaps(content):
    assert gaps.find(load_profile(), today=TODAY) == []  # Feb 2021, then Mar 2021
    edit_profile(content, lambda p: later_start(p, "Jun 2021 – Present"))  # 3 months away
    assert gaps.find(load_profile(), today=TODAY) == []
    assert len(gaps.find(load_profile(), least=3, today=TODAY)) == 1


def test_time_since_the_last_job_is_a_gap_until_a_present_break_covers_it(content):
    edit_profile(content, lambda p: later_start(p, "Mar 2021 – Dec 2024"))
    [gap] = gaps.find(load_profile(), today=TODAY)
    assert gap.ongoing and gap.dates() == "Jan 2025 – Present" and gap.before == ""
    edit_profile(content, lambda p: p.update(career_breaks=[{"id": "away", "dates": "Jan 2025 – Present"}]))
    assert gaps.find(load_profile(), today=TODAY) == []


def test_block_leaves_everything_but_the_dates_to_the_person(content):
    edit_profile(content, later_start)
    text = gaps.block(gaps.find(load_profile(), today=TODAY))
    entry = yaml.safe_load(text)["career_breaks"][0]
    assert entry == {"id": "career_break", "dates": "Mar 2021 – Aug 2022", "reason": "", "activities": {}}


@pytest.mark.parametrize("entry, message", [
    ({"id": "b", "dates": "Mar 2021 – Aug 2022", "title": "Consultant"}, "never a title or employer"),
    ({"id": "b", "dates": "Mar 2021 – Aug 2022", "org": "Self-employed"}, "never a title or employer"),
    ({"id": "b"}, "needs dates"),
    ({"id": "b", "dates": "for a while"}, "needs dates"),
    ({"dates": "Mar 2021 – Aug 2022"}, "needs an id"),
    ({"id": "b", "dates": "Mar 2021 – Aug 2022", "activities": ["a list"]}, "activities are id: text"),
])
def test_a_break_is_never_shaped_like_a_job(content, entry, message):
    edit_profile(content, lambda p: p.update(career_breaks=[entry]))
    with pytest.raises(ContentError, match=message):
        load_profile()


def test_a_break_id_shares_the_one_id_space(content):
    edit_profile(content, lambda p: p.update(career_breaks=[{**BREAK, "activities": {"ir_lead": "Volunteered"}}]))
    with pytest.raises(ContentError, match="duplicate id 'ir_lead'"):
        load_profile()


def test_a_version_shows_the_break_between_the_jobs_its_dates_fall_between(content):
    edit_profile(content, lambda p: (later_start(p), p.update(career_breaks=[BREAK])))
    spec = resolve("base")
    assert [r["title"] for r in spec.roles][1] == "Career Break"
    newer, away, older = spec.roles
    assert "Northwind" in newer["org"] and "Contoso" in older["org"]
    assert away["org"] == BREAK["reason"] and away["bullets"] == [BREAK["activities"]["cloud_course"]]
    assert "Career Break  |  Full-time caregiver for a family member  —  Mar 2021 – Aug 2022\n" in spec.text()


def test_a_break_with_no_reason_shows_only_its_dates_and_drop_leaves_it_off(content):
    edit_profile(content, lambda p: (later_start(p), p.update(career_breaks=[{"id": "away",
                                                                             "dates": "Mar 2021 – Aug 2022"}])))
    assert "Career Break  —  Mar 2021 – Aug 2022\n" in resolve("base").text()
    (content / "variants" / "t.yaml").write_text(yaml.safe_dump({"extends": "base", "output": "t", "drop": ["away"]}))
    assert all(r["title"] != "Career Break" for r in resolve("t").roles)


def test_a_break_activity_can_be_dropped_alone(content):
    edit_profile(content, lambda p: (later_start(p), p.update(career_breaks=[BREAK])))
    (content / "variants" / "t.yaml").write_text(yaml.safe_dump({"extends": "base", "output": "t",
                                                                 "drop": ["cloud_course"]}))
    [away] = [r for r in resolve("t").roles if r["title"] == "Career Break"]
    assert away["bullets"] == []


def test_gaps_command_prints_the_gap_and_a_block_to_paste(content, capsys):
    edit_profile(content, later_start)
    assert cli.main(["gaps"]) == 0
    out = capsys.readouterr().out
    assert "Mar 2021 – Aug 2022" in out and "career_breaks:" in out
    edit_profile(content, lambda p: p.update(career_breaks=[BREAK]))
    assert cli.main(["gaps"]) == 0
    assert "career_breaks:" not in capsys.readouterr().out


@pytest.mark.render
@pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                    reason="needs node, LibreOffice, and poppler")
def test_the_pdf_shows_the_break_with_no_stray_separator(content, tmp_path):
    edit_profile(content, lambda p: (later_start(p), p.update(career_breaks=[{"id": "away",
                                                                             "dates": "Mar 2021 – Aug 2022"}])))
    result = build("base", tmp_path)
    text = " ".join(page_text(result.pdf, 1, result.pages).split())
    assert "Career Break Mar 2021 – Aug 2022" in text and "Career Break |" not in text


@pytest.mark.render
@pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                    reason="needs node, LibreOffice, and poppler")
def test_fit_page_refills_the_jobs_and_leaves_the_break_alone(content):
    from resume_kit import pagefit

    edit_profile(content, lambda p: (later_start(p), p.update(career_breaks=[BREAK])))
    (content / "variants" / "short.yaml").write_text(yaml.safe_dump({
        "extends": "base", "title": "Short", "output": "Short", "posting": "postings/acme-detection-engineer.md",
        "pages": 1, "roles": {"northwind": ["iam_guardrails"], "contoso": ["soc_triage"]}}))
    assert pagefit.fit_page("short")["added"]
    assert [r["title"] for r in resolve("short").roles][1] == "Career Break"
