#!/usr/bin/env bash
# Funções compartilhadas pelos scripts do BCK Finance.
set -euo pipefail

BCK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY="$BCK_ROOT/deploy"
COMPOSE=(docker compose --project-directory "$DEPLOY" -f "$DEPLOY/docker-compose.yml")
# Modo "proxy compartilhado" (portas 80/443 já pertencem a outro Caddy, ex.: VM Windows/WSL)
atualizar_compose() {
  if [[ -f "$DEPLOY/.env" ]] && grep -qE '^BCK_SHARED_PROXY_NETWORK=.+' "$DEPLOY/.env" && [[ " ${COMPOSE[*]} " != *shared-proxy* ]]; then
    COMPOSE+=(-f "$DEPLOY/docker-compose.shared-proxy.yml")
  fi
}
atualizar_compose
em_wsl() { grep -qi microsoft /proc/version 2>/dev/null; }

verde() { printf '\033[32m%s\033[0m\n' "$*"; }
amarelo() { printf '\033[33m%s\033[0m\n' "$*"; }
vermelho() { printf '\033[31m%s\033[0m\n' "$*" >&2; }
titulo() { printf '\n\033[1;33m== %s ==\033[0m\n' "$*"; }

exigir_env() {
  if [[ ! -f "$DEPLOY/.env" ]]; then
    vermelho "Arquivo deploy/.env não encontrado. Rode primeiro: sudo ./scripts/install.sh"
    exit 1
  fi
}

env_valor() { grep -E "^$1=" "$DEPLOY/.env" | tail -1 | cut -d= -f2-; }

aguardar_saude() {
  local servico="$1" limite="${2:-180}" t=0
  while (( t < limite )); do
    local st
    st=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$("${COMPOSE[@]}" ps -q "$servico")" 2>/dev/null || echo "?")
    if [[ "$st" == "healthy" || "$st" == "running" && "$servico" != "bck-api" && "$servico" != "bck-database" ]]; then
      return 0
    fi
    sleep 3; t=$((t + 3))
  done
  vermelho "$servico não ficou saudável em ${limite}s"
  return 1
}
