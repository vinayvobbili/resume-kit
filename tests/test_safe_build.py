"""A build that spills past its page target never replaces the files a good build left."""

import pytest
import yaml
from test_content import write_variant

from resume_kit import build as build_mod
from resume_kit import cli
from resume_kit.build import BuildResult, build

OVERFLOW = "Certifications\n  AWS Certified Security\n\nOpen source\n  iam-diff\n"


@pytest.fixture
def renders(monkeypatch):
    """Stand in for the renderer: each build writes a PDF whose bytes say how many pages it has."""
    pages = {"now": 1}

    def typeset(doc, name, docx, target):
        n = pages["now"]
        docx.write_bytes(f"docx {n}".encode())
        pdf = docx.with_suffix(".pdf")
        pdf.write_bytes(f"pdf {n}".encode())
        return BuildResult(name, docx, pdf, n, target, OVERFLOW if n > target else "", 0.95)

    monkeypatch.setattr(build_mod, "typeset", typeset)
    monkeypatch.setattr(build_mod, "page_count", lambda pdf: int(pdf.read_bytes().split()[1]))
    return pages


@pytest.fixture
def variant(content, tmp_path):
    write_variant(content, "t", {"extends": "base", "output": "t", "copy_to": [str(tmp_path / "jobwatch")]})
    return tmp_path / "out"


def test_a_good_build_writes_the_files_and_copies(renders, variant, tmp_path):
    result = build("t", variant)
    assert result.ok and not result.held_back and result.previous is None
    assert (variant / "t.pdf").read_bytes() == b"pdf 1" and (variant / "t.docx").read_bytes() == b"docx 1"
    assert [c.read_bytes() for c in result.copies] == [b"pdf 1"]
    assert sorted(p.name for p in variant.iterdir()) == ["t.docx", "t.pdf"]  # no temp folder left behind


def test_a_spilling_build_leaves_the_old_files_and_copies_untouched(renders, variant, tmp_path):
    build("t", variant)
    renders["now"] = 2
    result = build("t", variant)
    assert result.held_back and not result.ok and result.lines_over == 4
    assert (variant / "t.pdf").read_bytes() == b"pdf 1" and (variant / "t.docx").read_bytes() == b"docx 1"
    assert (tmp_path / "jobwatch" / "t.pdf").read_bytes() == b"pdf 1" and result.copies == []
    assert result.pdf == variant / "t.spill.pdf" and result.pdf.read_bytes() == b"pdf 2"
    assert (variant / "t.spill.docx").read_bytes() == b"docx 2"
    assert not (variant / "t.prev.pdf").exists()  # nothing was replaced, so nothing to keep


def test_the_summary_names_the_pages_the_lines_over_and_the_untouched_files(renders, variant):
    build("t", variant)
    renders["now"] = 2
    text = build("t", variant).summary()
    assert text.startswith("error: t: 2 pages, target 1: 4 line(s) over.")
    assert "t.pdf, its .docx and any copy_to copies were NOT replaced" in text
    assert "--allow-spill" in text and "AWS Certified Security" in text


def test_no_copy_leaves_the_copy_to_folders_alone(renders, variant, tmp_path):
    build("t", variant)
    (tmp_path / "jobwatch" / "t.pdf").write_bytes(b"pdf the scorer reads")
    trial = tmp_path / "trial"
    assert cli.main(["build", "t", "--out", str(trial), "--no-copy"]) == 0
    assert (trial / "t.pdf").read_bytes() == b"pdf 1"
    assert (tmp_path / "jobwatch" / "t.pdf").read_bytes() == b"pdf the scorer reads"
    assert build("t", trial, copy=False).copies == []


def test_the_cli_exits_non_zero_with_the_error_and_keeps_the_old_pdf(renders, content, variant, capsys):
    argv = ["build", "t", "--out", str(variant)]
    assert cli.main(argv) == 0
    renders["now"] = 2
    capsys.readouterr()
    assert cli.main(argv) == 1
    captured = capsys.readouterr()
    assert "error: t: 2 pages, target 1: 4 line(s) over" in captured.err and "NOT replaced" in captured.err
    assert (variant / "t.pdf").read_bytes() == b"pdf 1"


def test_allow_spill_replaces_loudly_and_keeps_the_last_good_build(renders, variant, tmp_path, capsys):
    build("t", variant)
    renders["now"] = 2
    assert cli.main(["build", "t", "--out", str(variant), "--allow-spill"]) == 1  # still not on target
    captured = capsys.readouterr()
    assert "WARNING: --allow-spill: t is 2 pages, target 1" in captured.out
    assert "warning: --allow-spill replaced t's files" in captured.err
    assert (variant / "t.pdf").read_bytes() == b"pdf 2" and (variant / "t.docx").read_bytes() == b"docx 2"
    assert (variant / "t.prev.pdf").read_bytes() == b"pdf 1" and (variant / "t.prev.docx").read_bytes() == b"docx 1"
    assert (tmp_path / "jobwatch" / "t.pdf").read_bytes() == b"pdf 2"
    assert not (variant / "t.spill.pdf").exists()


def test_each_good_build_keeps_the_one_before_as_prev(renders, variant):
    build("t", variant)
    (variant / "t.pdf").write_bytes(b"pdf 1 again")  # an earlier build, still within its target
    result = build("t", variant)
    assert result.previous == variant / "t.prev.pdf" and result.previous.read_bytes() == b"pdf 1 again"
    assert f"previous build kept as {result.previous}" in result.summary()


def test_a_spilled_build_does_not_push_the_last_good_one_out_of_prev(renders, variant):
    build("t", variant)
    renders["now"] = 2
    build("t", variant, allow_spill=True)  # t.pdf is now the spilled one; prev holds the good one
    build("t", variant, allow_spill=True)  # the spilled t.pdf must not replace prev
    assert (variant / "t.prev.pdf").read_bytes() == b"pdf 1"
    renders["now"] = 1
    result = build("t", variant)  # a good build again
    assert result.ok and (variant / "t.prev.pdf").read_bytes() == b"pdf 1"
    assert (variant / "t.pdf").read_bytes() == b"pdf 1"


def test_a_good_build_clears_the_spilled_one_left_beside_it(renders, variant):
    build("t", variant)
    renders["now"] = 2
    build("t", variant)
    assert (variant / "t.spill.pdf").exists()
    renders["now"] = 1
    build("t", variant)
    assert not (variant / "t.spill.pdf").exists() and not (variant / "t.spill.docx").exists()


def test_a_spill_with_no_earlier_build_is_still_held_back(renders, variant):
    renders["now"] = 2
    result = build("t", variant)
    assert result.held_back and not (variant / "t.pdf").exists() and (variant / "t.spill.pdf").exists()


def test_a_failed_fact_check_writes_nothing(renders, content, variant):
    build("t", variant)
    guardrails = yaml.safe_load((content / "guardrails.yaml").read_text())
    guardrails.setdefault("forbidden", []).append({"id": "no_detection", "pattern": "detection", "why": "test"})
    (content / "guardrails.yaml").write_text(yaml.safe_dump(guardrails))
    with pytest.raises(build_mod.BuildError, match="fails fact checks"):
        build("t", variant)
    assert (variant / "t.pdf").read_bytes() == b"pdf 1" and not (variant / "t.prev.pdf").exists()
    assert sorted(p.name for p in variant.iterdir()) == ["t.docx", "t.pdf"]


def test_a_render_failure_leaves_the_old_files_and_no_temp_folder(renders, variant, monkeypatch):
    build("t", variant)

    def boom(*args):
        raise build_mod.BuildError("render.js failed")

    monkeypatch.setattr(build_mod, "typeset", boom)
    with pytest.raises(build_mod.BuildError):
        build("t", variant)
    assert sorted(p.name for p in variant.iterdir()) == ["t.docx", "t.pdf"]
    assert (variant / "t.pdf").read_bytes() == b"pdf 1"
