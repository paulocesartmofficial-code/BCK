# Manual do usuário — BCK Finance 2.0

Para Ricardo (Kiko) e Romario. Tudo o que um faz aparece para o outro em poucos segundos, com aviso na tela.

## 1. Primeiro acesso

1. Abra o endereço do sistema (no iPhone, pelo Safari).
2. Entre com seu usuário (`kiko` ou `romario`) e a senha inicial definida na instalação.
3. O sistema pede uma **senha nova** (mínimo 10 caracteres, com maiúsculas, minúsculas e números). As outras sessões são encerradas.
4. Vá em **Configurações › Segurança › Ativar 2FA**: leia o QR code com um app autenticador (Google Authenticator, Microsoft Authenticator, 1Password ou o app Senhas do iPhone), digite o código e **guarde os 8 códigos de recuperação** num lugar seguro.

### Instalar no iPhone

Safari › **Compartilhar** › **Adicionar à Tela de Início**. Abra sempre pelo ícone: fica em tela cheia e recebe notificações. Para ativar as notificações: Configurações › Notificações › **Ativar neste aparelho** › Permitir. Use **Enviar teste** para conferir.

### Esqueci a senha

Peça ao outro administrador: Configurações › Administradores › **Senha temporária**. Você entra com ela e define uma nova. Se os dois perderem o acesso, o comando de recuperação no servidor está no manual de instalação.

## 2. Barra superior

- **Busca**: nome, telefone, CPF, número de contrato ou recibo, documento ou importação.
- **Ponto verde "Sincronizado · hora"**: conectado ao servidor. Amarelo: reconectando. Vermelho: sem conexão (os dados na tela podem estar desatualizados; nada é salvo no aparelho sem conexão). Toque para sincronizar na hora.
- **Olho**: oculta todos os valores em reais (útil em público).
- **Sol/Lua**: tema claro ou escuro.
- **Sino**: notificações (lembretes, vencimentos do dia, avisos de backup e de importações).

## 3. Painel

Mostra somente números do banco de dados: total a receber, recebido no período (com comparação com o mês anterior), previsto, em atraso, valor concedido, fluxo de caixa (6 meses recebidos + 3 previstos; toque em **Ver tabela** para os números), próximos vencimentos, atividade recente e o estado do servidor e dos backups. Troque o período no seletor (este mês, mês anterior, 3 meses, ano ou personalizado).

Avisos no topo indicam itens que precisam de atenção: registros importados a conferir, contratos em conferência jurídica ou em contestação.

## 4. Clientes

- **Novo cliente**: só o nome é obrigatório. Registre apenas o necessário.
- **Autorização de mensagens**: marque só se o cliente autorizou e anote como (ex.: "autorizou no atendimento em 05/12"). Se ele pedir para não receber, marque **pediu para NÃO receber**: o sistema bloqueia mensagens.
- **Duplicidade**: se já existir alguém parecido, o sistema mostra quem é. Confirme apenas se for outra pessoa. CPF repetido é recusado.
- **Documentos**: anexe RG, comprovantes ou contratos assinados (até 25 MB). Arquivar esconde o documento, mas ele continua guardado.
- **Exportar**: ficha do cliente (PDF, DOCX, XLSX, CSV, PNG) e **dados do titular (JSON)** para atender a um pedido de acesso pela LGPD.
- **Arquivar**: tira das listas sem apagar o histórico; pode ser reativado.

Não registre contatos de familiares ou terceiros, localização ou qualquer dado que não seja necessário.

## 5. Contratos

1. **Novo contrato** › escolha o cliente, valor, juros (sem juros ou juros simples ao mês), número de parcelas, periodicidade (mensal, quinzenal, semanal), datas e as condições combinadas.
2. Toque em **Calcular prévia**: aparecem o total, os juros e todas as parcelas.
3. Se a taxa passar do teto configurado, aparece o aviso vermelho: o contrato é salvo **em conferência jurídica**, sem lembretes e sem mensagens.
4. **Salvar contrato**.

Regras fixas: juros sempre simples (sem juros sobre juros), sem multa automática e sem cobrança escondida.

Na tela do contrato:

- **Registrar pagamento**: valor, data e forma. Pagamento parcial é distribuído da parcela mais antiga para a mais nova; valor acima do saldo é recusado. Se a internet cair na hora, toque em **Confirmar pagamento** de novo: o servidor reconhece a tentativa e **não registra em dobro**.
- **Recibo**: PDF, PNG ou DOCX; no iPhone abre a folha de compartilhamento (salvar em Arquivos ou enviar).
- **Estornar**: com justificativa; o pagamento deixa de contar e a parcela volta a ficar em aberto, mas o registro original continua no histórico.
- **Alterar situação**: contestação (o cliente questionou valores; mensagens ficam bloqueadas), conferência jurídica, reativar ou cancelar. Sempre com justificativa.
- **Editar condições** e **Corrigir dados** (só enquanto não há pagamentos): ficam registrados na auditoria com os valores antigos.
- **Extrato** em todos os formatos.

Se o outro administrador alterar o mesmo contrato enquanto você edita, o sistema avisa que houve alteração e pede para recarregar, em vez de sobrescrever.

## 6. Pagamentos

Lista dos recebimentos do período, com filtro por data e opção de incluir estornos. Ao lado, a **conciliação**: total por forma de pagamento, estornos e a conferência automática de que pagamentos e parcelas batem.

## 7. Agenda

Calendário mensal no horário de Brasília. Os vencimentos aparecem sozinhos (azul em aberto, vermelho vencido, verde pago). Toque num dia para ver os itens ou criar um **compromisso** com lembrete (na hora, 15 min, 1 h ou 1 dia antes). Às 8h chega um resumo dos vencimentos do dia.

## 8. Mensagens (WhatsApp)

1. **Preparar mensagem**: escolha o cliente, o modelo e o contrato.
2. **Pré-visualizar**: o texto aparece pronto. Se houver bloqueio, o motivo é mostrado (sem autorização, pediu para não receber, contrato contestado ou em conferência, fora do horário 8h–20h ou domingo, mensagem recente demais).
3. **Abrir no WhatsApp**: a conversa abre com o texto; você revisa e envia pelo próprio WhatsApp.
4. Volte e toque em **Confirmei o envio** (ou **Não enviar**) para registrar no histórico.

Os modelos aceitam `{NOME}`, `{VALOR}`, `{DATA}`, `{CONTRATO}`, `{RECIBO}` e `{EMPRESA}`. Termos ameaçadores ou constrangedores são recusados, e toda mensagem leva a opção de o cliente pedir para não receber mais.

## 9. Importações (dados do sistema antigo)

1. **Nova importação**: envie PDF, fotos, Word, Excel (macros nunca são executadas), CSV ou JSON.
2. O servidor analisa em segundo plano (OCR para imagens e PDFs escaneados) e mostra as linhas com a situação: pronta, incompleta ou possível duplicidade.
3. Abra cada linha em **Revisar**: compare com o arquivo original (que pode ser baixado), corrija só o que estiver no documento, vincule a um cliente existente se for o caso e **aprove** ou **rejeite**. Campos sem informação ficam vazios: o sistema nunca inventa dados.
4. **Aprovar linhas sem problemas** aprova de uma vez as que não têm pendências.
5. **Importar aprovadas**: cria os clientes que não existiam (sem autorização de mensagens) e os registros **em conferência**.
6. Se algo der errado, **Desfazer importação** arquiva o que o lote criou (com justificativa).

## 10. Conferência

Lista o que precisa de análise humana antes de qualquer cobrança:

- **Registros importados**: confira com o documento original e escolha **Validar**, **Conferência jurídica** ou **Rejeitar**, sempre com uma anotação. Validar não gera cobrança. Para acompanhar um registro validado, crie um contrato novo com as condições confirmadas e use **Marcar como convertido**.
- **Conferência jurídica**: contratos acima do teto ou enviados para análise.
- **Contestações**: contratos questionados pelo cliente.

## 11. Relatórios

Relatório financeiro do período e lista de clientes em PDF, PNG, DOCX, XLSX, CSV ou JSON, com a marca. Cada exportação fica registrada. Recibos, extratos e fichas ficam nas telas de contrato e cliente.

## 12. Configurações

- **Conta**: seus dados, tema, ocultar valores ao abrir, trocar senha.
- **Segurança**: 2FA, sessões ativas por aparelho (encerre as que não reconhecer) e histórico de acessos.
- **Administradores**: situação de cada um e senha temporária para o outro.
- **Notificações**: ativar neste aparelho, testar e remover aparelhos.
- **Empresa**: nome, documento, telefone e rodapé dos recibos.
- **Backups**: último backup válido, criptografia, cópia externa, histórico e **Fazer backup agora**.
- **Sistema**: estado do servidor, banco, serviços, disco e as regras financeiras em vigor.
- **Auditoria**: todas as ações dos administradores com antes/depois.
