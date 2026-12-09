// Agenda (horário de Brasília) e central de notificações.
import { get, post, put, del } from "../api.js";
import { h, clear, icon, money, fmtDate, fmtDateTime, fmtTime, pageHead, empty, notice, modal, confirmDialog, field, select, busy, toast, showError, todaySP, addDays } from "../ui.js";
import { clientPicker } from "./clients.js";
import { enablePush, pushState } from "../push.js";

export const entities = ["event", "contract", "payment"];

const KINDS = [["compromisso", "Compromisso"], ["lembrete", "Lembrete"], ["conferencia", "Conferência"]];
const REMIND = [["", "Sem lembrete"], ["0", "Na hora"], ["15", "15 minutos antes"], ["60", "1 hora antes"], ["1440", "1 dia antes"]];
const DOW = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"];

let month = null; // "AAAA-MM"

/** "2026-12-10T17:00:00-03:00" → "2026-12-10T17:00" no horário de São Paulo (para <input type=datetime-local>). */
function toLocalInput(iso) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "America/Sao_Paulo", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
const spDay = (iso) => toLocalInput(iso).slice(0, 10);

export async function render({ el }) {
  const today = todaySP();
  if (!month) month = today.slice(0, 7);
  const [y, m] = month.split("-").map(Number);
  const first = `${month}-01`;
  const startOffset = new Date(Date.UTC(y, m - 1, 1)).getUTCDay();
  const gridStart = addDays(first, -startOffset);
  const gridEnd = addDays(gridStart, 41);
  const data = await get(`/api/calendar?date_from=${gridStart}&date_to=${gridEnd}`);

  const byDay = {};
  for (const e of data.events) (byDay[spDay(e.starts_at)] ||= []).push(e);
  for (const d of data.dues) (byDay[d.due_date] ||= []).push(d);

  const go = (delta) => { const d = new Date(Date.UTC(y, m - 1 + delta, 1)); month = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`; render({ el }); };
  const mname = new Date(Date.UTC(y, m - 1, 15)).toLocaleDateString("pt-BR", { month: "long", timeZone: "UTC" });
  const title = `${mname[0].toUpperCase()}${mname.slice(1)} de ${y}`;

  const grid = h("div", { class: "cal", role: "grid" }, DOW.map((d) => h("div", { class: "dow" }, d)));
  for (let i = 0; i < 42; i++) {
    const day = addDays(gridStart, i);
    const items = byDay[day] || [];
    const cell = h("div", { class: "day" + (day.slice(0, 7) !== month ? " out" : "") + (day === today ? " today" : "") + (items.length ? " has" : ""), role: "gridcell", tabindex: "0", onclick: () => dayModal(day, items, () => render({ el })), onkeydown: (e) => { if (e.key === "Enter") dayModal(day, items, () => render({ el })); } },
      h("span", { class: "n" }, String(Number(day.slice(8)))));
    items.slice(0, 3).forEach((it) => cell.appendChild(chip(it, today)));
    if (items.length > 3) cell.appendChild(h("span", { class: "more" }, `+${items.length - 3}`));
    grid.appendChild(cell);
  }

  clear(el,
    pageHead("Agenda", "Horário de Brasília · vencimentos das parcelas aparecem automaticamente",
      h("button", { class: "btn icon-only", "aria-label": "Mês anterior", onclick: () => go(-1) }, icon("chevronLeft")),
      h("strong", null, title),
      h("button", { class: "btn icon-only", "aria-label": "Próximo mês", onclick: () => go(1) }, icon("chevronRight")),
      h("button", { class: "btn", onclick: () => { month = today.slice(0, 7); render({ el }); } }, "Hoje"),
      h("button", { class: "btn primary", onclick: () => eventForm(null, today, () => render({ el })) }, icon("plus"), "Novo compromisso")),
    h("div", { class: "card" }, grid),
    h("div", { class: "legend mt" }, h("span", null, h("i", { class: "lg-ev" }), "Compromisso"), h("span", null, h("i", { class: "lg-due" }), "Vencimento"), h("span", null, h("i", { class: "lg-late" }), "Vencida"), h("span", null, h("i", { class: "lg-paid" }), "Paga")));
}

function chip(it, today) {
  if (it.type === "due") {
    const late = !it.paid && it.due_date < today;
    return h("div", { class: "ev due" + (it.paid ? " paid" : "") + (late ? " late" : ""), title: `${it.client_name} · parcela ${it.number}` }, `${it.client_name.split(" ")[0]} · ${it.number}ª`);
  }
  return h("div", { class: "ev" + (it.done_at ? " done" : ""), title: it.title }, `${fmtTime(it.starts_at)} ${it.title}`);
}

function dayModal(day, items, reload) {
  const today = todaySP();
  const list = items.length ? h("div", { class: "list card" }, items.map((it) => it.type === "due"
    ? h("a", { class: "row", href: `#/contratos/${it.contract_id}`, onclick: () => m.close() },
      h("div", { class: "grow" }, h("div", null, it.client_name), h("small", null, `Contrato nº ${it.contract_number} · parcela ${it.number}`)),
      it.paid ? h("span", { class: "badge ok" }, "Paga") : h("span", { class: "badge " + (day < today ? "bad" : "") }, h("span", null, "Em aberto "), money(it.open_amount)))
    : h("div", { class: "row" },
      h("div", { class: "grow" }, h("div", { class: it.done_at ? "muted" : null }, `${fmtTime(it.starts_at)} · ${it.title}`), it.notes ? h("small", null, it.notes) : null, h("small", { class: "block" }, `${KINDS.find((k) => k[0] === it.kind)?.[1] || it.kind} · criado por ${it.created_by || "—"}`)),
      it.done_at ? h("span", { class: "badge ok" }, "Concluído") : h("button", { class: "btn sm", onclick: (e) => busy(e.currentTarget, async () => { await post(`/api/events/${it.id}/done`); m.close(); reload(); }) }, icon("check"), "Concluir"),
      h("button", { class: "btn sm", onclick: () => { m.close(); eventForm(it, day, reload); } }, icon("edit")))))
    : empty("Nada agendado neste dia.", "calendar");
  const m = modal({
    title: fmtDate(day),
    body: [list],
    foot: h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => { m.close(); eventForm(null, day, reload); } }, icon("plus"), "Novo compromisso neste dia")),
  });
}

function eventForm(ev, day, reload) {
  let client = ev && ev.client_id ? { id: ev.client_id, full_name: "Cliente vinculado" } : null;
  const titleIn = h("input", { value: ev ? ev.title : "", placeholder: "Ex.: Conferir comprovantes do mês" });
  const kind = select("kind", KINDS, ev ? ev.kind : "compromisso");
  const starts = h("input", { type: "datetime-local", value: ev ? toLocalInput(ev.starts_at) : `${day}T09:00` });
  const remind = select("remind", REMIND, ev && ev.remind_minutes_before !== null ? String(ev.remind_minutes_before) : "60");
  const notes = h("textarea", { rows: 3 }, ev ? ev.notes || "" : "");
  const picker = clientPicker(client, (c) => { client = c; });
  const err = h("div");
  const save = h("button", { class: "btn primary", type: "button" }, "Salvar");
  const remove = ev ? h("button", { class: "btn danger", type: "button" }, "Excluir") : null;
  const m = modal({
    title: ev ? "Editar compromisso" : "Novo compromisso",
    body: [err, h("div", { class: "form-grid" }, field("Título", titleIn, "full"), field("Tipo", kind), field("Data e hora", starts), field("Lembrete", remind), field("Cliente (opcional)", picker), field("Observações", notes, "full"))],
    foot: h("div", { class: "actions" }, remove, h("button", { class: "btn", type: "button", onclick: () => m.close() }, "Cancelar"), save),
  });
  save.onclick = () => busy(save, async () => {
    const body = { title: titleIn.value.trim(), kind: kind.value, starts_at: starts.value, notes: notes.value.trim() || null, remind_minutes_before: remind.value === "" ? null : Number(remind.value), client_id: client ? client.id : null };
    if (body.title.length < 2 || !body.starts_at) { clear(err, notice("Informe título, data e hora.", "bad")); return; }
    try {
      if (ev) await put(`/api/events/${ev.id}`, { ...body, version: ev.version }); else await post("/api/events", body);
      m.close(); toast("Agenda atualizada.", "ok"); reload();
    } catch (e) { clear(err, notice(e.message, "bad")); }
  });
  if (remove) remove.onclick = async () => {
    if (!(await confirmDialog({ title: "Excluir compromisso", message: "O compromisso sai da agenda (a exclusão fica registrada na auditoria).", danger: true, confirmLabel: "Excluir" }))) return;
    try { await del(`/api/events/${ev.id}`); m.close(); reload(); } catch (e) { showError(e); }
  };
}

// ---------------------------------------------------------------- notificações
export async function openNotificationsPanel(onChange) {
  const body = h("div", { class: "grid" }, h("div", { class: "spinner" }));
  const pushBox = h("div");
  const m = modal({
    title: "Notificações",
    body: [pushBox, body],
    foot: h("div", { class: "actions" }, h("button", { class: "btn", onclick: (e) => busy(e.currentTarget, async () => { await post("/api/notifications/read-all"); onChange && onChange(); m.close(); }) }, icon("check"), "Marcar todas como lidas")),
  });
  renderPush(pushBox);
  try {
    const r = await get("/api/notifications?limit=40");
    clear(body, r.items.length ? h("div", { class: "list card" }, r.items.map((n) => h("div", { class: "row" },
      h("div", { class: "grow" }, h("div", { class: n.read_at ? "muted" : null }, n.title), h("small", { class: "block" }, n.body), h("small", null, fmtDateTime(n.created_at))),
      n.read_at ? null : h("span", { class: "badge gold" }, "Nova"))))
      : empty("Nenhuma notificação.", "bell"));
  } catch (e) { clear(body, notice(e.message, "bad")); }
}

async function renderPush(box) {
  const st = await pushState();
  if (st.state === "enabled") { clear(box, notice("Notificações neste aparelho: ativadas.", "ok")); return; }
  if (st.state === "needs_install") { clear(box, notice("No iPhone, as notificações funcionam com o BCK Finance instalado na Tela de Início (Compartilhar › Adicionar à Tela de Início), iOS 16.4 ou superior.", "info")); return; }
  if (st.state === "unsupported") { clear(box, notice(st.reason || "Este navegador não oferece notificações push.", "info")); return; }
  if (st.state === "denied") { clear(box, notice("As notificações foram bloqueadas para este site. Libere nos ajustes do aparelho/navegador.", "warn")); return; }
  const btn = h("button", { class: "btn primary sm", onclick: (e) => busy(e.currentTarget, async () => { try { await enablePush(); toast("Notificações ativadas neste aparelho.", "ok"); renderPush(box); } catch (er) { showError(er); } }) }, icon("bell"), "Ativar neste aparelho");
  clear(box, h("div", { class: "notice info" }, icon("bell"), h("div", { class: "grow" }, "Receba lembretes de vencimentos e compromissos mesmo com o app fechado."), btn));
}
