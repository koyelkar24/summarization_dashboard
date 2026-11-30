"""
Exports the AI summary (or study notes) as a downloadable PDF or TXT file.
"""
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

from config import OUTPUT_FOLDER

TITLE_COLOR = colors.HexColor("#0f172a")
BODY_COLOR = colors.HexColor("#334155")
MUTED_COLOR = colors.HexColor("#64748b")
LINE_COLOR = colors.HexColor("#e2e8f0")
SOFT_BG = colors.HexColor("#f8fafc")


def export_txt(job_id: str, title: str, content: str) -> str:
    path = OUTPUT_FOLDER / f"{job_id}_summary.txt"
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{title}\n{'=' * len(title)}\n\n{content}\n")
    return str(path)


def _inline_markdown(text: str) -> str:
    """Escapes text, then restores the small inline Markdown subset we render."""
    value = escape(text)
    value = re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', value)
    value = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", value)
    value = re.sub(r"__([^_]+)__", r"<b>\1</b>", value)
    value = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", value)
    value = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", value)
    return value


def _styles():
    base = getSampleStyleSheet()
    title = ParagraphStyle(
        "ClipsumTitle",
        parent=base["Title"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=25,
        textColor=TITLE_COLOR,
        alignment=0,
        spaceAfter=3,
    )
    subtitle = ParagraphStyle(
        "ClipsumSubtitle",
        parent=base["BodyText"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        textColor=MUTED_COLOR,
        spaceAfter=12,
    )
    heading = ParagraphStyle(
        "ClipsumHeading",
        parent=base["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13.5,
        leading=17,
        textColor=TITLE_COLOR,
        spaceBefore=13,
        spaceAfter=5,
    )
    subheading = ParagraphStyle(
        "ClipsumSubheading",
        parent=base["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=TITLE_COLOR,
        spaceBefore=10,
        spaceAfter=4,
    )
    body = ParagraphStyle(
        "ClipsumBody",
        parent=base["BodyText"],
        fontName="Helvetica",
        fontSize=10.5,
        leading=15.5,
        textColor=BODY_COLOR,
        spaceAfter=6,
    )
    bullet = ParagraphStyle(
        "ClipsumBullet",
        parent=body,
        leftIndent=16,
        bulletIndent=4,
        spaceAfter=4,
    )
    quote = ParagraphStyle(
        "ClipsumQuote",
        parent=body,
        leftIndent=12,
        rightIndent=8,
        textColor=MUTED_COLOR,
        backColor=SOFT_BG,
        borderPadding=7,
        spaceBefore=3,
        spaceAfter=8,
    )
    code = ParagraphStyle(
        "ClipsumCode",
        parent=body,
        fontName="Courier",
        fontSize=9,
        leading=12,
        textColor=BODY_COLOR,
        backColor=SOFT_BG,
        borderPadding=7,
        spaceBefore=3,
        spaceAfter=8,
    )
    return title, subtitle, heading, subheading, body, bullet, quote, code


def export_pdf(
    job_id: str,
    title: str,
    content: str,
    subtitle: str = "AI video summary",
    suffix: str = "summary",
) -> str:
    path = OUTPUT_FOLDER / f"{job_id}_{suffix}.pdf"
    title_style, subtitle_style, heading_style, subheading_style, body_style, bullet_style, quote_style, code_style = _styles()

    doc = SimpleDocTemplate(
        str(path),
        pagesize=LETTER,
        topMargin=0.9 * inch,
        bottomMargin=0.9 * inch,
        leftMargin=0.9 * inch,
        rightMargin=0.9 * inch,
        title=title,
        author="Clipsum",
    )

    story = [
        Paragraph(escape(title), title_style),
        Paragraph(escape(subtitle), subtitle_style),
        HRFlowable(width="100%", thickness=0.6, color=LINE_COLOR, spaceAfter=14),
    ]

    paragraph_lines = []
    code_lines = []
    in_code = False

    def flush_paragraph():
        if paragraph_lines:
            story.append(Paragraph(_inline_markdown(" ".join(paragraph_lines)), body_style))
            paragraph_lines.clear()

    for raw_line in content.replace("\r\n", "\n").split("\n"):
        line = raw_line.rstrip()

        if line.strip().startswith("```"):
            flush_paragraph()
            if in_code:
                story.append(Paragraph(escape("\n".join(code_lines)).replace("\n", "<br/>"), code_style))
                code_lines = []
                in_code = False
            else:
                in_code = True
            continue

        if in_code:
            code_lines.append(raw_line)
            continue

        if not line.strip():
            flush_paragraph()
            story.append(Spacer(1, 3))
            continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", line)
        if heading:
            flush_paragraph()
            style = heading_style if len(heading.group(1)) <= 2 else subheading_style
            story.append(Paragraph(_inline_markdown(heading.group(2)), style))
            continue

        bullet = re.match(r"^\s*[-*•]\s+(.*)$", line)
        if bullet:
            flush_paragraph()
            story.append(Paragraph(_inline_markdown(bullet.group(1)), bullet_style, bulletText="•"))
            continue

        numbered = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line)
        if numbered:
            flush_paragraph()
            story.append(Paragraph(_inline_markdown(numbered.group(2)), bullet_style, bulletText=f"{numbered.group(1)}."))
            continue

        quote = re.match(r"^>\s?(.*)$", line)
        if quote:
            flush_paragraph()
            story.append(Paragraph(_inline_markdown(quote.group(1)), quote_style))
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", line.strip()):
            flush_paragraph()
            story.append(HRFlowable(width="100%", thickness=0.6, color=LINE_COLOR, spaceBefore=5, spaceAfter=10))
            continue

        paragraph_lines.append(line.strip())

    flush_paragraph()
    if code_lines:
        story.append(Paragraph(escape("\n".join(code_lines)).replace("\n", "<br/>"), code_style))

    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(LINE_COLOR)
        canvas.setLineWidth(0.5)
        canvas.line(document.leftMargin, 0.62 * inch, LETTER[0] - document.rightMargin, 0.62 * inch)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED_COLOR)
        canvas.drawString(document.leftMargin, 0.45 * inch, "Generated by Clipsum")
        canvas.drawRightString(LETTER[0] - document.rightMargin, 0.45 * inch, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return str(path)
