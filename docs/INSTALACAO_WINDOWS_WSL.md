# Instalação na VM Windows (WSL2) com proxy compartilhado

Para a VM Windows Server 2025 do Azure, onde o Ubuntu do WSL2 já roda o Docker e as portas 80/443 já pertencem ao Caddy de outro sistema (Imperial). O BCK entra **como mais um site** nesse Caddy, sem publicar porta própria e sem derrubar os outros sites.

```
Internet ──► Windows :80/:443 ──(netsh portproxy)──► WSL :8082/:8443 ──► Caddy do Imperial
                                                                   ├─ imperialmg.ddns.net ─► Imperial
                                                                   ├─ ...outros sites
                                                                   └─ bck.<domínio> ─► bck-web:80 (Caddy interno do BCK)
                                                                                         ├─ /api ─► bck-api
                                                                                         └─ PWA
```

## Requisitos verificados na VM (09/12/2026)

- Windows Server 2025 Datacenter, WSL2 com Ubuntu 24.04 e systemd; Docker ativo dentro do WSL.
- 4 GB de RAM no total (≈1,3 GB livres no WSL). O BCK usa cerca de 350 MB.
- Portas 80/443 já redirecionadas para o Caddy do Imperial (`imperial-proxy-1`).

## Passos (no Ubuntu do WSL, como root)

```bash
git clone -b dev/bck-finance-2 https://github.com/paulocesartmofficial-code/BCK.git /opt/bck
cd /opt/bck
REDE=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' imperial-proxy-1)
BCK_DOMINIO=bck.135-237-98-55.sslip.io \
BCK_PROXY_COMPARTILHADO="$REDE" \
BCK_CHAVE_BACKUP_DESTINO=/mnt/c/Users/azureuser/Desktop/BCK-CHAVE-BACKUP-GUARDE-FORA.txt \
BCK_SENHAS_INICIAIS_ARQUIVO=/mnt/c/Users/azureuser/Desktop/BCK-SENHAS-INICIAIS.txt \
  ./scripts/install.sh
./scripts/proxy-compartilhado.sh /mnt/c/Users/azureuser/Desktop/Imperial/docker/caddy/Caddyfile imperial-proxy-1 bck.135-237-98-55.sslip.io
```

- O código fica no disco do Linux (`/opt/bck`), não em `C:\`, para o banco e os backups terem permissões corretas e bom desempenho.
- `proxy-compartilhado.sh` faz cópia do Caddyfile do Imperial, acrescenta só o bloco do BCK, valida e recarrega sem reiniciar. Se algo falhar, devolve o arquivo original.
- As senhas iniciais e a chave privada dos backups vão para arquivos na Área de Trabalho do Windows. **Mova a chave para fora da VM** (gerenciador de senhas) e apague os dois arquivos depois do primeiro acesso.

## Ligar tudo sozinho no boot (no Windows, PowerShell como administrador)

```powershell
cd C:\Users\azureuser\Desktop\BCK
powershell -ExecutionPolicy Bypass -File .\scripts\windows\registrar-boot.ps1 -TestarAgora
```

Cria a tarefa **BCK-Inicializacao** (roda no boot mesmo sem login, sem guardar senha) que:

1. liga o Ubuntu do WSL e o mantém ligado, e o systemd sobe o Docker, que religa todos os containers (BCK e Imperial);
2. atualiza os redirecionamentos `netsh portproxy` que apontavam para o IP antigo do WSL (o IP muda a cada boot). Regras para outros destinos não são tocadas.

O registro fica em `C:\ProgramData\BCK\boot.log`.

## Domínio

`bck.135-237-98-55.sslip.io` é um domínio gratuito que já aponta para o IP da VM, então o certificado HTTPS é emitido sozinho. Para trocar por outro (ex.: um `.ddns.net`), aponte o novo nome para 135.237.98.55, rode `proxy-compartilhado.sh` com ele e ajuste `BCK_DOMAIN`/`BCK_PUBLIC_URL` em `/opt/bck/deploy/.env`.

## Operação

Os comandos de `docs/INSTALACAO_VPS.md` (status, logs, backup, restauração, atualização) valem iguais, rodados dentro do WSL em `/opt/bck`.
