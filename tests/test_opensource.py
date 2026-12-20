"""Links in the open-source section, and the heading that only claims upstream work when it is shown."""

import json
import re
import shutil
import subprocess
import zipfile

import pytest
import yaml

from resume_kit import draft
from resume_kit.build import RENDER_JS, ensure_node_deps
from resume_kit.content import ContentError, load_profile, resolve

PATCH = "https://example.com/initech/pull/7"
LINT = "https://example.com/sigma-lint"


def configure(content, **extra):
    path = content / "profile.yaml"
    profile = yaml.safe_load(path.read_text())
    section = profile["open_source"]
    section["items"]["initech_patch"] = "initech-db (upstream, 1 merged PR): Fixed a cache bug"
    section["upstream"] = {"heading": " & Upstream Contributions", "items": ["initech_patch"]}
    section["links"] = {"1 merged PR": PATCH, "sigma-lint": LINT}
    section.update(extra)
    path.write_text(yaml.safe_dump(profile, allow_unicode=True, sort_keys=False))


def version(content, name, ids, **more):
    data = {"extends": "base", "output": name, "open_source": ids, **more}
    (content / "variants" / f"{name}.yaml").write_text(yaml.safe_dump(data))
    return resolve(name, content)


def test_the_heading_claims_upstream_work_only_when_an_item_shows_it(content):
    configure(content)
    assert version(content, "with", ["initech_patch"]).open_source_heading == "Open Source & Upstream Contributions"
    assert version(content, "without", ["sigma_lint"]).open_source_heading == "Open Source"
    assert version(content, "dropped", ["sigma_lint", "initech_patch"], drop=["initech_patch"]
                   ).open_source_heading == "Open Source"


def test_plain_text_never_carries_a_url(content):
    configure(content)
    spec = version(content, "with", ["initech_patch", "sigma_lint"])
    assert "https://" not in spec.text()


def test_a_link_that_is_no_url_and_an_unknown_upstream_id_are_refused(content):
    configure(content, links={"sigma-lint": "sigma-lint"})
    with pytest.raises(ContentError, match="not an http"):
        load_profile(content)
    configure(content, upstream={"heading": " x", "items": ["gone"]})
    with pytest.raises(ContentError, match="no open_source item"):
        load_profile(content)


def test_a_draft_says_when_it_leaves_every_upstream_item_off(content):
    configure(content)
    got = draft.draft("globex-sre", "Sigma rules linter for detection teams", content=content)
    assert "no upstream work shown (initech_patch left off" in got.summary()


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_document_links_the_words_and_prints_them_unchanged(content, tmp_path):
    configure(content)
    spec = version(content, "with", ["initech_patch", "sigma_lint"])
    spec.open_source_links["Source"] = "https://example.com/all"
    ensure_node_deps()
    data, docx = tmp_path / "spec.json", tmp_path / "out.docx"
    data.write_text(json.dumps(spec.to_render_json()))
    subprocess.run(["node", str(RENDER_JS), str(data), str(docx)], check=True)
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode()
        rels = z.read("word/_rels/document.xml.rels").decode()
    targets = {}
    for tag in re.findall(r"<Relationship [^>]*>", rels):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', tag))
        targets[attrs["Id"]] = attrs["Target"]
    linked = {targets[i]: "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", body))
              for i, body in re.findall(r'<w:hyperlink [^>]*r:id="([^"]+)"[^>]*>(.*?)</w:hyperlink>', xml)}
    assert linked == {PATCH: "1 merged PR", LINT: "sigma-lint", "https://example.com/all": "SOURCE"}
    plain = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))
    assert "initech-db (upstream, 1 merged PR): Fixed a cache bug" in plain
