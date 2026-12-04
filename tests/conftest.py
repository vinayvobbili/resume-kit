import shutil

import pytest

from resume_kit.build import ensure_node_deps
from resume_kit.content import EXAMPLE_CONTENT


def pytest_configure(config):
    """In a fresh checkout, pytest-xdist's workers would each find node_modules missing and run `npm install` into
    the same folder at once: the controller installs it once, before they start."""
    if not hasattr(config, "workerinput") and shutil.which("node") and shutil.which("npm"):
        ensure_node_deps()


@pytest.fixture(autouse=True)
def example_content(monkeypatch):
    """Every test runs against the bundled fictional example, never a real user's content."""
    monkeypatch.setenv("RESUME_KIT_CONTENT", str(EXAMPLE_CONTENT))
    return EXAMPLE_CONTENT


@pytest.fixture
def content(tmp_path, monkeypatch):
    """A writable copy of the example content, with answers.yaml filled from the example."""
    dst = tmp_path / "content"
    shutil.copytree(EXAMPLE_CONTENT, dst)
    shutil.copy(dst / "answers.example.yaml", dst / "answers.yaml")
    monkeypatch.setenv("RESUME_KIT_CONTENT", str(dst))
    return dst
