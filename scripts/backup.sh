#!/usr/bin/env bash
# Backup manual imediato (com teste de restauração e criptografia). Uso: sudo ./scripts/backup.sh
source "$(dirname "$0")/lib.sh"
exigir_env
titulo "Backup manual"
"${COMPOSE[@]}" exec -T bck-backup python -m app.backup_service once manual
echo
echo "Arquivos locais mais recentes:"
ls -lht "$DEPLOY"/backups/*/bck-* 2>/dev/null | grep -v sha256 | head -5
