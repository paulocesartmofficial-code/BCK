// Clientes (LGPD: dados mínimos, consentimento registrado, exportação dos próprios dados).
import { get, post, put, upload, download, qs } from "../api.js";
import {
  h, clear, icon, money, fmtDate, fmtDateTime, fmtPhone, fmtBytes, pageHead, card, empty, notice, table, tabs, pager, kv, badge,
  modal, confirmDialog, field, formData, busy, toast, showError, debounce,
} from "../ui.js";
import { navigate } from "../app.js";

export const entities = ["client", "contract", "payment", "document", "communication"];

let listState = { q: "", archived: false, page: 1 };

export async function render(ctx) {
  if (ctx.sub === "detail") return renderDetail(ctx);
  return renderList(ctx);
}

// ---------------------------------------------------------------- lista
async function renderList({ el }) {
  const data = await get("/api/clients" + qs({ q: listState.q, archived: listState.archived ? "true" : "", page: listState.page, page_size: 30 }));
  const search = h("input", { type: "search", placeholder: "Nome, telefone ou CPF", value: listState.q, "aria-label": "Filtrar clientes" });
  const reload = () => renderList({ el });
  search.addEventListener("input", debounce(() => { listState = { ...listState, q: search.value.trim(), page: 1 }; reload().then(() => { const s = el.querySelector('input[type="search"]'); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }); }, 350));
  const arch = h("label", { class: "check" }, h("input", { type: "checkbox", checked: listState.archived, onchange: (e) => { listState = { ...listState, archived: e.target.checked, page: 1 }; reload(); } }), "Mostrar arquivados");

  clear(el,
    pageHead("Clientes", `${data.total} cliente(s)`, h("button", { class: "btn primary", onclick: () => clientForm(null, (c) => navigate(`#/clientes/${c.id}`)) }, icon("plus"), "Novo cliente")),
    h("div", { class: "card" },
      h("div", { class: "card-head" }, h("div", { class: "grow" }, search), arch),
      data.items.length
        ? table([
          { label: "Nome", render: (c) => h("div", null, h("div", null, c.full_name), c.archived_at ? h("span", { class: "badge" }, "Arquivado") : null) },
          { label: "Telefone", render: (c) => fmtPhone(c.phone) },
          { label: "CPF", render: (c) => c.cpf || "—" },
          { label: "Mensagens", render: (c) => (c.msg_opt_out ? h("span", { class: "badge bad" }, "Não quer receber") : c.whatsapp_consent ? h("span", { class: "badge ok" }, "Autorizado") : h("span", { class: "badge" }, "Sem autorização")) },
          { label: "Em aberto", num: true, render: (c) => money(c.open_balance) },
        ], data.items, { onRow: (c) => navigate(`#/clientes/${c.id}`) })
        : empty(listState.q ? "Nenhum cliente encontrado para essa busca." : "Nenhum cliente cadastrado ainda.", "users")),
    pager(data.page, data.page_size, data.total, (p) => { listState.page = p; reload(); }));
}

// ---------------------------------------------------------------- formulário (novo / editar)
export function clientForm(c, onSaved) {
  const v = c || {};
  const f = h("form", { class: "form-grid", novalidate: true },
    field("Nome completo *", h("input", { name: "full_name", required: true, value: v.full_name || "", autocomplete: "off" }), "full"),
    field("CPF (opcional)", h("input", { name: "cpf", inputmode: "numeric", value: v.cpf || "", placeholder: "000.000.000-00" })),
    field("Telefone", h("input", { name: "phone", type: "tel", inputmode: "tel", value: v.phone || "" })),
    field("WhatsApp (se diferente)", h("input", { name: "whatsapp", type: "tel", inputmode: "tel", value: v.whatsapp && v.whatsapp !== v.phone ? v.whatsapp : "" })),
    field("E-mail", h("input", { name: "email", type: "email", value: v.email || "" })),
    field("Endereço", h("input", { name: "address", value: v.address || "" }), "full"),
    field("Observações", h("textarea", { name: "notes", rows: 3 }, v.notes || ""), "full"),
    h("div", { class: "full grid" },
      h("h3", null, "Comunicação"),
      h("label", { class: "check" }, h("input", { type: "checkbox", name: "whatsapp_consent", checked: !!v.whatsapp_consent }), "O cliente autorizou receber mensagens (lembretes e recibos) pelo WhatsApp."),
      field("Como a autorização foi dada", h("input", { name: "consent_source", value: v.consent_source || "", placeholder: "Ex.: verbalmente no atendimento em 05/12, por mensagem…" })),
      h("label", { class: "check" }, h("input", { type: "checkbox", name: "msg_opt_out", checked: !!v.msg_opt_out }), "O cliente pediu para NÃO receber mensagens."),
      h("small", null, "Colete só o necessário. Não registre dados de familiares, contatos de terceiros ou localização.")));
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, c ? "Salvar alterações" : "Cadastrar cliente");
  const m = modal({ title: c ? "Editar cliente" : "Novo cliente", body: [err, f], wide: true, foot: h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => m.close() }, "Cancelar"), save) });
  const submit = async (confirmDuplicate = false) => {
    clear(err);
    const body = formData(f);
    if (!body.full_name) { clear(err, notice("Informe o nome completo.", "bad")); return; }
    body.confirm_duplicate = confirmDuplicate;
    if (c) body.version = c.version;
    try {
      const saved = c ? await put(`/api/clients/${c.id}`, body) : await post("/api/clients", body);
      m.close();
      toast(c ? "Cliente atualizado." : "Cliente cadastrado.", "ok");
      onSaved && onSaved(saved.client || saved);
    } catch (e) {
      if (e.status === 409 && e.code === "possible_duplicate") {
        clear(err, h("div", { class: "notice warn" }, icon("alert"), h("div", { class: "grow" },
          h("strong", null, e.message), h("ul", null, (e.detail.duplicates || []).map((d) => h("li", null, h("a", { href: `#/clientes/${d.id}`, onclick: () => m.close() }, d.full_name), ` · ${fmtPhone(d.phone)}${d.cpf ? " · " + d.cpf : ""}`))),
          h("button", { class: "btn sm", type: "button", onclick: () => busy(save, () => submit(true)) }, "É outra pessoa — cadastrar mesmo assim"))));
      } else if (e.status === 409 && e.code === "duplicate_cpf") {
        clear(err, h("div", { class: "notice bad" }, icon("alert"), h("div", null, e.message, " ", (e.detail.duplicates || []).map((d) => h("a", { href: `#/clientes/${d.id}`, onclick: () => m.close() }, d.full_name)))));
      } else clear(err, notice(e.message, "bad"));
    }
  };
  save.onclick = () => busy(save, () => submit(false));
}

/** Seleção de cliente com busca (usada em contratos, agenda e importação). */
export function clientPicker(initial, onPick) {
  const wrap = h("div", { class: "grid" });
  const input = h("input", { type: "search", placeholder: "Buscar cliente por nome, telefone ou CPF", value: initial ? initial.full_name : "", autocomplete: "off" });
  const results = h("div", { class: "list card" });
  results.classList.add("hidden");
  input.addEventListener("input", debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) { results.classList.add("hidden"); return; }
    const r = await get("/api/clients" + qs({ q, page_size: 8 })).catch(() => ({ items: [] }));
    clear(results, r.items.length ? r.items.map((c) => h("button", { type: "button", class: "row btn ghost", onclick: () => { input.value = c.full_name; results.classList.add("hidden"); onPick(c); } },
      h("div", { class: "grow ellipsis right-none" }, c.full_name), h("small", null, fmtPhone(c.phone)))) : h("div", { class: "row muted" }, "Nenhum cliente encontrado"));
    results.classList.remove("hidden");
  }, 300));
  wrap.append(input, results);
  return wrap;
}

// ---------------------------------------------------------------- detalhe
const tabState = {};

async function renderDetail({ el, params }) {
  const id = params[0];
  const d = await get(`/api/clients/${id}`);
  const c = d.client;
  const active = tabState[id] || "dados";
  const reload = () => renderDetail({ el, params });

  const actions = c.archived_at
    ? [h("button", { class: "btn", onclick: (e) => busy(e.currentTarget, async () => { await post(`/api/clients/${id}/unarchive`); toast("Cliente reativado.", "ok"); reload(); }) }, "Reativar")]
    : [
      h("a", { class: "btn primary", href: `#/contratos/novo?cliente=${id}` }, icon("plus"), "Novo contrato"),
      h("button", { class: "btn", onclick: () => clientForm(c, reload) }, icon("edit"), "Editar"),
      h("button", { class: "btn", onclick: () => exportMenu(c) }, icon("download"), "Exportar"),
      h("button", { class: "btn danger", onclick: async () => {
        const reason = await confirmDialog({ title: "Arquivar cliente", message: "O cliente sai das listas, mas todo o histórico continua guardado e pode ser reativado.", reason: true, confirmLabel: "Arquivar", danger: true });
        if (!reason) return;
        try { await post(`/api/clients/${id}/archive`, { reason }); toast("Cliente arquivado.", "ok"); reload(); } catch (e) { showError(e); }
      } }, icon("archive"), "Arquivar"),
    ];

  const sections = {
    dados: () => h("div", { class: "grid two" },
      card("Dados cadastrais", kv([
        ["Nome", c.full_name], ["CPF", c.cpf], ["Telefone", fmtPhone(c.phone)], ["WhatsApp", fmtPhone(c.whatsapp)], ["E-mail", c.email], ["Endereço", c.address], ["Observações", c.notes],
        ["Origem", c.origin === "manual" ? "Cadastro manual" : "Importação"],
        ["Cadastrado", `${fmtDateTime(c.created_at)} por ${c.created_by || "—"}`], ["Última alteração", `${fmtDateTime(c.updated_at)} por ${c.updated_by || "—"}`],
        c.archived_at ? ["Arquivado", `${fmtDateTime(c.archived_at)} — ${c.archived_reason || ""}`] : null,
      ])),
      h("div", { class: "grid" },
        h("div", { class: "card kpi" }, h("div", { class: "label" }, "Saldo em aberto"), h("div", { class: "value" }, money(c.open_balance))),
        card("Comunicação", kv([
          ["Autorização", c.whatsapp_consent ? h("span", { class: "badge ok" }, "Autorizado") : h("span", { class: "badge" }, "Sem autorização")],
          ["Registrada em", c.consent_at ? fmtDateTime(c.consent_at) : null], ["Como", c.consent_source],
          ["Recusa", c.msg_opt_out ? h("span", { class: "badge bad" }, "Pediu para não receber") : "Não"],
        ])),
        d.legacy_records ? notice(h("span", null, `${d.legacy_records} registro(s) importado(s) ligados a este cliente aguardam conferência. `, h("a", { href: "#/conferencia" }, "Abrir")), "warn") : null)),
    contratos: () => card(null, d.contracts.length ? table([
      { label: "Nº", render: (k) => String(k.number) }, { label: "Situação", render: (k) => badge("contract", k.status) },
      { label: "Parcelas", render: (k) => `${k.installments_count} · ${k.frequency_label}` }, { label: "Próximo venc.", render: (k) => fmtDate(k.next_due_date) },
      { label: "Total", num: true, render: (k) => money(k.total_due) }, { label: "Em aberto", num: true, render: (k) => money(k.open_total) },
    ], d.contracts, { onRow: (k) => navigate(`#/contratos/${k.id}`) }) : empty("Nenhum contrato para este cliente.", "file")),
    pagamentos: () => card(null, d.payments.length ? table([
      { label: "Recibo", render: (p) => `nº ${p.receipt_number}` }, { label: "Data", render: (p) => fmtDate(p.paid_on) }, { label: "Contrato", render: (p) => h("a", { href: `#/contratos/${p.contract_id}` }, `nº ${p.contract_number}`) },
      { label: "Forma", render: (p) => p.method }, { label: "Situação", render: (p) => (p.reversed_at ? h("span", { class: "badge bad", title: p.reversal_reason }, "Estornado") : h("span", { class: "badge ok" }, "Válido")) },
      { label: "Valor", num: true, render: (p) => money(p.amount) },
    ], d.payments) : empty("Nenhum pagamento registrado.", "wallet")),
    documentos: () => documentsSection(c, d.documents, reload),
    mensagens: () => card(null, d.communications.length ? h("div", { class: "list" }, d.communications.map((m) => h("div", { class: "row" },
      h("div", { class: "grow" }, h("div", null, m.body), h("small", null, `${fmtDateTime(m.prepared_at)} · ${m.prepared_by || ""}`)),
      h("span", { class: "badge " + (m.status === "sent" ? "ok" : m.status === "cancelled" ? "" : "warn") }, commStatus(m.status)))))
      : empty("Nenhuma mensagem preparada para este cliente.", "message")),
  };

  clear(el,
    pageHead(c.full_name, c.archived_at ? "Cliente arquivado" : `Cliente desde ${fmtDate(c.created_at)}`, ...actions),
    tabs([["dados", "Dados"], ["contratos", `Contratos (${d.contracts.length})`], ["pagamentos", `Pagamentos (${d.payments.length})`], ["documentos", `Documentos (${d.documents.length})`], ["mensagens", "Mensagens"]], active, (k) => { tabState[id] = k; reload(); }),
    sections[active]());
}

export function commStatus(s) {
  return { prepared: "Preparada", sent: "Envio confirmado", cancelled: "Cancelada", blocked: "Bloqueada" }[s] || s;
}

function exportMenu(c) {
  const btn = (label, fn) => h("button", { class: "btn", type: "button", onclick: (e) => busy(e.currentTarget, async () => { try { await fn(); } catch (er) { showError(er); } }) }, icon("download"), label);
  modal({
    title: "Exportar dados do cliente",
    body: [
      h("h3", null, "Ficha do cliente"),
      h("div", { class: "row-flex" }, ["pdf", "docx", "xlsx", "csv", "png"].map((f) => btn(f.toUpperCase(), () => download(`/api/exports/client/${c.id}?fmt=${f}`)))),
      h("h3", null, "LGPD — dados pessoais do titular"),
      h("p", { class: "muted" }, "Arquivo JSON com todos os dados pessoais, contratos, pagamentos e mensagens deste cliente, para atender a um pedido de acesso do próprio titular. A exportação fica registrada na auditoria."),
      btn("Exportar dados (JSON)", () => download(`/api/clients/${c.id}/export`, `dados-cliente-${c.id}.json`)),
    ],
  });
}

function documentsSection(c, docs, reload) {
  const fileIn = h("input", { type: "file", accept: ".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx,.csv,image/*,application/pdf", class: "hidden" });
  const kind = h("select", null, [["documento", "Documento"], ["comprovante", "Comprovante"], ["contrato", "Contrato assinado"], ["outro", "Outro"]].map(([v, l]) => h("option", { value: v }, l)));
  const desc = h("input", { placeholder: "Descrição (opcional)" });
  const sendBtn = h("button", { class: "btn primary", type: "button", onclick: () => fileIn.click() }, icon("upload"), "Anexar arquivo");
  fileIn.onchange = () => {
    const f = fileIn.files[0];
    if (!f) return;
    busy(sendBtn, async () => {
      const fd = new FormData();
      fd.append("file", f); fd.append("kind", kind.value); if (desc.value.trim()) fd.append("description", desc.value.trim());
      try { await upload(`/api/clients/${c.id}/documents`, fd); toast("Documento anexado.", "ok"); reload(); } catch (e) { showError(e); }
      fileIn.value = "";
    });
  };
  return h("div", { class: "grid" },
    c.archived_at ? null : h("div", { class: "card pad row-flex" }, kind, h("div", { class: "grow" }, desc), sendBtn, fileIn, h("small", null, "PDF, imagens, Word, Excel ou CSV · até 25 MB. O tipo do arquivo é conferido pelo conteúdo.")),
    card(null, docs.length ? table([
      { label: "Arquivo", render: (d) => h("div", null, h("div", null, d.filename), d.description ? h("small", null, d.description) : null) },
      { label: "Tipo", render: (d) => d.kind }, { label: "Tamanho", render: (d) => fmtBytes(d.size) }, { label: "Enviado", render: (d) => `${fmtDateTime(d.created_at)} · ${d.uploaded_by || ""}` },
      { label: "", render: (d) => h("div", { class: "row-flex" },
        h("button", { class: "btn sm", onclick: (e) => busy(e.currentTarget, () => download(`/api/documents/${d.id}/download`, d.filename).catch(showError)) }, icon("download"), "Baixar"),
        h("button", { class: "btn sm danger", onclick: async () => {
          const reason = await confirmDialog({ title: "Arquivar documento", message: "O arquivo deixa de aparecer, mas continua guardado no servidor para auditoria.", reason: true, danger: true, confirmLabel: "Arquivar" });
          if (!reason) return;
          try { await post(`/api/documents/${d.id}/archive`, { reason }); reload(); } catch (e) { showError(e); }
        } }, "Arquivar")) },
    ], docs) : empty("Nenhum documento anexado.", "file")));
}

export { fmtDate };
