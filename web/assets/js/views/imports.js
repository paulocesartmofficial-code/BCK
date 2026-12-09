// Central de importação: arquivos antigos → revisão linha a linha → registros EM CONFERÊNCIA.
// Nada é inventado: campo ausente fica vazio, o arquivo original é guardado e pode ser baixado.
import { get, post, patch, upload, download, qs } from "../api.js";
import {
  h, clear, icon, money, fmtDate, fmtDateTime, fmtBytes, pageHead, card, empty, notice, table, pager, badge, modal, confirmDialog,
  field, busy, toast, showError, kv,
} from "../ui.js";
import { navigate } from "../app.js";
import { clientPicker } from "./clients.js";

export const entities = ["import"];

const ACCEPT = ".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx,.xlsm,.csv,.json";
const STEPS = ["Envio", "Validação", "Extração", "OCR", "Mapeamento", "Normalização", "Duplicidades", "Revisão", "Aprovação", "Importação", "Conferência", "Relatório"];
const STEP_AT = { uploading: 0, uploaded: 1, processing: 3, review: 7, committed: 11, reverted: 11, failed: 2 };

export async function render(ctx) {
  if (ctx.sub === "detail") return renderBatch(ctx);
  return renderList(ctx);
}

async function renderList({ el }) {
  const batches = await get("/api/imports");
  const files = h("input", { type: "file", multiple: true, accept: ACCEPT, class: "hidden" });
  const label = h("input", { placeholder: "Nome do lote (opcional), ex.: Planilha antiga 2024" });
  const chosen = h("small", null, "Nenhum arquivo selecionado");
  const sendBtn = h("button", { class: "btn primary", type: "button", disabled: true }, icon("upload"), "Enviar para análise");
  const zone = h("div", { class: "dropzone", tabindex: "0", role: "button", onclick: () => files.click(), onkeydown: (e) => { if (e.key === "Enter") files.click(); } },
    icon("upload", "icon big"), h("div", null, h("strong", null, "Toque para escolher arquivos"), " ou arraste aqui"),
    h("small", null, "PDF, imagens (PNG/JPG, lidas por OCR local), Word, Excel (XLS/XLSX/XLSM — macros nunca são executadas), CSV e JSON."));
  let picked = [];
  const pick = (list) => { picked = [...list]; chosen.textContent = picked.length ? picked.map((f) => `${f.name} (${fmtBytes(f.size)})`).join(" · ") : "Nenhum arquivo selecionado"; sendBtn.disabled = !picked.length; };
  files.onchange = () => pick(files.files);
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); pick(e.dataTransfer.files); });
  sendBtn.onclick = () => busy(sendBtn, async () => {
    const fd = new FormData();
    picked.forEach((f) => fd.append("files", f));
    if (label.value.trim()) fd.append("label", label.value.trim());
    try {
      const b = await upload("/api/imports", fd);
      toast("Arquivos recebidos. A análise roda no servidor; você pode sair desta tela.", "ok", 6000);
      navigate(`#/importacoes/${b.id}`);
    } catch (e) { showError(e); }
  });

  clear(el,
    pageHead("Importações", "Traga dados do sistema antigo com revisão antes de qualquer gravação"),
    h("div", { class: "grid two" },
      card("Nova importação", h("div", { class: "grid" }, zone, files, chosen, field("Nome do lote", label), h("div", { class: "actions" }, sendBtn))),
      card("Como funciona", h("ol", { class: "steps-list" },
        h("li", null, "O servidor confere o tipo real de cada arquivo e guarda o original."),
        h("li", null, "Extrai tabelas e textos (OCR local com Tesseract para imagens e PDFs escaneados)."),
        h("li", null, "Reconhece colunas (nome, telefone, CPF, datas, valores) e aponta problemas e duplicidades."),
        h("li", null, "Você revisa, corrige e aprova linha por linha."),
        h("li", null, "As linhas aprovadas viram registros EM CONFERÊNCIA — sem lembretes nem cobrança automática."),
        h("li", null, "Um lote inteiro pode ser desfeito depois, com justificativa.")))),
    h("div", { class: "mt" }, card("Lotes", batches.length ? table([
      { label: "Lote", render: (b) => h("div", null, h("div", null, b.label), h("small", null, `${b.files.length} arquivo(s) · ${b.created_by || ""} · ${fmtDateTime(b.created_at)}`)) },
      { label: "Situação", render: (b) => badge("batch", b.status) },
      { label: "Linhas", num: true, render: (b) => String((b.summary && b.summary.rows) || 0) },
    ], batches, { onRow: (b) => navigate(`#/importacoes/${b.id}`) }) : empty("Nenhuma importação ainda.", "upload"))));
}

// ---------------------------------------------------------------- lote
let rowFilter = "";
let rowPage = 1;
let pollTimer = null;

async function renderBatch({ el, params }) {
  clearTimeout(pollTimer);
  const id = params[0];
  const b = await get(`/api/imports/${id}` + qs({ status: rowFilter, page: rowPage, page_size: 50 }));
  const reload = () => renderBatch({ el, params });
  const step = STEP_AT[b.status] ?? 0;
  const counts = b.row_counts || {};
  const processing = ["uploading", "uploaded", "processing"].includes(b.status);
  if (processing) pollTimer = setTimeout(() => { if (location.hash.endsWith(id)) reload(); }, 3000);

  const actions = [];
  if (b.status === "review") {
    actions.push(h("button", { class: "btn", onclick: (e) => busy(e.currentTarget, async () => { const r = await post(`/api/imports/${id}/approve-ok`); toast(`${r.approved} linha(s) sem problemas aprovadas.`, "ok"); reload(); }) }, icon("check"), "Aprovar linhas sem problemas"));
    actions.push(h("button", { class: "btn primary", onclick: () => commitFlow(b, reload) }, "Importar aprovadas"));
  }
  if (b.status === "review" || b.status === "failed") actions.push(h("button", { class: "btn", onclick: (e) => busy(e.currentTarget, async () => { await post(`/api/imports/${id}/reprocess`); reload(); }) }, icon("refresh"), "Reprocessar"));
  if (b.status === "committed") actions.push(h("button", { class: "btn danger", onclick: () => revertFlow(b, reload) }, "Desfazer importação"));

  const filterBtns = h("div", { class: "row-flex" }, [["", "Todas"], ["ok", "Prontas"], ["incomplete", "Incompletas"], ["duplicate", "Duplicidades"], ["approved", "Aprovadas"], ["rejected", "Rejeitadas"], ["imported", "Importadas"]].map(([k, l]) =>
    h("button", { class: "btn sm" + (rowFilter === k ? " primary" : ""), onclick: () => { rowFilter = k; rowPage = 1; reload(); } }, `${l}${k && counts[k] !== undefined ? ` (${counts[k]})` : k === "" ? ` (${b.rows_total})` : ""}`)));

  clear(el,
    pageHead(b.label, `${b.created_by || ""} · ${fmtDateTime(b.created_at)}`, badge("batch", b.status), ...actions),
    h("div", { class: "steps mb" }, STEPS.map((s, i) => h("span", { class: i <= step ? "on" : null }, `${i + 1}. ${s}`))),
    processing ? notice(h("span", null, h("span", { class: "spinner" }), " Analisando os arquivos no servidor… esta tela atualiza sozinha."), "info") : null,
    b.status === "failed" ? notice(`A análise falhou: ${b.error || "erro desconhecido"}. Os arquivos originais estão guardados; você pode reprocessar.`, "bad") : null,
    b.status === "committed" && b.summary && b.summary.commit ? notice(`Importado: ${b.summary.commit.legacy_records} registro(s) em conferência · ${b.summary.commit.clients_created} cliente(s) criado(s) · ${b.summary.commit.clients_linked} vinculado(s) a clientes existentes · ${b.summary.commit.not_imported} linha(s) não importada(s). `, "ok") : null,
    b.status === "reverted" ? notice(`Importação desfeita em ${fmtDateTime(b.reverted_at)}: ${b.revert_reason || ""}`, "info") : null,
    h("div", { class: "grid two mt" },
      card(`Linhas (${b.rows_total})`, h("div", { class: "grid" }, filterBtns, b.rows.length ? rowsTable(b, reload) : empty(processing ? "Aguardando a análise." : "Nenhuma linha neste filtro."), pager(rowPage, 50, rowFilterTotal(b), (p) => { rowPage = p; reload(); }))),
      card("Arquivos originais", h("div", { class: "list" }, b.files.map((f) => h("div", { class: "row" },
        h("div", { class: "grow" }, h("div", { class: "ellipsis" }, f.name), h("small", null, `${f.kind.toUpperCase()} · ${fmtBytes(f.size)} · ${f.method || "—"}${f.error ? " · " + f.error : ""}`), h("small", { class: "block mono ellipsis", title: f.sha256 }, `SHA-256 ${f.sha256.slice(0, 16)}…`)),
        h("button", { class: "btn sm", title: "Baixar original", onclick: (e) => busy(e.currentTarget, () => download(`/api/imports/files/${f.id}/original`, f.name).catch(showError)) }, icon("download"))))))));
  return () => clearTimeout(pollTimer);
}

function rowFilterTotal(b) { return rowFilter ? (b.row_counts || {})[rowFilter] || 0 : b.rows_total; }

function rowsTable(b, reload) {
  const editable = b.status === "review";
  return table([
    { label: "Origem", render: (r) => h("small", null, r.source_ref) },
    { label: "Cliente", render: (r) => h("div", null, h("div", null, r.mapped.name || h("span", { class: "muted" }, "(sem nome)")), r.mapped.phone ? h("small", null, r.mapped.phone) : null) },
    { label: "Valores", render: (r) => h("div", null, r.mapped.original_amount ? h("div", null, "Original ", money(r.mapped.original_amount)) : null, r.mapped.paid_amount ? h("small", { class: "block" }, "Pago ", money(r.mapped.paid_amount)) : null, !r.mapped.original_amount && !r.mapped.paid_amount ? "—" : null) },
    { label: "Situação", render: (r) => h("div", null, badge("row", r.status), r.issues && r.issues.length ? h("small", { class: "block" }, r.issues.join(" · ")) : null) },
    { label: "", render: (r) => (editable && r.status !== "imported" ? h("button", { class: "btn sm", onclick: (e) => { e.stopPropagation(); rowModal(b, r, reload); } }, "Revisar") : null) },
  ], b.rows, { onRow: (r) => rowModal(b, r, reload) });
}

function rowModal(b, r, reload) {
  const editable = b.status === "review" && r.status !== "imported";
  const labels = b.fields || {};
  const inputs = {};
  const order = ["name", "phone", "document", "date", "due_date", "original_amount", "paid_amount", "notes", "receipt"];
  for (const f of order) {
    const val = r.mapped[f] ?? "";
    inputs[f] = h("input", { value: val, disabled: !editable ? true : undefined, placeholder: r.mapped[f + "_raw"] ? `lido: ${r.mapped[f + "_raw"]}` : "" });
  }
  let link = r.duplicate_client_id ? { id: r.duplicate_client_id } : null;
  const err = h("div");
  const linkBox = h("div", { class: "grid" },
    r.duplicate_client_id ? notice(h("span", null, "Possível cliente já cadastrado. Ao importar, o registro será VINCULADO a ele. ", h("a", { href: `#/clientes/${r.duplicate_client_id}`, target: "_blank" }, "Ver cliente")), "warn") : null,
    editable ? field("Vincular a cliente existente (opcional)", clientPicker(null, (c) => { link = c; })) : null);
  const btn = (label, cls, status) => h("button", { class: "btn " + cls, type: "button", onclick: (e) => busy(e.currentTarget, () => save(status)) }, label);
  const m = modal({
    title: "Revisar linha", wide: true,
    body: [
      err,
      r.issues && r.issues.length ? notice(r.issues.join(" · "), "warn") : null,
      h("div", { class: "form-grid" }, order.map((f) => field(labels[f] || f, inputs[f], f === "notes" ? "full" : ""))),
      linkBox,
      h("details", null, h("summary", null, "Dados originais desta linha"), h("pre", { class: "json" }, JSON.stringify(r.raw, null, 2))),
      h("small", null, "Corrija apenas com base no documento original. Campos sem informação devem ficar vazios."),
    ],
    foot: editable ? h("div", { class: "actions" },
      btn("Rejeitar", "danger", "rejected"),
      r.duplicate_client_id ? h("button", { class: "btn", type: "button", onclick: (e) => busy(e.currentTarget, async () => { try { await patch(`/api/imports/${b.id}/rows/${r.id}`, { create_new_client: true }); m.close(); reload(); } catch (er) { clear(err, notice(er.message, "bad")); } }) }, "É outra pessoa") : null,
      btn("Salvar correções", "", null),
      btn("Salvar e aprovar", "primary", "approved")) : null,
  });
  async function save(status) {
    clear(err);
    const mapped = {};
    let changed = false;
    for (const f of order) {
      const v = inputs[f].value.trim();
      mapped[f] = v === "" ? null : v;
      if ((r.mapped[f] ?? null) !== mapped[f]) changed = true;
    }
    const body = {};
    if (changed) body.mapped = mapped;
    if (link && link.id !== r.duplicate_client_id) body.link_client_id = link.id;
    if (status) body.status = status;
    try { await patch(`/api/imports/${b.id}/rows/${r.id}`, body); m.close(); reload(); } catch (e) { clear(err, notice(e.message, "bad")); }
  }
}

async function commitFlow(b, reload) {
  const approved = (b.row_counts || {}).approved || 0;
  if (!approved) { toast("Nenhuma linha aprovada ainda.", "info"); return; }
  const ok = await confirmDialog({
    title: "Importar linhas aprovadas",
    message: `${approved} linha(s) aprovada(s) serão gravadas como registros EM CONFERÊNCIA (sem cobrança automática). Clientes novos serão criados sem autorização de mensagens. As demais linhas ficam fora. Você poderá desfazer o lote depois.`,
    confirmLabel: "Importar",
  });
  if (!ok) return;
  try {
    const r = await post(`/api/imports/${b.id}/commit`, { confirm: true });
    toast(`Importado: ${r.legacy_records} registro(s) em conferência.`, "ok", 6000);
    reload();
  } catch (e) { showError(e); }
}

async function revertFlow(b, reload) {
  const reason = await confirmDialog({ title: "Desfazer importação", message: "Os registros em conferência deste lote serão arquivados e os clientes criados por ele (sem contratos ou pagamentos) também. Nada é apagado do histórico.", reason: true, danger: true, confirmLabel: "Desfazer" });
  if (!reason) return;
  try { const r = await post(`/api/imports/${b.id}/revert`, { reason }); toast("Importação desfeita.", "ok"); reload(); return r; } catch (e) { showError(e); }
}

export { kv, fmtDate };
