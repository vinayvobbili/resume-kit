"""Career breaks: showing time away from work on a resume, plainly and honestly.

A break is a dated entry of its own in profile.yaml's `career_breaks`, beside the jobs, never dressed up as one:

    career_breaks:
    - id: family_break
      dates: Mar 2022 – Present
      reason: Full-time caregiver for a family member   # optional, in your own words
      activities:                                       # optional: only what you really did
        aws_course: Completed an online course in cloud architecture (AWS)

It prints in Professional Experience, where its dates put it among the jobs, as "Career Break | <reason>" with its
dates, and its activities as bullets. It has no title or employer of its own: a break is not a job, and resume-kit
writes nothing into it that you didn't (no reason, no activity, no skill). A version shows every break by default;
`drop:` with a break's id leaves it off, and with an activity's id leaves that line off.

`resume gaps` finds the gaps between your jobs (six months or more, by default) that no break covers yet, and prints
a block for each with its dates filled in and the rest left for you to write or delete.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from .content import ContentError

TITLE = "Career Break"
KEYS = {"id", "dates", "reason", "activities"}
MONTHS = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
_MONTH_YEAR = re.compile(r"(?P<mon>[A-Za-z]{3,9})\.?\s+(?P<year>\d{4})|(?P<num>\d{1,2})/(?P<year2>\d{4})|"
                         r"(?P<year3>\d{4})")
_NOW = re.compile(r"present|now|current|today", re.IGNORECASE)


@dataclass(frozen=True)
class Span:
    start: tuple[int, int]  # (year, month)
    end: tuple[int, int]    # (year, month); today's month for "Present"
    ongoing: bool = False


def _month(text: str, end: bool) -> tuple[int, int] | None:
    m = _MONTH_YEAR.search(text)
    if not m:
        return None
    if m["mon"]:
        mon = MONTHS.get(m["mon"][:3].lower())
        return (int(m["year"]), mon) if mon else None
    if m["num"]:
        return int(m["year2"]), int(m["num"])
    return int(m["year3"]), 12 if end else 1  # a year alone: all of it


def span(dates: str, today: date | None = None) -> Span | None:
    """The months a role's or a break's dates cover: "Mar 2021 – Present", "Jun 2017 - Feb 2021", "2017 – 2019",
    "03/2019 to 11/2020". None when they can't be read."""
    parts = re.split(r"\s*(?:–|—|-|\bto\b)\s*", dates.strip(), maxsplit=1)
    start = _month(parts[0], end=False)
    if not start:
        return None
    if len(parts) < 2 or not parts[1].strip():
        return Span(start, start)
    if _NOW.search(parts[1]):
        t = today or date.today()
        return Span(start, (t.year, t.month), ongoing=True)
    end = _month(parts[1], end=True)
    return Span(start, end) if end else None


def months_between(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Whole months from the month after `a` to the month before `b`: 0 when b follows a straight on."""
    return (b[0] - a[0]) * 12 + (b[1] - a[1]) - 1


def breaks(profile: dict) -> list[dict]:
    """profile.yaml's career_breaks, checked: each has an id and dates that can be read, and nothing a job has (no
    title, no employer): resume-kit never presents a break as work."""
    out = []
    for n, b in enumerate(profile.get("career_breaks") or [], 1):
        if not isinstance(b, dict) or not b.get("id"):
            raise ContentError(f"career_breaks entry {n} needs an id")
        if extra := set(b) - KEYS:
            raise ContentError(f"career break {b['id']!r}: {sorted(extra)} not allowed; a break has dates, and "
                               f"optionally a reason and activities, never a title or employer (it isn't a job)")
        if not b.get("dates") or not span(str(b["dates"])):
            raise ContentError(f"career break {b['id']!r} needs dates like 'Mar 2022 – Present' or 'Jun 2019 – "
                               f"Jan 2021', got {b.get('dates')!r}")
        activities = b.get("activities") or {}
        if not isinstance(activities, dict):
            raise ContentError(f"career break {b['id']!r}: activities are id: text, like the bullets of a role")
        out.append({"id": str(b["id"]), "dates": str(b["dates"]).strip(), "reason": str(b.get("reason") or "").strip(),
                    "activities": {str(k): str(v).strip() for k, v in activities.items()}})
    return out


def as_role(b: dict, drop: set[str]) -> dict:
    """A break as the resume prints it: a role-shaped entry with the fixed title, the reason where an employer goes
    (or nothing), its dates and the activities not dropped."""
    return {"title": TITLE, "org": b["reason"], "dates": b["dates"], "break": True,
            "bullets": [t for i, t in b["activities"].items() if i not in drop]}


def place(roles: list[dict], extra: list[dict], today: date | None = None) -> list[dict]:
    """Jobs (newest first, as the profile lists them) with each break put where its dates fall: before the first job
    that ended by the time the break began. A break whose dates can't be placed goes first."""
    out = list(roles)
    for b in sorted(extra, key=lambda b: span(b["dates"], today).start):
        s = span(b["dates"], today)
        at = next((i for i, r in enumerate(out)
                   if not r.get("break") and (rs := span(r.get("dates") or "", today)) and rs.end <= s.start), len(out))
        out.insert(at, b)
    return out


@dataclass(frozen=True)
class Gap:
    after: str   # the job before the gap ("Security Analyst, Contoso Bank"), or "" for one at the start
    before: str  # the job after it, or "" for time since the last job
    start: tuple[int, int]
    end: tuple[int, int]
    months: int
    ongoing: bool = False

    def dates(self) -> str:
        start = _name(self.start)
        return f"{start} – Present" if self.ongoing else f"{start} – {_name(self.end)}"


def _name(ym: tuple[int, int]) -> str:
    return f"{list(MONTHS)[ym[1] - 1].title()} {ym[0]}"


def _next_month(ym: tuple[int, int], step: int = 1) -> tuple[int, int]:
    n = ym[0] * 12 + ym[1] - 1 + step
    return n // 12, n % 12 + 1


def find(profile: dict, least: int = 6, today: date | None = None) -> list[Gap]:
    """The gaps of `least` months or more between the jobs, and since the last one, that no career break covers.
    Roles whose dates can't be read are skipped."""
    t = today or date.today()
    now = (t.year, t.month)
    jobs = sorted(((s, f"{r['title']}, {r['org']}") for r in profile.get("roles") or []
                   if (s := span(str(r.get("dates") or ""), t))), key=lambda x: x[0].start)
    covered = [s for b in breaks(profile) if (s := span(b["dates"], t))]
    gaps = []
    for (a, name_a), (b, name_b) in pairwise(jobs):
        if (n := months_between(a.end, b.start)) >= least:
            gaps.append(Gap(name_a, name_b, _next_month(a.end), _next_month(b.start, -1), n))
    if jobs and not any(s.ongoing for s, _ in jobs):
        last = max(jobs, key=lambda x: x[0].end)
        if (n := months_between(last[0].end, now) + 1) >= least:
            gaps.append(Gap(last[1], "", _next_month(last[0].end), now, n, ongoing=True))
    return [g for g in gaps if not any(c.start <= g.start and (c.ongoing or c.end >= g.end) for c in covered)]


def block(gaps: list[Gap]) -> str:
    """profile.yaml text for these gaps: each break's id and dates, and the reason and activities left blank for the
    person (resume-kit never guesses them)."""
    lines = ["career_breaks:"]
    for n, g in enumerate(gaps, 1):
        lines += [f"- id: career_break_{n}" if len(gaps) > 1 else "- id: career_break",
                  f"  dates: {g.dates()}",
                  "  reason: ''          # optional, your own words (caregiving, health, study, relocation...)",
                  "  activities: {}      # optional: only what you really did, as id: text"]
    return "\n".join(lines) + "\n"
