import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from resume_kit import score
from resume_kit.build import BuildResult
from resume_kit.content import ContentError

CANNED = {
    "resume": "resume.pdf",
    "flags": [],
    "matches": [{
        "job_id": "acme-detection-engineer",
        "job": {"title": "Staff Detection Engineer", "requirements": []},
        "gaps": ["Production Kubernetes security experience", "Hands-on AWS security experience"],
        "candidate_id": "resume", "source_file": "resume.pdf", "score": 71.4,
        "must_haves_met": 3, "must_haves_total": 5, "summary": "Strong detection engineering.",
        "flags": [],
        "requirements": [
            {"requirement_id": "python", "verdict": "met", "evidence": ["Python"], "reasoning": "",
             "kind": "must_have", "evidence_verified": True},
            {"requirement_id": "kubernetes", "verdict": "not_met", "evidence": [], "reasoning": "",
             "kind": "must_have", "evidence_verified": True},
        ],
    }],
    "errors": {},
}


@pytest.fixture
def fake_shortlist(tmp_path, monkeypatch):
    """A stand-in `shortlist` that records its argv and prints canned JSON."""
    argv_file = tmp_path / "argv.json"
    exe = tmp_path / "shortlist"
    exe.write_text(f"#!{sys.executable}\nimport json, sys\n"
                   f"json.dump(sys.argv[1:], open({str(argv_file)!r}, 'w'))\n"
                   f"print({json.dumps(json.dumps(CANNED))})\n")
    exe.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(exe))
    monkeypatch.setattr(score, "CACHE", tmp_path / "cache")
    pdf = tmp_path / "resume.pdf"

    def fake_build(version, out_dir, content=None, copy=True):
        return BuildResult(version, pdf.with_suffix(".docx"), pdf, 1, 1, "")

    monkeypatch.setattr(score, "build", fake_build)
    return argv_file


def test_the_paid_claude_backend_is_never_in_a_chain(fake_shortlist, tmp_path):
    assert "claude" not in score.BACKENDS
    assert not any(e.startswith("claude") for e in score.DEFAULT_CHAIN)
    assert not any(e.startswith("claude") for e in score.configured_chain(tmp_path))
    for asked in ("claude", "claude:claude-sonnet-5-5", "claude,claude:model-a"):
        with pytest.raises(score.ScoreError, match="never used"):
            score.score("acme", backend=asked)
    assert not fake_shortlist.exists()  # shortlist was never even started


def test_claude_in_a_shared_backend_list_is_skipped_with_a_notice(fake_shortlist):
    data = score.score("acme", backend="claude,agy,local")  # the same list $RESUME_KIT_BACKEND holds
    assert data["backend"] == "agy" and data["skipped_backends"] == ["claude"]
    assert fake_shortlist.exists() and "claude" not in json.loads(fake_shortlist.read_text())
    assert "⚠️  skipped claude: the paid claude backend is never used for scoring" in score.to_text(data)
    # The JSON an MCP caller gets says why too, not only the text notice (a bare `claude` fell to local unexplained)
    assert "until YYYY-MM-DD" in data["skipped_why"]["claude"]


def test_a_claude_run_gets_the_api_key_from_the_keychain_item_jobwatch_names(tmp_path, monkeypatch):
    (tmp_path / "jobwatch.yaml").write_text("scoring:\n  keychain: acme-key\n")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(score.sys, "platform", "darwin")
    asked = []

    def fake_run(cmd, **kw):
        asked.append(cmd)
        return score.subprocess.CompletedProcess(cmd, 0, "sk-made-up\n", "")

    monkeypatch.setattr(score.subprocess, "run", fake_run)
    assert score._claude_env(tmp_path)["ANTHROPIC_API_KEY"] == "sk-made-up"
    assert asked[0][:4] == ["security", "find-generic-password", "-s", "acme-key"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "set")
    assert score._claude_env(tmp_path) is None  # one already set is left alone


def test_context_facts_reach_shortlist(fake_shortlist, tmp_path, monkeypatch):
    facts = tmp_path / "about.txt"
    facts.write_text("Based in the United States (Boulder, CO; the state of Colorado)\n")
    monkeypatch.chdir(tmp_path)
    score.score("acme", backend="local", context="about.txt")  # relative: shortlist runs from the cache dir
    argv = json.loads(fake_shortlist.read_text())
    assert argv[argv.index("--context") + 1] == str(facts.resolve())
    score.score("acme", backend="local")
    assert "--context" not in json.loads(fake_shortlist.read_text())
    with pytest.raises(ContentError, match="context file not found"):
        score.score("acme", backend="local", context=tmp_path / "gone.txt")


UNTIL = "claude:claude-sonnet-5-5 until 2026-12-20"


@pytest.fixture
def on(monkeypatch):
    """Sets the New York day the credit window is judged on."""
    def set_day(text):
        monkeypatch.setattr(score, "today_eastern", lambda now=None: date.fromisoformat(text))
    return set_day


@pytest.mark.parametrize("now, open_", [
    ("2026-12-19T23:59:00-05:00", True),    # the day before
    ("2026-12-20T00:00:00-05:00", False),   # the day itself
    ("2026-12-21T09:00:00-05:00", False),   # after
    ("2026-12-20T04:59:00+00:00", True),    # still the 19th in New York
    ("2026-12-20T05:00:00+00:00", False),
])
def test_a_credit_entry_is_open_before_its_day_and_closed_on_and_after_it(now, open_):
    assert score.credit_open(UNTIL, datetime.fromisoformat(now)) is open_


@pytest.mark.parametrize("entry", ["claude:claude-sonnet-5-5", "claude until 2026-12-20", "agy until 2026-12-20",
                                   "claude:claude-sonnet-5-5 until 2026-13-40", "claude:claude-sonnet-5-5 until soon"])
def test_only_a_claude_entry_with_a_model_and_a_real_date_can_be_open(entry):
    assert not score.credit_open(entry, datetime.fromisoformat("2026-11-19T12:00:00-05:00"))


def test_a_dated_claude_entry_before_its_day_is_used_first_and_asked_for_as_plain_claude(fake_shortlist, on):
    on("2026-11-19")
    data = score.score("acme", backend=f"agy,{UNTIL},local")
    argv = json.loads(fake_shortlist.read_text())
    assert argv[-4:] == ["--backend", "claude", "--model", "claude-sonnet-5-5"]
    assert data["backend"] == "claude:claude-sonnet-5-5" and data["skipped_backends"] == []


def test_a_claude_only_list_works_with_the_date_and_errors_without_it(fake_shortlist, on):
    on("2026-11-19")
    assert score.score("acme", backend=UNTIL)["backend"] == "claude:claude-sonnet-5-5"
    fake_shortlist.unlink()
    with pytest.raises(score.ScoreError, match="never used"):
        score.score("acme", backend="claude:claude-sonnet-5-5")
    assert not fake_shortlist.exists()


def test_a_dated_claude_entry_on_or_after_its_day_is_skipped_with_a_notice_and_alone_it_errors(fake_shortlist, on):
    on("2026-12-20")
    data = score.score("acme", backend=f"{UNTIL},agy,local")
    assert data["backend"] == "agy" and data["skipped_backends"] == [UNTIL]
    assert "claude" not in json.loads(fake_shortlist.read_text())
    assert f"⚠️  skipped {UNTIL}: its credit window ended" in score.to_text(data)
    with pytest.raises(score.ScoreError, match="never used"):
        score.score("acme", backend=UNTIL)


@pytest.mark.parametrize("entry", ["claude:claude-sonnet-5-5 monthly 11",
                                   "claude:claude-sonnet-5-5 monthly 11 until 2027-03-01"])
def test_a_monthly_credit_is_left_to_jobwatch_and_the_skip_says_so(fake_shortlist, on, entry):
    on("2026-11-19")  # nothing here counts spend, so a monthly credit is never spent, with or without a last day
    data = score.score("acme", backend=f"{entry},agy,local")
    assert data["backend"] == "agy" and "claude" not in json.loads(fake_shortlist.read_text())
    assert "spent only through jobwatch" in data["skipped_why"][entry]


MONTHLY = "claude:claude-sonnet-5-5 monthly 11"
PLANNED = "claude:claude-sonnet-5-5 until 2099-01-11"


@pytest.fixture
def fake_jobwatch(content, tmp_path, monkeypatch):
    """A content folder whose jobwatch.yaml has a monthly credit, and a stand-in `jobwatch` that answers
    `resume-credit` with what answer() set and logs each call (argv, stdin)."""
    (content / "jobwatch.yaml").write_text(
        f"scoring:\n  backend: agy\n  model: model-a\n  fallback:\n  - {MONTHLY}\n  - local\n")
    log, said = tmp_path / "jobwatch.log", tmp_path / "plan.json"
    exe = tmp_path / "jobwatch"
    exe.write_text(f"#!{sys.executable}\nimport json, sys\n"
                   f"sent = sys.stdin.read() if 'spend' in sys.argv else ''\n"
                   f"open({str(log)!r}, 'a').write(json.dumps([sys.argv[1:], sent]) + '\\n')\n"
                   f"print('{{\"spent\": \"$0.12 of the Claude credit\"}}' if 'spend' in sys.argv "
                   f"else open({str(said)!r}).read())\n")
    exe.chmod(0o755)
    monkeypatch.setenv(score.JOBWATCH_ENV, str(exe))
    monkeypatch.delenv(score.COUNTED_ENV, raising=False)

    class Fake:
        path = exe

        def answer(self, backend, credit="", why=""):
            passed = [{"scorer": "claude:claude-sonnet-5-5", "why": why}] if why else []
            said.write_text(json.dumps({"backend": backend, "credit": credit, "passed": passed}))

        def calls(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return Fake()


def test_a_monthly_credit_scores_through_jobwatch_and_its_spend_is_reported(fake_shortlist, fake_jobwatch, content):
    fake_jobwatch.answer(f"{PLANNED},agy:model-a,local", credit=MONTHLY)
    data = score.score("acme")
    assert data["backend"] == "claude:claude-sonnet-5-5" and data["credit_spend"] == "$0.12 of the Claude credit"
    (plan, _), (spend, sent) = fake_jobwatch.calls()
    assert plan == ["-c", str(content.resolve() / "jobwatch.yaml"), "resume-credit", "plan",
                    "--backend", f"agy:model-a,{MONTHLY},local"]
    assert spend[-3:] == ["spend", "--entry", MONTHLY]
    assert json.loads(sent)["backend"] == "claude:claude-sonnet-5-5"
    assert "$0.12 of the Claude credit" in score.to_text(data)


def test_claude_left_out_by_jobwatch_falls_through_with_its_reason_and_is_asked_again(fake_shortlist, fake_jobwatch):
    fake_jobwatch.answer("agy,local", why="credit daily cap $5.00 reached")
    data = score.score("acme", backend=f"{UNTIL},agy,local")  # even a dated entry is spent only as jobwatch says
    assert data["backend"] == "agy" and "claude" not in json.loads(fake_shortlist.read_text())
    assert "skipped claude:claude-sonnet-5-5: credit daily cap $5.00 reached" in score.to_text(data)
    fake_jobwatch.answer(f"{PLANNED},agy,local", credit=MONTHLY)
    assert score.score("acme", backend="claude,agy,local")["backend"] == "claude:claude-sonnet-5-5"
    fake_jobwatch.answer("", why="credit monthly cap $90.00 reached")
    with pytest.raises(score.ScoreError, match=r"no scorer to try\..*monthly cap"):
        score.score("acme", backend="claude")


def test_claude_is_never_spent_when_jobwatch_cannot_be_asked(fake_shortlist, fake_jobwatch):
    fake_jobwatch.path.write_text(f"#!{sys.executable}\nimport sys\n"
                                  "sys.exit(\"jobwatch: error: invalid choice: 'resume-credit'\")\n")
    data = score.score("acme", backend=f"{UNTIL},agy,local")
    assert data["backend"] == "agy" and "claude" not in json.loads(fake_shortlist.read_text())
    assert "too old" in data["skipped_why"][UNTIL]


def test_a_run_jobwatch_already_counts_is_not_asked_about_again(fake_shortlist, fake_jobwatch, monkeypatch):
    monkeypatch.setenv(score.COUNTED_ENV, "1")
    data = score.score("acme", backend=f"{PLANNED},local")
    assert data["backend"] == "claude:claude-sonnet-5-5" and "credit_spend" not in data
    assert fake_jobwatch.calls() == []


def test_a_claude_run_with_only_errors_falls_through_and_is_still_counted(fake_shortlist, fake_jobwatch, tmp_path,
                                                                          monkeypatch):
    broke = {**CANNED, "matches": [], "errors": {"job": "BackendError: credit balance is too low"},
             "usage": {"input_tokens": 10}}
    exe = tmp_path / "broke"  # exit 0 either way, as shortlist does when each posting fails
    exe.write_text(f"#!{sys.executable}\nimport sys\n"
                   f"print({json.dumps(json.dumps(broke))} if 'claude' in sys.argv else {json.dumps(json.dumps(CANNED))})\n")
    exe.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(exe))
    fake_jobwatch.answer(f"{PLANNED},local", credit=MONTHLY)
    data = score.score("acme")
    assert data["backend"] == "local" and "credit balance is too low" in data["failed_backends"]["claude:claude-sonnet-5-5"]
    assert data["also_spent"] == [{"backend": "claude:claude-sonnet-5-5", "usage": {"input_tokens": 10}}]
    assert [argv[3] for argv, _ in fake_jobwatch.calls()] == ["plan", "spend"]


@pytest.mark.skipif(not os.environ.get("RESUME_KIT_TEST_JOBWATCH"),
                    reason="set RESUME_KIT_TEST_JOBWATCH to a jobwatch executable to check the two against each other")
def test_the_real_jobwatch_counts_a_score_and_holds_its_cap(content, fake_shortlist, tmp_path, monkeypatch):
    """The contract with `jobwatch resume-credit`, on a made-up watchlist and its own state file; shortlist is fake."""
    (content / "jobwatch.yaml").write_text(
        f"companies:\n  - greenhouse:acme\nstate: {tmp_path / 'state.db'}\ncache: {tmp_path / 'jw-cache'}\n"
        f"scoring:\n  backend: agy\n  fallback: [\"{MONTHLY}\", local]\n  credit: {{daily_usd: 5, monthly_usd: 40}}\n")
    used = {**CANNED, "usage": {"input_tokens": 25_000_000}}  # more than the month's cap
    exe = tmp_path / "spender"
    exe.write_text(f"#!{sys.executable}\nprint({json.dumps(json.dumps(used))})\n")
    exe.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(exe))
    monkeypatch.setenv(score.JOBWATCH_ENV, os.environ["RESUME_KIT_TEST_JOBWATCH"])
    monkeypatch.delenv("JOBWATCH_CONFIG", raising=False)
    monkeypatch.delenv(score.COUNTED_ENV, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")  # so no keychain is read
    first = score.score("acme", backend="claude,agy,local")
    assert first["backend"] == "claude:claude-sonnet-5-5" and first["credit_spend"] == "$50.00 of the Claude credit"
    then = score.score("acme", backend="claude,agy,local")
    assert then["backend"] == "agy" and "monthly cap $40.00 reached" in then["skipped_why"]["claude:claude-sonnet-5-5"]


def test_the_chain_from_jobwatch_yaml_can_carry_a_dated_claude_entry(tmp_path, fake_shortlist, on):
    on("2026-11-19")
    (tmp_path / "jobwatch.yaml").write_text(
        f"scoring:\n  backend: agy\n  model: model-a\n  fallback:\n  - {UNTIL}\n  - local\n")
    assert score.configured_chain(tmp_path) == ["agy:model-a", UNTIL, "local"]


def test_the_chain_comes_from_the_content_dirs_jobwatch_yaml(tmp_path):
    (tmp_path / "jobwatch.yaml").write_text(
        "scoring:\n  backend: agy\n  model: model-a\n  fallback:\n  - agy:model-b\n  - local\n")
    assert score.configured_chain(tmp_path) == ["agy:model-a", "agy:model-b", "local"]
    (tmp_path / "jobwatch.yaml").write_text("boards: []\n")
    assert score.configured_chain(tmp_path) == list(score.DEFAULT_CHAIN)


def test_scores_against_the_versions_own_posting(fake_shortlist, example_content):
    data = score.score("acme")
    argv = json.loads(fake_shortlist.read_text())
    assert argv[0] == "jobs"
    assert argv[2] == str(example_content / "postings" / "acme-detection-engineer.md")
    assert argv[-6:] == ["--format", "json", "--backend", "agy", "--model", "claude-sonnet-5-5-high"]
    assert data["matches"][0]["score"] == 71.4


def test_the_json_says_which_version_which_posting_and_when(fake_shortlist, example_content):
    data = score.score("acme")
    assert data["version"] == "acme"
    assert data["postings"] == [str(example_content / "postings" / "acme-detection-engineer.md")]
    assert data["backend"] == "agy:claude-sonnet-5-5-high"  # the scorer that answered, with its model
    assert datetime.fromisoformat(data["scored_at"]).tzinfo is not None  # local time with its offset
    assert 0 <= (datetime.now().astimezone() - datetime.fromisoformat(data["scored_at"])).total_seconds() < 60


def test_an_agy_model_out_of_quota_falls_to_the_next_model_then_local(fake_shortlist, monkeypatch, tmp_path):
    quota = tmp_path / "quota"  # exit 3 / RESOURCE_EXHAUSTED for every model but the second one and local
    quota.write_text(f"#!{sys.executable}\nimport sys\na = sys.argv\nm = a[a.index('--model') + 1] if '--model' in a else ''\n"
                     f"if a[a.index('--backend') + 1] == 'agy' and m != 'model-b':\n"
                     f"    sys.stderr.write('RESOURCE_EXHAUSTED: ' + m); sys.exit(3)\n"
                     f"print({json.dumps(json.dumps(CANNED))})\n")
    quota.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(quota))
    data = score.score("acme", backend="agy:model-a,agy:model-b,local")
    assert data["backend"] == "agy:model-b" and list(data["failed_backends"]) == ["agy:model-a"]
    assert "RESOURCE_EXHAUSTED: model-a" in data["failed_backends"]["agy:model-a"]
    data = score.score("acme", backend="agy:model-a,agy:model-c,local")
    assert data["backend"] == "local" and list(data["failed_backends"]) == ["agy:model-a", "agy:model-c"]


def test_gaps_matching_a_guardrail_are_labeled_real(fake_shortlist):
    data = score.score("acme")
    notes = data["matches"][0]["gap_notes"]
    assert notes["Production Kubernetes security experience"][0].startswith("kubernetes:")
    assert notes["Hands-on AWS security experience"] == []
    text = score.to_text(data)
    assert "71/100, must-haves 3/5" in text
    assert "real gap, don't add it" in text
    assert "❌ kubernetes (must-have)" in text


def test_explicit_postings_override(fake_shortlist, tmp_path, monkeypatch):
    posting = tmp_path / "other.md"
    posting.write_text("# Other job")
    score.score("base", [posting], backend="local")
    argv = json.loads(fake_shortlist.read_text())
    assert argv[2] == str(posting) and argv[-1] == "local"


def test_version_without_posting_needs_one(fake_shortlist):
    with pytest.raises(ContentError, match="no posting"):
        score.score("base")


def test_missing_posting_file(fake_shortlist):
    with pytest.raises(ContentError, match="posting not found"):
        score.score("base", [Path("/nonexistent/job.md")])


def test_a_failing_backend_falls_back_to_the_next(fake_shortlist, monkeypatch, tmp_path):
    picky = tmp_path / "picky"  # only the local backend answers, the way agy out of quota would fail
    picky.write_text(f"#!{sys.executable}\nimport sys\nif sys.argv[-1] != 'local':\n"
                     f"    sys.stderr.write(sys.argv[-1] + ' is out of quota'); sys.exit(1)\n"
                     f"print({json.dumps(json.dumps(CANNED))})\n")
    picky.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(picky))
    data = score.score("acme", backend="agy,local")
    assert data["backend"] == "local" and list(data["failed_backends"]) == ["agy"]
    text = score.to_text(data)
    assert "with local" in text and "⚠️  agy failed, so it fell back: shortlist failed (1): agy is out of quota" in text
    with pytest.raises(score.ScoreError, match=r"agy: shortlist failed \(1\):\nagy is out of quota"):
        score.score("acme", backend="agy")
    with pytest.raises(score.ScoreError, match="backend must be one of"):
        score.score("acme", backend="agy,gpt")


def test_a_failure_said_on_stdout_is_shown(fake_shortlist, monkeypatch, tmp_path):
    # shortlist --format json can report its error on stdout with an empty stderr: the reason must still show
    quiet = tmp_path / "quiet"
    quiet.write_text(f"#!{sys.executable}\nimport sys\nif sys.argv[-1] == 'local':\n    sys.exit(1)\n"
                     "print('{\"error\": \"quota is used up\"}'); sys.exit(1)\n")
    quiet.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(quiet))
    with pytest.raises(score.ScoreError, match=r"(?s)agy: shortlist failed \(1\):\n.*quota is used up.*"
                                               r"local: shortlist failed \(1\):\n\(it said nothing\)"):
        score.score("acme", backend="agy,local")


def test_shortlist_failure_is_reported(fake_shortlist, monkeypatch, tmp_path):
    bad = tmp_path / "bad"
    bad.write_text(f"#!{sys.executable}\nimport sys\nsys.stderr.write('Error: model not found')\nsys.exit(1)\n")
    bad.chmod(0o755)
    monkeypatch.setenv("RESUME_KIT_SHORTLIST", str(bad))
    with pytest.raises(score.ScoreError, match="model not found"):
        score.score("acme")


def test_shortlist_not_installed(monkeypatch):
    monkeypatch.delenv("RESUME_KIT_SHORTLIST", raising=False)
    monkeypatch.setattr(score.shutil, "which", lambda _: None)
    with pytest.raises(score.ScoreError, match=r"pip install 'shortlist-ai\[local\]'"):
        score.find_shortlist()


def test_relative_content_dir_gives_absolute_posting(fake_shortlist, monkeypatch, example_content):
    monkeypatch.chdir(example_content.parent.parent)
    monkeypatch.setenv("RESUME_KIT_CONTENT", "examples/content")
    score.score("acme")
    posting = Path(json.loads(fake_shortlist.read_text())[2])
    assert posting.is_absolute() and posting.exists()


def test_unverified_evidence_lists_every_quote():
    match = {**CANNED["matches"][0], "gap_notes": {}, "gaps": [], "requirements": [
        {"requirement_id": "llm", "verdict": "partial", "evidence": ["LLM agents", "invented quote"],
         "reasoning": "", "kind": "must_have", "evidence_verified": False}]}
    text = score.to_text({"pdf": "r.pdf", "pages": 2, "flags": [], "matches": [match]})
    assert "🟡 llm (must-have) ⚠️ a quote was not found in the resume" in text
    assert "“LLM agents”" in text and "“invented quote”" in text


def test_brief_keeps_only_what_is_left_to_fix():
    match = {**CANNED["matches"][0], "gap_notes": {}, "gaps": ["kubernetes"], "requirements": [
        {"requirement_id": "llm", "verdict": "met", "evidence": ["LLM agents"],
         "reasoning": "", "kind": "must_have", "evidence_verified": True},
        {"requirement_id": "kubernetes", "verdict": "partial", "evidence": ["Docker"],
         "reasoning": "", "kind": "must_have", "evidence_verified": True}]}
    data = {"pdf": "r.pdf", "pages": 2, "flags": [], "matches": [match]}
    text = score.to_text(data, brief=True)
    assert "/100" in text and "    - kubernetes" in text
    assert "🟡 kubernetes (must-have) “Docker”" in text
    assert "llm" not in text and "Requirements not fully met:" in text
    assert "✅ llm" in score.to_text(data)


def test_names_the_failing_quote_when_shortlist_reports_it():
    match = {**CANNED["matches"][0], "gap_notes": {}, "gaps": [], "requirements": [
        {"requirement_id": "llm", "verdict": "partial", "evidence": ["LLM agents", "invented quote"],
         "reasoning": "", "kind": "must_have", "evidence_verified": False, "unverified_quotes": ["invented quote"]}]}
    text = score.to_text({"pdf": "r.pdf", "pages": 2, "flags": [], "matches": [match]})
    assert "“invented quote”  ← not found" in text
    assert "“LLM agents”\n" in text
