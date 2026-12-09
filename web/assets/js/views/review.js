// Área de conferência: registros importados duvidosos e contratos que exigem análise.
// Nenhum registro aqui gera lembrete, mensagem ou cobrança automática.
import { get, post, qs } from "../api.js";
import { h, clear, icon, money, fmtDate, fmtDateTime, pageHead, card, empty, notice, table, tabs, pager, badge, kv, modal, field, select, busy, toast } from "../ui.js";
import { navigate } from "../app.js";
import { clientPicker } from "./clients.js";

export const entities = ["legacy", "contract", "import"];

let tab = "legacy";
let status = "pending,legal_review";
let page = 1;

export async function render({ el }) {
  const reload = () => render({ el });
  let body;
  if (tab === "legacy") {
    const data = await get("/api/legacy" + qs({ review_status: status, page, page_size: 50 }));
    const sel = select("st", [["pending,legal_review", "A conferir"], ["pending", "Pendentes"], ["legal_review", "Conferência jurídica"], ["validated", "Validados"], ["rejected", "Rejeitados"], ["converted", "Convertidos em contrato"]], status);
    sel.onchange = () => { status = sel.value; page = 1; reload(); };
    body = h("div", { class: "grid" },
      notice("Registros vindos de importações. Confira cada um com o documento original antes de validar. Valores com juros acima do teto, cobranças sem comprovação ou dados incompletos devem ir para conferência jurídica ou ser rejeitados.", "info"),
      h("div", { class: "row-flex" }, sel, h("small", null, `${data.total} registro(s)`)),
      card(null, data.items.length ? table([
        { label: "Cliente", render: (r) => h("div", null, h("div", null, r.client_name || r.client_name_raw || h("span", { class: "muted" }, "(sem nome)")), h("small", null, r.source_ref)) },
        { label: "Datas", render: (r) => h("small", null, [r.date_raw ? `Data: ${r.date_raw}` : null, r.due_date_raw ? `Venc.: ${r.due_date_raw}` : null].filter(Boolean).join(" · ") || "—") },
        { label: "Original", num: true, render: (r) => (r.original_amount ? money(r.original_amount) : h("small", { class: "muted" }, r.amount_raw || "—")) },
        { label: "Pago", num: true, render: (r) => (r.paid_amount ? money(r.paid_amount) : h("small", { class: "muted" }, r.paid_raw || "—")) },
        { label: "Situação", render: (r) => badge("legacy", r.review_status) },
      ], data.items, { onRow: (r) => legacyModal(r, reload) }) : empty("Nada para conferir.", "shield")),
      pager(page, 50, data.total, (p) => { page = p; reload(); }));
  } else {
    const st = tab === "legal" ? "legal_review" : "disputed";
    const data = await get("/api/contracts" + qs({ status: st, page_size: 100 }));
    body = h("div", { class: "grid" },
      notice(tab === "legal"
        ? "Contratos com taxa acima do teto configurado ou enviados para análise. Ficam sem lembretes e mensagens até um administrador revisar (ajustar as condições ou cancelar)."
        : "Contratos contestados pelo cliente. Mensagens de cobrança ficam bloqueadas até a resolução.", tab === "legal" ? "warn" : "bad"),
      card(null, data.items.length ? table([
        { label: "Nº", render: (k) => String(k.number) }, { label: "Cliente", render: (k) => k.client_name },
        { label: "Motivo", render: (k) => h("small", null, k.status_reason || "—") }, { label: "Taxa", render: (k) => `${String(Number(k.monthly_rate)).replace(".", ",")}% a.m.` },
        { label: "Em aberto", num: true, render: (k) => money(k.open_total) },
      ], data.items, { onRow: (k) => navigate(`#/contratos/${k.id}`) }) : empty("Nenhum contrato nesta situação.", "file")));
  }
  clear(el,
    pageHead("Conferência", "Itens que precisam de análise humana antes de qualquer cobrança"),
    tabs([["legacy", "Registros importados"], ["legal", "Conferência jurídica"], ["disputed", "Contestações"]], tab, (k) => { tab = k; page = 1; reload(); }),
    body);
}

function legacyModal(r, reload) {
  let client = r.client_id ? { id: r.client_id, full_name: r.client_name } : null;
  const notes = h("textarea", { rows: 3, placeholder: "Anotação da conferência (obrigatória): o que foi verificado e com base em qual documento" }, r.review_notes || "");
  const err = h("div");
  const done = r.review_status === "converted";
  const act = (label, st, cls = "") => h("button", { class: "btn " + cls, type: "button", onclick: (e) => busy(e.currentTarget, async () => {
    if (notes.value.trim().length < 3) { clear(err, notice("Escreva a anotação da conferência.", "bad")); return; }
    try {
      await post(`/api/legacy/${r.id}/review`, { review_status: st, notes: notes.value.trim(), client_id: client ? client.id : null });
      m.close(); toast("Conferência registrada.", "ok"); reload();
    } catch (er) { clear(err, notice(er.message, "bad")); }
  }) }, label);

  const m = modal({
    title: "Conferir registro importado", wide: true,
    body: [
      err,
      kv([
        ["Situação", badge("legacy", r.review_status)], ["Origem", r.source_ref], ["Nome lido", r.client_name_raw], ["Telefone lido", r.phone_raw], ["Documento lido", r.document_raw],
        ["Data lida", r.date_raw], ["Vencimento lido", r.due_date_raw],
        ["Valor original", r.original_amount ? money(r.original_amount) : r.amount_raw], ["Valor pago", r.paid_amount ? money(r.paid_amount) : r.paid_raw], ["Observações", r.notes],
        r.reviewed_by ? ["Última conferência", `${r.reviewed_by} · ${fmtDateTime(r.reviewed_at)}${r.review_notes ? " — " + r.review_notes : ""}`] : null,
        r.converted_contract_id ? ["Contrato", h("a", { href: `#/contratos/${r.converted_contract_id}`, onclick: () => m.close() }, "Abrir contrato")] : null,
      ]),
      h("details", null, h("summary", null, "Linha original do arquivo"), h("pre", { class: "json" }, JSON.stringify(r.raw, null, 2))),
      done ? null : field("Cliente vinculado", clientPicker(client, (c) => { client = c; })),
      done ? null : field("Anotação", notes),
      done ? null : h("small", null, "Validar NÃO cria cobrança. Para passar a acompanhar, crie um contrato novo com as condições confirmadas e marque o registro como convertido."),
    ],
    foot: done ? null : h("div", { class: "actions" },
      act("Rejeitar", "rejected", "danger"), act("Conferência jurídica", "legal_review"), act("Validar", "validated", "primary"),
      r.review_status === "validated" ? h("button", { class: "btn", type: "button", onclick: () => { m.close(); convertModal(r, client, reload); } }, "Marcar como convertido") : null,
      r.review_status === "validated" && client ? h("a", { class: "btn", href: `#/contratos/novo?cliente=${client.id}`, onclick: () => m.close() }, icon("plus"), "Criar contrato") : null),
  });
}

async function convertModal(r, client, reload) {
  if (!client) { toast("Vincule um cliente ao registro antes.", "info"); return; }
  const d = await get(`/api/clients/${client.id}`);
  const options = d.contracts.filter((k) => k.status !== "cancelled");
  if (!options.length) { toast("Este cliente ainda não tem contrato. Crie o contrato primeiro.", "info"); return; }
  const sel = select("contract", options.map((k) => [k.id, `Nº ${k.number} · ${fmtDate(k.start_date)} · ${k.status_label}`]), options[0].id);
  const save = h("button", { class: "btn primary", type: "button" }, "Confirmar");
  const err = h("div");
  const m = modal({ title: "Vincular registro ao contrato", body: [err, field("Contrato criado a partir deste registro", sel)], foot: h("div", { class: "actions" }, save) });
  save.onclick = () => busy(save, async () => {
    try { await post(`/api/legacy/${r.id}/converted`, { contract_id: sel.value }); m.close(); toast("Registro marcado como convertido.", "ok"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}
