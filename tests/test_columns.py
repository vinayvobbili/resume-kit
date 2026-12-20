"""Certifications and a titles list print in two columns where entries pair, and read whole and in order."""
import re
import shutil
import subprocess

import pytest
import yaml

from resume_kit.build import build, page_text

pytestmark = [
    pytest.mark.render,
    pytest.mark.skipif(not all(shutil.which(t) for t in ("node", "soffice", "pdfinfo", "pdftotext")),
                       reason="needs node, LibreOffice, and poppler"),
]

SHORT = "Initech Certified Analyst (ICA)"
OTHER = "Globex Python Developer (GPD)"
LONG = "Umbrella Corporation Certified Security Automation Engineer, Advanced Track (UCSAE-A)"
# each fits half the width, and run on they fill just over two lines, so a lead line plus two rows costs no extra row
TITLES = ["“Initech: Writing Detections That Survive Every Rewrite”", "“Globex: Teaching a Reranker the Language of Tickets”",
          "“Umbrella: Why Our Review Agent Stopped Guessing Wildly”", "“Hooli: Catching Hallucinations Before the Report Ships”"]
LONG_TITLES = ["“Initech: A Very Long Post Title About Detection Engineering at Scale (+41% MRR@10)”",
               "“Globex: Another Very Long Post Title About Reranking Security Tickets for Analysts”",
               "“Umbrella: A Third Long Title About Forensic Agents That Catch Their Own Hallucinations”"]


def make(content, certs, blog=None):
    path = content / "profile.yaml"
    profile = yaml.safe_load(path.read_text())
    profile["certs"] = {f"c{i}": c for i, c in enumerate(certs)}
    if blog:
        profile["open_source"]["items"]["blog"] = "Blog (engineering-notes.initech.example, 4 posts): " + "; ".join(blog)
        profile["open_source"]["links"] = {t.strip("“”"): f"https://initech.example/{i}" for i, t in enumerate(blog)}
    path.write_text(yaml.safe_dump(profile, allow_unicode=True))
    variant = content / "variants" / "cols.yaml"
    variant.write_text(yaml.safe_dump({
        "extends": "base", "output": "cols", "certs": list(profile["certs"]), "certs_inline": False,
        "open_source": ["blog"] if blog else ["sigma_lint"]}))
    result = build("cols", content.parent / "out")
    return result.pdf


def lines_of(pdf, start):
    text = page_text(pdf, 1)
    rows = [line.strip() for line in text.splitlines() if line.strip()]
    return rows[rows.index(start) + 1:]


def raw_text(pdf):
    return subprocess.run(["pdftotext", "-raw", str(pdf), "-"], check=True, capture_output=True, text=True).stdout


def test_short_certs_pair_and_a_long_one_keeps_a_row_of_its_own(content):
    pdf = make(content, [SHORT, OTHER, LONG])
    rows = lines_of(pdf, "CERTIFICATIONS")
    assert re.split(r"\s{3,}", rows[0]) == [SHORT, OTHER]  # two on one row, whole
    assert rows[1] == LONG and len(rows) == 2  # three certs take two rows; the long one is not cut or wrapped


def test_certs_that_cannot_pair_stay_one_per_row(content):
    pdf = make(content, [LONG, SHORT, LONG.replace("Umbrella", "Hooli")])
    assert lines_of(pdf, "CERTIFICATIONS")[:3] == [LONG, SHORT, LONG.replace("Umbrella", "Hooli")]


def test_text_layer_reads_each_cert_whole_and_in_order(content):
    raw = " ".join(raw_text(make(content, [SHORT, OTHER, LONG])).split())
    assert f"{SHORT} {OTHER} {LONG}" in raw


def test_blog_titles_pair_under_a_lead_line(content):
    pdf = make(content, ["Initech Certified Analyst (ICA)"], TITLES)
    rows = lines_of(pdf, "OPEN SOURCE")
    assert rows[0].endswith("4 posts):") and "“" not in rows[0]
    assert re.split(r"\s{3,}", rows[1]) == TITLES[:2]
    assert re.split(r"\s{3,}", rows[2]) == TITLES[2:]
    raw = " ".join(raw_text(pdf).split())
    assert " ".join(TITLES) in raw  # every title whole, in order (the semicolons between them are not printed)


def test_long_titles_that_would_add_rows_stay_run_on_under_the_lead(content):
    pdf = make(content, [SHORT], LONG_TITLES)
    text = " ".join(page_text(pdf, 1).split())
    assert "; ".join(LONG_TITLES) in text
    rows = lines_of(pdf, "OPEN SOURCE")
    assert rows[0].endswith("4 posts):")
