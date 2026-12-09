"""Armazenamento seguro de arquivos enviados.

- Tipo verificado pelo conteúdo (assinatura/"magic bytes"), não pela extensão informada.
- Nome no disco é aleatório (UUID); o nome original fica só no banco.
- Tamanho limitado (MAX_UPLOAD_MB). Arquivos nunca são executados nem servidos inline.
"""
import hashlib
import os
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

from ..config import get_settings

KIND_MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "xls": "application/vnd.ms-excel",
    "csv": "text/csv",
    "json": "application/json",
}


def sniff(head: bytes, filename: str) -> str | None:
    """Descobre o tipo real do arquivo. Retorna None se não for um tipo aceito."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):  # OLE2: .doc ou .xls antigos
        return "xls" if ext == "xls" else "doc" if ext == "doc" else None
    if head.startswith(b"PK\x03\x04"):
        return ext if ext in {"docx", "xlsx", "xlsm"} else None  # confirmado depois por zip_kind()
    if ext in {"csv", "json", "txt"}:
        try:
            head.decode("utf-8")
        except UnicodeDecodeError:
            try:
                head.decode("latin-1")
            except UnicodeDecodeError:
                return None
        if b"\x00" in head:
            return None
        return "csv" if ext in {"csv", "txt"} else "json"
    return None


def zip_kind(path: Path) -> str | None:
    """Confere a estrutura interna de arquivos Office (evita ZIP disfarçado / zip bomb)."""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            total = sum(i.file_size for i in z.infolist())
            if total > 200 * 1024 * 1024 or len(names) > 5000:
                return None
            if "word/document.xml" in names:
                return "docx"
            if "xl/workbook.xml" in names:
                return "xlsm" if "xl/vbaProject.bin" in names else "xlsx"
    except zipfile.BadZipFile:
        return None
    return None


def safe_name(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in "._- " else "_" for c in (name or "arquivo"))
    return keep.strip()[:200] or "arquivo"


async def save_upload(upload: UploadFile, subdir: str, allowed: set[str]) -> dict:
    s = get_settings()
    max_bytes = s.max_upload_mb * 1024 * 1024
    folder = Path(s.data_dir) / subdir / datetime.now().strftime("%Y/%m")
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{uuid.uuid4().hex}.part"
    sha = hashlib.sha256()
    size = 0
    head = b""
    try:
        with open(tmp, "wb") as f:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Arquivo maior que {s.max_upload_mb} MB")
                if len(head) < 64:
                    head += chunk[: 64 - len(head)]
                sha.update(chunk)
                f.write(chunk)
        if size == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Arquivo vazio")
        kind = sniff(head, upload.filename or "")
        if kind in {"docx", "xlsx", "xlsm"}:
            kind = zip_kind(tmp)
        if kind is None or kind not in allowed:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"Tipo de arquivo não aceito ({safe_name(upload.filename or '')}). Aceitos: {', '.join(sorted(allowed))}",
            )
        final = folder / f"{uuid.uuid4().hex}.{kind}"
        os.replace(tmp, final)
        os.chmod(final, 0o640)
        return {
            "kind": kind,
            "mime": KIND_MIME.get(kind, "application/octet-stream"),
            "size": size,
            "sha256": sha.hexdigest(),
            "stored_path": str(final.relative_to(s.data_dir)),
            "filename": safe_name(upload.filename or f"arquivo.{kind}"),
        }
    finally:
        if tmp.exists():
            tmp.unlink()


def abs_path(stored_path: str) -> Path:
    base = Path(get_settings().data_dir).resolve()
    p = (base / stored_path).resolve()
    if base not in p.parents:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Caminho inválido")
    return p
