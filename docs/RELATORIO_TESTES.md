# Relatório de testes — BCK Finance 2.0

Data: 09/12/2026 · Branch `dev/bck-finance-2` · Todos os testes usam **somente dados fictícios**.

## Resumo

| Bloco | Resultado |
|---|---|
| Testes automatizados do backend (pytest, PostgreSQL 16 real) | **73 de 73 passaram** |
| Migrações Alembic (upgrade → downgrade → upgrade → `alembic check`) | OK, sem diferença entre modelos e banco |
| Infraestrutura Docker (T1–T7) | **7 de 7 passaram** |
| Teste ponta a ponta da web (Playwright + Chrome, desktop e iPhone 13 simulado) | **passou**, sem erros de JavaScript |
| Criptografia Web Push conferida com a biblioteca de referência `http_ece` | OK |

## 1. Backend (pytest)

| Arquivo | Testes | O que cobre |
|---|---|---|
| `test_auth.py` | 12 | `/health` e `/ready`; sem cadastro público; **todas as rotas da API exigem login**; troca obrigatória da senha inicial; bloqueio após tentativas erradas; mesma mensagem para usuário inexistente; senha fraca recusada; rotação e revogação do token de renovação; encerrar sessão de outro aparelho; fluxo completo de 2FA com código de recuperação; senha temporária entre administradores |
| `test_clients.py` | 7 | cadastro, busca e CPF mascarado; CPF inválido; duplicidade; **edição simultânea gera conflito 409**; arquivar e exportação LGPD; upload validado pelo conteúdo real; limite de tamanho |
| `test_contracts.py` | 8 | prévia e recusa de valores `float`; criação idempotente; taxa acima do teto → conferência jurídica; pagamento parcial, total e estorno com precisão de centavos; **repetição do pagamento com a mesma chave não duplica**; **pagamentos simultâneos dos dois administradores**; contestação bloqueia mensagens e é auditada; painel com números reais |
| `test_finance.py` | 17 | dinheiro só com `Decimal` (recusa float e casas extras); leitura de valores no formato brasileiro (10 casos); datas de fim de mês; soma exata das parcelas; juros simples e teto; 120 parcelas sem perder centavos; distribuição da parcela mais antiga e recusa de pagamento acima do saldo |
| `test_imports.py` | 6 | CSV, XLSX, XLS, XLSM (sem executar macro), DOC, DOCX, JSON e PDF com tabela; OCR de PNG, JPG e PDF escaneado; revisão, importação para conferência e desfazer lote; tipos desconhecidos recusados |
| `test_exports_sync_messaging.py` | 17 | todos os relatórios nos 6 formatos; números e totais no XLSX; CSV no padrão brasileiro; recibo com CPF mascarado; **sincronização em tempo real entre os dois administradores**; WebSocket recusa token inválido; recuperação de eventos após reconexão; regras de mensagens; modelos ameaçadores recusados; horário permitido; agenda e notificações; status do sistema |
| `test_push.py` | 5 | cifragem RFC 8291 conferida por implementação independente; lista de serviços de push permitidos (bloqueia endereços arbitrários); chave VAPID estável e nunca exposta; inscrição sem duplicar aparelho; worker envia notificação nova uma única vez e remove inscrição expirada |
| `test_backup_state.py` | 1 | backup que ficou "em andamento" por reinício vira "interrompido" e nunca conta como válido |

Saída: `73 passed in 8.79s`.

## 2. Infraestrutura (stack Docker completa, local)

Executado com a mesma `docker-compose.yml` de produção (api, worker, backup, PostgreSQL 16, Caddy), com certificado interno no lugar do Let's Encrypt.

| Teste | Resultado |
|---|---|
| T1 — reiniciar só a API | voltou saudável, dados intactos |
| T2 — matar o processo da API com SIGKILL (simula travamento/falta de memória) | o Docker reiniciou sozinho (RestartCount 0 → 1); banco não foi reiniciado; dados intactos |
| T3 — banco parado e religado | `/health` continuou 200, `/ready` foi para 503 e voltou para 200 **sem reiniciar a API** |
| T4 — `docker compose down` + `up` | containers recriados, volumes preservados, dados intactos |
| T5 — reinício do serviço Docker (equivalente ao boot da VPS) | os 5 containers voltaram sozinhos pela política `unless-stopped` |
| T6 — backup manual + `restore.sh` | backup criptografado, restauração de teste automática OK; cliente criado depois do backup sumiu após restaurar; contagem das 9 tabelas igual ao manifesto; documento restaurado. Três bugs do `restore.sh` encontrados e corrigidos neste teste |
| T7 — reinício do serviço de backup com execuções pendentes; novo backup | 2 execuções antigas marcadas como "interrompido"; novo backup válido (restauração de teste OK) e arquivos com permissão `600` |

Memória em uso: 50–85 MB por container.

## 3. Ponta a ponta na web (`tests/e2e/web-e2e.js`)

Dois navegadores ao mesmo tempo: Kiko no desktop (1366×900) e Romario num iPhone 13 simulado.

1. os dois entram e aparecem como "Sincronizado";
2. cadastro de cliente com autorização de mensagens; aviso de possível duplicidade ao repetir;
3. prévia com 5% a.m. mostra o aviso de conferência jurídica; com 1% a.m. o total fica R$ 1.236,00 e o contrato é salvo;
4. **pagamento com queda de conexão simulada**: o servidor grava, a resposta é cortada, a tela orienta tentar de novo, e o segundo toque devolve o mesmo pagamento → **1 recibo só**;
5. Romario, no iPhone, recebe o aviso "Kiko atualizou um pagamento" e a lista atualiza sozinha (4 → 5 linhas);
6. recibo PDF baixado; modo privacidade; tema claro;
7. compromisso criado na agenda;
8. mensagem para cliente sem autorização → bloqueada com o motivo;
9. importação de CSV fictício → análise no worker → aprovação → 2 registros em conferência → validação com anotação;
10. todas as abas de Configurações abrem; busca global encontra o cliente.

Os dois únicos registros de erro no console são os esperados (o 409 da duplicidade e o corte de conexão simulado).

## 4. O que NÃO foi possível testar aqui (limitações honestas)

- **Reboot real de uma VPS** e **certificado Let's Encrypt real**: o ambiente de testes não tem domínio público. O reinício do serviço Docker (T5) é o equivalente mais próximo; o comportamento real deve ser conferido na primeira instalação (`sudo reboot` e depois `./scripts/status.sh`).
- **Entrega real de notificação num iPhone**: a cifragem e o envio foram testados contra a especificação e a biblioteca de referência, mas a entrega pela Apple só pode ser confirmada num aparelho com o app instalado (botão **Enviar teste**).
- **Safari de verdade**: os testes de interface usaram Chrome com o perfil do iPhone 13 (tamanho de tela, toque, user agent). Recomendado conferir instalação e uso num iPhone real.
- **Cópia externa (rclone)**: o envio externo depende da conta escolhida (Google Drive, B2...) e só pode ser testado com ela configurada.
- **WhatsApp Cloud API oficial**: não implementada (exige conta Business verificada e tem custo por conversa). O sistema usa a abertura manual da conversa, gratuita.
- **Teto de juros**: o padrão é 1% a.m. e é configurável; o valor correto para o caso de vocês precisa ser confirmado com um advogado.
- **Dados do app Android antigo**: ficavam só no celular (Room local). Não há como importá-los automaticamente; podem entrar pela Central de Importação a partir de planilhas ou documentos.
