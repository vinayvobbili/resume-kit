import json
import shutil

import pytest
import yaml

from resume_kit import cli, draft, facts, wording
from resume_kit.content import ContentError, resolve

POSTING = """Staff Detection Engineer at Globex. Own detection-as-code: Sigma rules with unit tests and log replay in CI.
Lead incident response. Automate phishing triage with Python."""


def write_variant(content, name, data):
    (content / "variants" / f"{name}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True))


def test_a_draft_never_carries_another_postings_headline_and_summary(content):
    # acme was written for another employer's posting; it reads closest, so the draft extends it for its picks
    # a general version that only inherits acme's wording is no neutral source either
    write_variant(content, "detect-general", {"extends": "acme", "title": "Detection, general", "output": "y"})
    d = draft.draft("globex-detect", POSTING, title="Globex: Staff Detection Engineer")
    assert (d.shape, d.parent) == ("acme", "base")
    spec, base = resolve("globex-detect"), resolve("base")
    assert (spec.headline, " ".join(spec.summary.split())) == (base.headline, " ".join(base.summary.split()))
    s = wording.state("globex-detect")
    assert s["source"] == "general" and s["from"] == "base" and not s["ready"]
    assert "general resume" in s["why"] and "approve or edit" in s["why"]
    assert facts.check(spec) == []
    assert "Your general resume's (Base resume)" in d.summary()


def test_an_inherited_headline_names_the_job_it_was_written_for(content, capsys):
    write_variant(content, "globex-sre", {"extends": "acme", "title": "Globex: SRE", "output": "x"})
    s = wording.state("globex-sre")
    assert (s["source"], s["from"], s["ready"]) == ("inherited", "acme", False)
    assert "Acme Corp — Staff Detection Engineer" in s["why"]
    assert cli.main(["list", "--json"]) == 0
    got = {v["name"]: v for v in json.loads(capsys.readouterr().out)}
    assert got["globex-sre"]["own_summary"] is False and got["globex-sre"]["wording"]["source"] == "inherited"
    assert got["acme"]["own_summary"] is True  # its own, written by hand
    assert cli.main(["wording", "--all", "--not-ready", "--brief"]) == 0  # the audit view: one line per version to read
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("globex-sre: needs review (inherited, from acme): ") for line in lines)
    assert not any(line.startswith("acme:") for line in lines)


def test_model_wording_is_held_to_the_facts_and_titles(content):
    draft.draft("globex-detect", POSTING)
    # a title never held, and a number no fact has
    with pytest.raises(ContentError) as e:
        wording.set_wording("globex-detect", "Staff Detection Engineer  •  Detection-as-Code",
                            "Detection engineer who led a team of 250 engineers.", by="agy:test")
    assert "no title you held" in str(e.value) and "'staff' claims a rank" in str(e.value) and "250" in str(e.value)
    with pytest.raises(ContentError, match="CISSP"):
        wording.set_wording("globex-detect", "Senior Security Engineer  •  Detection-as-Code",
                            "Security engineer, CISSP. Moved 300+ detections to detection-as-code.", by="agy:test")
    s = wording.set_wording("globex-detect", "Senior Security Engineer  •  Detection-as-Code & Incident Response",
                            "Security engineer with 8 years in security operations and cloud security. Moved 300+ "
                            "detections to detection-as-code with unit tests and log replay in CI.", by="agy:test")
    assert s["source"] == "model" and s["ready"] and s["by"] == "agy:test"
    assert facts.check(resolve("globex-detect")) == []


def test_review_makes_it_ready_until_the_text_changes_and_applied_ones_stay_put(content):
    draft.draft("globex-detect", POSTING)
    assert wording.review("globex-detect")["ready"]
    # the person's own words: only a guardrail can refuse them
    s = wording.set_wording("globex-detect", "Senior Security Engineer", "My own summary of 8 years in security.")
    assert s["source"] == "person" and s["ready"]
    write_variant(content, "sent", {"extends": "acme", "title": "Sent", "output": "y", "applied": "2026-01-05"})
    with pytest.raises(ContentError, match="record of what was sent"):
        wording.review("sent")
    with pytest.raises(ContentError, match="record of what was sent"):
        wording.set_wording("sent", "Senior Security Engineer", "Anything.")


@pytest.mark.render
@pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                    reason="needs node, LibreOffice, and poppler")
def test_fit_page_fills_a_short_page_with_the_most_relevant_confirmed_facts(content):
    from resume_kit import pagefit

    write_variant(content, "short", {"extends": "base", "title": "Short", "output": "Short",
                                     "posting": "postings/acme-detection-engineer.md", "pages": 1,
                                     "roles": {"northwind": ["iam_guardrails"], "contoso": ["soc_triage"]}})
    got = pagefit.fit_page("short")
    assert got["added"] and got["pages"] == 1 and got["changed"]
    assert set(got["added"]) <= set(yaml.safe_load((content / "profile.yaml").read_text())["roles"][0]["bullets"]) | \
        set(yaml.safe_load((content / "profile.yaml").read_text())["roles"][1]["bullets"])
    assert facts.check(resolve("short")) == []
