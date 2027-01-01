import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timezone

from src.files import write_atomic

SECTION_ORDER = [
    "policy",
    "publications",
    "threats",
    "ai",
    "legislative",
    "conferences",
]

SECTION_TITLES = {
    "policy": "Policy & Compliance Updates",
    "publications": "Publications & Standards",
    "threats": "Threats & Incidents",
    "ai": "AI & Agentic Developments",
    "legislative": "Legislative Highlights",
    "conferences": "Upcoming Conferences",
}

MAX_ITEMS_PER_SECTION = 20

SOURCE_NAMES = {
    "cisa_alerts": "Cybersecurity and Infrastructure Security Agency (CISA) alerts",
    "cisa_kev": "Cybersecurity and Infrastructure Security Agency (CISA) Known Exploited Vulnerabilities catalog",
    "congress_gov": "Congress.gov",
    "cyberscoop": "CyberScoop",
    "dark_reading": "Dark Reading",
    "deepmind_blog": "Google DeepMind blog",
    "executive_orders": "White House presidential actions",
    "federal_register": "Federal Register",
    "fedramp_changelog": "FedRAMP Changelog",
    "fedramp_notices": "FedRAMP Notices",
    "google_ai_blog": "Google AI blog",
    "krebs_on_security": "Krebs on Security",
    "mit_tech_review_ai": "MIT Technology Review",
    "nextgov": "Nextgov/FCW",
    "nist_csrc": "National Institute of Standards and Technology (NIST) Cybersecurity Insights",
    "openai_blog": "OpenAI",
}


def _day(value: str) -> str:
    day = date.fromisoformat(value[:10])
    return f"{day:%B} {day.day}"


def _joined(names: list) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def coverage_note(health: dict) -> str:
    """The issue's "Source coverage" text from its _health.json, or "" when nothing fell short.

    WHY: the note was typed by hand, so rebuilding a draft dropped it and nothing said so
    (ticket 204). Reasons stay plain; the raw problem texts stay in _health.json.
    """
    missing, short, cut, sentences = [], [], [], []
    for source in health.get("sources", []):
        name = SOURCE_NAMES.get(source["source"], source["source"].replace("_", " "))
        status, gaps = source.get("status"), source.get("gaps") or []
        for gap in gaps:
            sentences.append(f"The feed for {name} may have dropped entries from around {_day(gap['after'])} "
                             f"to {_day(gap['before'])} before they could be collected.")
        if status in ("error", "unavailable"):
            missing.append(name)
        elif status == "partial":
            if source.get("window_start_reached") is False:
                short.append(name)
            if source.get("problems") or source.get("page_cap_reached"):
                cut.append(name)
            elif not gaps and source.get("window_start_reached") is not False:
                cut.append(name)
    start = (health.get("content_window") or {}).get("start")
    if short:
        since = _day(start) if start else "the start of the month"
        sentences.append(f"These sources did not reach back to {since}: {_joined(short)}.")
    if cut:
        sentences.append(f"These sources gave an incomplete answer: {_joined(cut)}.")
    if missing:
        sentences.append(f"These sources could not be read: {_joined(missing)}.")
    return " ".join(sentences)


def _first_sentence(text: str) -> str:
    """Extract a sentence without splitting common dotted abbreviations."""
    protected = text
    replacements = {
        "U.S.": "U<dot>S<dot>",
        "U.K.": "U<dot>K<dot>",
        "e.g.": "e<dot>g<dot>",
        "i.e.": "i<dot>e<dot>",
        "H.R. ": "H<dot>R<dot> ",
    }
    for original, placeholder in replacements.items():
        protected = protected.replace(original, placeholder)
    protected = re.sub(r"\bS\. (?=\d)", "S<dot> ", protected)  # A Senate bill: S. 6088.
    first = protected.split(". ", 1)[0].replace("<dot>", ".")
    return first if first.endswith(".") else first + "."


def _fix_encoding(text: str) -> str:
    """Fix common UTF-8 mojibake artifacts (e.g., em-dash encoded as â€")."""
    replacements = {
        "\u00e2\u20ac\u201c": "\u2014",  # em-dash
        "\u00e2\u20ac\u201d": "\u2014",  # em-dash variant
        "\u00e2\u20ac\u2122": "\u2019",  # right single quote
        "\u00e2\u20ac\u0153": "\u201c",  # left double quote
        "\u00e2\u20ac\u009d": "\u201d",  # right double quote
        "\u00e2\u20ac\u00a6": "\u2026",  # ellipsis
        "\u00c2\u00a0": " ",             # non-breaking space
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2014": "-",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    return text


def assemble_draft(curated_items: list, month_label: str = None, health: dict = None) -> str:
    """Assemble curated items into a SPECTRA markdown draft."""
    if month_label is None:
        month_label = datetime.now(timezone.utc).strftime("%B %Y").upper()

    if not curated_items:
        raise ValueError("no curated items; an empty issue is not assembled")

    # WHY: an item under any other key used to vanish from the draft without a word.
    # The collector's own hints ("news", "publication") are easy to copy by mistake.
    unknown = [f"{item.get('title', '(untitled)')!r}: {item.get('section')!r}"
               for item in curated_items if item.get("section") not in SECTION_TITLES]
    if unknown:
        raise ValueError(
            f"curated items need one of these sections: {', '.join(SECTION_ORDER)}. "
            f"Unknown: {'; '.join(unknown)}")

    # Group by section
    sections = defaultdict(list)
    for item in curated_items:
        sections[item["section"]].append(item)

    lines = []

    # Title
    lines.append(f"# SPECTRA - {month_label}")
    lines.append("")
    lines.append("**Security Policy, Emerging Cyber Threats, Research & AI**")
    lines.append("")
    lines.append("A monthly digest of cybersecurity policy, standards, threats, and AI developments relevant to DoD and federal practitioners. Compiled from public government and industry sources.")
    lines.append("")
    lines.append("---")
    lines.append("")

    # Executive summary — top 5 items by relevance
    all_sorted = sorted(
        curated_items, key=lambda x: x.get("relevance", 0), reverse=True
    )
    lines.append("## Executive Summary")
    lines.append("")
    for item in all_sorted[:5]:
        first_sentence = _first_sentence(_fix_encoding(item["summary"]))
        title = _fix_encoding(item["title"])
        lines.append(f"- **{title}** - {first_sentence}")
    note = coverage_note(health) if health else ""
    if note:
        lines.append(f"- **Source coverage** - {note}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # Each section
    for section_key in SECTION_ORDER:
        items = sections.get(section_key, [])
        if not items:
            continue

        sorted_items = sorted(
            items, key=lambda x: x.get("relevance", 0), reverse=True
        )
        # Limit to top N items
        top_items = sorted_items[:MAX_ITEMS_PER_SECTION]

        lines.append(f"## {SECTION_TITLES[section_key]}")
        lines.append("")

        if len(sorted_items) > MAX_ITEMS_PER_SECTION:
            lines.append(f"*Showing top {MAX_ITEMS_PER_SECTION} of {len(sorted_items)} items by relevance.*")
            lines.append("")

        for item in top_items:
            title = _fix_encoding(item["title"])
            summary = _fix_encoding(item["summary"])
            url = item.get("url", "")
            source = item.get("source", "Unknown")
            lines.append(f"### {title}")
            lines.append(f"*Source: [{source}]({url})*")
            lines.append("")
            lines.append(summary)
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def main():
    curated_path, month_label, draft_path, health_path = sys.argv[1:5]
    with open(curated_path) as f:
        items = json.load(f)
    health = None
    if os.path.exists(health_path):
        with open(health_path) as f:
            health = json.load(f)
    else:
        print(f"WARNING no source health at {health_path}; write the source coverage note by hand", file=sys.stderr)
    write_atomic(draft_path, assemble_draft(items, month_label, health))
    print(f"  Draft written to {draft_path}")
    print(f"  {len(items)} items across sections")
    if health:
        print(f"  Source coverage note: {coverage_note(health) or 'none needed'}")


if __name__ == "__main__":
    main()
