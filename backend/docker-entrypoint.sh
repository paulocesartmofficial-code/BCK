#!/bin/sh
set -e
case "$1" in
  api)
    # migrações (idempotentes) antes de subir; espera progressiva caso o banco ainda esteja iniciando
    n=0; delay=2
    until alembic upgrade head; do
      n=$((n+1)); [ $n -ge 8 ] && echo "banco indisponível; desistindo (o Docker tentará de novo)" && exit 1
      echo "aguardando banco (tentativa $n, próxima em ${delay}s)"; sleep $delay; delay=$((delay*2))
    done
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 15 --no-server-header
    ;;
  worker) exec python -m app.worker ;;
  backup) exec python -m app.backup_service ;;
  *) exec "$@" ;;
esac
