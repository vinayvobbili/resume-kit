import asyncio
import json
import shutil

import pytest

from resume_kit.mcp_server import server


def call(name, args):
    result = asyncio.run(server.call_tool(name, args))
    assert not result.is_error, result.content
    text = result.content[0].text
    return json.loads(text) if text[:1] in "[{" else text


def test_tools_are_registered():
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"list_versions", "show_version", "check_facts", "build_version", "build_cover_letter", "score_version",
                     "draft_version", "add_term", "application_answers", "ats_playbook"}


@pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                    reason="needs node, LibreOffice, and poppler")
def test_build_cover_letter_reports_pages(tmp_path):
    data = call("build_cover_letter", {"letter": "acme-detection-engineer", "out_dir": str(tmp_path)})
    assert data["ok"] and data["pages"] == 1 and data["pdf"] == str(tmp_path / "acme-detection-engineer.pdf")


def test_list_versions_reports_content_dir(example_content):
    data = call("list_versions", {})
    assert data["content"] == str(example_content)
    assert [v["version"] for v in data["versions"]] == ["acme", "base"]


def test_check_facts_all_versions_ok():
    assert set(call("check_facts", {}).values()) == {"ok"}


def test_show_version_is_plain_text():
    assert "Alex Rivera" in call("show_version", {"version": "base"})


def test_ats_playbook():
    assert call("ats_playbook", {"system": "taleo"})["system"] == "taleo"


def test_an_unknown_ats_says_which_ones_are_known():
    """Not a bare "Error executing tool": the assistant needs the list to pick a name or a host."""
    try:
        result = asyncio.run(server.call_tool("ats_playbook", {"system": "successfactors"}))
        text = result.content[0].text
    except Exception as e:  # noqa: BLE001  (the server can raise the ToolError rather than return it as a result)
        text = str(e)
    assert "unknown ATS 'successfactors'" in text and "greenhouse" in text
