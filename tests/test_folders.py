"""The library (resume-kit.yaml): every build is filed under its company and day, and `resume organize` files the
rest."""

import hashlib
import json
import os
import time
from datetime import date, timedelta

import pytest
import yaml
from test_content import write_variant

from resume_kit import cli, folders, organize
from resume_kit.build import build

ACME = "Alex_Rivera_Resume_Acme_Detection"  # the example's acme version, titled "Acme Corp — ..."
TODAY = folders.today()


def ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


@pytest.fixture
def library(content, tmp_path, monkeypatch):
    monkeypatch.delenv("RESUME_KIT_OUT", raising=False)
    root = tmp_path / "library"
    root.mkdir()
    (content / folders.CONFIG).write_text(yaml.safe_dump(
        {"library": str(root), "companies": {"initech labs": "Initech"}, "files": {"banner.*": "_generic"}}))
    return root


def put(path, text="x", days=1, minutes=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    then = time.time() - days * 86400 - minutes * 60
    os.utime(path, (then, then))
    return path


def files(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and organize.LOG_DIR not in p.parts)


def test_a_build_into_another_tools_folder_is_filed_under_its_company_and_day_too(renders, library, tmp_path):
    package = tmp_path / "package"  # what a caller like a job tracker passes: its own temp folder
    assert cli.main(["build", "acme", "--out", str(package)]) == 0
    assert (package / f"{ACME}.pdf").is_file()
    assert files(library) == [f"Acme/{TODAY}/{ACME}.docx", f"Acme/{TODAY}/{ACME}.pdf"]
    result = build("base", package)
    assert result.filed == library / "_generic" / TODAY / "Alex_Rivera_Resume.pdf"
    assert str(result.filed) in result.summary()


def test_a_trial_build_is_filed_nowhere(renders, library, tmp_path):
    assert cli.main(["build", "acme", "--out", str(tmp_path / "trial"), "--no-copy"]) == 0
    assert files(library) == []


def test_a_later_build_gets_its_own_day_and_leaves_the_sent_one_alone(renders, content, library):
    sent = put(library / "Acme" / ago(30) / f"{ACME}.pdf", "pdf 1")
    first = build("acme", sent.parent)  # even when pointed at the old day
    assert first.pdf == library / "Acme" / TODAY / f"{ACME}.pdf" and first.previous is None
    second = build("acme", library)  # the library's root named outright, as RESUME_KIT_OUT does
    assert second.previous == library / "Acme" / TODAY / "_prev" / f"{ACME}.prev.pdf"
    assert sent.read_text() == "pdf 1"


def test_a_rebuild_on_the_day_it_was_applied_with_keeps_that_file(renders, content, library):
    write_variant(content, "sentnow", {"extends": "base", "output": "sentnow", "company": "Acme", "applied": TODAY})
    there = put(library / "Acme" / TODAY / "sentnow.pdf", "pdf 1 as sent")
    build("sentnow", as_sent=True)
    build("sentnow", as_sent=True)
    assert (there.parent / "_prev" / "sentnow.applied.pdf").read_text() == "pdf 1 as sent"


def test_which_folder_a_file_belongs_in(content, library):
    (library / "GLOBEX").mkdir()
    write_variant(content, "hooli", {"extends": "base", "title": "Generic: platform", "company": "Hooli",
                                     "output": "Alex_Rivera_Resume_Search"})
    lib = folders.load(content)
    assert lib.folder("Alex_Rivera_Resume_Globex_Staff_Engineer.pdf") == "GLOBEX"  # the spelling already there
    assert lib.folder("Alex_Rivera_Cover_Letter_Initech_Labs.docx") == "Initech"   # configured
    assert lib.folder("Alex_Rivera_Resume_Search.prev.pdf") == "Hooli"             # the version's company:
    assert lib.folder("Alex_Rivera_Resume_Umbrella.2026-01-02.pdf") == "Umbrella"  # first word of the name
    assert lib.folder("Alex_Rivera_Resume_AI_Security.pdf") == "_generic"
    assert lib.folder("banner.png") == "_generic"
    assert lib.folder("somebody_elses.pdf") is None


def test_a_cover_letter_joins_its_resume_of_the_last_week(content, library):
    put(library / "Globex" / ago(3) / "Alex_Rivera_Resume_Globex_SRE.pdf")
    put(library / "Initech" / ago(30) / "Alex_Rivera_Resume_Initech_SRE.pdf")
    lib = folders.load(content)
    assert lib.cover_day("Globex", "Alex_Rivera_Cover_Letter_Globex_SRE") == ago(3)
    assert lib.cover_day("Initech", "Alex_Rivera_Cover_Letter_Initech_SRE") == TODAY


def test_organize_dates_what_it_moves_overwrites_nothing_and_undoes(content, library, tmp_path, capsys):
    pdf = f"{ACME}.pdf"
    put(library / pdf, "newer loose", days=5)
    put(library / "Acme" / pdf, "older, same day", days=5, minutes=1)
    put(library / f"{ACME}.prev.pdf", "previous", days=9)
    put(library / "Alex_Rivera_Cover_Letter_Acme.pdf", "letter", days=4)
    put(library / "Initech_Labs" / "Alex_Rivera_Resume_Initech.pdf", "other spelling", days=2)
    sent = put(library / "Globex" / "Alex_Rivera_Resume_Globex.pdf", "the file that went out", days=2)
    put(library / "Globex" / "Alex_Rivera_Resume_Globex.docx", "its other half", days=2)
    put(library / "Alex_Rivera_Resume_Umbrella.pdf", "still building", days=0, minutes=1)
    put(library / "Alex_Rivera_Resume_Umbrella.docx", "its older half")
    put(library / "mystery.pdf")
    kept = put(library / "Hooli" / "2026-01-02" / "Alex_Rivera_Resume_Hooli.pdf", "already filed")
    dates = tmp_path / "dates.json"
    dates.write_text(json.dumps({hashlib.sha256(sent.read_bytes()).hexdigest(): "2026-02-03"}))
    before = files(library)
    argv = ["organize", "--dates", str(dates)]
    assert cli.main(argv) == 0  # a dry run
    assert files(library) == before and "dry run" in capsys.readouterr().out

    assert cli.main([*argv, "--apply"]) == 0
    after = files(library)
    assert (library / "Acme" / ago(5) / pdf).read_text() == "newer loose"
    assert (library / "Acme" / ago(5) / "_prev" / f"{ACME}.{ago(5)}.pdf").read_text() == "older, same day"
    assert {f"Acme/{ago(5)}/_prev/{ACME}.prev.pdf", f"Acme/{ago(5)}/Alex_Rivera_Cover_Letter_Acme.pdf",
            f"Initech/{ago(2)}/Alex_Rivera_Resume_Initech.pdf", "Globex/2026-02-03/Alex_Rivera_Resume_Globex.docx",
            "Globex/2026-02-03/Alex_Rivera_Resume_Globex.pdf", "Alex_Rivera_Resume_Umbrella.pdf",
            "Alex_Rivera_Resume_Umbrella.docx", "mystery.pdf", str(kept.relative_to(library))} <= set(after)
    assert not (library / "Initech_Labs").exists() and len(after) == len(before)
    assert organize.build_plan(folders.load(content), min_age=10).moves == []  # run again: nothing left to do

    [log] = (library / organize.LOG_DIR).iterdir()
    assert cli.main(["organize", "--undo", str(log)]) == 0
    assert files(library) == before
    assert (library / pdf).read_text() == "newer loose"


def test_organize_uses_the_applied_day_unless_the_file_is_a_later_build(content, library):
    write_variant(content, "g", {"extends": "base", "output": "Alex_Rivera_Resume_Globex", "applied": ago(2)})
    write_variant(content, "i", {"extends": "base", "output": "Alex_Rivera_Resume_Initech", "applied": ago(20)})
    put(library / "Alex_Rivera_Resume_Globex.pdf", days=6)
    put(library / "Alex_Rivera_Resume_Initech.pdf", days=6)
    plan = organize.build_plan(folders.load(content))
    assert {m.dst.parent.name for m in plan.moves} == {ago(2), ago(6)}


def test_organize_leaves_what_skip_names(content, library):
    put(library / f"{ACME}.pdf")
    plan = organize.build_plan(folders.load(content), skip=["*Acme*"])
    assert plan.moves == [] and len(plan.skipped) == 1
