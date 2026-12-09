// Utilitários de interface. Todo texto vindo do servidor entra como textContent (nunca innerHTML).
import { icon } from "./icons.js";

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, v);
    }
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === undefined || c === null || c === false) continue;
    el.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}

export function clear(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

export { icon };

// ---------------------------------------------------------------- formatação (America/Sao_Paulo)
const TZ = "America/Sao_Paulo";
const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

/** Valores chegam como texto decimal ("1234.50"); só convertidos para exibir. */
export function fmtMoney(v) {
  if (v === null || v === undefined || v === "") return "—";
  return brl.format(Number(v));
}
export function money(v, cls = "") { return h("span", { class: ("money " + cls).trim() }, fmtMoney(v)); }

export function fmtDate(d) {
  if (!d) return "—";
  if (/^\d{4}-\d{2}-\d{2}$/.test(d)) { const [y, m, dd] = d.split("-"); return `${dd}/${m}/${y}`; }
  return new Date(d).toLocaleDateString("pt-BR", { timeZone: TZ });
}
export function fmtDateTime(d) {
  if (!d) return "—";
  return new Date(d).toLocaleString("pt-BR", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
export function fmtTime(d) { return d ? new Date(d).toLocaleTimeString("pt-BR", { timeZone: TZ, hour: "2-digit", minute: "2-digit" }) : ""; }
export function fmtBytes(n) {
  if (n === null || n === undefined) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; let v = Number(n);
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i ? 1 : 0).replace(".", ",")} ${u[i]}`;
}
export function fmtPhone(p) {
  if (!p) return "—";
  const d = String(p).replace(/\D/g, "");
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return p;
}

/** Data de hoje no fuso de São Paulo (AAAA-MM-DD). */
export function todaySP() {
  const p = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  return p;
}
export function monthRange(ref = todaySP()) {
  const [y, m] = ref.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${y}-${String(m).padStart(2, "0")}-01`, to: `${y}-${String(m).padStart(2, "0")}-${last}` };
}
export function addDays(iso, n) {
  const d = new Date(iso + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
export function addMonthsISO(iso, n) {
  const [y, m, d] = iso.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1 + n, 1));
  const last = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth() + 1, 0)).getUTCDate();
  return `${t.getUTCFullYear()}-${String(t.getUTCMonth() + 1).padStart(2, "0")}-${String(Math.min(d, last)).padStart(2, "0")}`;
}

/** Converte "1.234,56" / "1234.56" / "R$ 50" em "1234.56" (texto) sem passar por float. */
export function parseMoneyInput(s) {
  if (s === null || s === undefined) return null;
  let t = String(s).replace(/[R$\s]/g, "");
  if (!t) return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  if (!/^-?\d+(\.\d{1,2})?$/.test(t)) return null;
  return t;
}

// ---------------------------------------------------------------- status
const CONTRACT = {
  active: ["Ativo", "ok"], settled: ["Quitado", "info"], cancelled: ["Cancelado", ""], legal_review: ["Conferência jurídica", "warn"], disputed: ["Em contestação", "bad"],
};
const INSTALLMENT = { open: ["Em aberto", ""], partial: ["Parcial", "warn"], paid: ["Paga", "ok"], overdue: ["Vencida", "bad"], cancelled: ["Cancelada", ""] };
const ROW = {
  ok: ["Pronta", "ok"], incomplete: ["Incompleta", "warn"], duplicate: ["Possível duplicidade", "bad"], approved: ["Aprovada", "gold"], rejected: ["Rejeitada", ""], imported: ["Importada", "info"], pending: ["Pendente", ""],
};
const BATCH = { uploading: ["Enviando", ""], uploaded: ["Na fila", "info"], processing: ["Processando", "info"], review: ["Em revisão", "warn"], committed: ["Importado", "ok"], reverted: ["Desfeito", ""], failed: ["Falhou", "bad"] };
const LEGACY = { pending: ["Pendente", "warn"], legal_review: ["Conferência jurídica", "bad"], validated: ["Validado", "ok"], rejected: ["Rejeitado", ""], converted: ["Convertido", "info"] };
const MAPS = { contract: CONTRACT, installment: INSTALLMENT, row: ROW, batch: BATCH, legacy: LEGACY };

export function badge(kind, status) {
  const [label, cls] = (MAPS[kind] && MAPS[kind][status]) || [status, ""];
  return h("span", { class: "badge " + cls }, label);
}
export const statusLabel = (kind, s) => ((MAPS[kind] && MAPS[kind][s]) || [s])[0];

// ---------------------------------------------------------------- avisos
export function toast(msg, kind = "info", ms = 4200) {
  const box = document.getElementById("toasts");
  const t = h("div", { class: "toast " + kind, role: kind === "bad" ? "alert" : "status" }, msg);
  box.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
export function showError(e) { toast(e && e.message ? e.message : String(e), "bad", 6500); }

// ---------------------------------------------------------------- modal
let openModals = 0;
export const modalOpen = () => openModals > 0;

export function modal({ title, body, foot, wide = false, onClose }) {
  const close = () => {
    back.remove();
    openModals--;
    document.removeEventListener("keydown", esc);
    onClose && onClose();
    document.dispatchEvent(new CustomEvent("bck:modal-closed"));
  };
  const esc = (e) => { if (e.key === "Escape") close(); };
  const box = h("div", { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": title },
    h("div", { class: "modal-head" }, h("h2", null, title), h("button", { class: "btn ghost icon-only", "aria-label": "Fechar", onclick: close }, icon("x"))),
    h("div", { class: "modal-body" }, body),
    foot ? h("div", { class: "modal-foot" }, foot) : null);
  const back = h("div", { class: "modal-back", onmousedown: (e) => { if (e.target === back) close(); } }, box);
  document.body.appendChild(back);
  openModals++;
  document.addEventListener("keydown", esc);
  const first = box.querySelector("input, select, textarea");
  if (first) setTimeout(() => first.focus(), 30);
  return { close, box };
}

/** Confirmação; com `reason`, exige justificativa por escrito (vai para a auditoria). */
export function confirmDialog({ title, message, confirmLabel = "Confirmar", danger = false, reason = false, reasonLabel = "Justificativa", minReason = 5 }) {
  return new Promise((resolve) => {
    let done = false;
    const ta = reason ? h("textarea", { required: true, minlength: minReason, placeholder: "Descreva o motivo (fica registrado na auditoria)" }) : null;
    const ok = h("button", { class: "btn " + (danger ? "danger" : "primary"), type: "button" }, confirmLabel);
    const cancel = h("button", { class: "btn", type: "button" }, "Voltar");
    const m = modal({
      title,
      body: [message ? h("p", null, message) : null, reason ? h("label", { class: "field" }, reasonLabel, ta) : null],
      foot: h("div", { class: "actions" }, cancel, ok),
      onClose: () => { if (!done) resolve(null); },
    });
    cancel.onclick = () => m.close();
    ok.onclick = () => {
      if (reason && ta.value.trim().length < minReason) { ta.setAttribute("aria-invalid", "true"); ta.focus(); return; }
      done = true;
      m.close();
      resolve(reason ? ta.value.trim() : true);
    };
  });
}

// ---------------------------------------------------------------- formulários
export function field(label, input, cls = "") {
  return h("label", { class: ("field " + cls).trim() }, label, input);
}
export function input(name, attrs = {}) { return h("input", { name, ...attrs }); }
export function select(name, options, value, attrs = {}) {
  return h("select", { name, ...attrs }, options.map(([v, l]) => h("option", { value: v, selected: String(v) === String(value) ? true : undefined }, l)));
}
export function formData(form) {
  const out = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") out[el.name] = el.checked;
    else if (el.type === "file") continue;
    else out[el.name] = el.value.trim() === "" ? null : el.value.trim();
  }
  return out;
}

/** Botão que mostra carregamento enquanto a ação roda e impede clique duplo. */
export async function busy(btn, fn) {
  if (btn.disabled) return;
  const old = [...btn.childNodes];
  btn.disabled = true;
  btn.replaceChildren(h("span", { class: "spinner" }), " Aguarde…");
  try { return await fn(); } finally { btn.disabled = false; btn.replaceChildren(...old); }
}

// ---------------------------------------------------------------- blocos
export function loading(lines = 4) {
  return h("div", { class: "loading-block", "aria-busy": "true" }, Array.from({ length: lines }, (_, i) => h("div", { class: "skeleton", style: null, dataset: { w: i } })));
}
export function empty(text, ico = "info") { return h("div", { class: "empty" }, icon(ico), h("div", null, text)); }
export function notice(text, kind = "warn") {
  return h("div", { class: "notice " + kind }, icon(kind === "ok" ? "check" : kind === "bad" ? "alert" : "info"), h("div", null, text));
}
export function pageHead(title, sub, ...actions) {
  return h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h1", null, title), sub ? h("small", null, sub) : null), ...actions);
}
export function card(title, body, ...headExtra) {
  return h("section", { class: "card" }, title ? h("div", { class: "card-head" }, h("h2", { class: "grow" }, title), ...headExtra) : null, h("div", { class: "card-body" }, body));
}
export function kv(pairs) {
  return h("dl", { class: "kv" }, pairs.filter(Boolean).flatMap(([k, v]) => [h("dt", null, k), h("dd", null, v === null || v === undefined || v === "" ? "—" : v)]));
}

/** Tabela simples. cols: [{label, num, render(row)}] */
export function table(cols, rows, { onRow, foot } = {}) {
  return h("div", { class: "table-wrap" }, h("table", null,
    h("thead", null, h("tr", null, cols.map((c) => h("th", { class: c.num ? "num" : null }, c.label)))),
    h("tbody", null, rows.map((r) => h("tr", { class: onRow ? "click" : null, onclick: onRow ? () => onRow(r) : null }, cols.map((c) => h("td", { class: c.num ? "num" : null }, c.render(r)))))),
    foot ? h("tfoot", null, h("tr", null, foot.map((f) => h("td", { class: f && f.num ? "num" : null }, f ? f.v : "")))) : null));
}

export function tabs(items, active, onPick) {
  const bar = h("div", { class: "tabs", role: "tablist" });
  for (const [key, label] of items) {
    bar.appendChild(h("button", { class: key === active ? "active" : null, role: "tab", "aria-selected": key === active ? "true" : "false", onclick: () => onPick(key) }, label));
  }
  return bar;
}

export function pager(page, pageSize, total, go) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return h("div", { class: "row-flex mt" },
    h("button", { class: "btn sm", disabled: page <= 1 ? true : undefined, onclick: () => go(page - 1) }, icon("chevronLeft"), "Anterior"),
    h("small", null, `Página ${page} de ${pages} · ${total} registros`),
    h("button", { class: "btn sm", disabled: page >= pages ? true : undefined, onclick: () => go(page + 1) }, "Próxima", icon("chevronRight")));
}

export function debounce(fn, ms = 300) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
