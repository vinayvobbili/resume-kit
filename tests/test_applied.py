"""`resume applied`: the day a version was applied with, written into its own file."""

import json

import pytest

from resume_kit.cli import main
from resume_kit.content import raw_version


def test_the_day_is_added_once_and_the_rest_of_the_file_stays(content, capsys):
    path = content / "variants" / "acme.yaml"
    path.write_text("# kept comment\n" + path.read_text())
    before = path.read_text()
    assert main(["applied", "acme", "--on", "2026-03-02", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"version": "acme", "applied": "2026-03-02", "changed": True}
    assert path.read_text() == before.rstrip("\n") + "\napplied: 2026-03-02\n"
    assert str(raw_version("acme")["applied"]) == "2026-03-02"
    assert main(["applied", "acme", "--on", "2026-04-09"]) == 0  # sent again: the first day stays
    assert "already applied 2026-03-02" in capsys.readouterr().out and path.read_text().count("applied:") == 1


def test_a_version_that_isnt_there_is_refused(content):
    with pytest.raises(SystemExit) as refused:
        raise SystemExit(main(["applied", "nobody"]))
    assert refused.value.code
    assert not (content / "variants" / "nobody.yaml").exists()
