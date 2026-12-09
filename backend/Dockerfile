# BCK Finance — imagem única usada por bck-api, bck-worker e bck-backup
# Ubuntu 24.04 LTS: mesmo sistema da VPS recomendada; PostgreSQL client 16 = versão do banco.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    TZ=America/Sao_Paulo PATH=/opt/venv/bin:$PATH

# OCR local (tesseract + português), leitura de PDF/DOC, cliente PostgreSQL (backup/restore),
# age (criptografia de backup) e rclone (cópia externa). Nada disso envia dados para fora sozinho.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-venv tesseract-ocr tesseract-ocr-por poppler-utils antiword \
      postgresql-client age rclone curl ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN useradd --system --uid 10001 --home /app bck \
 && mkdir -p /data /backups \
 && chown -R bck:bck /data /backups \
 && chmod +x /usr/local/bin/docker-entrypoint.sh
USER bck

EXPOSE 8000
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["api"]
