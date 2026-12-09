// Relatórios e exportações com a identidade visual (PDF, PNG, DOCX, XLSX, CSV, JSON).
import { get, download, qs } from "../api.js";
import { h, clear, icon, fmtDateTime, pageHead, card, empty, table, busy, showError, monthRange, field } from "../ui.js";

export const entities = [];
const FORMATS = ["pdf", "png", "docx", "xlsx", "csv", "json"];
const NAMES = { receipt: "Recibo", statement: "Extrato de contrato", client: "Ficha de cliente", financial: "Relatório financeiro", clients: "Lista de clientes" };

function fmtButtons(build) {
  return h("div", { class: "row-flex" }, FORMATS.map((f) => h("button", { class: "btn", type: "button", onclick: (e) => busy(e.currentTarget, () => download(build(f)).catch(showError)) }, icon("download"), f.toUpperCase())));
}

export async function render({ el }) {
  const r = monthRange();
  const from = h("input", { type: "date", value: r.from });
  const to = h("input", { type: "date", value: r.to });
  const hist = await get("/api/exports/history").catch(() => []);
  clear(el,
    pageHead("Relatórios", "Gerados no servidor com os dados atuais; cada exportação fica registrada"),
    h("div", { class: "grid half" },
      card("Relatório financeiro do período", h("div", { class: "grid" },
        h("div", { class: "form-grid" }, field("De", from), field("Até", to)),
        h("small", null, "Recebimentos, estornos, previstos, inadimplência e contratos novos do período."),
        fmtButtons((f) => "/api/exports/financial" + qs({ date_from: from.value, date_to: to.value, fmt: f })))),
      card("Lista de clientes", h("div", { class: "grid" },
        h("small", null, "Clientes ativos com contato, saldo em aberto e situação de autorização de mensagens."),
        fmtButtons((f) => `/api/exports/clients?fmt=${f}`)))),
    h("p", { class: "muted mt" }, "Recibos, extratos e fichas de cliente ficam nas telas do contrato e do cliente."),
    card("Exportações recentes", hist.length ? table([
      { label: "Quando", render: (x) => fmtDateTime(x.at) }, { label: "Quem", render: (x) => x.who || "—" },
      { label: "Relatório", render: (x) => NAMES[x.report] || x.report }, { label: "Formato", render: (x) => (x.format || "").toUpperCase() },
    ], hist.slice(0, 30)) : empty("Nenhuma exportação ainda.", "report")));
}
