#!/usr/bin/env bash
# Configura a cópia EXTERNA dos backups com rclone (Google Drive, OneDrive, Backblaze B2, S3, outra VPS via SFTP...).
# Uso: sudo ./scripts/backup-remote.sh
source "$(dirname "$0")/lib.sh"
exigir_env
command -v rclone >/dev/null || { apt-get install -y -q rclone; }
mkdir -p "$DEPLOY/rclone"
amarelo "Vamos criar um destino externo no rclone. Sugestões gratuitas/baratas:"
echo "  - Google Drive (15 GB grátis)   - OneDrive   - Backblaze B2 (10 GB grátis)   - outra máquina via SFTP"
echo "Os backups já saem CRIPTOGRAFADOS da VPS: o provedor externo não consegue ler os dados."
read -rp "Pressione ENTER para abrir o assistente do rclone..."
RCLONE_CONFIG="$DEPLOY/rclone/rclone.conf" rclone config
NOMES=$(RCLONE_CONFIG="$DEPLOY/rclone/rclone.conf" rclone listremotes)
echo "Destinos configurados: $NOMES"
read -rp "Nome do destino a usar (ex.: gdrive): " NOME
read -rp "Pasta dentro do destino [bck-backups]: " PASTA
PASTA=${PASTA:-bck-backups}
REMOTE="${NOME%:}:$PASTA"
RCLONE_CONFIG="$DEPLOY/rclone/rclone.conf" rclone mkdir "$REMOTE"
sed -i "s|^BACKUP_RCLONE_REMOTE=.*|BACKUP_RCLONE_REMOTE=$REMOTE|" "$DEPLOY/.env"
chown -R 10001:10001 "$DEPLOY/rclone"; chmod 700 "$DEPLOY/rclone"; chmod 600 "$DEPLOY/rclone/rclone.conf"
"${COMPOSE[@]}" up -d --no-deps bck-backup
verde "Destino configurado: $REMOTE. Testando com um backup manual..."
"$(dirname "$0")/backup.sh"
