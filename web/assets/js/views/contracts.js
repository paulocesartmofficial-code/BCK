// Contratos, parcelas e pagamentos. Juros apenas simples, com teto legal configurável.
import { get, post, put, download, qs, newKey } from "../api.js";
import {
  h, clear, icon, money, fmtMoney, fmtDate, fmtDateTime, pageHead, card, empty, notice, table, pager, kv, badge,
  modal, confirmDialog, field, select, busy, toast, showError, todaySP, addMonthsISO, parseMoneyInput, statusLabel,
} from "../ui.js";
import { navigate } from "../app.js";
import { clientPicker } from "./clients.js";

export const entities = ["contract", "payment", "client"];

const METHODS = [["pix", "Pix"], ["dinheiro", "Dinheiro"], ["transferencia", "Transferência"], ["boleto", "Boleto"], ["cartao", "Cartão"], ["outro", "Outro"]];
const FREQ = [["monthly", "Mensal"], ["biweekly", "Quinzenal"], ["weekly", "Semanal"]];
export const methodLabel = (m) => (METHODS.find((x) => x[0] === m) || [m, m])[1];

let listState = { status: "", page: 1 };

export async function render(ctx) {
  if (ctx.sub === "new") return renderNew(ctx);
  if (ctx.sub === "detail") return renderDetail(ctx);
  return renderList(ctx);
}

async function renderList({ el, query }) {
  if (query.get("status") !== null) listState = { status: query.get("status"), page: 1 };
  const data = await get("/api/contracts" + qs({ status: listState.status, page: listState.page, page_size: 30 }));
  const sel = select("status", [["", "Todas as situações"], ["active", "Ativos"], ["legal_review", "Conferência jurídica"], ["disputed", "Em contestação"], ["settled", "Quitados"], ["cancelled", "Cancelados"]], listState.status, { "aria-label": "Situação" });
  sel.onchange = () => { listState = { status: sel.value, page: 1 }; history.replaceState(null, "", "#/contratos"); renderList({ el, query: new URLSearchParams() }); };
  clear(el,
    pageHead("Contratos", `${data.total} contrato(s)`, sel, h("a", { class: "btn primary", href: "#/contratos/novo" }, icon("plus"), "Novo contrato")),
    h("div", { class: "card" }, data.items.length ? table([
      { label: "Nº", render: (k) => String(k.number) },
      { label: "Cliente", render: (k) => k.client_name },
      { label: "Situação", render: (k) => badge("contract", k.status) },
      { label: "Parcelas", render: (k) => `${k.installments_count}× ${k.frequency_label.toLowerCase()}` },
      { label: "Próximo venc.", render: (k) => (k.next_due_date ? h("span", null, fmtDate(k.next_due_date), " · ", money(k.next_due_amount)) : "—") },
      { label: "Total", num: true, render: (k) => money(k.total_due) },
      { label: "Em aberto", num: true, render: (k) => money(k.open_total) },
    ], data.items, { onRow: (k) => navigate(`#/contratos/${k.id}`) }) : empty("Nenhum contrato encontrado.", "file")),
    pager(data.page, data.page_size, data.total, (p) => { listState.page = p; renderList({ el, query: new URLSearchParams() }); }));
}

// ---------------------------------------------------------------- novo contrato
function contractFields(v = {}) {
  const today = todaySP();
  return {
    principal: h("input", { name: "principal", inputmode: "decimal", placeholder: "0,00", value: v.principal ? String(v.principal).replace(".", ",") : "" }),
    interest_mode: select("interest_mode", [["none", "Sem juros"], ["simple_monthly", "Juros simples ao mês"]], v.interest_mode || "none"),
    monthly_rate: h("input", { name: "monthly_rate", inputmode: "decimal", placeholder: "0,00", value: v.monthly_rate && Number(v.monthly_rate) ? String(Number(v.monthly_rate)).replace(".", ",") : "" }),
    installments_count: h("input", { name: "installments_count", type: "number", min: "1", max: "120", value: v.installments_count || 1 }),
    frequency: select("frequency", FREQ, v.frequency || "monthly"),
    start_date: h("input", { name: "start_date", type: "date", value: v.start_date || today }),
    first_due_date: h("input", { name: "first_due_date", type: "date", value: v.first_due_date || addMonthsISO(today, 1) }),
    terms: h("textarea", { name: "terms", rows: 4, placeholder: "Descreva as condições combinadas (mínimo 10 caracteres). Ex.: forma de pagamento, datas, o que acontece em caso de atraso conforme a lei." }, v.terms || ""),
  };
}

function readContract(fields, clientId) {
  const principal = parseMoneyInput(fields.principal.value);
  const rate = fields.interest_mode.value === "none" ? "0" : (parseMoneyInput(fields.monthly_rate.value) || "0");
  const problems = [];
  if (!clientId) problems.push("selecione o cliente");
  if (!principal || Number(principal) <= 0) problems.push("informe o valor (ex.: 1.500,00)");
  if (fields.terms.value.trim().length < 10) problems.push("descreva as condições (mínimo 10 caracteres)");
  return {
    problems,
    body: {
      client_id: clientId, principal, interest_mode: fields.interest_mode.value, monthly_rate: rate,
      installments_count: Number(fields.installments_count.value || 1), frequency: fields.frequency.value,
      start_date: fields.start_date.value, first_due_date: fields.first_due_date.value, terms: fields.terms.value.trim(),
    },
  };
}

function fieldsGrid(fields, picker) {
  const rateField = field("Taxa de juros (% ao mês)", fields.monthly_rate);
  const syncRate = () => rateField.classList.toggle("hidden", fields.interest_mode.value === "none");
  fields.interest_mode.addEventListener("change", syncRate);
  syncRate();
  return h("div", { class: "form-grid" },
    picker ? field("Cliente *", picker, "full") : null,
    field("Valor concedido (R$) *", fields.principal), field("Juros", fields.interest_mode), rateField,
    field("Número de parcelas", fields.installments_count), field("Periodicidade", fields.frequency),
    field("Data do contrato", fields.start_date), field("Primeiro vencimento", fields.first_due_date),
    field("Condições do contrato *", fields.terms, "full"));
}

function previewBox(p) {
  return h("div", { class: "grid" },
    p.over_legal_cap ? notice(p.warning, "bad") : null,
    h("div", { class: "grid kpis" },
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Total a pagar"), h("div", { class: "value" }, money(p.total_due))),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Juros (simples)"), h("div", { class: "value" }, money(p.interest_total)), h("div", { class: "sub" }, `${p.monthly_rate.replace(".", ",")}% a.m. · teto ${p.legal_cap.replace(".", ",")}% a.m.`))),
    table([{ label: "Parcela", render: (i) => String(i.number) }, { label: "Vencimento", render: (i) => fmtDate(i.due_date) }, { label: "Valor", num: true, render: (i) => money(i.amount) }], p.installments));
}

async function renderNew({ el, query }) {
  let client = null;
  const preId = query.get("cliente");
  if (preId) { try { client = (await get(`/api/clients/${preId}`)).client; } catch { client = null; } }
  const fields = contractFields();
  const picker = clientPicker(client, (c) => { client = c; });
  const out = h("div");
  const idemKey = newKey(); // mesma chave em todas as tentativas deste formulário: nunca duplica
  const previewBtn = h("button", { class: "btn", type: "button" }, "Calcular prévia");
  const saveBtn = h("button", { class: "btn primary", type: "button", disabled: true }, "Salvar contrato");
  let lastPreview = null;
  const invalidate = () => { saveBtn.disabled = true; lastPreview = null; };
  Object.values(fields).forEach((f) => f.addEventListener("input", invalidate));
  Object.values(fields).forEach((f) => f.addEventListener("change", invalidate));

  previewBtn.onclick = () => busy(previewBtn, async () => {
    const { problems, body } = readContract(fields, client && client.id);
    if (problems.length) { clear(out, notice("Falta: " + problems.join(", ") + ".", "bad")); return; }
    try {
      const p = await post("/api/contracts/preview", body);
      lastPreview = body;
      clear(out, previewBox(p));
      saveBtn.disabled = false;
    } catch (e) { clear(out, notice(e.message, "bad")); }
  });
  saveBtn.onclick = () => busy(saveBtn, async () => {
    if (!lastPreview) return;
    try {
      const k = await post("/api/contracts", lastPreview, { "Idempotency-Key": idemKey });
      toast(`Contrato nº ${k.number} salvo.`, "ok");
      navigate(`#/contratos/${k.id}`);
    } catch (e) {
      clear(out, notice(e.status === 0 ? "A conexão caiu. Toque em “Salvar contrato” de novo: o servidor reconhece a tentativa e não cria contrato duplicado." : e.message, "bad"));
    }
  });

  clear(el,
    pageHead("Novo contrato", "Confira a prévia antes de salvar. Nenhuma multa ou juro é aplicado automaticamente depois."),
    h("div", { class: "grid two" },
      card("Dados do contrato", h("div", { class: "grid" }, fieldsGrid(fields, picker), h("div", { class: "actions" }, previewBtn, saveBtn))),
      card("Prévia", h("div", { class: "grid" }, out, h("small", null, "Juros sempre simples (sem capitalização). Contratos acima do teto configurado vão para conferência jurídica e ficam sem lembretes e mensagens.")))));
  if (!out.childNodes.length) clear(out, empty("Preencha os dados e toque em “Calcular prévia”.", "report"));
}

// ---------------------------------------------------------------- detalhe
async function renderDetail({ el, params }) {
  const id = params[0];
  const k = await get(`/api/contracts/${id}`);
  const reload = () => renderDetail({ el, params });
  const canPay = k.status === "active" || k.status === "disputed";
  const transitions = { active: ["disputed", "legal_review", "cancelled"], disputed: ["active", "legal_review", "cancelled"], legal_review: ["active", "disputed", "cancelled"] }[k.status] || [];

  const banner = {
    legal_review: notice("Em conferência jurídica: a taxa está acima do teto configurado ou o contrato precisa de análise. Sem lembretes e sem mensagens até ser revisado.", "warn"),
    disputed: notice("Em contestação: o cliente questionou valores. Mensagens de cobrança ficam bloqueadas até a resolução.", "bad"),
    cancelled: notice(`Cancelado${k.status_reason ? ": " + k.status_reason : ""}. O histórico permanece guardado.`, "info"),
    settled: notice("Contrato quitado.", "ok"),
  }[k.status];

  clear(el,
    pageHead(`Contrato nº ${k.number}`, h("span", null, h("a", { href: `#/clientes/${k.client_id}` }, k.client_name), " · ", statusLabel("contract", k.status)),
      canPay ? h("button", { class: "btn primary", onclick: () => paymentModal(k, reload) }, icon("wallet"), "Registrar pagamento") : null,
      h("button", { class: "btn", onclick: () => statementMenu(k) }, icon("download"), "Extrato"),
      k.status === "active" ? h("a", { class: "btn", href: `#/mensagens?cliente=${k.client_id}&contrato=${k.id}` }, icon("message"), "Mensagem") : null,
      transitions.length ? h("button", { class: "btn", onclick: () => statusModal(k, transitions, reload) }, "Alterar situação") : null),
    banner ? h("div", { class: "mb" }, banner) : null,
    h("div", { class: "grid kpis" },
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Valor concedido"), h("div", { class: "value" }, money(k.principal))),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Total do contrato"), h("div", { class: "value" }, money(k.total_due)), h("div", { class: "sub" }, k.interest_mode === "none" ? "Sem juros" : `Juros simples ${String(Number(k.monthly_rate)).replace(".", ",")}% a.m.`)),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Pago"), h("div", { class: "value" }, money(k.paid_total))),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Em aberto"), h("div", { class: "value" }, money(k.open_total)))),
    h("div", { class: "grid two mt" },
      card("Parcelas", table([
        { label: "Nº", render: (i) => String(i.number) }, { label: "Vencimento", render: (i) => fmtDate(i.due_date) }, { label: "Situação", render: (i) => badge("installment", i.status) },
        { label: "Valor", num: true, render: (i) => money(i.amount) }, { label: "Pago", num: true, render: (i) => money(i.paid_amount) }, { label: "Em aberto", num: true, render: (i) => money(i.open_amount) },
      ], k.installments)),
      card("Condições", h("div", { class: "grid" },
        h("p", { class: "pre-wrap" }, k.terms),
        kv([["Periodicidade", k.frequency_label], ["Data do contrato", fmtDate(k.start_date)], ["Origem", k.origin === "manual" ? "Cadastro manual" : "Importação"], ["Criado", `${fmtDateTime(k.created_at)} por ${k.created_by || "—"}`]]),
        ["active", "legal_review", "disputed"].includes(k.status) ? h("div", { class: "row-flex" },
          h("button", { class: "btn sm", onclick: () => termsModal(k, reload) }, icon("edit"), "Editar condições"),
          k.payments.filter((p) => !p.reversed_at).length === 0 ? h("button", { class: "btn sm", onclick: () => correctModal(k, reload) }, "Corrigir dados do contrato") : null) : null))),
    h("div", { class: "mt" }, card("Pagamentos", k.payments.length ? table([
      { label: "Recibo", render: (p) => `nº ${p.receipt_number}` }, { label: "Data", render: (p) => fmtDate(p.paid_on) }, { label: "Forma", render: (p) => methodLabel(p.method) },
      { label: "Parcelas", render: (p) => (p.allocations || []).map((a) => `${a.installment_number}ª`).join(", ") || "—" },
      { label: "Registrado", render: (p) => `${p.created_by || ""} · ${fmtDateTime(p.created_at)}` },
      { label: "Situação", render: (p) => (p.reversed_at ? h("span", { class: "badge bad", title: p.reversal_reason || "" }, `Estornado por ${p.reversed_by || "—"}`) : h("span", { class: "badge ok" }, "Válido")) },
      { label: "Valor", num: true, render: (p) => money(p.amount) },
      { label: "", render: (p) => h("div", { class: "row-flex" },
        h("button", { class: "btn sm", title: "Recibo", onclick: () => receiptMenu(p) }, icon("receipt"), "Recibo"),
        p.reversed_at ? null : h("button", { class: "btn sm danger", onclick: () => reverseFlow(p, reload) }, "Estornar")) },
    ], k.payments) : empty("Nenhum pagamento registrado ainda.", "wallet"))));
}

export function paymentModal(k, onDone) {
  const idemKey = newKey(); // reaproveitada se a conexão cair e o usuário tentar de novo
  const next = k.installments.find((i) => Number(i.open_amount) > 0);
  const amount = h("input", { inputmode: "decimal", placeholder: "0,00", value: next ? String(next.open_amount).replace(".", ",") : "" });
  const date = h("input", { type: "date", value: todaySP(), max: todaySP() });
  const method = select("method", METHODS, "pix");
  const notes = h("textarea", { rows: 2, placeholder: "Observações (opcional)" });
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Confirmar pagamento");
  const m = modal({
    title: `Registrar pagamento — contrato nº ${k.number}`,
    body: [
      h("p", { class: "muted" }, `${k.client_name} · em aberto: `, money(k.open_total)),
      err,
      h("div", { class: "form-grid" }, field("Valor recebido (R$)", amount), field("Data do pagamento", date), field("Forma", method), field("Observações", notes, "full")),
      h("small", null, "Pagamentos parciais são distribuídos da parcela mais antiga para a mais nova. Valor acima do saldo em aberto é recusado."),
    ],
    foot: h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => m.close() }, "Cancelar"), save),
  });
  save.onclick = () => busy(save, async () => {
    clear(err);
    const v = parseMoneyInput(amount.value);
    if (!v || Number(v) <= 0) { clear(err, notice("Informe um valor válido (ex.: 250,00).", "bad")); return; }
    try {
      const p = await post(`/api/contracts/${k.id}/payments`, { amount: v, paid_on: date.value, method: method.value, notes: notes.value.trim() || null }, { "Idempotency-Key": idemKey });
      m.close();
      toast(`Pagamento de ${fmtMoney(p.amount)} registrado · recibo nº ${p.receipt_number}.`, "ok", 6000);
      onDone && onDone();
    } catch (e) {
      clear(err, notice(e.status === 0 ? "A conexão caiu antes da confirmação. Toque em “Confirmar pagamento” de novo: o servidor reconhece esta tentativa e não registra em dobro." : e.message, "bad"));
    }
  });
}

async function reverseFlow(p, reload) {
  const reason = await confirmDialog({ title: `Estornar recibo nº ${p.receipt_number}`, message: `O pagamento de ${fmtMoney(p.amount)} deixa de contar e as parcelas voltam a ficar em aberto. O registro original continua no histórico.`, reason: true, danger: true, confirmLabel: "Estornar" });
  if (!reason) return;
  try { await post(`/api/payments/${p.id}/reverse`, { reason }); toast("Pagamento estornado.", "ok"); reload(); } catch (e) { showError(e); }
}

function formatButtons(base, formats = ["pdf", "png", "docx", "xlsx", "csv", "json"]) {
  return h("div", { class: "row-flex" }, formats.map((f) => h("button", { class: "btn", type: "button", onclick: (e) => busy(e.currentTarget, () => download(`${base}?fmt=${f}`).catch(showError)) }, icon("download"), f.toUpperCase())));
}
export function receiptMenu(p) {
  modal({ title: `Recibo nº ${p.receipt_number}`, body: [h("p", { class: "muted" }, "Escolha o formato. No iPhone, o arquivo abre na folha de compartilhamento para salvar ou enviar."), formatButtons(`/api/exports/receipt/${p.id}`, ["pdf", "png", "docx"])] });
}
function statementMenu(k) {
  modal({ title: `Extrato do contrato nº ${k.number}`, body: [formatButtons(`/api/exports/statement/${k.id}`)] });
}

function statusModal(k, transitions, reload) {
  const sel = select("status", transitions.map((s) => [s, statusLabel("contract", s)]), transitions[0]);
  const reason = h("textarea", { rows: 3, placeholder: "Justificativa (fica registrada na auditoria)" });
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Salvar");
  const m = modal({
    title: "Alterar situação do contrato",
    body: [err, field("Nova situação", sel), field("Justificativa", reason), h("small", null, "Cancelamento é definitivo e fica auditado. Contestação bloqueia mensagens de cobrança.")],
    foot: h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => m.close() }, "Voltar"), save),
  });
  save.onclick = () => busy(save, async () => {
    if (reason.value.trim().length < 5) { clear(err, notice("Escreva a justificativa.", "bad")); return; }
    try { await post(`/api/contracts/${k.id}/status`, { status: sel.value, reason: reason.value.trim(), version: k.version }); m.close(); toast("Situação atualizada.", "ok"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

function termsModal(k, reload) {
  const terms = h("textarea", { rows: 6 }, k.terms);
  const reason = h("input", { placeholder: "Motivo da alteração" });
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Salvar condições");
  const m = modal({ title: "Editar condições", wide: true, body: [err, field("Condições", terms), field("Motivo", reason)], foot: h("div", { class: "actions" }, save) });
  save.onclick = () => busy(save, async () => {
    try { await put(`/api/contracts/${k.id}/terms`, { terms: terms.value.trim(), reason: reason.value.trim(), version: k.version }); m.close(); toast("Condições atualizadas.", "ok"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

function correctModal(k, reload) {
  const fields = contractFields(k);
  const reason = h("input", { placeholder: "Motivo da correção (ex.: valor digitado errado)" });
  const out = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Salvar correção");
  const m = modal({
    title: `Corrigir contrato nº ${k.number}`, wide: true,
    body: [notice("Disponível só enquanto não há pagamentos válidos. As parcelas são recalculadas e os valores antigos ficam na auditoria.", "info"), fieldsGrid(fields, null), field("Motivo *", reason), out],
    foot: h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => m.close() }, "Cancelar"), save),
  });
  save.onclick = () => busy(save, async () => {
    const { problems, body } = readContract(fields, k.client_id);
    if (reason.value.trim().length < 5) problems.push("escreva o motivo");
    if (problems.length) { clear(out, notice("Falta: " + problems.join(", ") + ".", "bad")); return; }
    try { await post(`/api/contracts/${k.id}/correct`, { ...body, reason: reason.value.trim(), version: k.version }); m.close(); toast("Contrato corrigido.", "ok"); reload(); }
    catch (e) { clear(out, notice(e.message, "bad")); }
  });
}
