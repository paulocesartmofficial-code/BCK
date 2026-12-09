#!/usr/bin/env bash
# Gera um relatório de diagnóstico (sem senhas) para suporte. Uso: sudo ./scripts/diagnostico.sh
source "$(dirname "$0")/lib.sh"
exigir_env
OUT="$BCK_ROOT/diagnostico-$(date +%Y%m%d-%H%M).txt"
{
  echo "BCK Finance — diagnóstico $(date -Iseconds)"
  echo; echo "## Sistema"; uname -a; . /etc/os-release && echo "$PRETTY_NAME"; uptime
  echo; echo "## Docker"; docker --version; docker compose version
  systemctl is-enabled docker 2>/dev/null | sed 's/^/docker no boot: /'
  echo; echo "## Containers"; "${COMPOSE[@]}" ps
  echo; echo "## Reinícios por container"
  for c in $("${COMPOSE[@]}" ps -q); do docker inspect -f '{{.Name}} reinícios={{.RestartCount}} estado={{.State.Status}} saúde={{if .State.Health}}{{.State.Health.Status}}{{end}}' "$c"; done
  echo; echo "## Recursos"; free -h; df -h /; docker system df
  echo; echo "## Firewall"; ufw status 2>/dev/null || echo "ufw indisponível"
  echo; echo "## Portas abertas"; ss -tlnp 2>/dev/null | grep -E ':(80|443|5432|8000)\b' || true
  echo; echo "## Configuração (segredos ocultos)"
  sed -E 's/^(POSTGRES_PASSWORD|JWT_SECRET|BCK_ADMIN[0-9]_PASSWORD)=.*/\1=***oculto***/' "$DEPLOY/.env"
  for s in bck-api bck-worker bck-backup bck-proxy bck-database; do
    echo; echo "## Últimas linhas de log: $s"
    "${COMPOSE[@]}" logs --no-color --tail=80 "$s" 2>&1 | sed -E 's/(password|senha|token)=[^ &]*/\1=***/Ig'
  done
} > "$OUT" 2>&1
chmod 600 "$OUT"
verde "Relatório gerado: $OUT"
