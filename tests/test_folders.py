"""The library (resume-kit.yaml): every build is filed under its company, and `resume organize` files the rest."""

import os
import time

import pytest
import yaml
from test_content import write_variant

from resume_kit import cli, folders, organize
from resume_kit.build import build

ACME = "Alex_Rivera_Resume_Acme_Detection"  # the example's acme version, titled "Acme Corp — ..."


@pytest.fixture
def library(content, tmp_path, monkeypatch):
    monkeypatch.delenv("RESUME_KIT_OUT", raising=False)
    root = tmp_path / "library"
    root.mkdir()
    (content / folders.CONFIG).write_text(yaml.safe_dump(
        {"library": str(root), "companies": {"initech labs": "Initech"}, "files": {"banner.*": "_generic"}}))
    return root


def put(path, text="x", age_minutes=60):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    then = time.time() - age_minutes * 60
    os.utime(path, (then, then))
    return path


def files(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and organize.LOG_DIR not in p.parts)


def test_a_build_into_another_tools_folder_is_filed_under_its_company_too(renders, library, tmp_path):
    package = tmp_path / "package"  # what a caller like a job tracker passes: its own temp folder
    assert cli.main(["build", "acme", "--out", str(package)]) == 0
    assert (package / f"{ACME}.pdf").is_file()
    assert files(library) == [f"Acme/{ACME}.docx", f"Acme/{ACME}.pdf"]
    result = build("base", package)
    assert result.filed == library / "_generic" / "Alex_Rivera_Resume.pdf"
    assert str(result.filed) in result.summary()


def test_a_trial_build_is_filed_nowhere(renders, library, tmp_path):
    assert cli.main(["build", "acme", "--out", str(tmp_path / "trial"), "--no-copy"]) == 0
    assert files(library) == []


def test_a_build_into_the_library_lands_in_the_company_folder_with_earlier_ones_aside(renders, library):
    first = build("acme")  # no --out: the library
    assert first.pdf == library / "Acme" / f"{ACME}.pdf" and first.filed is None
    second = build("acme", library)  # the library's root named outright, as RESUME_KIT_OUT does
    assert second.previous == library / "Acme" / "_prev" / f"{ACME}.prev.pdf"
    assert files(library) == [f"Acme/{ACME}.docx", f"Acme/{ACME}.pdf",
                              f"Acme/_prev/{ACME}.prev.docx", f"Acme/_prev/{ACME}.prev.pdf"]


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


def test_organize_moves_everything_overwrites_nothing_and_undoes(library, capsys):
    pdf = f"{ACME}.pdf"
    put(library / pdf, "newer loose")
    put(library / "Acme" / pdf, "older filed", age_minutes=600)
    put(library / f"{ACME}.prev.pdf", "previous")
    put(library / "Initech_Labs" / "notes.pdf", "other spelling")
    put(library / "Alex_Rivera_Resume_Globex.pdf", "still building", age_minutes=1)
    put(library / "Alex_Rivera_Resume_Globex.docx", "its older half")
    put(library / "mystery.pdf")
    before = files(library)
    assert cli.main(["organize"]) == 0  # a dry run
    assert files(library) == before and "dry run" in capsys.readouterr().out

    assert cli.main(["organize", "--apply"]) == 0
    day = time.strftime("%Y-%m-%d", time.localtime((library / "Acme" / pdf).stat().st_mtime - 540 * 60))
    after = files(library)
    assert (library / "Acme" / pdf).read_text() == "newer loose"
    assert (library / "Acme" / "_prev" / f"{ACME}.{day}.pdf").read_text() == "older filed"
    assert f"Acme/_prev/{ACME}.prev.pdf" in after and "Initech/notes.pdf" in after
    assert not (library / "Initech_Labs").exists()
    assert {"Alex_Rivera_Resume_Globex.pdf", "Alex_Rivera_Resume_Globex.docx", "mystery.pdf"} <= set(after)
    assert len(after) == len(before)

    [log] = (library / organize.LOG_DIR).iterdir()
    assert cli.main(["organize", "--undo", str(log)]) == 0
    assert files(library) == before
    assert (library / pdf).read_text() == "newer loose"


def test_organize_leaves_what_skip_names(library):
    put(library / f"{ACME}.pdf")
    plan = organize.build_plan(folders.load(library.parent / "content"), skip=["*Acme*"])
    assert plan.moves == [] and len(plan.skipped) == 1
