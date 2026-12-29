import io
import re
import sys
import unicodedata
from html import escape
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from src.files import write_atomic


# --- Color palette ---
NAVY = HexColor("#0b1d3a")
TEAL = HexColor("#1a7a6d")
STEEL = HexColor("#3d5a80")
MUTED = HexColor("#666666")
LIGHT_GRAY = HexColor("#f0f2f5")
DARK_TEXT = HexColor("#1a1a1a")
LINK_COLOR = HexColor("#1a7a6d")
REPOSITORY_URL = "https://github.com/JAKSecurity/SPECTRA"

# Section heading colors — each section gets its own accent
SECTION_COLORS = {
    "Executive Summary": NAVY,
    "Policy & Compliance Updates": HexColor("#b5343e"),
    "Publications & Standards": HexColor("#2a6496"),
    "Threats & Incidents": HexColor("#c44900"),
    "AI & Agentic Developments": HexColor("#6a4c93"),
    "Legislative Highlights": HexColor("#3a7d44"),
    "Upcoming Conferences": STEEL,
}


class BannerFlowable(Flowable):
    """A colored banner block for the document header."""

    def __init__(self, width, height, color, title, subtitle, blurb):
        super().__init__()
        self.banner_width = width
        self.banner_height = height
        self.color = color
        self.title = title
        self.subtitle = subtitle
        self.blurb = blurb

    def wrap(self, available_width, available_height):
        return self.banner_width, self.banner_height

    def draw(self):
        self.canv.saveState()
        # Background
        self.canv.setFillColor(self.color)
        self.canv.rect(0, 0, self.banner_width, self.banner_height, fill=1, stroke=0)
        # Title
        self.canv.setFillColor(white)
        self.canv.setFont("Helvetica-Bold", 28)
        self.canv.drawString(24, self.banner_height - 40, self.title)
        # Subtitle
        self.canv.setFont("Helvetica", 11)
        self.canv.drawString(24, self.banner_height - 60, self.subtitle)
        # Blurb
        self.canv.setFillColor(HexColor("#c0d0e0"))
        self.canv.setFont("Helvetica", 9)
        # Word-wrap blurb to ~90 chars per line
        words = self.blurb.split()
        line = ""
        y = self.banner_height - 82
        for word in words:
            test = f"{line} {word}".strip()
            if len(test) > 95:
                self.canv.drawString(24, y, line)
                y -= 13
                line = word
            else:
                line = test
        if line:
            self.canv.drawString(24, y, line)
        self.canv.restoreState()


class SectionHeadingFlowable(Flowable):
    """A colored bar behind the section heading text."""

    def __init__(self, width, text, color):
        super().__init__()
        self.bar_width = width
        self.text = text
        self.color = color

    def wrap(self, available_width, available_height):
        return self.bar_width, 28

    def draw(self):
        self.canv.saveState()
        # Colored bar
        self.canv.setFillColor(self.color)
        self.canv.rect(0, 0, self.bar_width, 28, fill=1, stroke=0)
        # White text
        self.canv.setFillColor(white)
        self.canv.setFont("Helvetica-Bold", 14)
        self.canv.drawString(10, 8, self.text)
        self.canv.restoreState()


def _fix_encoding(text: str) -> str:
    """Fix common UTF-8 mojibake."""
    replacements = {
        "\u00e2\u20ac\u201c": "\u2014",
        "\u00e2\u20ac\u201d": "\u2014",
        "\u00e2\u20ac\u2122": "\u2019",
        "\u00e2\u20ac\u0153": "\u201c",
        "\u00e2\u20ac\u009d": "\u201d",
        "\u00e2\u20ac\u00a6": "\u2026",
        "\u00c2\u00a0": " ",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    return text


def _has_glyph(char: str) -> bool:
    """Whether Helvetica, or the symbol fonts reportlab falls back to, can draw it."""
    font = pdfmetrics.getFont("Helvetica")
    for candidate in [font, *font.substitutionFonts]:
        try:
            char.encode(candidate.encName)
            return True
        except UnicodeError:
            continue
    return False


def _drawable(text: str) -> str:
    """Swap characters the PDF fonts lack for close ones they have.

    WHY: a missing glyph prints as a black square and nothing else says so. The
    non-breaking hyphen (U+2011) is in the feeds every month.
    """
    drawn = []
    # An accent sent as its own character (e + U+0301) has a glyph only once composed.
    for char in unicodedata.normalize("NFC", text):
        if char.isspace() or _has_glyph(char):
            drawn.append(char)
            continue
        if unicodedata.category(char) == "Cf":
            continue  # Zero-width marks have no ink.
        # A raised digit or a fraction would read as another number: 10\u2074 as 104.
        if unicodedata.decomposition(char).startswith(("<super>", "<fraction>")):
            close = ""
        elif unicodedata.category(char) == "Pd":
            close = "-"
        else:
            close = "".join(part for part in unicodedata.normalize("NFKD", char)
                            if not unicodedata.combining(part))
        if close and all(_has_glyph(part) for part in close):
            drawn.append(close)
        else:
            print(f"WARNING no glyph for {char!r} (U+{ord(char):04X}); it prints as a square")
            drawn.append(char)
    return "".join(drawn)


# A markdown link whose address may hold one level of parentheses.
_LINK = re.compile(r"\[([^\[\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)")


def _clean_for_reportlab(text: str) -> str:
    """Escape XML special chars and convert markdown bold and links to reportlab tags."""
    addresses = []

    def hold(match):
        # Keep the address out of the glyph swaps; the marks count as white space.
        addresses.append(match.group(2))
        return f"\x1c{len(addresses) - 1}\x1d{match.group(1)}\x1e"

    text = _drawable(_LINK.sub(hold, _fix_encoding(text)))
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\x1c(\d+)\x1d",
                  lambda m: f'<link href="{escape(addresses[int(m.group(1))], quote=True)}">', text)
    return text.replace("\x1e", "</link>")


def _add_body_line(body: list, line: str) -> None:
    """Append a markdown line to ordered [kind, text] blocks ("text" or "bullet").

    A blank line ends the current block; other lines continue it.
    """
    bullet = re.match(r"\s*[-*+] +(.+)", line)
    if bullet:
        body.append(["bullet", bullet.group(1)])
    elif not line.strip():
        if body and body[-1][1]:
            body.append(["text", ""])
    elif body:
        body[-1][1] = f"{body[-1][1]} {line.strip()}".strip()
    else:
        body.append(["text", line.strip()])


def parse_markdown(md_text: str) -> dict:
    """Parse SPECTRA markdown into a structured dict for rendering."""
    lines = md_text.split("\n")
    title = ""
    subtitle = ""
    blurb = ""
    cover = []
    sections = []
    current_section = None
    current_items = []

    i = 0
    while i < len(lines):
        line = lines[i].rstrip()

        if line.startswith("# ") and not line.startswith("## "):
            title = line[2:]

        elif line.startswith("**Security Policy"):
            subtitle = line.strip("*")

        elif line.startswith("A monthly digest of"):
            blurb = line

        elif line.startswith("## "):
            if current_section is not None:
                sections.append(
                    {"title": current_section, "items": current_items}
                )
            current_section = line[3:]
            current_items = []

        elif line.startswith("### "):
            item = {"title": line[4:], "source_line": "", "source_url": "", "summary": "", "body": []}
            i += 1
            while i < len(lines):
                next_line = lines[i].rstrip()
                if next_line.startswith("### ") or next_line.startswith("## "):
                    i -= 1
                    break
                if next_line == "---":
                    break
                if next_line.startswith("*Source:"):
                    # Greedy to the last ")": report URLs can contain parentheses.
                    match = re.search(r"\[(.+?)\]\((.+)\)", next_line)
                    if match and next_line.count("](") == 1:
                        item["source_line"] = match.group(1)
                        item["source_url"] = match.group(2)
                    else:
                        item["source_line"] = next_line.strip("*")
                else:
                    _add_body_line(item["body"], next_line)
                i += 1
            item["summary"] = " ".join(text for _, text in item["body"] if text)
            current_items.append(item)

        elif current_section is not None and line != "---":
            # WHY: text outside a "###" story, such as the "Source coverage"
            # sentence, was approved in the draft and missing from the PDF.
            if not current_items or "body" not in current_items[-1] or "title" in current_items[-1]:
                if line:
                    current_items.append({"body": []})
            if current_items and "title" not in current_items[-1]:
                note = line.startswith("*Showing top")  # The draft lists the best 20 only.
                _add_body_line(current_items[-1]["body"], line.strip("*") if note else line)

        elif line != "---":
            _add_body_line(cover, line)  # A cover note, such as source coverage.

        i += 1

    if current_section is not None:
        sections.append({"title": current_section, "items": current_items})

    return {"title": title, "subtitle": subtitle, "blurb": blurb, "cover": cover, "sections": sections}


def _build_styles():
    """Create reportlab paragraph styles for SPECTRA."""
    styles = getSampleStyleSheet()

    return {
        "section": ParagraphStyle(
            "SPSection",
            parent=styles["Heading1"],
            fontSize=16,
            spaceBefore=20,
            spaceAfter=10,
            textColor=NAVY,
        ),
        "item_title": ParagraphStyle(
            "SPItemTitle",
            parent=styles["Heading2"],
            fontSize=11,
            spaceBefore=12,
            spaceAfter=2,
            textColor=DARK_TEXT,
        ),
        "source": ParagraphStyle(
            "SPSource",
            parent=styles["Normal"],
            fontSize=8,
            textColor=LINK_COLOR,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "SPBody",
            parent=styles["Normal"],
            fontSize=10,
            spaceAfter=8,
            leading=14,
            textColor=DARK_TEXT,
        ),
        "conference_item_title": ParagraphStyle(
            "SPConferenceItemTitle",
            parent=styles["Heading2"],
            fontSize=9,
            leading=11,
            spaceBefore=6,
            spaceAfter=1,
            textColor=DARK_TEXT,
        ),
        "conference_source": ParagraphStyle(
            "SPConferenceSource",
            parent=styles["Normal"],
            fontSize=7,
            leading=8,
            textColor=LINK_COLOR,
            spaceAfter=2,
        ),
        "conference_body": ParagraphStyle(
            "SPConferenceBody",
            parent=styles["Normal"],
            fontSize=8.5,
            leading=10.5,
            spaceAfter=4,
            textColor=DARK_TEXT,
        ),
        "bullet": ParagraphStyle(
            "SPBullet",
            parent=styles["Normal"],
            fontSize=10,
            spaceAfter=6,
            leftIndent=20,
            leading=14,
            textColor=DARK_TEXT,
        ),
        "repository_note": ParagraphStyle(
            "SPRepositoryNote",
            parent=styles["Normal"],
            fontSize=7.5,
            leading=9,
            alignment=1,
            spaceBefore=8,
            textColor=MUTED,
        ),
    }


def _body_flowables(body: list, text_style, bullet_style) -> list:
    return [Paragraph(_clean_for_reportlab(text), bullet_style if kind == "bullet" else text_style)
            for kind, text in body if text]


def _page_footer(canvas, doc):
    """Draw page number footer on each page."""
    canvas.saveState()
    page_width = letter[0]
    # Footer line
    canvas.setStrokeColor(LIGHT_GRAY)
    canvas.setLineWidth(0.5)
    canvas.line(0.75 * inch, 0.55 * inch, page_width - 0.75 * inch, 0.55 * inch)
    # Left: SPECTRA branding
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(MUTED)
    canvas.drawString(0.75 * inch, 0.4 * inch, "SPECTRA - Security Policy, Emerging Cyber Threats, Research & AI")
    # Right: page number
    canvas.drawRightString(page_width - 0.75 * inch, 0.4 * inch, f"Page {doc.page}")
    canvas.restoreState()


def render_pdf(md_text: str, output_path: str) -> str:
    """Render SPECTRA markdown to a PDF file."""
    parsed = parse_markdown(md_text)
    st = _build_styles()

    page_width = letter[0]
    margin = 0.75 * inch
    content_width = page_width - 2 * margin

    pdf = io.BytesIO()
    doc = SimpleDocTemplate(
        pdf,
        pagesize=letter,
        topMargin=margin,
        bottomMargin=0.75 * inch,
        leftMargin=margin,
        rightMargin=margin,
    )

    story = []

    # Banner
    banner_title = _fix_encoding(parsed["title"])
    banner_subtitle = parsed["subtitle"] or "Security Policy, Emerging Cyber Threats, Research & AI"
    banner_blurb = parsed.get("blurb", "") or "A monthly digest of cybersecurity policy, standards, threats, and AI developments relevant to DoD and federal practitioners."
    story.append(BannerFlowable(
        content_width, 105, NAVY,
        banner_title, banner_subtitle, banner_blurb
    ))
    story.append(Spacer(1, 16))
    story.extend(_body_flowables(parsed["cover"], st["body"], st["bullet"]))

    # Sections
    for section in parsed["sections"]:
        section_title = section["title"]
        section_color = SECTION_COLORS.get(section_title, NAVY)

        # Conferences are a reference section and read better as a clean final page.
        if section_title == "Upcoming Conferences":
            story.append(PageBreak())

        # Section heading — colored bar with white text
        # WHY kept with the first entry: a bar alone at the foot of a page made its section look empty,
        # and the December 2026 issue needed that patched by hand (ticket 204).
        heading = [SectionHeadingFlowable(content_width, section_title, section_color), Spacer(1, 8)]

        for item in section["items"]:
            if "title" not in item:
                body = _body_flowables(item["body"], st["body"], st["bullet"])
                if body:
                    story.append(KeepTogether(heading + body[:1]))
                    story.extend(body[1:])
                    heading = []
            else:
                title_style = (
                    st["conference_item_title"]
                    if section_title == "Upcoming Conferences"
                    else st["item_title"]
                )
                source_style = (
                    st["conference_source"]
                    if section_title == "Upcoming Conferences"
                    else st["source"]
                )
                body_style = (
                    st["conference_body"]
                    if section_title == "Upcoming Conferences"
                    else st["body"]
                )
                item_flowables = [
                    Paragraph(
                        _clean_for_reportlab(item["title"]), title_style
                    )
                ]
                if item.get("source_url"):
                    source_url = escape(item["source_url"], quote=True)
                    source_text = f'<link href="{source_url}">{_clean_for_reportlab(item["source_line"])} - {_clean_for_reportlab(item["source_url"])}</link>'
                    item_flowables.append(Paragraph(source_text, source_style))
                elif item.get("source_line"):
                    item_flowables.append(
                        Paragraph(
                            _clean_for_reportlab(item["source_line"]),
                            source_style,
                        )
                    )
                item_flowables.extend(_body_flowables(item["body"], body_style, st["bullet"]))
                # Keep a story heading attached to its source and summary so a
                # page break cannot leave an orphaned title at the page bottom.
                story.append(KeepTogether(heading + item_flowables))
                heading = []

        story.extend(heading)
        story.append(Spacer(1, 12))

    repository_link = escape(REPOSITORY_URL, quote=True)
    story.append(
        Paragraph(
            "SPECTRA is developed and maintained at "
            f'<link href="{repository_link}">{REPOSITORY_URL}</link>.',
            st["repository_note"],
        )
    )

    doc.build(story, onFirstPage=_page_footer, onLaterPages=_page_footer)
    write_atomic(output_path, pdf.getvalue())
    return output_path


def main():
    if len(sys.argv) < 3:
        print("Usage: python -m src.render.render <markdown_path> <output_pdf>")
        sys.exit(1)

    md_path = sys.argv[1]
    output_path = sys.argv[2]

    with open(md_path) as f:
        md_text = f.read()

    print(f"SPECTRA Render — {md_path} -> {output_path}")
    if not re.search(r"^### ", md_text, re.MULTILINE):
        raise SystemExit(f"Error: {md_path} holds no stories; it may have been cut off. No PDF was written.")
    render_pdf(md_text, output_path)
    print(f"  Done: {output_path}")


if __name__ == "__main__":
    main()
