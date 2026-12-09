# PROGRESS — BCK Finance 2.0

Atualizado em 09/12/2026. Branch de trabalho: `dev/bck-finance-2`. A `main` original não foi alterada; a tag `backup/original-main-2026-12-09` aponta para o estado original (5d4d739).

## Decisões de escopo

- **App Android nativo fora da versão 2.0** (pedido do projeto em 09/12: o usuário usa iPhone). A interface é a PWA web, otimizada para iPhone. A pasta `app/` ficou como histórico.
- WhatsApp por abertura manual da conversa (gratuito); Cloud API oficial não implementada.
- Sem Redis: a sincronização usa a tabela `change_events` + WebSocket, suficiente para dois administradores numa VPS de 2 GB.
- **Pendente de decisão**: o servidor vai rodar numa VPS Linux (scripts prontos) ou na VM Windows do Azure onde está a pasta do projeto.

## Situação por área

| Área | Situação | Evidência |
|---|---|---|
| Auditoria do app original e revisão de segredos no histórico | ✅ concluído | `docs/AUDITORIA.md` (nenhuma credencial real exposta) |
| Identidade visual (logo SVG/PNG, ícones, favicon, splash) | ✅ concluído | `brand/`, `web/icons/` |
| Backend (auth, 2FA, clientes, contratos, pagamentos, agenda, mensagens, importação, exportação, sincronização, auditoria) | ✅ concluído | 73 testes passando |
| Migrações Alembic | ✅ 0001 + 0002 | upgrade/downgrade/`alembic check` OK |
| Notificações Web Push (iPhone/PWA) | ✅ implementado e testado em código | entrega real só confirmável num iPhone |
| Infraestrutura Docker/Caddy/HTTPS/firewall/limites/logs | ✅ concluído | T1–T7 no relatório |
| Backups criptografados com restauração verificada, retenção e cópia externa | ✅ concluído | T6/T7; cópia externa depende da conta do usuário |
| Scripts install/update/backup/restore/status/logs/diagnóstico | ✅ concluído | `scripts/` |
| Versão web PWA (todas as telas) | ✅ concluído | teste ponta a ponta com 2 administradores |
| Documentação PT-BR (instalação, usuário, API, testes) | ✅ concluído | `docs/` |
| Instalação na VPS de produção | ⏳ aguardando decisão Linux × Windows e acesso ao servidor | — |
| Teste num iPhone real (instalação e notificações) | ⏳ depende do usuário | — |

## Não testado neste ambiente

Reboot real da VPS, certificado Let's Encrypt real, entrega Apple Push num iPhone, Safari real, envio rclone para um provedor. Detalhes em `docs/RELATORIO_TESTES.md`.

## Próximos passos sugeridos

1. Definir o servidor (Linux recomendado) e rodar `sudo ./scripts/install.sh`.
2. Cada administrador troca a senha, ativa 2FA e instala o app no iPhone.
3. Configurar a cópia externa dos backups e fazer um teste de restauração.
4. Confirmar o teto de juros com advogado e ajustar `LEGAL_MAX_MONTHLY_RATE`.
5. Importar os dados antigos pela Central de Importação e conferir cada registro.
