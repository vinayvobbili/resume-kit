import fcntl
import json
import os
import threading

import pytest
import yaml

from resume_kit import cli, draft, rebase, versionfile, wording
from resume_kit.content import ContentError, resolve, set_own

POSTING = """Staff Detection Engineer at Initech. Own detection-as-code: Sigma rules with unit tests and log replay in CI.
Lead incident response and postmortems. Automate phishing triage with Python and SOAR."""


def write_variant(content, name, data):
    (content / "variants" / f"{name}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))


def own(content, name):
    return yaml.safe_load((content / "variants" / f"{name}.yaml").read_text())


@pytest.fixture
def chained(content):
    """base -> acme (another employer's, own headline) -> globex (inherits acme's headline, cuts and pages)."""
    write_variant(content, "globex", {"extends": "acme", "title": "Globex: SRE", "output": "globex",
                                      "posting": "postings/acme-detection-engineer.md", "pages": 2,
                                      "roles": {"contoso": ["phishing_automation"]}, "drop": ["sigma_lint"]})
    return content


def test_a_redraft_never_extends_a_version_built_on_it(chained):
    # the loop of 12/20: a redraft over acme took its shape from globex, which extends acme
    with pytest.raises(ContentError, match="built on 'acme'"):
        draft.draft("acme", POSTING, parent="globex", force=True)
    d = draft.draft("acme", POSTING, force=True)
    assert d.shape != "globex" and own(chained, "acme")["extends"] == "base"
    for v in ("acme", "globex", "base"):
        resolve(v)  # every chain still resolves
    # and no writer can save a loop, whoever calls it
    with pytest.raises(ContentError, match="would loop"):
        versionfile.write_version(chained / "variants" / "base.yaml", "extends: globex\n")


def test_a_draft_extends_a_general_version_and_resolves_to_the_same_resume(chained):
    d = draft.draft("initech", POSTING, parent="globex")
    assert (d.parent, d.shape) == ("base", "globex") and own(chained, "initech")["extends"] == "base"
    # the same draft written the old way (extending globex) is the same resume, with the same headline source
    write_variant(chained, "twin", {**d.chained, "output": "twin"})
    assert resolve("initech").text() == resolve("twin").text()
    a, b = wording.state("initech"), wording.state("twin")
    assert [a[k] for k in ("source", "from", "ready")] == [b[k] for k in ("source", "from", "ready")]
    # an edit to the version it took its shape from no longer changes it
    set_own(chained / "variants" / "globex.yaml", {"pages": 3})
    assert resolve("initech").pages == 2


def test_flatten_writes_the_chain_in_and_keeps_the_resume(chained):
    before, said = resolve("globex").text(), wording.state("globex")
    assert rebase.flatten("globex", dry_run=True)["written"] is False
    assert own(chained, "globex")["extends"] == "acme"  # a dry run writes nothing
    got = rebase.flatten("globex")
    assert (got["from"], got["to"], got["written"]) == ("acme", "base", True)
    assert own(chained, "globex")["extends"] == "base" and resolve("globex").text() == before
    now = wording.state("globex")
    assert (now["source"], now["from"], now["ready"]) == (said["source"], said["from"], said["ready"]) == \
        ("inherited", "acme", False)
    with pytest.raises(ContentError, match="already extends a general version"):
        rebase.flatten("globex")
    write_variant(chained, "loner", {"title": "x", "output": "x", "headline": "h", "summary": "s", "skills": []})
    with pytest.raises(ContentError, match="extends nothing"):
        rebase.flatten("loner")


def test_chains_lists_versions_built_on_another_jobs_version(chained, capsys):
    got = rebase.chains()
    assert [c["chain"] for c in got["chained"]] == [["globex", "acme", "base"]] and got["broken"] == []
    assert cli.main(["chains"]) == 0
    assert capsys.readouterr().out.startswith("1 of 3 versions extend another job's version")


def test_list_survives_a_version_whose_extends_loops(chained, capsys):
    write_variant(chained, "loop-a", {"extends": "loop-b", "title": "Loop A", "output": "loop_a"})
    write_variant(chained, "loop-b", {"extends": "loop-a", "title": "Loop B", "output": "loop_b"})
    assert cli.main(["list", "--json"]) == 0
    out = capsys.readouterr()
    got = {v["name"]: v for v in json.loads(out.out)}
    assert got["acme"]["title"] and "error" not in got["acme"]  # the rest are listed as ever
    assert got["loop-a"]["output"] == "loop_a" and "extends cycle" in got["loop-a"]["error"]
    assert "loop-a can't be read" in out.err
    assert [b["name"] for b in rebase.chains()["broken"]] == ["loop-a", "loop-b"]
    assert draft.draft("initech", POSTING).name == "initech"  # a draft isn't stopped by them either


def test_a_failed_write_leaves_the_old_file_whole(content, monkeypatch):
    path = content / "variants" / "acme.yaml"
    before = path.read_text()

    def boom(*_a):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        set_own(path, {"pages": 2})
    assert path.read_text() == before
    assert not [p for p in path.parent.iterdir() if p.suffix == ".tmp"]


def test_writers_take_turns_on_one_lock_across_processes(content):
    path = content / "variants" / "acme.yaml"
    done = threading.Event()
    with open(versionfile.lock_path(path.parent), "a") as held:  # another process's turn (an flock of its own)
        fcntl.flock(held, fcntl.LOCK_EX)
        writer = threading.Thread(target=lambda: (set_own(path, {"pages": 2}), done.set()))
        writer.start()
        assert not done.wait(0.3) and "pages: 2" not in path.read_text()
        fcntl.flock(held, fcntl.LOCK_UN)
    writer.join(5)
    assert done.is_set() and own(content, "acme")["pages"] == 2
