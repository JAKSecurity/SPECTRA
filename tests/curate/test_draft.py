import pytest

from src.curate.draft import _first_sentence, assemble_draft, coverage_note, MAX_ITEMS_PER_SECTION


class TestAssembleDraft:
    def test_produces_markdown_with_title(self, sample_curated_items):
        md = assemble_draft(sample_curated_items, month_label="APRIL 2026")
        assert "# SPECTRA" in md
        assert "APRIL 2026" in md
        assert "Security Policy, Emerging Cyber Threats, Research & AI" in md

    def test_includes_blurb(self, sample_curated_items):
        md = assemble_draft(sample_curated_items, month_label="APRIL 2026")
        assert "monthly digest" in md
        assert "DoD and federal practitioners" in md

    def test_normalizes_ai_style_punctuation(self):
        items = [{
            "id": "a",
            "title": "Agency’s \u201cnew\u201d rule",
            "url": "https://example.com",
            "source": "test",
            "section": "policy",
            "summary": "A first clause \u2014 and a second clause.",
            "relevance": 8,
        }]
        md = assemble_draft(items, month_label="APRIL 2026")
        assert "\u2014" not in md
        assert "\u2018" not in md and "\u2019" not in md
        assert "\u201c" not in md and "\u201d" not in md

    def test_includes_executive_summary(self, sample_curated_items):
        md = assemble_draft(sample_curated_items, month_label="APRIL 2026")
        assert "## Executive Summary" in md
        assert "CISA Releases Emergency Directive" in md

    def test_executive_summary_keeps_bill_numbers_whole(self):
        for first in ("The president signed H.R. 1520 on December 12.", "The House passed S. 6088 on December 21."):
            assert _first_sentence(first + " It takes effect at once.") == first

    def test_executive_summary_preserves_dotted_abbreviations(self):
        items = [{
            "id": "a",
            "title": "Power security",
            "url": "https://example.com",
            "source": "test",
            "section": "policy",
            "summary": "The U.S. bulk-power system changed. Agencies must review equipment.",
            "relevance": 10,
        }]
        md = assemble_draft(items, month_label="APRIL 2026")
        assert "The U.S. bulk-power system changed." in md

    def test_groups_items_by_section(self, sample_curated_items):
        md = assemble_draft(sample_curated_items, month_label="APRIL 2026")
        assert "## Policy & Compliance Updates" in md
        assert "## Publications & Standards" in md
        assert "## Threats & Incidents" in md

    def test_includes_full_source_url(self, sample_curated_items):
        md = assemble_draft(sample_curated_items, month_label="APRIL 2026")
        assert "[cisa_alerts](https://example.com/cisa-ed-2026-01)" in md
        assert "[nist_csrc](https://example.com/nist-sp-800-207a)" in md

    def test_skips_empty_sections(self):
        items = [
            {
                "id": "a",
                "title": "Only Policy Item",
                "url": "https://example.com",
                "source": "test",
                "section": "policy",
                "summary": "A policy update.",
                "relevance": 8,
            }
        ]
        md = assemble_draft(items, month_label="APRIL 2026")
        assert "## Policy & Compliance Updates" in md
        assert "## Threats & Incidents" not in md
        assert "## AI & Agentic Developments" not in md

    def test_sorts_items_by_relevance_within_section(self):
        items = [
            {
                "id": "low",
                "title": "Low Relevance",
                "url": "https://example.com/low",
                "source": "test",
                "section": "policy",
                "summary": "Low.",
                "relevance": 4,
            },
            {
                "id": "high",
                "title": "High Relevance",
                "url": "https://example.com/high",
                "source": "test",
                "section": "policy",
                "summary": "High.",
                "relevance": 9,
            },
        ]
        md = assemble_draft(items, month_label="APRIL 2026")
        high_pos = md.index("High Relevance")
        low_pos = md.index("Low Relevance")
        assert high_pos < low_pos

    def test_limits_items_per_section(self):
        items = [
            {
                "id": f"item_{i}",
                "title": f"Threat Item {i}",
                "url": f"https://example.com/{i}",
                "source": "test",
                "section": "threats",
                "summary": f"Summary {i}.",
                "relevance": 10 - (i % 5),
            }
            for i in range(30)
        ]
        md = assemble_draft(items, month_label="APRIL 2026")
        # Should only have MAX_ITEMS_PER_SECTION items rendered
        assert md.count("### Threat Item") == MAX_ITEMS_PER_SECTION
        assert f"Showing top {MAX_ITEMS_PER_SECTION} of 30 items" in md

    def test_unknown_section_is_refused_by_name(self):
        items = [{"title": "Kept", "section": "policy", "summary": "S.", "relevance": 5},
                 {"title": "Would vanish", "section": "publication", "summary": "S.", "relevance": 5}]
        with pytest.raises(ValueError, match="'Would vanish': 'publication'"):
            assemble_draft(items, month_label="APRIL 2026")


class TestCoverageNote:
    """The issue says what its sources missed, without anybody typing it (ticket 204)."""

    HEALTH = {"content_window": {"start": "2026-12-01"}, "sources": [
        {"source": "cisa_alerts", "status": "partial", "window_start_reached": True,
         "gaps": [{"after": "2026-12-14", "before": "2026-12-15"}]},
        {"source": "google_ai_blog", "status": "partial", "window_start_reached": False, "gaps": []},
        {"source": "nextgov", "status": "ok", "window_start_reached": True, "gaps": []},
        {"source": "federal_register", "status": "partial", "window_start_reached": True,
         "problems": ["page 2 was cut off"]},
        {"source": "krebs_on_security", "status": "error", "error": "secret detail"},
        {"source": "congress_gov", "status": "unavailable"},
    ]}

    def test_every_shortfall_is_named_with_its_reason(self):
        note = coverage_note(self.HEALTH)
        assert "(CISA) alerts may have dropped entries from around December 14 to December 15" in note
        assert "did not reach back to December 1: Google AI blog." in note
        assert "incomplete answer: Federal Register." in note
        assert "could not be read: Krebs on Security and Congress.gov." in note
        assert "Nextgov" not in note and "secret detail" not in note

    def test_gap_of_a_source_that_later_failed_is_kept(self):
        note = coverage_note({"sources": [{"source": "cisa_alerts", "status": "error",
                                           "gaps": [{"after": "2026-12-14", "before": "2026-12-15"}]}]})
        assert "December 14" in note and "could not be read" in note

    def test_note_sits_in_the_executive_summary(self, sample_curated_items):
        summary = assemble_draft(sample_curated_items, "JANUARY 2027", self.HEALTH).split("\n---\n")[1]
        assert "## Executive Summary" in summary and "- **Source coverage** - The feed for " in summary

    def test_full_coverage_needs_no_note(self, sample_curated_items):
        healthy = {"sources": [{"source": "nextgov", "status": "ok"}]}
        assert "Source coverage" not in assemble_draft(sample_curated_items, "JANUARY 2027", healthy)


def test_empty_issue_is_refused():
    with pytest.raises(ValueError, match="no curated items"):
        assemble_draft([], "JANUARY 2027")
