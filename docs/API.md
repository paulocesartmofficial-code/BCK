# API do BCK Finance 2.0

A documentação interativa (OpenAPI/Swagger) fica em `https://SEU_DOMINIO/api/docs` e o esquema em `/api/openapi.json`. Este arquivo é um resumo gerado a partir desse esquema.

## Convenções

- **Autenticação**: `POST /api/auth/login` devolve `access_token` (JWT, 15 min) e `refresh_token` (opaco, rotacionado a cada `POST /api/auth/refresh`). Envie `Authorization: Bearer <access_token>`. Com 2FA ativo, o login devolve `mfa_required` e um `mfa_token` de 5 minutos para `POST /api/auth/mfa`.
- Todas as rotas de dados exigem perfil ADMIN e senha inicial já trocada (`403 password_change_required`).
- **Dinheiro** trafega como texto decimal (`"1234.50"`), nunca número de ponto flutuante.
- **Concorrência**: edições enviam `version`; versão desatualizada → `409 conflict`; ausente → `428`.
- **Idempotência**: `POST /api/contracts` e `POST /api/contracts/{id}/payments` exigem o cabeçalho `Idempotency-Key`. Repetir a mesma chave devolve o mesmo registro (sem duplicar).
- **Erros**: `{"detail": "mensagem"}` ou `{"detail": {"code": "...", "message": "..."}}`, sempre em português.
- **Sincronização**: WebSocket em `/api/sync/ws` (o token vai na primeira mensagem: `{"token": "..."}`; o servidor responde `hello` e depois envia `changes`). Após reconectar, `GET /api/sync/changes?since=<último id>` traz o que foi perdido.
- **Datas e horas**: datas `AAAA-MM-DD`; horários com fuso, e horários sem fuso são interpretados como America/Sao_Paulo.
- **Limites**: tentativas de login e rotas sensíveis têm limite por IP (`429`).

## Sistema

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/health` |  | Vivo: o processo responde (não consulta o banco, para o Docker não reiniciar a API por queda do banco). |
| GET | `/ready` |  | Pronto: consegue falar com o banco e o esquema está migrado. |
| GET | `/api/system/status` |  |  |
| GET | `/api/settings` |  |  |
| PUT | `/api/settings/{key}` |  |  |
| GET | `/api/backups` |  |  |
| POST | `/api/backups/request` |  |  |
| GET | `/api/audit` | entity_type, entity_id, page, page_size |  |
| GET | `/api/exports/history` |  |  |

## Autenticação

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| POST | `/api/auth/login` |  |  |
| POST | `/api/auth/mfa` |  |  |
| POST | `/api/auth/refresh` |  |  |
| POST | `/api/auth/logout` |  |  |
| GET | `/api/auth/me` |  |  |
| PATCH | `/api/auth/me/preferences` |  |  |
| POST | `/api/auth/change-password` |  |  |
| POST | `/api/auth/2fa/setup` |  |  |
| POST | `/api/auth/2fa/enable` |  |  |
| POST | `/api/auth/2fa/disable` |  |  |
| GET | `/api/auth/sessions` |  |  |
| DELETE | `/api/auth/sessions/{session_id}` |  |  |
| GET | `/api/auth/access-log` | limit |  |
| GET | `/api/auth/admins` |  |  |
| POST | `/api/auth/admins/{user_id}/reset-password` |  | Recuperação de acesso: um administrador redefine a senha do outro (exige a própria senha). |

## Clientes

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/clients` | q, archived, page, page_size |  |
| POST | `/api/clients` |  |  |
| POST | `/api/clients/check-duplicates` |  |  |
| GET | `/api/clients/{client_id}` |  |  |
| PUT | `/api/clients/{client_id}` |  |  |
| POST | `/api/clients/{client_id}/archive` |  |  |
| POST | `/api/clients/{client_id}/unarchive` |  |  |
| GET | `/api/clients/{client_id}/export` |  | LGPD (direito de acesso/portabilidade): todos os dados do titular em JSON. |
| POST | `/api/clients/{client_id}/documents` |  |  |

## Documentos

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/documents/{doc_id}/download` |  |  |
| POST | `/api/documents/{doc_id}/archive` |  |  |

## Contratos e pagamentos

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| POST | `/api/contracts/preview` |  |  |
| POST | `/api/contracts` | header Idempotency-Key |  |
| GET | `/api/contracts` | status, client_id, page, page_size |  |
| GET | `/api/contracts/{contract_id}` |  |  |
| PUT | `/api/contracts/{contract_id}/terms` |  |  |
| POST | `/api/contracts/{contract_id}/status` |  |  |
| POST | `/api/contracts/{contract_id}/correct` |  | Correção de condições com justificativa. Só permitido enquanto não houver pagamento registrado; |
| POST | `/api/contracts/{contract_id}/payments` | header Idempotency-Key | Registra pagamento integral ou parcial. O Idempotency-Key (gerado pelo app ao abrir o formulário) |
| POST | `/api/payments/{payment_id}/reverse` |  | Estorno auditável (nunca apaga): desfaz a alocação nas parcelas e registra o motivo. |
| GET | `/api/payments` | date_from, date_to, include_reversed, page, page_size |  |
| GET | `/api/payments/{payment_id}` |  |  |
| GET | `/api/reconciliation` | date_from, date_to | Conciliação: totais por forma de pagamento e verificação de consistência interna. |

## Painel e pesquisa

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/dashboard` | date_from, date_to |  |
| GET | `/api/search` | q | Pesquisa global. Retorna só o mínimo para identificar o item (CPF nunca aparece aqui). |

## Agenda e notificações

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/calendar` | date_from, date_to |  |
| POST | `/api/events` |  |  |
| PUT | `/api/events/{event_id}` |  |  |
| DELETE | `/api/events/{event_id}` |  |  |
| POST | `/api/events/{event_id}/done` |  |  |
| GET | `/api/notifications` | limit |  |
| POST | `/api/notifications/pull` |  | Entrega notificações ainda não entregues a ESTE administrador e marca como entregues. |
| POST | `/api/notifications/read-all` |  |  |

## Comunicação

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/messaging/templates` |  |  |
| POST | `/api/messaging/templates` |  |  |
| PUT | `/api/messaging/templates/{tpl_id}` |  |  |
| POST | `/api/messaging/prepare` |  |  |
| POST | `/api/messaging/{comm_id}/confirm` |  |  |
| POST | `/api/messaging/{comm_id}/cancel` |  |  |
| GET | `/api/messaging/history` | client_id, limit |  |

## Importação

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/imports` |  |  |
| POST | `/api/imports` |  |  |
| GET | `/api/imports/{batch_id}` | status, page, page_size |  |
| PATCH | `/api/imports/{batch_id}/rows/{row_id}` |  |  |
| POST | `/api/imports/{batch_id}/approve-ok` |  | Aprova de uma vez as linhas sem nenhum problema (não aprova duplicadas nem incompletas). |
| POST | `/api/imports/{batch_id}/reprocess` |  |  |
| POST | `/api/imports/{batch_id}/commit` |  |  |
| POST | `/api/imports/{batch_id}/revert` |  |  |
| GET | `/api/imports/files/{file_id}/original` |  |  |
| GET | `/api/legacy` | review_status, client_id, page, page_size |  |
| POST | `/api/legacy/{rec_id}/review` |  | Revisão manual/jurídica. 'validated' NÃO ativa cobrança: apenas libera o registro para que um |
| POST | `/api/legacy/{rec_id}/converted` |  |  |

## Exportação

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/exports/receipt/{payment_id}` | fmt |  |
| GET | `/api/exports/statement/{contract_id}` | fmt |  |
| GET | `/api/exports/client/{client_id}` | fmt |  |
| GET | `/api/exports/financial` | date_from, date_to, fmt |  |
| GET | `/api/exports/clients` | fmt |  |

## Sincronização

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/sync/changes` | since |  |

## Notificações push

| Método | Rota | Parâmetros | Observação |
|---|---|---|---|
| GET | `/api/push/config` |  |  |
| POST | `/api/push/subscribe` |  |  |
| POST | `/api/push/unsubscribe` |  |  |
| DELETE | `/api/push/devices/{sub_id}` |  |  |
| POST | `/api/push/test` |  |  |
