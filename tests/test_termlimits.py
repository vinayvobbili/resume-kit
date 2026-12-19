"""A keyword true only in a limited way is not added by itself: a skills line would print it without the limit. The
content is the bundled example and the postings are made up."""

import json

from resume_kit import autoterms, llm, score, termlimits, terms
from resume_kit.cli import main
from resume_kit.content import load_profile


def _posting(content, text):
    (content / "postings").mkdir(exist_ok=True)
    (content / "postings" / "acme.md").write_text(text)
    variant = content / "variants" / "acme.yaml"
    lines = [x for x in variant.read_text().splitlines() if not x.startswith("posting:")]
    variant.write_text("\n".join([*lines, "posting: postings/acme.md"]) + "\n")


def _set(content, term, **keys):
    """A person's edit of terms.yaml by hand."""
    path = content / "terms.yaml"
    path.write_text(path.read_text().replace(f"  {term}:\n", f"  {term}:\n" + "".join(
        f"    {k}: {json.dumps(v)}\n" for k, v in keys.items())))


def test_a_limited_term_stays_click_to_add_and_one_already_added_comes_off(content, capsys):
    terms.confirm("Haskell", said="used Haskell in production work")
    terms.confirm("Erlang", said="built a proof of concept in Erlang")
    _posting(content, "Haskell and Erlang")
    assert autoterms.add("acme") == ["Haskell"]
    assert autoterms.HELD["acme"] == {"Erlang": "proof of concept"}
    assert main(["add-term", "acme", "Haskell", "--limit", "coursework only"]) == 0  # the person's own add stays
    assert "limit: coursework only" in capsys.readouterr().out
    terms.drop("acme", "Haskell")
    assert autoterms.add("acme") == [] and set(autoterms.HELD["acme"]) == {"Haskell", "Erlang"}
    _set(content, "Haskell", auto=True)
    assert autoterms.add("acme") == ["Haskell"]
    del_limit = (content / "terms.yaml").read_text().replace("    limit: coursework only\n", "")
    (content / "terms.yaml").write_text(del_limit.replace("    auto: true\n", ""))
    assert autoterms.add("acme") == ["Haskell"]
    _set(content, "Haskell", limit="familiarity only")  # limited after it was added by itself
    assert autoterms.add("acme") == []


def test_the_patterns_read_limits_and_work_elsewhere_clears_them(content):
    profile = load_profile(content)
    project = next(iter(profile["open_source"]["items"]))
    role = profile["roles"][0]["bullets"]
    role["made_up"] = "Ran Erlang services for the billing team"
    said = {"said": "a side project I wrote in Erlang"}
    assert termlimits.by_pattern("Haskell", {"said": said["said"]}, profile) == "personal project"
    assert termlimits.by_pattern("Haskell", {"backed_by": [project]}, profile) == "personal project"
    assert termlimits.by_pattern("Haskell", {"backed_by": [project, "made_up"]}, profile) == ""
    assert termlimits.by_pattern("Erlang", said, profile) == ""
    assert termlimits.by_pattern("machine learning", {"said": "built machine learning models at work"}, profile) == ""


def test_the_model_is_given_the_words_and_judges_the_limit(content, monkeypatch, tmp_path):
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    seen = {}

    def complete(system, user, content_, **_kw):
        seen.update(json.loads(user.split("\n\n<posting>", 1)[0]))
        rows = [{"term": t, "asked": True, "limit": "personal project" if t == "Erlang" else ""}
                for t in seen["keywords"]]
        return json.dumps({"terms": rows}), "agy:test"
    monkeypatch.setattr(llm, "complete", complete)
    terms.confirm("Erlang", said="tinkered with it at home")
    terms.confirm("Haskell", said="a proof of concept that became our service")
    _posting(content, "Haskell and Erlang")
    assert autoterms.add("acme") == ["Haskell"]  # the model's reading wins over the pattern's
    assert seen["backing"]["Erlang"]["own_words"] == "tinkered with it at home" and seen["work_facts"]
    assert autoterms.HELD["acme"] == {"Erlang": "personal project"}
    assert terms.plan("acme", "Erlang")["limit"] == "personal project"
    assert "limit" not in terms.plan("acme", "Haskell")
