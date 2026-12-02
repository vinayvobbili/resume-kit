"""Each PDF conversion runs LibreOffice on a profile of its own, so builds at the same time don't collide."""

from pathlib import Path

from resume_kit import build as build_mod


def test_each_conversion_gets_its_own_libreoffice_profile(monkeypatch, tmp_path):
    calls = []

    def run(cmd, **kwargs):
        profile = next(a for a in cmd if a.startswith("-env:UserInstallation="))
        calls.append((cmd, profile, Path(profile.split("file://", 1)[1]).is_dir()))

    monkeypatch.setattr(build_mod, "_need", lambda tool, hint: "/usr/bin/soffice")
    monkeypatch.setattr(build_mod.subprocess, "run", run)
    docx = tmp_path / "resume.docx"

    assert build_mod.to_pdf(docx) == tmp_path / "resume.pdf"
    build_mod.to_pdf(docx)

    (first, profile_a, existed_a), (_, profile_b, existed_b) = calls
    assert profile_a != profile_b and existed_a and existed_b
    assert first[-3:] == ["--outdir", str(tmp_path), str(docx)]
    assert not Path(profile_a.split("file://", 1)[1]).exists()  # removed after the conversion
