#!/usr/bin/env bash
# Situação dos serviços, saúde, disco, memória e últimos backups. Uso: ./scripts/status.sh
source "$(dirname "$0")/lib.sh"
exigir_env
DOM=$(env_valor BCK_DOMAIN)

titulo "Containers"
"${COMPOSE[@]}" ps --format "table {{.Service}}\t{{.Status}}"

titulo "Saúde"
H=$("${COMPOSE[@]}" exec -T bck-api curl -fsS http://localhost:8000/health 2>/dev/null || echo "FALHOU")
R=$("${COMPOSE[@]}" exec -T bck-api curl -fsS http://localhost:8000/ready 2>/dev/null || echo "FALHOU")
echo "  /health (interno): $H"
echo "  /ready  (interno): $R"
EXT=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 "https://$DOM/health" || true)
echo "  https://$DOM/health (externo): HTTP $EXT"

titulo "Recursos"
docker stats --no-stream --format "  {{.Name}}: CPU {{.CPUPerc}}  RAM {{.MemUsage}}" $("${COMPOSE[@]}" ps -q)
df -h / | awk 'NR==2 {print "  Disco: usado " $3 " de " $2 " (" $5 ")"}'
free -h | awk '/Mem:/ {print "  Memória da VPS: usada " $3 " de " $2}'

titulo "Últimos backups"
U=$(env_valor POSTGRES_USER); DB=$(env_valor POSTGRES_DB)
"${COMPOSE[@]}" exec -T bck-database psql -U "$U" -d "$DB" -c \
  "SELECT id, kind AS tipo, status, verified AS verificado, to_char(finished_at AT TIME ZONE 'America/Sao_Paulo','DD/MM HH24:MI') AS fim, left(coalesce(offsite_status,''),40) AS externo FROM backups ORDER BY id DESC LIMIT 5" 2>/dev/null || echo "  (sem dados)"
