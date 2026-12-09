# BCK Finance 2.0

Sistema para gestão de clientes, contratos, parcelas e recebimentos, usado por dois administradores (Ricardo/Kiko e Romario), com sincronização em tempo real, backups criptografados e trilha de auditoria completa.

A interface é um **aplicativo web instalável (PWA)**, pensado primeiro para o **iPhone** (Safari › Compartilhar › Adicionar à Tela de Início) e que também funciona em Android, Windows e Mac pelo navegador.

> O app Android nativo da versão 1 (pasta `app/`) foi mantido no repositório só como histórico e **não faz parte** da versão 2.0, por decisão do projeto: os usuários acessam pela web.

## O que tem

| Área | Resumo |
|---|---|
| Acesso | Senha individual (Argon2id), 2FA (TOTP) com códigos de recuperação, bloqueio após tentativas, sessões por aparelho revogáveis, histórico de acessos. Sem cadastro público. |
| Painel | Apenas dados reais: a receber, recebido (com comparação mensal), previsto, em atraso, concedido, fluxo de caixa, próximos vencimentos, estado do servidor e dos backups. Modo privacidade. |
| Clientes | Dados mínimos (LGPD), detecção de duplicidade, consentimento para mensagens registrado, documentos anexos, exportação dos dados do titular. |
| Contratos | Valores em `NUMERIC` (nunca `float`), juros **somente simples**, teto mensal configurável: acima dele o contrato vai para conferência jurídica, sem lembretes nem mensagens. Pagamentos parciais, recibos numerados, estorno com justificativa, contestação, cancelamento auditado, conciliação. |
| Sincronização | WebSocket + recuperação de eventos perdidos, controle de versão (conflito 409), `Idempotency-Key` nos pagamentos: queda de conexão nunca duplica pagamento. |
| Agenda | Horário de Brasília, vencimentos automáticos, compromissos com lembrete e notificações Web Push (com o app fechado). |
| Mensagens | WhatsApp por abertura manual da conversa, modelos com filtro de termos abusivos, consentimento, horário permitido, intervalo mínimo, opção de sair, bloqueio para valores contestados. |
| Importação | PDF, imagens (OCR local Tesseract), DOC/DOCX, XLS/XLSX/XLSM (macros nunca executadas), CSV, JSON. Revisão linha a linha, nada é inventado, original guardado, desfazer por lote. Registros importados ficam **em conferência**, sem cobrança automática. |
| Relatórios | PDF, PNG, DOCX, XLSX, CSV e JSON com a identidade visual. Busca global. |
| Servidor | Docker Compose (api, worker, backup, banco, proxy), HTTPS automático (Caddy), banco sem porta exposta, limites de memória, healthchecks, reinício automático. |
| Backups | Diário + manual + antes de atualização, criptografados (age), restauração de teste automática antes de marcar como válido, cópia externa (rclone), retenção 7/4/6. |

## Estrutura

```
backend/   API FastAPI, modelos, migrações Alembic, worker, serviço de backup, testes (pytest)
web/       PWA (HTML/CSS/JS sem etapa de build), service worker, ícones
deploy/    docker-compose.yml, Caddyfile, .env.example
scripts/   install, update, backup, restore, status, logs, diagnostico, backup-remote
brand/     logo e ícones (SVG/PNG) e geradores
docs/      auditoria, manuais, API e relatório de testes
tests/e2e/ teste ponta a ponta da versão web (Playwright, dados fictícios)
```

## Documentação

- [Instalação na VPS](docs/INSTALACAO_VPS.md) (inclui backup, restauração e atualização)
- [Instalação na VM Windows (WSL2) com proxy compartilhado](docs/INSTALACAO_WINDOWS_WSL.md)
- [Manual do usuário](docs/MANUAL_USUARIO.md)
- [API](docs/API.md) (a documentação interativa fica em `/api/docs` no servidor)
- [Relatório de testes](docs/RELATORIO_TESTES.md)
- [Auditoria do app original](docs/AUDITORIA.md)
- [Andamento do projeto](PROGRESS.md)

## Desenvolvimento rápido

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
# PostgreSQL de teste local (dados fictícios):
export DATABASE_URL=postgresql+psycopg://bck:bck_test_only@localhost/bck_test JWT_SECRET=$(openssl rand -hex 32)
pytest -q
```

Segredos ficam só no `deploy/.env` do servidor (nunca no Git). As senhas iniciais dos administradores são digitadas durante a instalação.
