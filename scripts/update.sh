#!/usr/bin/env bash
# Atualização controlada: backup antes, build, troca só dos serviços alterados, verificação de saúde.
# Uso: sudo ./scripts/update.sh            (usa o código já presente na pasta)
#      sudo ./scripts/update.sh --git      (faz git pull antes)
source "$(dirname "$0")/lib.sh"
exigir_env

if [[ "${1:-}" == "--git" ]]; then
  titulo "Baixando código novo (git pull)"
  git -C "$BCK_ROOT" pull --ff-only
fi
VERSAO_ANTERIOR=$(docker image inspect bck-finance:latest -f '{{.Id}}' 2>/dev/null || true)

titulo "1/4 Backup antes da atualização (obrigatório)"
if ! "${COMPOSE[@]}" exec -T bck-backup python -m app.backup_service once pre_update; then
  vermelho "Backup pré-atualização FALHOU. Atualização cancelada (nada foi alterado)."
  exit 1
fi

titulo "2/4 Construindo nova versão"
[[ -n "$VERSAO_ANTERIOR" ]] && docker tag "$VERSAO_ANTERIOR" bck-finance:anterior
"${COMPOSE[@]}" build

titulo "3/4 Aplicando (só recria o que mudou; banco não é reiniciado)"
"${COMPOSE[@]}" up -d --no-deps bck-api
if ! aguardar_saude bck-api 240; then
  vermelho "Nova versão da API não ficou saudável. Voltando para a versão anterior..."
  if [[ -n "$VERSAO_ANTERIOR" ]]; then
    docker tag bck-finance:anterior bck-finance:latest
    "${COMPOSE[@]}" up -d --no-deps bck-api
  fi
  vermelho "Veja os logs: ./scripts/logs.sh bck-api"
  exit 1
fi
"${COMPOSE[@]}" up -d --no-deps bck-worker bck-backup bck-proxy

titulo "4/4 Conferência"
"$(dirname "$0")/status.sh"
verde "Atualização concluída."
