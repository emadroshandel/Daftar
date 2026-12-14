"""Word (.docx) export of Daftar's Markdown files.

Converts the small Markdown subset Daftar writes (front matter, # headings, bullets,
**bold**, `code`, <div dir> blocks, <details>, <sub>) into a clean Word document.
Paragraphs written in Persian are set right-to-left so they read correctly in Word.
"""
from __future__ import annotations

import re
from pathlib import Path

_PERSIAN = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile(r"[A-Za-z]")
_INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)")
_TAG = re.compile(r"</?(div|details|summary|sub|span)[^>]*>", re.I)

FONT = "Calibri"
PERSIAN_FONT = "Vazirmatn"   # falls back to Word's default Persian font if not installed


class ExportUnavailable(RuntimeError):
    pass


def is_rtl(text: str) -> bool:
    """A paragraph is right-to-left when Persian letters outnumber Latin ones."""
    fa, en = len(_PERSIAN.findall(text)), len(_LATIN.findall(text))
    return fa > 0 and fa >= en


def _set_rtl(paragraph) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    ppr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    ppr.insert(0, bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _style_run(run, text: str, rtl: bool) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rpr = run._r.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    fonts.set(qn("w:cs"), PERSIAN_FONT)
    if rtl and _PERSIAN.search(text):
        rtl_el = OxmlElement("w:rtl")
        rtl_el.set(qn("w:val"), "1")
        rpr.append(rtl_el)


def _add_inline(paragraph, text: str, rtl: bool) -> None:
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2]); run.bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1]); run.font.name = "Consolas"
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1]); run.italic = True
        else:
            run = paragraph.add_run(part)
        _style_run(run, part, rtl)


def markdown_to_docx(md: str, out_path: str | Path, title: str | None = None) -> Path:
    try:
        from docx import Document
        from docx.shared import Pt, RGBColor
    except ImportError as e:  # pragma: no cover
        raise ExportUnavailable(
            "Word export needs the python-docx package. In Ubuntu run:  cd ~/projects/daftar && uv sync --extra gpu --extra dev"
        ) from e

    md = re.sub(r"\A---\n.*?\n---\n", "", md, count=1, flags=re.S)   # drop front matter
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(11)
    for lvl in (1, 2, 3):
        st = doc.styles[f"Heading {lvl}"]
        st.font.name = FONT
        st.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
    if title:
        doc.core_properties.title = title

    para_buf: list[str] = []

    def flush():
        text = " ".join(s.strip() for s in para_buf if s.strip())
        para_buf.clear()
        if text:
            p = doc.add_paragraph()
            rtl = is_rtl(text)
            if rtl:
                _set_rtl(p)
            _add_inline(p, text, rtl)

    for raw in md.splitlines():
        line = _TAG.sub("", raw).rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            flush()
            level = min(len(m.group(1)), 3)
            h = doc.add_heading(level=level)
            rtl = is_rtl(m.group(2))
            if rtl:
                _set_rtl(h)
            _add_inline(h, m.group(2), rtl)
            continue
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if m:
            flush()
            style = "List Bullet 2" if len(m.group(1)) >= 2 else "List Bullet"
            p = doc.add_paragraph(style=style)
            rtl = is_rtl(m.group(2))
            if rtl:
                _set_rtl(p)
            _add_inline(p, m.group(2), rtl)
            continue
        m = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if m:
            flush()
            p = doc.add_paragraph(style="List Number")
            rtl = is_rtl(m.group(1))
            if rtl:
                _set_rtl(p)
            _add_inline(p, m.group(1), rtl)
            continue
        para_buf.append(stripped)
    flush()

    out = Path(out_path)
    doc.save(out)
    return out


def export_markdown_file(md_path: str | Path) -> Path:
    """Write <name>.docx next to <name>.md and return its path."""
    md_path = Path(md_path)
    text = md_path.read_text(encoding="utf-8")
    return markdown_to_docx(text, md_path.with_suffix(".docx"), title=md_path.stem)
