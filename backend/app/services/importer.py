"""Central de importação do sistema antigo.

Fluxo: arquivo salvo (original preservado + SHA-256) → extração segura → mapeamento de colunas →
análise (inconsistências, duplicidades) → revisão manual → confirmação → registros LEGADOS em conferência.

Garantias:
- Nada é inventado: campo ausente fica vazio; valor que não dá para ler fica só como texto bruto.
- Macros de XLSM nunca são executadas (openpyxl apenas lê os valores das células).
- OCR 100% local (Tesseract). Nenhum dado sai do servidor.
- Importar NÃO cria contrato nem cobrança: cria LegacyRecord com status "pending".
"""
import csv
import io
import json
import logging
import re
import subprocess
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import normalize_name, now_utc, only_digits, valid_cpf
from ..finance import parse_br_money
from ..models import Client, Contract, ImportBatch, ImportFile, ImportRow, LegacyRecord
from .storage import abs_path

log = logging.getLogger("bck.import")

MAX_ROWS_PER_FILE = 20000
MAX_OCR_PAGES = 40

FIELDS = ["name", "phone", "document", "date", "due_date", "original_amount", "paid_amount", "notes", "receipt"]
FIELD_LABELS = {
    "name": "Nome do cliente",
    "phone": "Telefone",
    "document": "Documento (CPF)",
    "date": "Data",
    "due_date": "Vencimento",
    "original_amount": "Valor original",
    "paid_amount": "Valor pago",
    "notes": "Observações",
    "receipt": "Comprovante",
}
SYNONYMS = {
    "name": ["nome completo", "nome do cliente", "cliente", "nome", "devedor", "tomador", "razao social", "favorecido"],
    "phone": ["whatsapp", "telefone", "celular", "fone", "contato", "tel", "cel", "zap"],
    "document": ["cpf/cnpj", "cpf", "cnpj", "documento", "doc", "rg"],
    "due_date": ["data de vencimento", "data vencimento", "vencimento", "venc", "prazo", "data limite"],
    "date": ["data do emprestimo", "data emprestimo", "data contrato", "data inicio", "data de inicio", "data", "emissao", "dt"],
    "paid_amount": ["valor pago", "total pago", "pago", "recebido", "valor recebido", "amortizado", "quitado"],
    "original_amount": ["valor emprestado", "valor original", "valor do emprestimo", "valor total", "principal", "capital", "emprestimo", "valor", "total"],
    "notes": ["observacoes", "observacao", "obs", "descricao", "historico", "anotacoes", "detalhes"],
    "receipt": ["comprovante", "recibo", "n recibo", "numero recibo"],
}

RE_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
RE_PHONE = re.compile(r"(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}")
RE_MONEY = re.compile(r"R\$\s?-?[\d.]+(?:,\d{2})?|\b\d{1,3}(?:\.\d{3})+,\d{2}\b|\b\d+,\d{2}\b")
RE_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b|\b(\d{4})-(\d{2})-(\d{2})\b")


# ============================================================ extração
class Table:
    def __init__(self, source: str, headers: list[str] | None, rows: list[list], method: str):
        self.source, self.headers, self.rows, self.method = source, headers, rows, method


def _cell(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _split_header(rows: list[list]) -> tuple[list[str] | None, list[list]]:
    """Encontra a linha de cabeçalho nas primeiras 15 linhas (a que tiver mais nomes de coluna conhecidos)."""
    best, best_score = None, 0
    for idx, row in enumerate(rows[:15]):
        score = sum(1 for c in row if isinstance(c, str) and guess_field(c))
        if score > best_score:
            best, best_score = idx, score
    if best is None or best_score < 2:
        return None, rows
    headers = [str(c).strip() if c is not None else f"coluna_{i + 1}" for i, c in enumerate(rows[best])]
    return headers, rows[best + 1 :]


def extract_csv(path: Path, name: str) -> list[Table]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=";,\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ";" if text.count(";") > text.count(",") else ","
    rows = [[_cell(c) for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)][:MAX_ROWS_PER_FILE]
    rows = [r for r in rows if any(c for c in r)]
    headers, body = _split_header(rows)
    return [Table(name, headers, body, "tabela")]


def extract_xlsx(path: Path, name: str) -> list[Table]:
    import openpyxl

    # read_only + data_only: lê valores calculados salvos; macros (vbaProject.bin) são ignoradas.
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_vba=False)
    out = []
    try:
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows(values_only=True):
                vals = [_cell(c) for c in r]
                if any(v is not None for v in vals):
                    rows.append(vals)
                if len(rows) >= MAX_ROWS_PER_FILE:
                    break
            if rows:
                headers, body = _split_header(rows)
                out.append(Table(f"{name} › {ws.title}", headers, body, "tabela"))
    finally:
        wb.close()
    return out


def extract_xls(path: Path, name: str) -> list[Table]:
    import xlrd

    book = xlrd.open_workbook(str(path), on_demand=True)
    out = []
    for sh in book.sheets():
        rows = []
        for i in range(min(sh.nrows, MAX_ROWS_PER_FILE)):
            vals = []
            for c in sh.row(i):
                if c.ctype == xlrd.XL_CELL_DATE:
                    vals.append(_cell(xlrd.xldate.xldate_as_datetime(c.value, book.datemode)))
                elif c.ctype == xlrd.XL_CELL_EMPTY:
                    vals.append(None)
                else:
                    vals.append(_cell(c.value))
            if any(v is not None for v in vals):
                rows.append(vals)
        if rows:
            headers, body = _split_header(rows)
            out.append(Table(f"{name} › {sh.name}", headers, body, "tabela"))
    return out


def extract_docx(path: Path, name: str) -> tuple[list[Table], str]:
    import docx

    d = docx.Document(str(path))
    tables = []
    for ti, t in enumerate(d.tables):
        rows = [[_cell(c.text) for c in r.cells] for r in t.rows]
        rows = [r for r in rows if any(r)]
        if rows:
            headers, body = _split_header(rows)
            tables.append(Table(f"{name} › tabela {ti + 1}", headers, body, "tabela"))
    text = "\n".join(p.text for p in d.paragraphs)
    return tables, text


def extract_doc(path: Path) -> str:
    try:
        res = subprocess.run(["antiword", "-m", "UTF-8.txt", str(path)], capture_output=True, timeout=60, check=True)
    except FileNotFoundError as e:
        raise RuntimeError("Leitor de .doc (antiword) não instalado. Converta o arquivo para .docx.") from e
    return res.stdout.decode("utf-8", "replace")


def ocr_image(path: Path) -> str:
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        if im.width < 1500:  # textos pequenos melhoram muito com ampliação
            factor = 1500 / im.width
            im = im.resize((int(im.width * factor), int(im.height * factor)))
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            im.save(tmp.name)
            res = subprocess.run(["tesseract", tmp.name, "stdout", "-l", "por", "--psm", "6"], capture_output=True, timeout=180)
    if res.returncode != 0:
        raise RuntimeError("OCR falhou: " + res.stderr.decode("utf-8", "replace")[:300])
    return res.stdout.decode("utf-8", "replace")


def _pdf_positional_table(page) -> list[list] | None:
    """Reconstrói uma tabela sem bordas: acha a linha de cabeçalho (nomes de coluna conhecidos) e
    distribui as palavras das linhas seguintes pela coluna cujo intervalo contém o centro da frase."""
    words = page.extract_words(x_tolerance=1.5, y_tolerance=3)
    if not words:
        return None
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    def phrases(line):
        line = sorted(line, key=lambda w: w["x0"])
        out = []
        for w in line:
            if out and w["x0"] - out[-1]["x1"] < 6:
                out[-1] = {"text": out[-1]["text"] + " " + w["text"], "x0": out[-1]["x0"], "x1": w["x1"]}
            else:
                out.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"]})
        return out
    header_idx, header = None, None
    for i, ln in enumerate(lines[:40]):
        ph = phrases(ln)
        if sum(1 for p in ph if guess_field(p["text"])) >= 2:
            header_idx, header = i, ph
            break
    if header is None:
        return None
    bounds = [(header[i]["x0"] + header[i - 1]["x1"]) / 2 if i else -1e9 for i in range(len(header))] + [1e9]
    table = [[p["text"] for p in header]]
    for ln in lines[header_idx + 1 :]:
        row = [None] * len(header)
        for p in phrases(ln):
            center = (p["x0"] + p["x1"]) / 2
            col = next(i for i in range(len(header)) if bounds[i] <= center < bounds[i + 1])
            row[col] = p["text"] if row[col] is None else row[col] + " " + p["text"]
        table.append(row)
    return table


def extract_pdf(path: Path, name: str) -> tuple[list[Table], str, str]:
    import pdfplumber

    tables, texts, method = [], [], "texto"
    with pdfplumber.open(str(path)) as pdf:
        pages_without_text = []
        for pi, page in enumerate(pdf.pages):
            found = page.extract_tables() or []
            if not found:  # tabela sem linhas de grade: reconstrói colunas pela posição do cabeçalho
                pos = _pdf_positional_table(page)
                found = [pos] if pos else []
            for ti, t in enumerate(found):
                rows = [[_cell(c) for c in r] for r in t if r and any(r)]
                if rows:
                    headers, body = _split_header(rows)
                    tables.append(Table(f"{name} › pág. {pi + 1} tabela {ti + 1}", headers, body, "tabela"))
            txt = page.extract_text() or ""
            if len(txt.strip()) < 20:
                pages_without_text.append(pi + 1)
            texts.append(txt)
        if pages_without_text:  # PDF digitalizado: OCR local por página
            method = "ocr"
            with tempfile.TemporaryDirectory() as tmpd:
                for pno in pages_without_text[:MAX_OCR_PAGES]:
                    out = Path(tmpd) / f"p{pno}"
                    subprocess.run(["pdftoppm", "-r", "300", "-png", "-f", str(pno), "-l", str(pno), "-singlefile", str(path), str(out)], check=True, timeout=120, capture_output=True)
                    texts.append(ocr_image(out.with_suffix(".png")))
    return tables, "\n".join(texts), method if not tables else ("tabela+ocr" if method == "ocr" else "tabela")


def extract_json(path: Path, name: str) -> list[Table]:
    data = json.loads(path.read_text("utf-8-sig"))
    if isinstance(data, dict):
        # aceita {"clientes": [...]} ou {"clients":[...], "loans":[...]} (exportação do app BCK antigo)
        lists = [(k, v) for k, v in data.items() if isinstance(v, list) and v and isinstance(v[0], dict)]
    elif isinstance(data, list):
        lists = [("registros", data)]
    else:
        lists = []
    out = []
    for key, items in lists:
        headers = []
        for it in items[:MAX_ROWS_PER_FILE]:
            for k in it:
                if k not in headers:
                    headers.append(k)
        rows = [[_cell(it.get(h)) if not isinstance(it.get(h), (dict, list)) else json.dumps(it.get(h), ensure_ascii=False) for h in headers] for it in items[:MAX_ROWS_PER_FILE]]
        out.append(Table(f"{name} › {key}", headers, rows, "tabela"))
    return out


def text_to_table(text: str, source: str, method: str) -> Table | None:
    """Transforma texto livre (PDF/OCR/DOC) em linhas: separa colunas por 2+ espaços, ';', '|' ou tab."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    rows = []
    for ln in lines:
        parts = [p.strip() for p in re.split(r"\s{2,}|\t|;|\|", ln) if p.strip()]
        rows.append(parts)
    multi = [r for r in rows if len(r) >= 3]
    if len(multi) >= 3 and len(multi) >= len(rows) * 0.5:
        headers, body = _split_header(multi)
        return Table(source, headers, body, method)
    # texto corrido: cada linha com algum dado útil vira um registro só com "texto"
    useful = [[ln] for ln in lines if RE_MONEY.search(ln) or RE_CPF.search(ln) or RE_PHONE.search(ln)]
    return Table(source, ["texto"], useful, method) if useful else None


def extract_file(f: ImportFile) -> tuple[list[Table], str]:
    path = abs_path(f.stored_path)
    name = f.original_name
    kind = f.kind
    excerpt = ""
    if kind == "csv":
        tables = extract_csv(path, name)
    elif kind in {"xlsx", "xlsm"}:
        tables = extract_xlsx(path, name)
    elif kind == "xls":
        tables = extract_xls(path, name)
    elif kind == "json":
        tables = extract_json(path, name)
    elif kind == "docx":
        tables, text = extract_docx(path, name)
        excerpt = text[:2000]
        if not tables and (t := text_to_table(text, name, "texto")):
            tables = [t]
    elif kind == "doc":
        text = extract_doc(path)
        excerpt = text[:2000]
        tables = [t] if (t := text_to_table(text, name, "texto")) else []
    elif kind == "pdf":
        tables, text, method = extract_pdf(path, name)
        excerpt = text[:2000]
        if not tables and (t := text_to_table(text, name, method)):
            tables = [t]
    elif kind in {"png", "jpg", "webp"}:
        text = ocr_image(path)
        excerpt = text[:2000]
        tables = [t] if (t := text_to_table(text, name, "ocr")) else []
    else:
        raise RuntimeError(f"tipo não suportado: {kind}")
    return tables, excerpt


# ============================================================ mapeamento e análise
def guess_field(header: str) -> str | None:
    h = normalize_name(str(header)).replace("_", " ").replace("º", "").strip(" :")
    if not h:
        return None
    for field, words in SYNONYMS.items():
        if h in words:
            return field
    for field, words in SYNONYMS.items():
        for w in words:
            if len(w) >= 4 and (h.startswith(w) or f" {w}" in f" {h}"):
                return field
    return None


def build_mapping(headers: list[str] | None) -> dict[int, str]:
    if not headers:
        return {}
    mapping, used = {}, set()
    for i, h in enumerate(headers):
        f = guess_field(h)
        if f and f not in used:
            mapping[i] = f
            used.add(f)
    return mapping


def parse_date_any(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # número serial do Excel
        from datetime import timedelta

        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    m = RE_DATE.search(s)
    if m and m.group(1):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000 if y < 70 else 1900
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    return None


def map_row(headers: list[str] | None, mapping: dict[int, str], row: list) -> tuple[dict, dict]:
    raw = {}
    for i, v in enumerate(row):
        key = headers[i] if headers and i < len(headers) and headers[i] else f"coluna_{i + 1}"
        raw[str(key)] = v if not isinstance(v, Decimal) else str(v)
    m: dict = {f: None for f in FIELDS}
    if mapping:
        for i, f in mapping.items():
            if i < len(row) and row[i] not in (None, ""):
                m[f] = row[i]
    else:
        # sem cabeçalho reconhecido: detecta pelo conteúdo (sempre marcado para revisão)
        text = " ".join(str(c) for c in row if c is not None)
        if (c := RE_CPF.search(text)) and valid_cpf(c.group()):
            m["document"] = c.group()
        if p := RE_PHONE.search(RE_CPF.sub(" ", text)):
            m["phone"] = p.group()
        monies = RE_MONEY.findall(text)
        if monies:
            m["original_amount"] = monies[0]
            if len(monies) > 1:
                m["paid_amount"] = monies[1]
        dates = [x.group() for x in RE_DATE.finditer(text)]
        if dates:
            m["date"] = dates[0]
            if len(dates) > 1:
                m["due_date"] = dates[1]
        name_part = re.split(r"\d|R\$", text, maxsplit=1)[0]
        name_part = re.sub(r"^\s*(cliente|nome|devedor|tomador)\s*[:\-]?\s*", "", name_part, flags=re.I)
        name_part = re.sub(r"\s*\b(cpf|rg|tel|telefone|fone|celular|data|valor)\b.*$", "", name_part, flags=re.I).strip(" -:;,")
        if len(name_part) >= 5 and len(name_part.split()) >= 2:
            m["name"] = name_part[:160]
        m["notes"] = text[:1000]
    return raw, normalize_mapped(m)


def normalize_mapped(m: dict) -> dict:
    out = dict(m)
    for f in ("name", "notes", "receipt"):
        if out.get(f) is not None:
            out[f] = " ".join(str(out[f]).split())[: 1000 if f == "notes" else 160]
    for f in ("original_amount", "paid_amount"):
        rawv = out.get(f)
        out[f + "_raw"] = None if rawv is None else str(rawv)
        val = parse_br_money(rawv)
        out[f] = str(val) if val is not None else None
    for f in ("date", "due_date"):
        rawv = out.get(f)
        out[f + "_raw"] = None if rawv is None else str(rawv)
        out[f] = parse_date_any(rawv)
    for f in ("phone", "document"):
        out[f] = (only_digits(str(out[f])) or None) if out.get(f) is not None else None
    return out


def analyze(db: Session, m: dict, ocr: bool) -> tuple[list[str], str, object]:
    issues = []
    if not m.get("name"):
        issues.append("Nome do cliente ausente")
    if m.get("document") and len(m["document"]) == 11 and not valid_cpf(m["document"]):
        issues.append("CPF inválido")
    if m.get("original_amount_raw") and m.get("original_amount") is None:
        issues.append(f"Valor original ilegível: '{m['original_amount_raw']}'")
    if m.get("paid_amount_raw") and m.get("paid_amount") is None:
        issues.append(f"Valor pago ilegível: '{m['paid_amount_raw']}'")
    if not m.get("original_amount") and not m.get("paid_amount"):
        issues.append("Nenhum valor encontrado")
    if m.get("original_amount") and Decimal(m["original_amount"]) < 0:
        issues.append("Valor original negativo")
    if m.get("original_amount") and m.get("paid_amount") and Decimal(m["paid_amount"]) > Decimal(m["original_amount"]) * 3:
        issues.append("Valor pago muito acima do valor original — conferir")
    for f in ("date", "due_date"):
        if m.get(f + "_raw") and not m.get(f):
            issues.append(f"{FIELD_LABELS[f]} ilegível: '{m[f + '_raw']}'")
    if ocr:
        issues.append("Lido por OCR: confira nome e valores com o documento original")
    dup_client = None
    if m.get("name") or m.get("document") or m.get("phone"):
        conds = []
        if m.get("document") and len(m["document"]) == 11:
            conds.append(Client.cpf == m["document"])
        if m.get("phone") and len(m["phone"]) >= 10:
            ph = m["phone"][-11:]
            conds.append(Client.phone.endswith(ph[-8:]))
        if m.get("name"):
            conds.append(Client.name_search == normalize_name(m["name"]))
        from sqlalchemy import or_

        dup_client = db.scalar(select(Client).where(Client.archived_at.is_(None), or_(*conds)).limit(1)) if conds else None
    blocking = [i for i in issues if not i.startswith("Lido por OCR")]
    if blocking:
        status = "incomplete"
    elif dup_client is not None:
        status = "duplicate"
    else:
        status = "ok"
    return issues, status, dup_client


def _row_fingerprint(m: dict) -> str:
    return "|".join(str(m.get(k) or "") for k in ("name", "document", "original_amount", "paid_amount", "date", "due_date")).lower()


def process_batch(db: Session, batch: ImportBatch) -> None:
    """Extrai e analisa todos os arquivos do lote. Idempotente: apaga linhas anteriores do lote antes."""
    batch.status = "processing"
    db.commit()
    for r in db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id)):
        db.delete(r)
    db.flush()
    counts = {"files": 0, "files_failed": 0, "rows": 0, "ok": 0, "incomplete": 0, "duplicate": 0, "duplicate_in_batch": 0}
    seen: set[str] = set()
    for f in batch.files:
        counts["files"] += 1
        try:
            tables, excerpt = extract_file(f)
            f.text_excerpt = excerpt or None
            f.method = ",".join(sorted({t.method for t in tables})) or "sem dados"
            f.status = "extracted"
            f.error = None if tables else "Nenhum registro identificado no arquivo (verifique se é o arquivo certo)."
        except Exception as e:  # um arquivo ruim não derruba o lote
            log.exception("falha ao extrair %s", f.original_name)
            f.status, f.error = "failed", f"{type(e).__name__}: {e}"[:500]
            counts["files_failed"] += 1
            continue
        for t in tables:
            mapping = build_mapping(t.headers)
            ocr = "ocr" in t.method
            for idx, row in enumerate(t.rows):
                raw, m = map_row(t.headers, mapping, row)
                if not any(m.get(k) for k in ("name", "original_amount", "paid_amount", "document", "phone")):
                    continue  # linha de total/rodapé sem dados úteis
                issues, status, dup = analyze(db, m, ocr)
                fp = _row_fingerprint(m)
                if fp in seen:
                    issues.append("Linha repetida neste lote")
                    if status != "incomplete":
                        status = "duplicate"
                    counts["duplicate_in_batch"] += 1
                seen.add(fp)
                db.add(
                    ImportRow(
                        batch_id=batch.id,
                        file_id=f.id,
                        source_ref=f"{t.source} › linha {idx + 1}"[:120],
                        raw={"_mapping": {str(k): v for k, v in mapping.items()}, **{k: (v if isinstance(v, (str, int, float, type(None))) else str(v)) for k, v in raw.items()}},
                        mapped=m,
                        issues=issues,
                        status=status,
                        duplicate_client_id=dup.id if dup else None,
                    )
                )
                counts["rows"] += 1
                counts[status] = counts.get(status, 0) + 1
    batch.summary = counts
    batch.status = "review"
    db.commit()


def reanalyze_row(db: Session, row: ImportRow, new_mapped: dict) -> None:
    m = normalize_mapped({f: new_mapped.get(f) for f in FIELDS})
    ocr = any("OCR" in i for i in (row.issues or []))
    issues, status, dup = analyze(db, m, ocr)
    row.mapped, row.issues, row.status = m, issues, status
    row.duplicate_client_id = dup.id if dup else None


def commit_batch(db: Session, batch: ImportBatch, user_id: int) -> dict:
    """Cria clientes (quando não existirem) e registros legados EM CONFERÊNCIA para as linhas aprovadas."""
    rows = list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id, ImportRow.status == "approved").order_by(ImportRow.id)))
    created_clients, linked_clients, legacy = 0, 0, 0
    cache: dict[str, Client] = {}
    for r in rows:
        m = r.mapped
        client = None
        if r.duplicate_client_id:
            client = db.get(Client, r.duplicate_client_id)
            linked_clients += 1
        elif m.get("name"):
            key = normalize_name(m["name"]) + "|" + (m.get("document") or "")
            client = cache.get(key)
            if client is None:
                cpf = m.get("document") if m.get("document") and valid_cpf(m["document"]) else None
                if cpf and db.scalar(select(Client).where(Client.cpf == cpf, Client.archived_at.is_(None))):
                    cpf = None  # nunca sobrescreve/duplica CPF: vínculo deve ser feito manualmente
                client = Client(
                    full_name=m["name"],
                    name_search=normalize_name(m["name"]),
                    cpf=cpf,
                    phone=m.get("phone") if m.get("phone") and 10 <= len(m["phone"]) <= 13 else None,
                    whatsapp=None,  # sem consentimento comprovado: não habilita mensagens
                    notes=f"Importado de: {r.source_ref}",
                    origin="import",
                    import_batch_id=batch.id,
                    created_by=user_id,
                    updated_by=user_id,
                )
                db.add(client)
                db.flush()
                cache[key] = client
                r.created_client_id = client.id
                created_clients += 1
        rec = LegacyRecord(
            import_batch_id=batch.id,
            client_id=client.id if client else None,
            source_ref=r.source_ref,
            client_name_raw=m.get("name"),
            phone_raw=m.get("phone"),
            document_raw=m.get("document"),
            date_raw=m.get("date_raw"),
            due_date_raw=m.get("due_date_raw"),
            original_amount=Decimal(m["original_amount"]) if m.get("original_amount") else None,
            paid_amount=Decimal(m["paid_amount"]) if m.get("paid_amount") else None,
            amount_raw=m.get("original_amount_raw"),
            paid_raw=m.get("paid_amount_raw"),
            notes=m.get("notes"),
            raw=r.raw,
            review_status="pending",
        )
        db.add(rec)
        db.flush()
        r.legacy_record_id = rec.id
        r.status = "imported"
        legacy += 1
    batch.status = "committed"
    batch.committed_at = now_utc()
    batch.committed_by = user_id
    report = {
        "approved_rows": len(rows),
        "clients_created": created_clients,
        "clients_linked": linked_clients,
        "legacy_records": legacy,
        "not_imported": db.query(ImportRow).filter(ImportRow.batch_id == batch.id, ImportRow.status != "imported").count(),
    }
    batch.summary = {**(batch.summary or {}), "commit": report}
    return report


def revert_batch(db: Session, batch: ImportBatch, user_id: int, reason: str) -> dict:
    """Desfaz o lote arquivando (não apagando) o que ele criou. Clientes que já ganharam contrato
    manual depois da importação são mantidos e listados no relatório."""
    archived_legacy, archived_clients, kept = 0, 0, []
    for rec in db.scalars(select(LegacyRecord).where(LegacyRecord.import_batch_id == batch.id, LegacyRecord.archived_at.is_(None))):
        if rec.review_status == "converted":
            kept.append(f"registro {rec.source_ref} já convertido em contrato")
            continue
        rec.archived_at = now_utc()
        rec.archived_reason = f"Importação desfeita: {reason}"
        archived_legacy += 1
    for c in db.scalars(select(Client).where(Client.import_batch_id == batch.id, Client.archived_at.is_(None))):
        has_contract = db.scalar(select(Contract.id).where(Contract.client_id == c.id).limit(1))
        if has_contract:
            kept.append(f"cliente {c.full_name} possui contrato e foi mantido")
            continue
        c.archived_at = now_utc()
        c.archived_reason = f"Importação desfeita: {reason}"
        c.version += 1
        archived_clients += 1
    batch.status = "reverted"
    batch.reverted_at = now_utc()
    batch.reverted_by = user_id
    batch.revert_reason = reason
    report = {"legacy_archived": archived_legacy, "clients_archived": archived_clients, "kept": kept}
    batch.summary = {**(batch.summary or {}), "revert": report}
    return report
