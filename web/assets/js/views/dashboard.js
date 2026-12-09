// Painel: somente números reais vindos do servidor.
import { get, qs } from "../api.js";
import { h, clear, icon, money, fmtMoney, fmtDate, fmtDateTime, pageHead, card, empty, notice, todaySP, monthRange, addMonthsISO, select, table } from "../ui.js";

export const entities = ["client", "contract", "payment", "legacy", "import", "backup"];

const PERIODS = [["month", "Este mês"], ["prev", "Mês anterior"], ["q", "Últimos 3 meses"], ["year", "Este ano"], ["custom", "Personalizado"]];

function rangeFor(kind) {
  const t = todaySP();
  if (kind === "prev") return monthRange(addMonthsISO(t.slice(0, 8) + "01", -1));
  if (kind === "q") return { from: addMonthsISO(t.slice(0, 8) + "01", -2), to: monthRange(t).to };
  if (kind === "year") return { from: t.slice(0, 4) + "-01-01", to: t.slice(0, 4) + "-12-31" };
  return monthRange(t);
}

let periodKind = "month";
let custom = null;

export async function render({ el }) {
  const r = periodKind === "custom" && custom ? custom : rangeFor(periodKind);
  const [d, sys] = await Promise.all([get("/api/dashboard" + qs({ date_from: r.from, date_to: r.to })), get("/api/system/status").catch(() => null)]);

  const sel = select("period", PERIODS, periodKind, { "aria-label": "Período" });
  const from = h("input", { type: "date", value: r.from, "aria-label": "De" });
  const to = h("input", { type: "date", value: r.to, "aria-label": "Até" });
  const customBox = h("div", { class: "row-flex" + (periodKind === "custom" ? "" : " hidden") }, from, to,
    h("button", { class: "btn sm", onclick: () => { if (from.value && to.value) { custom = { from: from.value, to: to.value }; render({ el }); } } }, "Aplicar"));
  sel.onchange = () => { periodKind = sel.value; if (periodKind !== "custom") render({ el }); else customBox.classList.remove("hidden"); };

  const rec = Number(d.received_period), prev = Number(d.received_previous_month);
  let cmp = null;
  if (periodKind === "month") {
    if (prev > 0) {
      const pct = ((rec - prev) / prev) * 100;
      cmp = h("div", { class: "sub " + (pct >= 0 ? "up" : "down") }, `${pct >= 0 ? "▲" : "▼"} ${Math.abs(pct).toFixed(1).replace(".", ",")}% vs. mês anterior (`, money(d.received_previous_month), ")");
    } else cmp = h("div", { class: "sub" }, "Sem recebimentos no mês anterior");
  }

  const kpis = h("div", { class: "grid kpis" },
    kpi("A receber (em aberto)", money(d.receivable_open), h("div", { class: "sub" }, `${d.clients_total} cliente(s) cadastrados`)),
    kpi("Recebido no período", money(d.received_period), cmp),
    kpi("Previsto no período", money(d.expected_period), h("div", { class: "sub" }, "Parcelas com vencimento no período")),
    kpi("Em atraso", money(d.overdue_amount), h("div", { class: "sub" }, `${d.overdue_count} parcela(s) vencida(s)`), d.overdue_count > 0),
    kpi("Concedido no período", money(d.lent_period), h("div", { class: "sub" }, "Valor de contratos novos")));

  const pr = d.pending_review || {};
  const alerts = [];
  if (pr.legacy_records) alerts.push(notice(h("span", null, `${pr.legacy_records} registro(s) importado(s) aguardando conferência. Nenhuma cobrança é feita sobre eles até a validação. `, h("a", { href: "#/conferencia" }, "Abrir conferência")), "warn"));
  if (pr.contracts_legal_review) alerts.push(notice(h("span", null, `${pr.contracts_legal_review} contrato(s) em conferência jurídica (taxa acima do teto configurado), sem lembretes nem mensagens. `, h("a", { href: "#/contratos?status=legal_review" }, "Ver contratos")), "warn"));
  if (pr.contracts_disputed) alerts.push(notice(h("span", null, `${pr.contracts_disputed} contrato(s) em contestação — mensagens bloqueadas até a resolução. `, h("a", { href: "#/contratos?status=disputed" }, "Ver contratos")), "bad"));
  if (pr.imports_in_review) alerts.push(notice(h("span", null, `${pr.imports_in_review} importação(ões) aguardando revisão. `, h("a", { href: "#/importacoes" }, "Revisar")), "info"));

  clear(el,
    pageHead("Painel", `Período: ${fmtDate(d.period.from)} a ${fmtDate(d.period.to)}`, sel, customBox,
      h("a", { class: "btn primary", href: "#/contratos/novo" }, icon("plus"), "Novo contrato")),
    alerts.length ? h("div", { class: "grid mb" }, alerts) : null,
    kpis,
    h("div", { class: "grid two mt" },
      cashflowCard(d.cashflow),
      card("Próximos vencimentos (14 dias)", d.upcoming.length
        ? h("div", { class: "list" }, d.upcoming.map((u) => h("a", { class: "row", href: `#/contratos/${u.contract_id}` },
          h("div", { class: "grow ellipsis" }, h("div", { class: "ellipsis" }, u.client_name), h("small", null, `Contrato nº ${u.contract_number} · parcela ${u.number}/${u.of} · ${fmtDate(u.due_date)}`)),
          money(u.open_amount))))
        : empty("Nenhum vencimento nos próximos 14 dias.", "calendar"))),
    h("div", { class: "grid half mt" },
      card("Atividade recente", d.recent_activity.length
        ? h("div", { class: "list" }, d.recent_activity.map((a) => h("div", { class: "row" },
          h("div", { class: "avatar" }, (a.who || "?").slice(0, 2).toUpperCase()),
          h("div", { class: "grow" }, h("div", null, `${a.who || "Sistema"} ${a.action} ${a.entity}`), a.reason ? h("small", null, a.reason) : null),
          h("small", null, fmtDateTime(a.at)))))
        : empty("Nenhuma atividade registrada ainda.")),
      systemCard(sys, d)));
}

function kpi(label, value, sub, alert = false) {
  return h("div", { class: "card kpi" + (alert ? " alert" : "") }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), sub);
}

function cashflowCard(rows) {
  let showTable = false;
  const body = h("div");
  const toggle = h("button", { class: "btn sm ghost" }, "Ver tabela");
  const draw = () => {
    toggle.textContent = showTable ? "Ver gráfico" : "Ver tabela";
    clear(body, showTable
      ? table([{ label: "Mês", render: (r) => monthLabel(r.month, true) }, { label: "Recebido", num: true, render: (r) => money(r.received) }, { label: "Previsto", num: true, render: (r) => money(r.expected) }], rows)
      : [h("div", { class: "legend mb" }, h("span", null, h("i", { class: "r" }), "Recebido"), h("span", null, h("i", { class: "e" }), "Previsto (parcelas em aberto)")), barChart(rows)]);
  };
  toggle.onclick = () => { showTable = !showTable; draw(); };
  draw();
  return card("Fluxo de caixa", body, toggle);
}

function monthLabel(ym, long = false) {
  const [y, m] = ym.split("-").map(Number);
  const s = new Date(Date.UTC(y, m - 1, 15)).toLocaleDateString("pt-BR", { month: long ? "long" : "short", timeZone: "UTC" }).replace(".", "");
  return long ? `${s} de ${y}` : s;
}

function barChart(rows) {
  const ns = "http://www.w3.org/2000/svg";
  const narrow = window.innerWidth < 640;
  const W = narrow ? 360 : 640, H = narrow ? 200 : 220, L = 8, B = 24, T = 10;
  const max = Math.max(1, ...rows.flatMap((r) => [Number(r.received), Number(r.expected)]));
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("class", "chart");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Gráfico de recebido e previsto por mês");
  const mk = (tag, attrs) => { const e = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  for (let i = 0; i <= 3; i++) {
    const y = T + ((H - B - T) * i) / 3;
    svg.appendChild(mk("line", { x1: L, x2: W - L, y1: y, y2: y, class: "grid-line" }));
  }
  const slot = (W - 2 * L) / rows.length;
  const bw = Math.min(22, slot / 3);
  const tip = document.createElement("div");
  tip.className = "chart-tip hidden";
  document.body.appendChild(tip);
  const cleanupTip = new MutationObserver(() => { if (!svg.isConnected) { tip.remove(); cleanupTip.disconnect(); } });
  cleanupTip.observe(document.getElementById("content") || document.body, { childList: true, subtree: false });
  rows.forEach((r, i) => {
    const x0 = L + slot * i + slot / 2;
    const g = mk("g", {});
    const base = H - B;
    const bar = (val, x, cls) => {
      const hgt = Math.max(Number(val) > 0 ? 2 : 0, ((H - B - T) * Number(val)) / max);
      const rad = Math.min(4, hgt / 2, bw / 2);
      // topo arredondado (4px), base reta apoiada na linha de base
      const d = `M${x},${base} V${base - hgt + rad} Q${x},${base - hgt} ${x + rad},${base - hgt} H${x + bw - rad} Q${x + bw},${base - hgt} ${x + bw},${base - hgt + rad} V${base} Z`;
      g.appendChild(mk("path", { d, class: "bar " + cls }));
    };
    bar(r.received, x0 - bw - 1, "bar-received"); // 2px de separação entre as barras
    bar(r.expected, x0 + 1, "bar-expected");
    const hit = mk("rect", { x: L + slot * i, y: T, width: slot, height: H - B - T, class: "hit" });
    g.prepend(hit);
    const text = mk("text", { x: x0, y: H - 6, "text-anchor": "middle" });
    text.textContent = monthLabel(r.month);
    g.appendChild(text);
    g.addEventListener("mousemove", (e) => {
      clear(tip, h("strong", null, monthLabel(r.month, true)), h("br"), `Recebido: ${hideVals() ? "R$ •••••" : fmtMoney(r.received)}`, h("br"), `Previsto: ${hideVals() ? "R$ •••••" : fmtMoney(r.expected)}`);
      tip.classList.remove("hidden");
      tip.style.left = Math.min(e.clientX + 12, window.innerWidth - 180) + "px";
      tip.style.top = e.clientY + 12 + "px";
    });
    g.addEventListener("mouseleave", () => tip.classList.add("hidden"));
    svg.appendChild(g);
  });
  return svg;
}
const hideVals = () => document.body.classList.contains("hide-values");

function systemCard(sys, d) {
  if (!sys) return card("Servidor", notice("Não foi possível obter o estado do servidor.", "bad"));
  const st = (ok, label) => h("span", { class: "badge " + (ok ? "ok" : "bad") }, label);
  const backupOk = sys.last_backup_ok && !sys.backup_overdue;
  return card("Servidor, sincronização e backup", h("dl", { class: "kv" },
    h("dt", null, "Servidor"), h("dd", null, st(sys.database.status === "ok", sys.database.status === "ok" ? "Online" : "Banco indisponível"), " ", h("small", null, `versão ${sys.version}`)),
    h("dt", null, "Serviço de tarefas"), h("dd", null, st(sys.worker.status === "ok", sys.worker.status === "ok" ? "Funcionando" : "Parado")),
    h("dt", null, "Aparelhos conectados"), h("dd", null, String(sys.sync_clients)),
    h("dt", null, "Último backup válido"), h("dd", null, st(backupOk, backupOk ? "Em dia" : "Atrasado"), " ", h("small", null, sys.last_backup_ok ? fmtDateTime(sys.last_backup_ok) : "nenhum ainda")),
    h("dt", null, "Cópia externa"), h("dd", null, sys.offsite_configured ? st(true, "Configurada") : h("span", { class: "badge warn" }, "Não configurada")),
    h("dt", null, "Disco"), h("dd", null, `${sys.disk.percent_used.toString().replace(".", ",")}% usado`)),
  );
}
