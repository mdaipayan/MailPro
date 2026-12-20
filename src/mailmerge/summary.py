"""Summary after a send: one combined PDF of the letters and a PDF log report.

combine_letters()  -> one PDF, a bookmark per person (and per letter under it).
                      The letterhead and signature, the same on every page,
                      are stored only once, so 400 letters stay small.
letters_in_parts() -> the same, cut into parts that each fit one email.
report_pdf()       -> the send log as a printable A4 table.
"""

from __future__ import annotations

import io
import math
from typing import Dict, List, Sequence, Tuple
from xml.sax.saxutils import escape

from .core import MergeError

Letter = Tuple[str, bytes]                 # (letter name, PDF bytes)
Person = Tuple[str, List[Letter]]          # (bookmark label, that person's letters)
EMAIL_PART_BYTES = 15 * 1024 * 1024        # stays under Gmail's 25 MB after encoding


def combine_letters(people: Sequence[Person]) -> bytes:
    """Join all letters into one PDF, in the given order."""
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        raise MergeError("The 'pypdf' package is needed: pip install pypdf") from None
    if not people:
        raise MergeError("There are no letters to combine.")
    writer = PdfWriter()
    for label, letters in people:
        parent = None
        for name, data in letters:
            start = len(writer.pages)
            writer.append(PdfReader(io.BytesIO(data)))
            if parent is None:
                parent = writer.add_outline_item(title=label, page_number=start)
            if len(letters) > 1:
                writer.add_outline_item(title=name, page_number=start, parent=parent)
    try:                                   # pypdf 7 and later
        writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    except TypeError:                      # pypdf 4 to 6
        writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def letters_in_parts(people: Sequence[Person], limit: int = EMAIL_PART_BYTES) -> List[bytes]:
    """One combined PDF, or several if one would be too big for an email.

    A person's letters are never split between two parts.
    """
    whole = combine_letters(people)
    if len(whole) <= limit or len(people) == 1:
        return [whole]
    parts_wanted = math.ceil(len(whole) / limit)
    while parts_wanted <= len(people):
        size = math.ceil(len(people) / parts_wanted)
        parts = [combine_letters(people[i:i + size]) for i in range(0, len(people), size)]
        if all(len(p) <= limit for p in parts):
            return parts
        parts_wanted += 1
    raise MergeError("One person's letters alone are too big for an email.")


def report_pdf(rows: Sequence[Dict[str, str]], meta: Dict[str, str]) -> bytes:
    """The send log as a landscape A4 PDF.

    rows: dicts with row, name, email, attachments, status, time, error.
    meta: title, lines (list of 'Label: value' strings), footer.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError:
        raise MergeError("The 'reportlab' package is needed: pip install reportlab") from None

    base = ParagraphStyle("b", fontName="Times-Roman", fontSize=9.5, leading=11.5)
    bold = ParagraphStyle("h", parent=base, fontName="Times-Bold")
    title = ParagraphStyle("t", parent=base, fontName="Times-Bold", fontSize=15, leading=19)
    info = ParagraphStyle("i", parent=base, fontSize=10.5, leading=14)
    cell = lambda text, style=base: Paragraph(escape(str(text or "")), style)  # noqa: E731

    sent = sum(1 for r in rows if r.get("status") == "sent")
    failed = sum(1 for r in rows if r.get("status") == "failed")
    others = len(rows) - sent - failed
    story = [Paragraph(escape(meta.get("title", "Mail report")), title), Spacer(1, 3 * mm)]
    for line in meta.get("lines", []):
        story.append(Paragraph(escape(line), info))
    totals = f"Rows: {len(rows)}    Sent: {sent}    Failed: {failed}"
    if others:
        totals += f"    Not sent: {others}"
    story += [Spacer(1, 2 * mm), Paragraph(escape(totals), bold), Spacer(1, 4 * mm)]

    head = ["Row", "Name", "Email", "Attachments", "Status", "Time", "Error"]
    data = [[cell(h, bold) for h in head]]
    for r in rows:
        data.append([cell(r.get("row")), cell(r.get("name")), cell(r.get("email")),
                     cell(r.get("attachments")), cell(r.get("status")),
                     cell(r.get("time")), cell(r.get("error"))])
    widths = [12, 42, 55, 62, 16, 36, 47]          # mm, total 270 = A4 landscape body
    table = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce3ec")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    for i, r in enumerate(rows, start=1):
        if r.get("status") == "failed":
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fbe3e3")))
        elif r.get("status") != "sent":
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fff4d6")))
    table.setStyle(TableStyle(style))
    story.append(table)

    footer = meta.get("footer", "")

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Times-Roman", 8.5)
        canvas.drawString(12 * mm, 8 * mm, footer)
        canvas.drawRightString(landscape(A4)[0] - 12 * mm, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                      topMargin=12 * mm, bottomMargin=15 * mm,
                      title=meta.get("title", "Mail report")).build(
        story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
