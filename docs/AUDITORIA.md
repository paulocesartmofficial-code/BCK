# Auditoria do código original — BCK (estado em 09/12/2026)

Base auditada: branch `main`, commit `5d4d739` ("build: configure project structure and android build").
Backup imutável criado: tag git `backup/original-main-2026-12-09` (aponta para o mesmo commit).
O ZIP `BCK-main.zip` enviado pelo usuário foi comparado arquivo a arquivo com o clone do GitHub: **idênticos**.

## 1. O que existe

| Item | Situação |
|---|---|
| Plataforma | Projeto Android gerado pelo Google AI Studio (pacote `com.example`, `applicationId com.aistudio.bckloanmanagement.xpkqvw`) |
| Linguagem / UI | Kotlin 2.2.10, Jetpack Compose (BOM 2024.09), Material 3 |
| Build | AGP 9.1.1, compileSdk/targetSdk 36, minSdk 24, Java 11 |
| Persistência | **Somente local**: Room (SQLite) no próprio celular, banco `bck_database`, versão 2 |
| Backend / servidor | **Não existe** |
| Autenticação | **Não existe de verdade** (ver vulnerabilidades) |
| Sincronização | Não existe; cada celular tem seu próprio banco isolado |
| Versão web | Não existe |
| Testes | Apenas exemplos gerados pelo template (`ExampleUnitTest`, `GreetingScreenshotTest` etc.) |
| Histórico git | 2 commits (`Initial commit`, `build: ...`) |

### Telas (12 arquivos de UI, ~6.600 linhas no total)
Login (`AuthScreen`), Dashboard, Clientes, Ficha do cliente, Cadastro de empréstimo, Pagamentos, Relatórios,
Configurações, Pesquisa global, cabeçalho com logo, barra inferior, modal de recibo.

### Funcionalidades que funcionam e foram preservadas na nova arquitetura
- Cadastro de clientes (nome, telefone, WhatsApp, CPF, endereço, observações).
- Registro de contrato com cronograma de parcelas (diário/semanal/mensal).
- Baixa de parcela única ou de várias parcelas de uma vez, com geração de recibo.
- Recibo em imagem (PNG) com compartilhamento.
- Abertura manual de conversa no WhatsApp com texto pré-preenchido (`api.whatsapp.com/send`) — mecanismo legítimo, mantido.
- Pesquisa global por cliente/parcela.
- Tema claro/escuro.
- Relatórios por período.

## 2. Problemas e vulnerabilidades encontrados

### Críticos
1. **Login falso.** `BCKViewModel.isLoggedIn` começa como `true`: o app abre direto, sem senha. A tela de login aceita
   qualquer nome/e-mail/senha não vazios (`AuthScreen.kt`, linha ~285) e vem pré-preenchida com
   `romario.guimaraes@bck.com` / senha `123456` escritos no código.
2. **Dinheiro em `Double`.** Todos os valores (`loanAmount`, `amount`, `remainingBalance`...) usam ponto flutuante,
   gerando erros de arredondamento. Há até tolerância "mágica" `newRemaining <= 0.05` para quitar contrato.
3. **Perda de dados em atualização.** `Room...fallbackToDestructiveMigration()` apaga o banco inteiro sempre que
   a versão do schema mudar e não houver migração.
4. **Dados presos a um único celular.** Sem servidor: Ricardo e Romario não veem os mesmos dados; perder/formatar
   o celular = perder tudo. `allowBackup=true` com regras padrão é a única "cópia".
5. **Juros sem nenhum limite ou registro contratual.** Taxa padrão 10–12% por contrato (configurável sem teto),
   aplicada de forma fixa sobre o principal independentemente do prazo, e frequência **diária** de cobrança.
   Não há campo para condições contratuais documentadas. Ver seção 4.

### Altos
6. `clearAllData()` apaga só clientes, deixando contratos/parcelas/recibos órfãos.
7. IDs gerados com `System.currentTimeMillis().takeLast(6)` (clientes e recibos) → colisões possíveis; com
   `OnConflictStrategy.REPLACE` uma colisão **sobrescreve silenciosamente** outro registro.
8. Exclusão física de clientes (`@Delete`), sem auditoria e sem confirmação de vínculos.
9. Status "Atrasado" (`OVERDUE`) nunca é calculado em lugar nenhum: o dashboard sempre mostra 0 em atraso.
10. Pagamento sem proteção contra duplo toque: dois toques rápidos podem baixar a mesma parcela duas vezes no saldo.
11. Mensagens de WhatsApp de "cobrança" com resumo de atrasos, sem registro de consentimento, sem limite de
    frequência, sem horário e sem bloqueio para valores contestados.
12. `signingConfig` debug com senha `android` (padrão público do Android, não é segredo real, mas o arquivo
    `debug.keystore` não está no repositório, então o build de debug falha em máquina nova).

### Médios / baixos
13. Dependências não usadas e pesadas: Firebase AI (Gemini), App Check, Retrofit/Moshi/OkHttp sem uso, Coil.
    `firebase-ai` sem `google-services.json` gera aviso em build e aumenta o APK.
14. `metadata.json` declara `MAJOR_CAPABILITY_SERVER_SIDE_GEMINI_API` sem uso real.
15. Datas como `String` e `SimpleDateFormat` com `Locale.getDefault()`; fuso não fixado em America/Sao_Paulo.
16. Toda a lista de parcelas é carregada em memória e filtrada na UI (sem paginação).
17. Nomes de pacote genéricos (`com.example`).
18. Testes inexistentes para regras de negócio.

## 3. Revisão de segredos no histórico git
Comando executado: `git log -p --all | grep -iE 'key|secret|password|token|senha'` em todos os commits.

| Achado | Risco | Ação |
|---|---|---|
| `.env.example` com `# GEMINI_API_KEY=MY_GEMINI_API_KEY` (comentado, placeholder) | Nenhum — não é chave real | Removido do projeto novo |
| Senha `android` do keystore de debug padrão | Nenhum — valor público do Android SDK | Mantido apenas para debug, documentado |
| Senha `123456` pré-preenchida no login | Baixo (login era falso) | Removida |
| Keystore de release (`my-upload-key.jks`) | Não está no repositório (bom) | Senhas via variáveis de ambiente |
| `google-services.json`, `.env`, chaves de API | Não encontrados no histórico | — |

**Conclusão: nenhuma credencial real exposta no histórico. Não há necessidade de revogação.** Se algum dia uma
chave Gemini real foi colocada no painel de Secrets do AI Studio, ela ficou fora do git; por precaução, se ela não
for mais usada, pode ser apagada no Google AI Studio.

## 4. Análise de conformidade (operações financeiras)
O app original calcula juros de 10–12% "por contrato" sem teto e permite cobranças diárias, sem registro das
condições pactuadas, sem limites e com mensagens de cobrança. Para empréstimos entre pessoas que **não** são
instituições financeiras autorizadas, a legislação brasileira (Lei de Usura — Decreto 22.626/1933, Código Civil
art. 591 e 406, alterados pela Lei 14.905/2024) limita os juros remuneratórios. Por isso, no BCK Finance 2.0:

- Juros somente **simples** (sem capitalização), com **teto mensal configurável no servidor**
  (`LEGAL_MAX_MONTHLY_RATE`, padrão 1% a.m.). Contratos acima do teto não ficam ativos: vão para
  **conferência jurídica**, sem lembretes nem mensagens.
- **Nenhuma multa ou encargo é calculado automaticamente.** Só se registra o que estiver documentado no contrato.
- Contrato contestado bloqueia mensagens e lembretes automaticamente.
- Registros importados do sistema antigo entram como **registros legados em conferência**, nunca como
  cobrança ativa.

> Isto não é parecer jurídico. O teto padrão é conservador e deve ser confirmado com um advogado antes do uso.

## 5. Decisões técnicas a partir da auditoria
- **Preservar** Kotlin + Compose + Material 3 (funciona, é o pedido) e o fluxo de telas; **trocar** a fonte de dados
  de Room-local para a API central. Room antigo é mantido **somente leitura** para exportar dados de quem tem
  registros no app antigo (sem destruir o banco).
- **Remover** Firebase AI/App Check (não usados).
- Backend novo (não havia): FastAPI + PostgreSQL + SQLAlchemy + Alembic.
- Redis **não** é necessário neste porte (2 administradores, VPS 2 GB): a sincronização usa uma tabela de eventos no
  PostgreSQL + WebSocket. Menos um container para manter.
