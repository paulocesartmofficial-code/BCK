// Mensagens por WhatsApp com abertura manual da conversa (o administrador revisa e envia).
// Bloqueios: sem autorização, pedido de não receber, contrato contestado/em conferência,
// fora do horário (8h–20h, seg–sáb), intervalo mínimo entre mensagens e duplicidade.
import { get, post, put, qs } from "../api.js";
import { h, clear, icon, fmtDateTime, pageHead, card, empty, notice, table, tabs, modal, field, select, busy, toast, showError } from "../ui.js";
import { clientPicker, commStatus } from "./clients.js";

export const entities = ["template", "communication", "client"];

let tab = "send";

export async function render({ el, query }) {
  const reload = () => render({ el, query: new URLSearchParams() });
  let body;
  if (tab === "send") body = await sendPanel(query);
  else if (tab === "templates") body = await templatesPanel(reload);
  else body = await historyPanel();
  clear(el,
    pageHead("Mensagens", "Lembretes e recibos com respeito: nada de ameaças, exposição ou insistência"),
    tabs([["send", "Preparar mensagem"], ["templates", "Modelos"], ["history", "Histórico"]], tab, (k) => { tab = k; reload(); }),
    body);
}

async function sendPanel(query) {
  const tpls = (await get("/api/messaging/templates")).items.filter((t) => t.active);
  let client = null;
  let contracts = [];
  const preId = query.get("cliente");
  if (preId) { try { const d = await get(`/api/clients/${preId}`); client = d.client; contracts = d.contracts; } catch { client = null; } }
  const contractSel = h("select");
  const fillContracts = (pre) => {
    clear(contractSel, h("option", { value: "" }, "— sem contrato —"), contracts.filter((k) => k.status === "active").map((k) => h("option", { value: k.id, selected: k.id === pre ? true : undefined }, `Nº ${k.number} · próximo venc. ${k.next_due_date || "—"}`)));
  };
  fillContracts(query.get("contrato"));
  const picker = clientPicker(client, async (c) => { client = c; contracts = (await get(`/api/clients/${c.id}`)).contracts; fillContracts(null); });
  const tplSel = select("tpl", tpls.map((t) => [t.id, t.name]), tpls[0] && tpls[0].id);
  const receipt = h("input", { inputmode: "numeric", placeholder: "Nº do recibo (para o modelo de recibo)" });
  const out = h("div");
  const prepBtn = h("button", { class: "btn primary", type: "button" }, "Pré-visualizar");
  prepBtn.onclick = () => busy(prepBtn, async () => {
    if (!client) { clear(out, notice("Selecione o cliente.", "bad")); return; }
    try {
      const r = await post("/api/messaging/prepare", { client_id: client.id, template_id: Number(tplSel.value), contract_id: contractSel.value || null, receipt_number: receipt.value ? Number(receipt.value) : null });
      clear(out, previewBox(r, () => clear(out)));
    } catch (e) { clear(out, notice(e.message, "bad")); }
  });
  if (!tpls.length) return notice("Nenhum modelo ativo. Crie um em “Modelos”.", "warn");
  return h("div", { class: "grid two" },
    card("Dados", h("div", { class: "grid" }, field("Cliente", picker), field("Modelo", tplSel), field("Contrato", contractSel), field("Recibo", receipt), h("div", { class: "actions" }, prepBtn))),
    card("Pré-visualização", h("div", { class: "grid" }, out, h("small", null, "A conversa abre no WhatsApp com o texto pronto. Você revisa e envia pelo próprio aplicativo; depois confirme aqui para manter o histórico."))));
}

function previewBox(r, onDone) {
  const bubble = h("div", { class: "bubble" }, r.text);
  if (r.blocked) return h("div", { class: "grid" }, bubble, h("div", { class: "notice bad" }, icon("alert"), h("div", null, h("strong", null, "Envio bloqueado"), h("ul", null, r.reasons.map((x) => h("li", null, x))))));
  const confirmBtn = h("button", { class: "btn primary", type: "button", disabled: true }, icon("check"), "Confirmei o envio");
  const cancelBtn = h("button", { class: "btn", type: "button" }, "Não enviar");
  const open = h("a", { class: "btn wa", href: r.whatsapp_url, target: "_blank", rel: "noopener noreferrer", onclick: () => { confirmBtn.disabled = false; } }, icon("whatsapp"), "Abrir no WhatsApp");
  confirmBtn.onclick = () => busy(confirmBtn, async () => { try { await post(`/api/messaging/${r.communication_id}/confirm`); toast("Envio registrado no histórico.", "ok"); onDone(); } catch (e) { showError(e); } });
  cancelBtn.onclick = () => busy(cancelBtn, async () => { try { await post(`/api/messaging/${r.communication_id}/cancel`); toast("Mensagem descartada.", "info"); onDone(); } catch (e) { showError(e); } });
  return h("div", { class: "grid" }, bubble, h("div", { class: "row-flex" }, open, confirmBtn, cancelBtn));
}

async function templatesPanel(reload) {
  const r = await get("/api/messaging/templates");
  return h("div", { class: "grid" },
    notice(h("span", null, "Use os campos ", r.placeholders.map((p) => h("code", null, p + " ")), ". Termos ameaçadores ou constrangedores são recusados automaticamente. O texto “Se preferir não receber mais mensagens…” é acrescentado sempre."), "info"),
    h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => templateModal(null, r.placeholders, reload) }, icon("plus"), "Novo modelo")),
    card(null, r.items.length ? table([
      { label: "Nome", render: (t) => t.name }, { label: "Texto", render: (t) => h("small", null, t.body) },
      { label: "Situação", render: (t) => h("span", { class: "badge " + (t.active ? "ok" : "") }, t.active ? "Ativo" : "Inativo") },
    ], r.items, { onRow: (t) => templateModal(t, r.placeholders, reload) }) : empty("Nenhum modelo.", "message")));
}

function templateModal(t, placeholders, reload) {
  const name = h("input", { value: t ? t.name : "" });
  const body = h("textarea", { rows: 6 }, t ? t.body : "");
  const active = h("input", { type: "checkbox", checked: t ? t.active : true });
  const sample = { "{NOME}": "Maria", "{VALOR}": "R$ 300,00", "{DATA}": "10/01/2027", "{CONTRATO}": "12", "{RECIBO}": "45", "{EMPRESA}": "BCK Finance" };
  const prev = h("div", { class: "bubble" });
  const upd = () => { prev.textContent = Object.entries(sample).reduce((s, [k, v]) => s.split(k).join(v), body.value) + "\n\nSe preferir não receber mais mensagens por aqui, é só responder SAIR."; };
  body.addEventListener("input", upd); upd();
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Salvar modelo");
  const m = modal({
    title: t ? "Editar modelo" : "Novo modelo", wide: true,
    body: [err, field("Nome", name), field("Texto", body), h("div", { class: "row-flex" }, placeholders.map((p) => h("button", { class: "btn sm", type: "button", onclick: () => { body.setRangeText(p, body.selectionStart, body.selectionEnd, "end"); upd(); body.focus(); } }, p))),
      h("label", { class: "check" }, active, "Modelo ativo"), h("h3", null, "Exemplo com dados fictícios"), prev],
    foot: h("div", { class: "actions" }, save),
  });
  save.onclick = () => busy(save, async () => {
    const payload = { name: name.value.trim(), body: body.value.trim(), active: active.checked };
    try { if (t) await put(`/api/messaging/templates/${t.id}`, payload); else await post("/api/messaging/templates", payload); m.close(); toast("Modelo salvo.", "ok"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

async function historyPanel() {
  const r = await get("/api/messaging/history" + qs({ limit: 100 }));
  const items = Array.isArray(r) ? r : r.items || [];
  return card(null, items.length ? table([
    { label: "Data", render: (m) => fmtDateTime(m.prepared_at) }, { label: "Cliente", render: (m) => h("a", { href: `#/clientes/${m.client_id}` }, m.client_name) },
    { label: "Mensagem", render: (m) => h("small", null, m.body) }, { label: "Por", render: (m) => m.prepared_by || "—" },
    { label: "Situação", render: (m) => h("span", { class: "badge " + (m.status === "sent" ? "ok" : m.status === "cancelled" ? "" : "warn") }, commStatus(m.status)) },
  ], items) : empty("Nenhuma mensagem no histórico.", "message"));
}
