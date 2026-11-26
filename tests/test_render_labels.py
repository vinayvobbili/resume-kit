import html
import json
import re
import shutil
import subprocess
import zipfile

import pytest

from resume_kit.build import RENDER_JS, ensure_node_deps

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# Made-up skills lines. The label is the text before the first colon.
SHORT = "Detection Engineering"  # an ordinary label
LONG_LABEL = "Cloud & Infrastructure as Code (personal proof of concept, initech-lab)"  # 71 characters, a real label
PHRASE = ("Led the migration of a legacy ticketing platform onto a managed cluster across three regions "
          "while keeping every team on call")  # a sentence with its colon later in the line, not a label


def render_xml(tmp_path, skills, contact=""):
    """Render a minimal resume with node alone and return its document.xml."""
    ensure_node_deps()
    spec = {"name": "Alex Rivera", "headline": "", "contact": contact, "summary": "s", "skills": skills, "roles": [],
            "open_source_heading": "Open Source", "open_source": [], "education": [], "certs": [], "certs_inline": False}
    spec_path, docx = tmp_path / "spec.json", tmp_path / "out.docx"
    spec_path.write_text(json.dumps(spec))
    subprocess.run(["node", str(RENDER_JS), str(spec_path), str(docx)], check=True)
    return zipfile.ZipFile(docx).read("word/document.xml").decode()


def test_each_line_of_the_contact_text_is_its_own_centered_paragraph(tmp_path):
    xml = render_xml(tmp_path, [], "alex@example.com  |  Denver, CO\ngithub.com/alex-example")
    assert html.unescape(" / ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml)[1:3])) == (
        "alex@example.com  |  Denver, CO / github.com/alex-example")
    assert "\n" not in "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))


def bold_runs(tmp_path, skills):
    """Render a minimal resume and return the text of every bold run in its Core Skills bullets."""
    xml = render_xml(tmp_path, skills)
    runs = re.findall(r"<w:r>(?:(?!</w:r>).)*?<w:b/>(?:(?!</w:r>).)*?<w:t[^>]*>([^<]*)</w:t>", xml, re.DOTALL)
    return [html.unescape(r) for r in runs if r.endswith(": ")]


def test_a_label_up_to_eighty_characters_is_bold(tmp_path):
    assert len(LONG_LABEL) == 71
    at_limit = "x" * 80
    runs = bold_runs(tmp_path, [f"{SHORT}: a", f"{LONG_LABEL}: b", f"{at_limit}: c"])
    assert runs == [f"{SHORT}: ", f"{LONG_LABEL}: ", f"{at_limit}: "]


def test_a_long_phrase_with_a_late_colon_stays_unbolded(tmp_path):
    assert len(PHRASE) > 80
    assert bold_runs(tmp_path, [f"{PHRASE}: results followed", f"{'x' * 81}: d"]) == []
