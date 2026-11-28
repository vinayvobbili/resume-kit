import shutil

import pytest

from resume_kit import build as build_mod
from resume_kit.build import build, page_text, preview
from resume_kit.content import EXAMPLE_CONTENT, list_versions

pytestmark = [
    pytest.mark.render,
    pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                       reason="needs node, LibreOffice, and poppler"),
]


@pytest.mark.parametrize("version", list_versions(EXAMPLE_CONTENT))  # collected before fixtures run
def test_renders_to_its_page_target(version, tmp_path):
    result = build(version, tmp_path)
    assert result.docx.exists()
    assert result.ok, result.summary()


def test_pdf_carries_the_content(tmp_path):
    result = build("acme", tmp_path)
    text = " ".join(page_text(result.pdf, 1, result.pages).split())
    assert "Staff Detection Engineer" in text
    assert "Moved 300+ detections to detection-as-code" in text
    assert "iam-diff" not in text  # dropped by the acme version


def test_copy_to_puts_the_pdf_in_each_folder_and_is_not_inherited(content, tmp_path):
    from test_content import write_variant  # the content fixture's variants folder

    write_variant(content, "t", {"extends": "base", "output": "t", "copy_to": [str(tmp_path / "jobwatch")]})
    write_variant(content, "t2", {"extends": "t", "output": "t2"})
    result = build("t", tmp_path / "out")
    assert result.copies == [tmp_path / "jobwatch" / "t.pdf"] and result.copies[0].read_bytes() == result.pdf.read_bytes()
    assert f"copied to {tmp_path / 'jobwatch' / 't.pdf'}" in result.summary()
    assert build("t2", tmp_path / "out").copies == []


def test_a_short_last_page_is_reported(tmp_path):
    result = build("base", tmp_path)  # the example base fills a little of its one page
    assert 0 < result.fill < build_mod.FULL
    assert f"page 1 is {result.fill:.0%} full" in result.summary()


def test_fill_measures_the_lowest_text_inside_the_margins():
    xml = ('<page width="612.000000" height="792.000000"><flow><block xMin="36" yMin="40" xMax="500" yMax="100">'
           '</block><block xMin="36" yMin="300" xMax="500" yMax="396.000000"></block></flow></page>')
    assert build_mod.fill(xml) == pytest.approx(0.5)
    assert build_mod.fill('<page width="612" height="792"></page>') == 0.0


def test_overflow_is_reported(content, tmp_path):
    variant = content / "variants" / "base.yaml"
    variant.write_text(variant.read_text().replace("summary: >-\n", "summary: >-\n  " + "Long filler text. " * 400 + "\n"))
    result = build("base", tmp_path)
    assert not result.ok and result.pages > 1
    assert "spills onto page 2" in result.summary()


def test_build_refuses_guardrail_violations(content, tmp_path):
    variant = content / "variants" / "base.yaml"
    variant.write_text(variant.read_text().replace("Security engineer with", "CISSP security engineer with"))
    with pytest.raises(Exception, match="cissp"):
        build("base", tmp_path)


def test_a_version_sent_before_a_correction_builds_only_as_sent(content, tmp_path):
    (content / "guardrails.yaml").write_text(
        "forbidden:\n  - {id: cissp, pattern: CISSP, why: not certified, since: 2026-10-13}\n")
    variant = content / "variants" / "base.yaml"
    variant.write_text(variant.read_text().replace("Security engineer with", "CISSP security engineer with")
                       + "applied: 2026-10-01\n")
    with pytest.raises(build_mod.BuildError, match=r"(?s)cissp.*sent on 2026-10-01.*--as-sent"):
        build("base", tmp_path)  # a copy to send again: the correction holds
    assert build("base", tmp_path, as_sent=True).ok  # the record, re-rendered as it was sent


def test_previews_stay_out_of_the_output_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(build_mod, "PREVIEWS", tmp_path / "previews")
    result = build("acme", tmp_path / "out")
    stale = tmp_path / "previews" / f"{result.pdf.stem}-9.jpg"  # left by an earlier, longer build
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"")
    images = preview(result.pdf)
    assert [p.name for p in images] == [f"{result.pdf.stem}-1.jpg"]
    assert not list((tmp_path / "out").glob("*.jpg"))


def test_a_real_spill_keeps_the_good_pdf_byte_for_byte(content, tmp_path, capsys):
    from resume_kit import cli

    out = tmp_path / "out"
    good = build("base", out).pdf
    kept = good.read_bytes()
    variant = content / "variants" / "base.yaml"
    variant.write_text(variant.read_text().replace("summary: >-\n", "summary: >-\n  " + "Long filler text. " * 400 + "\n"))
    capsys.readouterr()
    assert cli.main(["build", "base", "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "pages, target 1" in err and "line(s) over" in err and "NOT replaced" in err
    assert good.read_bytes() == kept
    assert build_mod.page_count(good.with_suffix(".spill.pdf")) > 1
