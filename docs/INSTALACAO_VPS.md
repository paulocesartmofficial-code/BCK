# Instalação do BCK Finance numa VPS

Este guia serve para uma VPS **Ubuntu 22.04 ou 24.04** com pelo menos **2 GB de RAM e 2 vCPU** (testado nessa configuração: os cinco serviços somam cerca de 350 MB em uso normal). Tudo usado é gratuito e de código aberto.

## 1. Antes de começar

1. **Domínio**: crie um registro DNS do tipo `A` (por exemplo `bck.seudominio.com.br`) apontando para o IP público da VPS. O certificado HTTPS (Let's Encrypt) é emitido sozinho pelo Caddy, mas só funciona com domínio apontado e com as portas 80 e 443 abertas no painel do provedor.
2. **Acesso SSH** à VPS com um usuário que tenha `sudo`.
3. **Um lugar seguro fora da VPS** para guardar a chave privada dos backups (gerenciador de senhas ou pendrive guardado).

## 2. Instalação

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/paulocesartmofficial-code/BCK.git /opt/bck
cd /opt/bck
sudo ./scripts/install.sh
```

O instalador faz, em ordem:

1. instala Docker e ativa o início automático no boot;
2. liga o firewall (`ufw`) liberando só SSH, 80 e 443 (o PostgreSQL não publica porta nenhuma);
3. cria 2 GB de swap se não houver;
4. pergunta o domínio e gera `deploy/.env` com senhas aleatórias (permissão 600);
5. gera a chave de criptografia dos backups e **mostra a chave privada uma única vez**: copie para fora da VPS e digite `SIM` para apagá-la do servidor;
6. constrói e inicia os containers e espera ficarem saudáveis;
7. pede a **senha inicial** de `kiko` e de `romario` (digitada na hora, não fica gravada em arquivo). No primeiro login cada um é obrigado a trocar a senha.

Depois:

- cada administrador entra em `https://SEU_DOMINIO`, troca a senha e ativa o **2FA** em Configurações › Segurança;
- configure a cópia externa dos backups (passo 4 abaixo);
- confira tudo com `./scripts/status.sh`.

## 3. Instalar no iPhone

1. Abra `https://SEU_DOMINIO` no **Safari**.
2. Toque em **Compartilhar** › **Adicionar à Tela de Início**.
3. Abra pelo ícone, entre e vá em Configurações › Notificações › **Ativar neste aparelho** (exige iOS 16.4 ou mais recente; no iPhone, notificações só funcionam com o app instalado na Tela de Início).

## 4. Backups

- **Automático**: todo dia às 03h (horário de Brasília), configurável por `BACKUP_HOUR`.
- **Manual**: `sudo ./scripts/backup.sh` ou o botão em Configurações › Backups.
- **Antes de atualizar**: o `update.sh` faz um backup e só continua se ele for válido.

Cada backup contém o banco (`pg_dump`) e os arquivos enviados, com manifesto e SHA-256, e é **criptografado com age**. Antes de ser marcado como válido, o serviço restaura o dump num banco temporário separado e confere a contagem de registros de cada tabela. Retenção: 7 diários, 4 semanais, 6 mensais, 10 manuais e 5 de antes de atualização.

### Cópia fora da VPS (obrigatória)

Um backup que fica só na própria VPS se perde junto com ela. Configure um destino externo com:

```bash
sudo ./scripts/backup-remote.sh
```

O assistente do rclone aceita Google Drive (15 GB grátis), OneDrive, Backblaze B2 (10 GB grátis), S3 ou outra máquina via SFTP. Os arquivos já saem criptografados: o provedor não consegue ler os dados. Enquanto isso não estiver configurado, o painel e a tela de Backups mostram o aviso "Cópia externa: não configurada".

### Restaurar

```bash
sudo ./scripts/restore.sh deploy/backups/daily/bck-daily-AAAAMMDD-HHMMSS.tar.age /caminho/da/chave-privada.txt
```

O script faz um backup de segurança do estado atual, para os serviços que escrevem dados, restaura banco e arquivos, confere as contagens com o manifesto e religa tudo. Se algo falhar no meio, os serviços são religados automaticamente. Para restaurar a partir da cópia externa, baixe o arquivo com `rclone copy` para a VPS (ou para uma VPS nova já instalada) e rode o mesmo comando.

**Teste a restauração periodicamente** (por exemplo, uma vez por mês numa VPS de teste): backup só é confiável depois de restaurado com sucesso.

## 5. Atualizar

```bash
cd /opt/bck
sudo ./scripts/update.sh --git
```

Faz backup, baixa o código, reconstrói a imagem, aplica as migrações do banco e confere a saúde. Se a API não ficar saudável, volta para a imagem anterior. Se a atualização tiver alterado a estrutura do banco e a versão anterior não funcionar com ela, restaure o backup feito no início da atualização (tipo `pre_update`).

## 6. Operação do dia a dia

| Comando | Para quê |
|---|---|
| `./scripts/status.sh` | situação dos containers, saúde, disco, memória e últimos backups |
| `./scripts/logs.sh bck-api` | logs em tempo real de um serviço (`bck-api`, `bck-worker`, `bck-backup`, `bck-database`, `bck-proxy`) |
| `sudo ./scripts/diagnostico.sh` | relatório para suporte, sem senhas |
| `sudo ./scripts/backup.sh` | backup imediato |

### Recuperação de acesso (no servidor)

```bash
cd /opt/bck/deploy
docker compose exec bck-api python -m app.cli reset-password kiko   # senha temporária, troca obrigatória
docker compose exec bck-api python -m app.cli unlock romario        # desbloqueia após tentativas erradas
docker compose exec bck-api python -m app.cli disable-2fa kiko      # se perdeu o autenticador e os códigos
```

Pelo próprio sistema, um administrador também pode definir uma senha temporária para o outro (Configurações › Administradores).

## 7. Funcionamento 24/7

- Todos os containers usam `restart: unless-stopped` e healthcheck; o Docker inicia com o sistema, então após um reboot da VPS tudo volta sozinho.
- Se o banco cair, a API continua respondendo `/health`, marca `/ready` como indisponível e reconecta sozinha quando o banco volta.
- O worker e o backup tentam de novo com espera progressiva em caso de erro e encerram de forma limpa ao receber `docker stop`.
- Dados ficam em volumes Docker (`pgdata`, `appdata`) e na pasta `deploy/backups`: reiniciar ou recriar containers não apaga nada. **Nunca rode `docker compose down -v`**: o `-v` apaga os volumes.
- Logs com rotação (10 MB × 5 arquivos por serviço).

## 8. Configurações importantes (`deploy/.env`)

| Variável | Padrão | Observação |
|---|---|---|
| `LEGAL_MAX_MONTHLY_RATE` | `1.00` | teto de juros simples mensais (%). Acima disso o contrato vai para conferência jurídica. **Confirme o limite aplicável com um advogado.** |
| `MSG_QUIET_START_HOUR` / `MSG_QUIET_END_HOUR` | `20` / `8` | janela em que o sistema não prepara mensagens (domingos também bloqueados) |
| `MSG_MIN_INTERVAL_HOURS` | `72` | intervalo mínimo entre mensagens ao mesmo cliente |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCK_MINUTES` | `5` / `15` | bloqueio por tentativas erradas |
| `BACKUP_AGE_RECIPIENT` | gerado | chave **pública** de criptografia dos backups |
| `BACKUP_RCLONE_REMOTE` | vazio | destino externo (ex.: `gdrive:bck-backups`) |
| `JWT_SECRET` | gerado | trocar encerra todas as sessões e exige reconfigurar o 2FA |

Depois de editar o `.env`: `cd deploy && docker compose up -d`.

## 9. Segurança

- HTTPS obrigatório com HSTS, CSP restrita, sem iframes.
- Banco só na rede interna do Docker (`internal: true`).
- Senhas com Argon2id; tokens de acesso de 15 minutos; tokens de renovação rotacionados e revogáveis; 2FA cifrado no banco.
- Limite de tentativas no login e nas rotas sensíveis; uploads validados pelo conteúdo real do arquivo.
- Toda alteração fica na auditoria com antes/depois, autor, IP e justificativa quando exigida.
- O `.env`, backups, chaves e documentos nunca vão para o GitHub (`.gitignore`).
