#!/usr/bin/env bash
# Inclui o BCK no Caddy que já é dono das portas 80/443 (ex.: o do Imperial na VM Windows/WSL).
# Uso: sudo ./scripts/proxy-compartilhado.sh <Caddyfile do proxy da frente> <container do proxy> <domínio do BCK>
#   ex.: sudo ./scripts/proxy-compartilhado.sh /mnt/c/Users/azureuser/Desktop/Imperial/docker/caddy/Caddyfile imperial-proxy-1 bck.135-237-98-55.sslip.io
#
# Segurança da operação:
#  - faz cópia do Caddyfile (Caddyfile.antes-bck-AAAAMMDD-HHMMSS) antes de mexer;
#  - só ACRESCENTA um bloco novo (não altera os sites existentes);
#  - valida a configuração dentro do container e só então recarrega (sem reiniciar: os outros sites não caem);
#  - se a validação ou a recarga falhar, devolve o arquivo original.
source "$(dirname "$0")/lib.sh"

ARQ="${1:-}"; CONT="${2:-}"; DOM="${3:-}"
if [[ -z "$ARQ" || -z "$CONT" || -z "$DOM" || ! -f "$ARQ" ]]; then
  vermelho "Uso: sudo ./scripts/proxy-compartilhado.sh <Caddyfile> <container> <domínio>"; exit 1
fi
[[ "$DOM" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] || { vermelho "Domínio inválido: '$DOM'"; exit 1; }
docker inspect "$CONT" >/dev/null 2>&1 || { vermelho "Container '$CONT' não encontrado"; exit 1; }
echo "Redes do proxy da frente: $(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$CONT")"

if grep -qE "^[[:space:]]*${DOM//./\\.}[[:space:]]*\{" "$ARQ"; then
  verde "O domínio $DOM já está no Caddyfile. Nada a fazer."; exit 0
fi

COPIA="$ARQ.antes-bck-$(date +%Y%m%d-%H%M%S)"
cp -p "$ARQ" "$COPIA"
verde "Cópia de segurança: $COPIA"

# acrescenta (>>) para manter o mesmo arquivo: o Caddyfile costuma estar montado no container
cat >> "$ARQ" <<BLOCO

# BCK Finance — acrescentado em $(date '+%d/%m/%Y %H:%M') por scripts/proxy-compartilhado.sh
$DOM {
	encode zstd gzip
	reverse_proxy bck-web:80
}
BLOCO

restaurar() {
  vermelho "$1 — devolvendo o Caddyfile original."
  cat "$COPIA" > "$ARQ"
  docker exec "$CONT" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || true
  exit 1
}
docker exec "$CONT" caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || restaurar "Configuração inválida"
docker exec "$CONT" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || restaurar "Falha ao recarregar"
verde "Proxy da frente recarregado com o site $DOM (os outros sites continuaram no ar)."
amarelo "O certificado HTTPS é emitido na primeira visita (pode levar alguns segundos)."
