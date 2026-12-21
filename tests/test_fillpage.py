import copy
import shutil

import pytest

from resume_kit import fillpage
from resume_kit.build import page_count, typeset
from resume_kit.content import EXAMPLE_CONTENT, resolve

pytestmark = [
    pytest.mark.render,
    pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                       reason="needs node, LibreOffice, and poppler"),
]


def with_lines(spec, n):
    """The example resume with n more one-line bullets (made-up filler) on its first role."""
    out = copy.copy(spec)
    first = {**spec.roles[0], "bullets": spec.roles[0]["bullets"] + [f"Globex filler line {i}" for i in range(n)]}
    out.roles = [first, *spec.roles[1:]]
    return out


def render(spec, tmp_path, n):
    return typeset(with_lines(spec, n), "t", tmp_path / f"n{n}" / "t.docx", 2)


@pytest.fixture(scope="module")
def longest(tmp_path_factory):
    """The most filler lines that still keep the example at two pages."""
    tmp, spec = tmp_path_factory.mktemp("fill"), resolve("base", EXAMPLE_CONTENT)  # not the user's own content
    lo, hi = 0, 60
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if render(spec, tmp, mid).pages <= 2 else (lo, mid - 1)
    return spec, lo


def test_a_short_last_page_is_filled_and_stays_two_pages(longest, tmp_path):
    spec, n = longest
    short = render(spec, tmp_path, max(n - 9, 0))
    assert short.pages == 2 and short.fill < 0.92
    filled = fillpage.fill_last_page(with_lines(spec, max(n - 9, 0)), "t", short.docx, 2, short)
    assert filled.pages == 2
    assert filled.fill >= 0.94
    assert filled.pdf.exists() and page_count(filled.pdf) == 2


def test_a_full_last_page_is_not_pushed_to_a_third(longest, tmp_path):
    spec, n = longest
    full = render(spec, tmp_path, n)
    assert full.pages == 2
    filled = fillpage.fill_last_page(with_lines(spec, n), "t", full.docx, 2, full)
    assert filled.pages == 2


def test_spacing_stretch_is_capped_gaps_first():
    assert resolve("base").fill is True
    assert fillpage.spacing(0) == {"gap": 1, "para": 1, "line": 1}
    assert fillpage.spacing(3) == {"gap": 1.4, "para": 1.4, "line": 1.1}
