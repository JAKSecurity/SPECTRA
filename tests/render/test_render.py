import os

import pytest
from reportlab.platypus import KeepTogether, Paragraph

import src.render.render as render_module
from src.render.render import parse_markdown, render_pdf


SAMPLE_MARKDOWN = """# SPECTRA \u2014 APRIL 2026

**Security Policy, Emerging Cyber Threats, Research & AI**

A monthly digest of cybersecurity policy, standards, threats, and AI developments relevant to DoD and federal practitioners. Compiled from public government and industry sources.

---

## Executive Summary

- **CISA Emergency Directive** \u2014 CISA issued ED 26-01 requiring immediate patching.
- **NIST Zero Trust Guide** \u2014 NIST released updated zero trust guidance.

---

## Policy & Compliance Updates

### CISA Releases Emergency Directive on Critical Vulnerability
*Source: [cisa_alerts](https://example.com/cisa-ed-2026-01)*

CISA issued Emergency Directive 26-01 requiring all federal civilian agencies to patch CVE-2026-XXXX within 72 hours. The directive applies to a critical vulnerability in widely deployed network infrastructure that is under active exploitation.

---

## Publications & Standards

### NIST Publishes Updated Zero Trust Architecture Guide
*Source: [nist_csrc](https://example.com/nist-sp-800-207a)*

NIST released SP 800-207A providing updated implementation guidance for zero trust architecture in federal environments. The publication expands on the original SP 800-207 with practical deployment patterns.

---

## Threats & Incidents

### Major Ransomware Campaign Targets Healthcare Sector
*Source: [dark_reading](https://example.com/ransomware-healthcare)*

A ransomware group is actively targeting US healthcare organizations using a novel phishing vector. Multiple hospital systems have reported incidents affecting patient care operations.

---
"""


class TestParseMarkdown:
    def test_extracts_title(self):
        parsed = parse_markdown(SAMPLE_MARKDOWN)
        assert "APRIL 2026" in parsed["title"]

    def test_extracts_blurb(self):
        parsed = parse_markdown(SAMPLE_MARKDOWN)
        assert "monthly digest" in parsed["blurb"]

    def test_extracts_sections(self):
        parsed = parse_markdown(SAMPLE_MARKDOWN)
        section_titles = [s["title"] for s in parsed["sections"]]
        assert "Executive Summary" in section_titles
        assert "Policy & Compliance Updates" in section_titles
        assert "Publications & Standards" in section_titles
        assert "Threats & Incidents" in section_titles

    def test_extracts_items_within_sections(self):
        parsed = parse_markdown(SAMPLE_MARKDOWN)
        policy_section = next(
            s for s in parsed["sections"] if s["title"] == "Policy & Compliance Updates"
        )
        assert len(policy_section["items"]) == 1
        assert "Emergency Directive" in policy_section["items"][0]["title"]

    def test_extracts_source_url(self):
        parsed = parse_markdown(SAMPLE_MARKDOWN)
        policy_section = next(
            s for s in parsed["sections"] if s["title"] == "Policy & Compliance Updates"
        )
        item = policy_section["items"][0]
        assert item["source_line"] == "cisa_alerts"
        assert item["source_url"] == "https://example.com/cisa-ed-2026-01"


class TestRenderPdf:
    def test_adds_repository_link_after_report_content(self, tmp_path, monkeypatch):
        captured_story = []

        class CapturingDocument:
            def __init__(self, *args, **kwargs):
                pass

            def build(self, story, **kwargs):
                captured_story.extend(story)

        monkeypatch.setattr(render_module, "SimpleDocTemplate", CapturingDocument)
        render_pdf(SAMPLE_MARKDOWN, str(tmp_path / "unused.pdf"))

        repository_notes = [
            flowable
            for flowable in captured_story
            if isinstance(flowable, Paragraph)
            and "github.com/JAKSecurity/SPECTRA" in flowable.getPlainText()
        ]
        assert len(repository_notes) == 1
        assert captured_story[-1] is repository_notes[0]
        assert "https://github.com/JAKSecurity/SPECTRA" in repository_notes[0].text

    def test_keeps_item_title_source_and_summary_together(self, tmp_path, monkeypatch):
        captured_story = []

        class CapturingDocument:
            def __init__(self, *args, **kwargs):
                pass

            def build(self, story, **kwargs):
                captured_story.extend(story)

        monkeypatch.setattr(render_module, "SimpleDocTemplate", CapturingDocument)
        render_pdf(SAMPLE_MARKDOWN, str(tmp_path / "unused.pdf"))

        grouped_items = [flowable for flowable in captured_story if isinstance(flowable, KeepTogether)
                         and any(getattr(part, "style", None) and "ItemTitle" in part.style.name
                                 for part in flowable._content)]
        assert len(grouped_items) == 3
        # Every section bar travels with its first entry, never alone (ticket 204).
        assert not any(isinstance(f, render_module.SectionHeadingFlowable) for f in captured_story)

    def test_creates_pdf_file(self, tmp_path):
        output_path = str(tmp_path / "test_output.pdf")
        render_pdf(SAMPLE_MARKDOWN, output_path)
        assert os.path.exists(output_path)
        assert os.path.getsize(output_path) > 0

    def test_pdf_starts_with_pdf_header(self, tmp_path):
        output_path = str(tmp_path / "test_output.pdf")
        render_pdf(SAMPLE_MARKDOWN, output_path)
        with open(output_path, "rb") as f:
            header = f.read(5)
        assert header == b"%PDF-"

    def test_creates_missing_output_directory(self, tmp_path):
        output_path = tmp_path / "nested" / "test_output.pdf"
        render_pdf(SAMPLE_MARKDOWN, str(output_path))
        assert output_path.exists()


def story_text(markdown, monkeypatch, tmp_path):
    """Paragraph texts handed to the PDF, stories unpacked."""
    story = []

    class CapturingDocument:
        def __init__(self, *args, **kwargs):
            pass

        def build(self, flowables, **kwargs):
            for flowable in flowables:
                story.extend(flowable._content if isinstance(flowable, KeepTogether) else [flowable])

    monkeypatch.setattr(render_module, "SimpleDocTemplate", CapturingDocument)
    render_pdf(markdown, str(tmp_path / "unused.pdf"))
    return [f.getPlainText() for f in story if isinstance(f, Paragraph)], story


class TestNothingApprovedIsLost:
    """The approved markdown reaches the PDF whole (ticket 203)."""

    def test_plain_sentence_and_wrapped_bullet_in_executive_summary(self, monkeypatch, tmp_path):
        texts, _ = story_text(
            "# T\n\n## Executive Summary\n\n- **A** - first line\n  wrapped tail\n\n"
            "Source coverage: Nextgov did not reach back to October 1.\n\n---\n",
            monkeypatch, tmp_path)
        assert texts[:2] == ["A - first line wrapped tail",
                             "Source coverage: Nextgov did not reach back to October 1."]

    def test_paragraphs_and_lists_in_a_story(self, monkeypatch, tmp_path):
        texts, _ = story_text(
            "# T\n\n## Threats & Incidents\n\n### Story\n*Source: [s](https://example.com)*\n\n"
            "One\ncontinued.\n\nTwo.\n\n- first\n- second\n", monkeypatch, tmp_path)
        assert texts[2:6] == ["One continued.", "Two.", "first", "second"]

    def test_link_with_parentheses(self, monkeypatch, tmp_path):
        url = "https://en.wikipedia.org/wiki/Mole_(espionage)"
        _, story = story_text(
            f"# T\n\n## Threats & Incidents\n\n### Story\n*Source: [s]({url})*\n\nBody.\n",
            monkeypatch, tmp_path)
        assert any(f'href="{url}"' in f.text for f in story if isinstance(f, Paragraph))

    def test_characters_without_a_glyph(self, monkeypatch, tmp_path, capsys):
        texts, _ = story_text(
            "# T\n\n## Threats & Incidents\n\n### Zero\u2011day in \u010ce\u0161tina \u2265 5 \u65e5\n\nBody.\n",
            monkeypatch, tmp_path)
        assert texts[0] == "Zero-day in Ce\u0161tina \u2265 5 \u65e5"
        assert "no glyph for '\u65e5' (U+65E5)" in capsys.readouterr().out

    def test_several_links_on_a_line_and_links_in_text(self, monkeypatch, tmp_path):
        texts, story = story_text(
            "# T\n\n## Threats & Incidents\n\n### Story\n"
            "*Source: [A](https://a.test/x_(1)) and [B](https://b.test/?p=1&q=2)*\n\n"
            "See **[Docket](https://c.test/a\u2011b)**.\n", monkeypatch, tmp_path)
        assert texts[1:3] == ["Source: A and B", "See Docket."]
        markup = " ".join(f.text for f in story if isinstance(f, Paragraph))
        for address in ("https://a.test/x_(1)", "https://b.test/?p=1&amp;q=2", "https://c.test/a\u2011b"):
            assert f'<link href="{address}">' in markup

    def test_raised_digit_is_not_flattened(self, monkeypatch, tmp_path, capsys):
        texts, _ = story_text("# T\n\n## Threats & Incidents\n\n### 10\u2074 systems\n\nBody.\n",
                              monkeypatch, tmp_path)
        assert texts[0] == "10\u2074 systems"
        assert "U+2074" in capsys.readouterr().out

    def test_cover_note_and_section_limit_note(self, monkeypatch, tmp_path):
        texts, _ = story_text(
            "# T\n\nCoverage note: verified through October 31.\n\n---\n\n## Threats & Incidents\n\n"
            "*Showing top 20 of 21 items by relevance.*\n\n### Story\n\nBody.\n", monkeypatch, tmp_path)
        assert texts[:3] == ["Coverage note: verified through October 31.",
                             "Showing top 20 of 21 items by relevance.", "Story"]


def test_accents_sent_as_separate_characters_print_as_letters(capsys):
    assert render_module._drawable("Jose\u0301") == "Jos\u00e9"
    assert "WARNING" not in capsys.readouterr().out


def test_failed_render_keeps_the_last_good_pdf(tmp_path, monkeypatch):
    output = tmp_path / "issue.pdf"
    render_pdf(SAMPLE_MARKDOWN, str(output))
    good = output.read_bytes()
    monkeypatch.setattr(render_module, "_page_footer", lambda *args: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        render_pdf(SAMPLE_MARKDOWN, str(output))
    assert output.read_bytes() == good
    assert [f.name for f in tmp_path.iterdir()] == ["issue.pdf"]
