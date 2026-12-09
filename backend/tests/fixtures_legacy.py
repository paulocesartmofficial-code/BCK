"""Gera arquivos FICTÍCIOS no formato de um "sistema antigo" para testar a importação."""
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HEAD = ["Nome do Cliente", "CPF", "Telefone", "Data", "Vencimento", "Valor Emprestado", "Valor Pago", "Obs"]
ROWS = [
    ["Carlos Eduardo Teste", "529.982.247-25", "(35) 98877-1100", "05/01/2025", "05/02/2025", "R$ 1.500,00", "R$ 500,00", "pagou entrada"],
    ["Beatriz Fictícia Souza", "", "35 9 9123-4567", "10/02/2025", "10/03/2025", "2.000,00", "0", ""],
    ["", "", "", "", "", "R$ 300,00", "", "linha sem nome"],
    ["Carlos Eduardo Teste", "529.982.247-25", "(35) 98877-1100", "05/01/2025", "05/02/2025", "R$ 1.500,00", "R$ 500,00", "pagou entrada"],
    ["Diego Valor Ilegível", "", "35988001122", "1/13/2025", "", "mil reais", "", ""],
]
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def csv_bytes():
    out = io.StringIO()
    out.write(";".join(HEAD) + "\n")
    for r in ROWS:
        out.write(";".join(r) + "\n")
    return out.getvalue().encode("cp1252")  # sistemas antigos costumam exportar em ANSI


def xlsx_bytes(macro=False):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Clientes"
    ws.append(["RELATÓRIO DO SISTEMA ANTIGO"])
    ws.append([])
    ws.append(HEAD)
    for r in ROWS:
        r = list(r)
        if r[5] == "R$ 1.500,00":
            r[5] = 1500.0  # célula numérica
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    if not macro:
        return buf.getvalue()
    # injeta um vbaProject.bin (macro) para simular .xlsm: a importação deve ler os dados e IGNORAR a macro
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(b"</Types>", b'<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>')
            z.writestr(item, data)
        z.writestr("xl/vbaProject.bin", b"Attribute VB_Name = \"Module1\"\nSub Auto_Open()\nShell \"calc.exe\"\nEnd Sub\n")
    return out.getvalue()


def xls_bytes():
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Antigo")
    for c, h in enumerate(HEAD):
        ws.write(0, c, h)
    for r, row in enumerate(ROWS, 1):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docx_bytes():
    import docx

    d = docx.Document()
    d.add_paragraph("Relatório de clientes — sistema anterior")
    t = d.add_table(rows=1, cols=len(HEAD))
    for i, h in enumerate(HEAD):
        t.rows[0].cells[i].text = h
    for r in ROWS:
        cells = t.add_row().cells
        for i, v in enumerate(r):
            cells[i].text = v
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def doc_bytes(tmp: Path):
    """Converte o DOCX em .doc (Word 97) com o LibreOffice, se instalado."""
    if not shutil.which("soffice"):
        return None
    src = tmp / "legado.docx"
    src.write_bytes(docx_bytes())
    subprocess.run(["soffice", "--headless", "--convert-to", "doc", "--outdir", str(tmp), str(src)], capture_output=True, timeout=120)
    out = tmp / "legado.doc"
    return out.read_bytes() if out.exists() else None


def pdf_text_bytes():
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Table

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4))
    doc.build([Table([HEAD] + ROWS)])
    return buf.getvalue()


def text_image(lines: list[str]) -> Image.Image:
    font = ImageFont.truetype(FONT, 34)
    width = 80 + int(max(font.getlength(ln) for ln in lines))
    img = Image.new("RGB", (width, 90 + 60 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((40, 40 + 60 * i), ln, fill="black", font=font)
    return img


OCR_LINES = [
    "Cliente: Fernanda Ocr Teste   CPF 529.982.247-25",
    "Telefone (35) 99876-5432   Data 12/03/2025",
    "Valor R$ 750,00   Pago R$ 250,00",
]


def png_bytes():
    buf = io.BytesIO()
    text_image([" ".join(OCR_LINES)]).save(buf, "PNG")
    return buf.getvalue()


def jpg_bytes():
    buf = io.BytesIO()
    text_image([" ".join(OCR_LINES)]).save(buf, "JPEG", quality=92)
    return buf.getvalue()


def pdf_scanned_bytes():
    """PDF só com imagem (sem texto) — força o caminho de OCR."""
    buf = io.BytesIO()
    text_image([" ".join(OCR_LINES)]).save(buf, "PDF", resolution=150)
    return buf.getvalue()


def json_bytes():
    return json.dumps({"clients": [{"fullName": "Gabriel App Antigo", "phone": "35988776655", "cpf": "", "notes": "veio do app BCK antigo"}],
                       "loans": [{"clientName": "Gabriel App Antigo", "loanAmount": 800.0, "loanDate": "2025-04-01"}]}).encode()
