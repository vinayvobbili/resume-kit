"""The open-source section of profile.yaml beyond its items: links, and a heading that only claims what is shown.

    open_source:
      heading: Open Source
      upstream:                       # optional: added to the heading only when one of these items is picked
        heading: " & Upstream Contributions"
        items: [initech_patch]
      links:                          # optional: words as printed in an item or the heading, and where they go
        "sigma-lint": https://example.com/sigma-lint

Links are kept apart from the text, so fact checks, scoring and plain-text output never see a URL. Only the
renderer (links.js) uses them.
"""
from __future__ import annotations


def _upstream(section: dict) -> tuple[str, list[str]]:
    block = section.get("upstream") or {}
    return str(block.get("heading", "")), list(block.get("items") or [])


def heading(section: dict, shown: list[str]) -> str:
    """The section's heading for a resume showing these ids."""
    suffix, items = _upstream(section)
    return section["heading"] + (suffix if set(items) & set(shown) else "")


def left_off(section: dict, shown: list[str]) -> str:
    """A note when the profile has upstream work and these ids show none of it, else ""."""
    suffix, items = _upstream(section)
    if not items or set(items) & set(shown):
        return ""
    drops = f"; the heading leaves out {suffix.strip(' &')!r}" if suffix else ""
    return (f"no upstream work shown ({', '.join(items)} left off{drops}). "
            "Add an id to the version's open_source to show it.")


def problems(section: dict) -> list[str]:
    """What is wrong with the section's links and upstream block."""
    out = [f"open_source.upstream names {i!r}, which is no open_source item"
           for i in _upstream(section)[1] if i not in section["items"]]
    links = section.get("links") or {}
    if not isinstance(links, dict):
        return [*out, "open_source.links must map printed words to a URL"]
    out += [f"open_source.links {words!r}: {url!r} is not an http(s) URL"
            for words, url in links.items() if not str(url).startswith(("https://", "http://"))]
    return out


def links(section: dict) -> dict[str, str]:
    return {str(k): str(v) for k, v in (section.get("links") or {}).items()}
