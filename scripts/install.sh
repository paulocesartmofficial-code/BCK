#!/usr/bin/env bash
# Instalação do BCK Finance numa VPS Ubuntu LTS (22.04/24.04) ou no Ubuntu do WSL2 (Windows Server).
# Uso: sudo ./scripts/install.sh
#
# Variáveis opcionais (instalação sem perguntas, ex.: feita por script no Windows):
#   BCK_DOMINIO=bck.exemplo.com.br         domínio público do sistema
#   BCK_PROXY_COMPARTILHADO=rede_docker    80/443 já são de outro Caddy: o BCK entra na rede dele
#   BCK_CHAVE_BACKUP_DESTINO=/caminho.txt  grava a chave privada dos backups nesse arquivo (mova-o para fora do servidor)
#   BCK_SENHAS_INICIAIS_ARQUIVO=/caminho   gera senhas iniciais fortes e grava SÓ nesse arquivo (troca obrigatória no 1º acesso)
source "$(dirname "$0")/lib.sh"

if [[ $EUID -ne 0 ]]; then vermelho "Rode como root: sudo ./scripts/install.sh"; exit 1; fi

titulo "1/7 Pacotes do sistema e Docker"
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -y -q ca-certificates curl gnupg ufw age openssl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
else
  apt-get install -y -q ufw age openssl >/dev/null
  verde "Docker já instalado: $(docker --version)"
fi
# Docker inicia sozinho quando a VPS reinicia; containers voltam pela política unless-stopped
systemctl enable --now docker containerd

titulo "2/7 Firewall (somente SSH, HTTP e HTTPS)"
if em_wsl; then
  amarelo "WSL2 detectado: o firewall e o redirecionamento de portas ficam no Windows (scripts/windows)."
else
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw allow 443/udp >/dev/null
ufw --force enable >/dev/null
ufw status | sed 's/^/  /'
fi
amarelo "O PostgreSQL não publica porta nenhuma: só é acessível pela rede interna do Docker."

titulo "3/7 Swap (evita travamentos por falta de memória em VPS de 2 GB)"
if em_wsl; then
  amarelo "WSL2: a memória e o swap são administrados pelo Windows (.wslconfig)."
elif ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  verde "Swap de 2 GB criado"
else
  verde "Swap já existe"
fi

titulo "4/7 Configuração (deploy/.env)"
if [[ -f "$DEPLOY/.env" ]]; then
  amarelo "deploy/.env já existe — mantido (nenhum segredo foi trocado)."
else
  DOMINIO="${BCK_DOMINIO:-}"
  [[ -z "$DOMINIO" ]] && read -rp "Domínio do sistema (ex.: bck.seudominio.com.br): " DOMINIO
  [[ -z "$DOMINIO" ]] && { vermelho "Domínio é obrigatório para HTTPS válido"; exit 1; }
  cp "$DEPLOY/.env.example" "$DEPLOY/.env"
  sed -i "s|^BCK_DOMAIN=.*|BCK_DOMAIN=$DOMINIO|; s|^BCK_PUBLIC_URL=.*|BCK_PUBLIC_URL=https://$DOMINIO|" "$DEPLOY/.env"
  sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" "$DEPLOY/.env"
  sed -i "s|^JWT_SECRET=.*|JWT_SECRET=$(openssl rand -hex 32)|" "$DEPLOY/.env"
  if [[ -n "${BCK_PROXY_COMPARTILHADO:-}" ]]; then
    printf '\n# Proxy da frente (outro Caddy já dono das portas 80/443)\nBCK_SHARED_PROXY_NETWORK=%s\n' "$BCK_PROXY_COMPARTILHADO" >> "$DEPLOY/.env"
  fi
  chmod 600 "$DEPLOY/.env"
  verde "deploy/.env criado com segredos aleatórios (permissão 600)"
fi

atualizar_compose

titulo "5/7 Chave de criptografia dos backups"
if [[ -z "$(env_valor BACKUP_AGE_RECIPIENT)" ]]; then
  KEYFILE="$DEPLOY/CHAVE-BACKUP-GUARDE-FORA-DA-VPS.txt"
  [[ -n "${BCK_CHAVE_BACKUP_DESTINO:-}" ]] && KEYFILE="$BCK_CHAVE_BACKUP_DESTINO"
  age-keygen -o "$KEYFILE" 2>/dev/null
  chmod 600 "$KEYFILE" 2>/dev/null || true
  PUB=$(grep 'public key:' "$KEYFILE" | awk '{print $4}')
  sed -i "s|^BACKUP_AGE_RECIPIENT=.*|BACKUP_AGE_RECIPIENT=$PUB|" "$DEPLOY/.env"
  if [[ -n "${BCK_CHAVE_BACKUP_DESTINO:-}" ]]; then
    amarelo "Chave PRIVADA dos backups gravada em: $KEYFILE"
    amarelo "Copie esse arquivo para um lugar seguro FORA do servidor e apague-o daqui depois."
  else
  echo
  amarelo "================ CHAVE PRIVADA DOS BACKUPS ================"
  cat "$KEYFILE"
  amarelo "==========================================================="
  amarelo "Copie o conteúdo acima para um lugar SEGURO fora da VPS (gerenciador de senhas,"
  amarelo "pendrive guardado). Sem ela NINGUÉM consegue restaurar os backups — nem você."
  read -rp "Já copiou a chave para fora da VPS? Digite SIM para apagá-la daqui: " OK
  if [[ "$OK" == "SIM" ]]; then
    shred -u "$KEYFILE" 2>/dev/null || rm -f "$KEYFILE"
    verde "Chave privada removida da VPS."
  else
    amarelo "A chave ficou em $KEYFILE. Copie e apague depois: shred -u '$KEYFILE'"
  fi
  fi
fi
mkdir -p "$DEPLOY/backups" "$DEPLOY/rclone"
chown -R 10001:10001 "$DEPLOY/backups"
chmod 700 "$DEPLOY/backups"

titulo "6/7 Construindo e iniciando os serviços"
"${COMPOSE[@]}" build --pull
"${COMPOSE[@]}" up -d
aguardar_saude bck-database 120
aguardar_saude bck-api 240
verde "Serviços no ar."

titulo "7/7 Contas administrativas"
for n in 1 2; do
  U=$(env_valor "BCK_ADMIN${n}_USERNAME")
  [[ -z "$U" ]] && continue
  if "${COMPOSE[@]}" exec -T bck-api python -c "
from sqlalchemy import select
from app.db import SessionLocal
from app.models import User
import sys
with SessionLocal() as db: sys.exit(0 if db.scalar(select(User).where(User.username=='$U')) else 1)"; then
    verde "Administrador '$U' já existe."
    continue
  fi
  if [[ -n "${BCK_SENHAS_INICIAIS_ARQUIVO:-}" ]]; then
    # senha temporária forte (letras maiúsculas/minúsculas + números), gravada só no arquivo indicado
    P1="Bck-$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | head -c 14)-7a"
    printf '%s  senha inicial: %s\n' "$U" "$P1" >> "$BCK_SENHAS_INICIAIS_ARQUIVO"
    chmod 600 "$BCK_SENHAS_INICIAIS_ARQUIVO" 2>/dev/null || true
  else
  while true; do
    read -rsp "Senha INICIAL para '$U' (mín. 10, maiúscula, minúscula e número): " P1; echo
    read -rsp "Repita: " P2; echo
    [[ "$P1" == "$P2" && -n "$P1" ]] && break
    vermelho "As senhas não conferem."
  done
  fi
  # senha passada só por variável de ambiente do processo (não fica em arquivo nem no histórico)
  if "${COMPOSE[@]}" exec -T -e "BCK_ADMIN${n}_PASSWORD=$P1" -e "BCK_ADMIN$((3 - n))_USERNAME=" bck-api python -m app.cli bootstrap; then
    verde "'$U' criado. A troca de senha será exigida no primeiro acesso."
  else
    vermelho "Falha ao criar '$U' (senha fraca?). Rode de novo: sudo ./scripts/install.sh"
  fi
  unset P1 P2
done

DOM=$(env_valor BCK_DOMAIN)
if [[ -n "${BCK_SENHAS_INICIAIS_ARQUIVO:-}" ]]; then
  amarelo "Senhas iniciais gravadas em: $BCK_SENHAS_INICIAIS_ARQUIVO (apague o arquivo depois do primeiro acesso)."
fi
if [[ -n "$(env_valor BCK_SHARED_PROXY_NETWORK)" ]]; then
  amarelo "Modo proxy compartilhado: inclua o BCK no Caddy da frente com scripts/proxy-compartilhado.sh"
fi
echo
verde "Instalação concluída!  Acesse: https://$DOM"
amarelo "Próximos passos: 1) cada administrador entra e troca a senha;  2) ative o 2FA em Configurações;"
amarelo "3) configure a cópia externa dos backups: sudo ./scripts/backup-remote.sh;  4) confira: ./scripts/status.sh"
