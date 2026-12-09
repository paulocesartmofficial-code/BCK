#!/usr/bin/env bash
# Logs em tempo real. Uso: ./scripts/logs.sh [bck-api|bck-worker|bck-backup|bck-database|bck-proxy]
source "$(dirname "$0")/lib.sh"
exigir_env
"${COMPOSE[@]}" logs -f --tail=200 "$@"
