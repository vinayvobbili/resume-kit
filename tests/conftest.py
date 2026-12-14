import shutil

import pytest

from resume_kit import build as build_mod
from resume_kit.build import BuildResult, ensure_node_deps
from resume_kit.content import EXAMPLE_CONTENT

OVERFLOW = "Certifications\n  AWS Certified Security\n\nOpen source\n  iam-diff\n"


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


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """No test asks a real model: the patterns judge keywords unless a test stands in for the model."""
    from resume_kit import llm

    def none(*_a, **_k):
        raise llm.NoModel("no model in tests")
    monkeypatch.setattr(llm, "_agy", none)
    monkeypatch.setattr(llm, "_local", none)
    monkeypatch.setattr(llm.claudeapi, "complete", none)


@pytest.fixture
def content(tmp_path, monkeypatch):
    """A writable copy of the example content, with answers.yaml filled from the example."""
    dst = tmp_path / "content"
    shutil.copytree(EXAMPLE_CONTENT, dst)
    shutil.copy(dst / "answers.example.yaml", dst / "answers.yaml")
    monkeypatch.setenv("RESUME_KIT_CONTENT", str(dst))
    return dst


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
