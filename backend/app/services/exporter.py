"""Geração de documentos com a identidade BCK Finance: PDF, PNG, DOCX, XLSX, CSV e JSON.

Todo relatório é descrito uma única vez como um `Report` (seções com pares chave/valor e tabelas)
e cada formato só "desenha" esse mesmo conteúdo — assim os totais são idênticos em todos os formatos.
"""
import csv
import io
import json
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..finance import brl

ASSETS = Path(__file__).resolve().parent.parent / "assets"
GOLD = "#B8934A"  # dourado escurecido para contraste em papel branco
INK = "#0B111C"
MUTED = "#64748B"
LINE = "#E2E8F0"


@dataclass
class Table:
    title: str
    headers: list[str]
    rows: list[list]
    money_cols: set[int] = field(default_factory=set)
    total_cols: set[int] = field(default_factory=set)  # colunas somadas na linha de total


@dataclass
class Section:
    title: str
    pairs: list[tuple[str, str]] = field(default_factory=list)
    table: Table | None = None
    note: str | None = None


@dataclass
class Report:
    slug: str
    title: str
    subtitle: str
    issued_by: str
    issued_at: datetime
    company: str
    footer: str
    sections: list[Section]
    data: dict  # versão estruturada (JSON)

    def filename(self, ext: str) -> str:
        return f"{self.slug}-{self.issued_at:%Y%m%d-%H%M}.{ext}"


def _fmt(v, money: bool) -> str:
    if v is None:
        return "—"
    if money:
        return brl(Decimal(str(v)))
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M")
    if hasattr(v, "strftime"):
        return v.strftime("%d/%m/%Y")
    return str(v)


def totals(t: Table) -> list | None:
    if not t.total_cols:
        return None
    out = [""] * len(t.headers)
    out[0] = "TOTAL"
    for c in t.total_cols:
        out[c] = sum((Decimal(str(r[c])) for r in t.rows if r[c] not in (None, "")), Decimal("0.00"))
    return out


# ------------------------------------------------------------------ PDF
_fonts_registered = False


def _register_fonts():
    global _fonts_registered
    if _fonts_registered:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for name, f in {"Inter": "Inter-Regular.ttf", "Inter-Medium": "Inter-Medium.ttf", "Inter-SemiBold": "Inter-SemiBold.ttf", "Inter-Bold": "Inter-Bold.ttf"}.items():
        pdfmetrics.registerFont(TTFont(name, str(ASSETS / "fonts" / f)))
    from reportlab.pdfbase.pdfmetrics import registerFontFamily

    registerFontFamily("Inter", normal="Inter", bold="Inter-Bold", italic="Inter", boldItalic="Inter-Bold")
    _fonts_registered = True


def to_pdf(r: Report) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer
    from reportlab.platypus import Table as RTable
    from reportlab.platypus import TableStyle

    _register_fonts()
    buf = io.BytesIO()
    W, H = A4
    st_title = ParagraphStyle("t", fontName="Inter-Bold", fontSize=16, leading=20, textColor=colors.HexColor(INK))
    st_sub = ParagraphStyle("s", fontName="Inter", fontSize=9.5, leading=13, textColor=colors.HexColor(MUTED))
    st_h = ParagraphStyle("h", fontName="Inter-SemiBold", fontSize=11, leading=14, textColor=colors.HexColor(INK), spaceBefore=8, spaceAfter=4)
    st_cell = ParagraphStyle("c", fontName="Inter", fontSize=8.5, leading=11, textColor=colors.HexColor(INK))
    st_cell_r = ParagraphStyle("cr", parent=st_cell, alignment=TA_RIGHT)
    st_head = ParagraphStyle("hd", fontName="Inter-SemiBold", fontSize=8, leading=10, textColor=colors.HexColor(MUTED))
    st_note = ParagraphStyle("n", fontName="Inter", fontSize=8, leading=11, textColor=colors.HexColor(MUTED))

    def esc(s: str) -> str:
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def on_page(canvas, doc):
        canvas.saveState()
        logo = ASSETS / "logo-light.png"
        if logo.exists():
            canvas.drawImage(str(logo), 18 * mm, H - 22 * mm, height=11 * mm, width=11 * mm * 3.04, mask="auto", preserveAspectRatio=True, anchor="w")
        canvas.setFont("Inter", 8)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawRightString(W - 18 * mm, H - 15 * mm, r.company)
        canvas.drawRightString(W - 18 * mm, H - 19.5 * mm, f"Emitido em {r.issued_at:%d/%m/%Y %H:%M} por {r.issued_by}")
        canvas.setStrokeColor(colors.HexColor(GOLD))
        canvas.setLineWidth(0.8)
        canvas.line(18 * mm, H - 25 * mm, W - 18 * mm, H - 25 * mm)
        canvas.setStrokeColor(colors.HexColor(LINE))
        canvas.line(18 * mm, 15 * mm, W - 18 * mm, 15 * mm)
        canvas.drawString(18 * mm, 10 * mm, r.footer[:110])
        canvas.drawRightString(W - 18 * mm, 10 * mm, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=32 * mm, bottomMargin=22 * mm, title=r.title, author=r.company)
    story = [Paragraph(esc(r.title), st_title), Paragraph(esc(r.subtitle), st_sub), Spacer(1, 6)]
    avail = W - 36 * mm
    for s in r.sections:
        block = [Paragraph(esc(s.title), st_h)]
        if s.pairs:
            data = [[Paragraph(esc(k), st_head), Paragraph(esc(v), st_cell)] for k, v in s.pairs]
            t = RTable(data, colWidths=[avail * 0.32, avail * 0.68])
            t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            block.append(t)
        if s.table:
            tb = s.table
            data = [[Paragraph(esc(h), st_head) for h in tb.headers]]
            for row in tb.rows:
                data.append([Paragraph(esc(_fmt(v, i in tb.money_cols)), st_cell_r if i in tb.money_cols else st_cell) for i, v in enumerate(row)])
            tot = totals(tb)
            if tot:
                data.append([Paragraph("<b>" + esc(_fmt(v, i in tb.money_cols and v != "")) + "</b>" if v != "" else "", st_cell_r if i in tb.money_cols else st_cell) for i, v in enumerate(tot)])
            if not tb.rows:
                data.append([Paragraph("Nenhum registro no período.", st_note)] + [""] * (len(tb.headers) - 1))
            t = RTable(data, repeatRows=1, colWidths=[avail / len(tb.headers)] * len(tb.headers))
            style = [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(GOLD)),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor(LINE)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
            if tot:
                style.append(("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor(INK)))
            t.setStyle(TableStyle(style))
            block.append(t)
        if s.note:
            block += [Spacer(1, 3), Paragraph(esc(s.note), st_note)]
        story.append(KeepTogether(block) if not s.table or len(s.table.rows) < 15 else block[0])
        if s.table and len(s.table.rows) >= 15:
            story += block[1:]
        story.append(Spacer(1, 4))
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def to_png(r: Report) -> bytes:
    """PNG da primeira página (ideal para recibos e fichas). Usa o poppler (pdftoppm) local."""
    pdf = to_pdf(r)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "doc.pdf"
        p.write_bytes(pdf)
        subprocess.run(["pdftoppm", "-png", "-r", "150", "-singlefile", "-f", "1", "-l", "1", str(p), str(Path(d) / "out")], check=True, timeout=60, capture_output=True)
        return (Path(d) / "out.png").read_bytes()


# ------------------------------------------------------------------ DOCX
def to_docx(r: Report) -> bytes:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt, RGBColor

    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(18)
    style = d.styles["Normal"]
    style.font.name = "Inter"
    style.font.size = Pt(9.5)
    header = sec.header.paragraphs[0]
    logo = ASSETS / "logo-light.png"
    if logo.exists():
        header.add_run().add_picture(str(logo), height=Mm(10))
    header.add_run(f"     {r.company} · emitido em {r.issued_at:%d/%m/%Y %H:%M} por {r.issued_by}").font.size = Pt(8)
    # rodapé com numeração de página (campo PAGE)
    fp = sec.footer.paragraphs[0]
    fp.text = r.footer + "   ·   Página "
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = fp.add_run()
    for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.text = text
        run._r.append(el)
    for p in (fp,):
        for rr in p.runs:
            rr.font.size = Pt(8)
    h = d.add_heading(r.title, level=1)
    for rr in h.runs:
        rr.font.color.rgb = RGBColor(0x0B, 0x11, 0x1C)
    d.add_paragraph(r.subtitle).runs[0].font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    for s in r.sections:
        d.add_heading(s.title, level=2)
        if s.pairs:
            t = d.add_table(rows=0, cols=2)
            t.style = "Light List"
            for k, v in s.pairs:
                cells = t.add_row().cells
                cells[0].text, cells[1].text = k, v
        if s.table:
            tb = s.table
            t = d.add_table(rows=1, cols=len(tb.headers))
            t.style = "Light Grid"
            for i, hname in enumerate(tb.headers):
                t.rows[0].cells[i].text = hname
            rows = tb.rows + ([totals(tb)] if totals(tb) else [])
            for row in rows:
                cells = t.add_row().cells
                for i, v in enumerate(row):
                    cells[i].text = _fmt(v, i in tb.money_cols and v != "") if v != "" else ""
                    if i in tb.money_cols:
                        cells[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if s.note:
            d.add_paragraph(s.note).runs[0].font.size = Pt(8)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ XLSX
def to_xlsx(r: Report) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws0 = wb.active
    ws0.title = "Resumo"
    ws0["A1"] = r.title
    ws0["A1"].font = Font(bold=True, size=14, color="0B111C")
    ws0["A2"] = r.subtitle
    ws0["A3"] = f"Emitido em {r.issued_at:%d/%m/%Y %H:%M} por {r.issued_by} — {r.company}"
    for c in ("A2", "A3"):
        ws0[c].font = Font(color="64748B", size=9)
    row = 5
    head_fill = PatternFill("solid", fgColor="0B111C")
    head_font = Font(bold=True, color="D9B66D")
    thin = Side(style="thin", color="E2E8F0")
    money_fmt = '"R$" #,##0.00;[Red]-"R$" #,##0.00'
    for s in r.sections:
        if s.pairs:
            ws0.cell(row=row, column=1, value=s.title).font = Font(bold=True)
            row += 1
            for k, v in s.pairs:
                ws0.cell(row=row, column=1, value=k).font = Font(color="64748B")
                ws0.cell(row=row, column=2, value=v)
                row += 1
            row += 1
    ws0.column_dimensions["A"].width = 32
    ws0.column_dimensions["B"].width = 50
    used = set()
    for s in r.sections:
        if not s.table:
            continue
        tb = s.table
        name = "".join(ch for ch in tb.title if ch not in "[]:*?/\\")[:28] or "Dados"
        base, n = name, 2
        while name in used:
            name = f"{base[:25]} {n}"
            n += 1
        used.add(name)
        ws = wb.create_sheet(name)
        for i, hname in enumerate(tb.headers, 1):
            c = ws.cell(row=1, column=i, value=hname)
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(vertical="center")
        for ri, data in enumerate(tb.rows, 2):
            for ci, v in enumerate(data, 1):
                if (ci - 1) in tb.money_cols and v not in (None, ""):
                    v = Decimal(str(v))  # openpyxl grava Decimal como número exato
                elif hasattr(v, "isoformat") and not isinstance(v, str):
                    pass
                c = ws.cell(row=ri, column=ci, value=v)
                c.border = Border(bottom=thin)
                if (ci - 1) in tb.money_cols:
                    c.number_format = money_fmt
                elif hasattr(v, "strftime"):
                    c.number_format = "DD/MM/YYYY"
        last = len(tb.rows) + 1
        ws.auto_filter.ref = f"A1:{get_column_letter(len(tb.headers))}{max(last, 1)}"
        ws.freeze_panes = "A2"
        if tb.total_cols and tb.rows:
            tr = last + 1
            ws.cell(row=tr, column=1, value="TOTAL").font = Font(bold=True)
            for c in tb.total_cols:
                col = get_column_letter(c + 1)
                cell = ws.cell(row=tr, column=c + 1, value=f"=SUBTOTAL(9,{col}2:{col}{last})")
                cell.number_format = money_fmt
                cell.font = Font(bold=True)
        for i, hname in enumerate(tb.headers, 1):
            width = max([len(str(hname))] + [len(_fmt(rw[i - 1], (i - 1) in tb.money_cols)) for rw in tb.rows[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 48)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ CSV / JSON
def to_csv(r: Report) -> bytes:
    """CSV no padrão brasileiro do Excel: separador ';', vírgula decimal, UTF-8 com BOM."""
    tables = [s.table for s in r.sections if s.table]
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    for idx, tb in enumerate(tables):
        if len(tables) > 1:
            w.writerow([tb.title])
        w.writerow(tb.headers)
        for row in tb.rows + ([totals(tb)] if totals(tb) else []):
            out = []
            for i, v in enumerate(row):
                if v is None:
                    out.append("")
                elif i in tb.money_cols and v != "":
                    out.append(f"{Decimal(str(v)):.2f}".replace(".", ","))
                elif hasattr(v, "strftime"):
                    out.append(v.strftime("%d/%m/%Y"))
                else:
                    out.append(str(v))
            w.writerow(out)
        if idx < len(tables) - 1:
            w.writerow([])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def to_json(r: Report) -> bytes:
    def default(o):
        if isinstance(o, Decimal):
            return str(o)
        if hasattr(o, "isoformat"):
            return o.isoformat()
        return str(o)

    payload = {"relatorio": r.title, "emitido_em": r.issued_at, "emitido_por": r.issued_by, "empresa": r.company, "dados": r.data}
    return json.dumps(payload, ensure_ascii=False, indent=2, default=default).encode("utf-8")


RENDERERS = {
    "pdf": (to_pdf, "application/pdf"),
    "png": (to_png, "image/png"),
    "docx": (to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "json": (to_json, "application/json"),
}
