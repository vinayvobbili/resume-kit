"""How render.js's Node packages get installed, in a checkout and in an installed copy."""

import subprocess
import tomllib
from pathlib import Path

import pytest

from resume_kit import build

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """An installed copy (no package files beside the code) whose npm calls are recorded, not run."""
    packaged = tmp_path / "packaged"
    packaged.mkdir()
    (packaged / "package.json").write_text("{}")
    (packaged / "package-lock.json").write_text("lock 1")
    monkeypatch.setattr(build, "REPO", tmp_path / "site-packages")
    monkeypatch.setattr(build, "PACKAGED_NODE", packaged)
    monkeypatch.setattr(build, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(build, "_need", lambda tool, hint: tool)
    calls = []

    def run(command, **kw):
        calls.append((command, kw))
        (Path(kw["cwd"]) / "node_modules" / "docx").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(build.subprocess, "run", run)
    return packaged, tmp_path / "cache" / "node", calls


def test_installed_copy_installs_the_locked_packages_into_the_cache_without_scripts(copy):
    _, home, calls = copy
    assert build.ensure_node_deps() == home / "node_modules"
    command, kw = calls[0]
    assert command[:3] == ["npm", "ci", "--ignore-scripts"]
    assert kw["cwd"] == home
    assert kw["capture_output"]  # nothing may reach the MCP server's stdout
    assert (home / "package-lock.json").read_text() == "lock 1"


def test_installed_copy_installs_again_only_when_the_lock_changes(copy):
    packaged, _, calls = copy
    build.ensure_node_deps()
    build.ensure_node_deps()
    assert len(calls) == 1
    (packaged / "package-lock.json").write_text("lock 2")
    build.ensure_node_deps()
    assert len(calls) == 2


def test_checkout_installs_beside_its_own_package_files(copy):
    _, home, calls = copy
    build.REPO.mkdir()
    (build.REPO / "package-lock.json").write_text("{}")
    assert build.ensure_node_deps() == build.REPO / "node_modules"
    assert calls[0][0][:2] == ["npm", "install"]
    assert not home.exists()


def test_a_failed_install_says_why_and_runs_again(copy, monkeypatch):
    *_, calls = copy
    works = build.subprocess.run

    def run(command, **kw):
        works(command, **kw)  # leaves node_modules half there, as a stopped npm does
        raise subprocess.CalledProcessError(1, command, stderr="registry unreachable")

    monkeypatch.setattr(build.subprocess, "run", run)
    with pytest.raises(build.BuildError, match="registry unreachable"):
        build.ensure_node_deps()
    monkeypatch.setattr(build.subprocess, "run", works)
    build.ensure_node_deps()
    assert len(calls) == 2


def test_the_wheel_carries_what_an_installed_copy_needs():
    wheel = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["hatch"]["build"]["targets"]["wheel"]
    included = wheel["force-include"]
    assert {included[name] for name in build.NODE_FILES} == {f"resume_kit/node/{name}" for name in build.NODE_FILES}
    assert included["examples/content"] == "resume_kit/examples/content"
