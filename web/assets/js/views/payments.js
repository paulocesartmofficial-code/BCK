// Pagamentos recebidos e conciliação do período.
import { get, qs } from "../api.js";
import { h, clear, icon, money, fmtDate, fmtDateTime, pageHead, card, empty, notice, table, pager, monthRange, kv } from "../ui.js";
import { navigate } from "../app.js";
import { methodLabel, receiptMenu } from "./contracts.js";

export const entities = ["payment", "contract"];

let st = null;

export async function render({ el }) {
  if (!st) st = { ...monthRange(), reversed: false, page: 1 };
  const [list, rec] = await Promise.all([
    get("/api/payments" + qs({ date_from: st.from, date_to: st.to, include_reversed: st.reversed ? "true" : "", page: st.page, page_size: 50 })),
    get("/api/reconciliation" + qs({ date_from: st.from, date_to: st.to })),
  ]);
  const from = h("input", { type: "date", value: st.from, "aria-label": "De" });
  const to = h("input", { type: "date", value: st.to, "aria-label": "Até" });
  const rev = h("label", { class: "check" }, h("input", { type: "checkbox", checked: st.reversed, onchange: (e) => { st.reversed = e.target.checked; st.page = 1; render({ el }); } }), "Incluir estornados");
  const apply = h("button", { class: "btn", onclick: () => { st = { ...st, from: from.value, to: to.value, page: 1 }; render({ el }); } }, "Filtrar");
  const checks = rec.checks || {};
  const allOk = checks.payments_equal_allocations && checks.installments_consistent;

  clear(el,
    pageHead("Pagamentos", `${fmtDate(st.from)} a ${fmtDate(st.to)}`, from, to, apply, rev),
    h("div", { class: "grid two" },
      h("div", { class: "card" }, list.items.length ? table([
        { label: "Recibo", render: (p) => `nº ${p.receipt_number}` },
        { label: "Data", render: (p) => fmtDate(p.paid_on) },
        { label: "Cliente", render: (p) => p.client_name },
        { label: "Contrato", render: (p) => `nº ${p.contract_number}` },
        { label: "Forma", render: (p) => methodLabel(p.method) },
        { label: "Situação", render: (p) => (p.reversed_at ? h("span", { class: "badge bad", title: p.reversal_reason || "" }, "Estornado") : h("span", { class: "badge ok" }, "Válido")) },
        { label: "Valor", num: true, render: (p) => money(p.amount) },
        { label: "", render: (p) => h("button", { class: "btn sm", onclick: (e) => { e.stopPropagation(); receiptMenu(p); } }, icon("receipt")) },
      ], list.items, { onRow: (p) => navigate(`#/contratos/${p.contract_id}`) }) : empty("Nenhum pagamento no período.", "wallet")),
      card("Conciliação do período", h("div", { class: "grid" },
        h("div", { class: "kpi" }, h("div", { class: "label" }, "Total recebido"), h("div", { class: "value" }, money(rec.total_received))),
        kv([
          ...rec.by_method.map((m) => [methodLabel(m.method), h("span", null, money(m.total), h("small", null, ` · ${m.count}`))]),
          ["Estornos", h("span", null, money(rec.reversed.total), h("small", null, ` · ${rec.reversed.count}`))],
        ]),
        allOk ? notice("Conferência automática OK: pagamentos e parcelas batem.", "ok")
          : notice("Divergência encontrada entre pagamentos e parcelas. Verifique a auditoria e fale com o suporte técnico antes de novos lançamentos.", "bad"),
        h("small", null, `Atualizado ${fmtDateTime(new Date())}`)))),
    pager(list.page, list.page_size, list.total, (p) => { st.page = p; render({ el }); }));
}
