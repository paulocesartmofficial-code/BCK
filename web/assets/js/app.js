// BCK Finance — aplicativo web (PWA). Roteamento por hash, sem etapa de build.
import { get, patch, post, hasSession, clearTokens, onLogout, refresh } from "./api.js";
import { h, clear, icon, toast, modalOpen, debounce, fmtTime } from "./ui.js";
import { startSync, stopSync, onStatus, onChanges, syncNow } from "./sync.js";

export const app = { me: null, prefs: {}, counts: {} };

const ROUTES = [
  { path: /^\/$/, view: "dashboard", nav: "dashboard" },
  { path: /^\/clientes$/, view: "clients", nav: "clientes" },
  { path: /^\/clientes\/([\w-]+)$/, view: "clients", nav: "clientes", sub: "detail" },
  { path: /^\/contratos$/, view: "contracts", nav: "contratos" },
  { path: /^\/contratos\/novo$/, view: "contracts", nav: "contratos", sub: "new" },
  { path: /^\/contratos\/([\w-]+)$/, view: "contracts", nav: "contratos", sub: "detail" },
  { path: /^\/pagamentos$/, view: "payments", nav: "pagamentos" },
  { path: /^\/agenda$/, view: "calendar", nav: "agenda" },
  { path: /^\/importacoes$/, view: "imports", nav: "importacoes" },
  { path: /^\/importacoes\/([\w-]+)$/, view: "imports", nav: "importacoes", sub: "detail" },
  { path: /^\/conferencia$/, view: "review", nav: "conferencia" },
  { path: /^\/mensagens$/, view: "messages", nav: "mensagens" },
  { path: /^\/relatorios$/, view: "reports", nav: "relatorios" },
  { path: /^\/configuracoes$/, view: "settings", nav: "configuracoes" },
  { path: /^\/busca$/, view: "search", nav: null },
];

const NAV = [
  ["dashboard", "#/", "Painel", "dashboard"],
  ["clientes", "#/clientes", "Clientes", "users"],
  ["contratos", "#/contratos", "Contratos", "file"],
  ["pagamentos", "#/pagamentos", "Pagamentos", "wallet"],
  ["agenda", "#/agenda", "Agenda", "calendar"],
  "sep",
  ["importacoes", "#/importacoes", "Importações", "upload"],
  ["conferencia", "#/conferencia", "Conferência", "shield"],
  ["mensagens", "#/mensagens", "Mensagens", "message"],
  ["relatorios", "#/relatorios", "Relatórios", "report"],
  "sep",
  ["configuracoes", "#/configuracoes", "Configurações", "settings"],
];

const root = document.getElementById("app");
let shell = null;
let current = { cleanup: null, view: null, entities: null, pending: false };

// ---------------------------------------------------------------- preferências
export function applyPrefs() {
  const theme = app.prefs.theme || "dark";
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').setAttribute("content", theme === "light" ? "#F4F6F9" : "#0B111C");
  document.body.classList.toggle("hide-values", !!app.prefs.hide_values);
  document.querySelectorAll("img[data-logo]").forEach((img) => { img.src = theme === "light" ? "/assets/img/logo-light.svg" : "/assets/img/logo-dark.svg"; });
  if (shell) {
    clear(shell.themeBtn, icon(theme === "light" ? "moon" : "sun"));
    clear(shell.privBtn, icon(app.prefs.hide_values ? "eyeOff" : "eye"));
    shell.privBtn.setAttribute("aria-pressed", app.prefs.hide_values ? "true" : "false");
  }
  localStorage.setItem("bck.theme", theme);
}
export async function setPref(key, value) {
  app.prefs = { ...app.prefs, [key]: value };
  applyPrefs();
  try { await patch("/api/auth/me/preferences", { [key]: value }); } catch { /* preferência local continua valendo */ }
}

// ---------------------------------------------------------------- estrutura
function buildShell() {
  const navEl = h("nav", { class: "nav", "aria-label": "Menu principal" });
  for (const n of NAV) {
    if (n === "sep") { navEl.appendChild(h("div", { class: "sep" })); continue; }
    const [key, href, label, ico] = n;
    navEl.appendChild(h("a", { href, dataset: { nav: key }, onclick: () => sidebar.classList.remove("open") }, icon(ico), h("span", null, label), h("span", { class: "badge gold hidden", dataset: { count: key } })));
  }
  const initials = (app.me.nickname || app.me.full_name || app.me.username).slice(0, 2).toUpperCase();
  const sidebar = h("aside", { class: "sidebar" },
    h("div", { class: "logo" }, h("img", { src: "/assets/img/logo-dark.svg", alt: "BCK Finance", dataset: { logo: "1" } })),
    navEl,
    h("div", { class: "me" }, h("div", { class: "avatar" }, initials),
      h("div", { class: "grow ellipsis" }, h("div", null, app.me.nickname || app.me.full_name), h("small", null, "Administrador")),
      h("button", { class: "btn ghost icon-only", title: "Sair", "aria-label": "Sair", onclick: logout }, icon("logout"))));

  const searchInput = h("input", { type: "search", placeholder: window.innerWidth < 640 ? "Buscar…" : "Buscar cliente, contrato, recibo, documento…", "aria-label": "Busca global", enterkeyhint: "search" });
  const goSearch = () => { const q = searchInput.value.trim(); if (q.length >= 2) location.hash = "#/busca?q=" + encodeURIComponent(q); };
  searchInput.addEventListener("keydown", (e) => { if (e.key === "Enter") goSearch(); });
  searchInput.addEventListener("input", debounce(() => { if (location.hash.startsWith("#/busca")) goSearch(); }, 450));

  const dot = h("span", { class: "dot" });
  const connLabel = h("span", { class: "label" }, "Conectando…");
  const conn = h("button", { class: "conn btn ghost", title: "Sincronizar agora", onclick: () => syncNow() }, dot, connLabel);
  const themeBtn = h("button", { class: "btn ghost icon-only theme-btn", title: "Tema claro/escuro", "aria-label": "Alternar tema", onclick: () => setPref("theme", (app.prefs.theme || "dark") === "dark" ? "light" : "dark") });
  const privBtn = h("button", { class: "btn ghost icon-only", title: "Ocultar valores", "aria-label": "Ocultar valores", onclick: () => setPref("hide_values", !app.prefs.hide_values) });
  const bellCount = h("span", { class: "badge bad hidden" });
  const bell = h("button", { class: "btn ghost", title: "Notificações", "aria-label": "Notificações", onclick: openNotifications }, icon("bell"), bellCount);

  const content = h("main", { class: "content", id: "content", tabindex: "-1" });
  const el = h("div", { class: "shell" }, sidebar,
    h("div", { class: "main" },
      h("header", { class: "topbar" },
        h("button", { class: "btn ghost icon-only menu-btn", "aria-label": "Abrir menu", onclick: () => sidebar.classList.toggle("open") }, icon("menu")),
        h("div", { class: "search" }, icon("search"), searchInput),
        h("div", { class: "spacer" }), conn, privBtn, themeBtn, bell),
      content));
  sidebar.addEventListener("click", (e) => { if (e.target === sidebar) sidebar.classList.remove("open"); });
  shell = { el, content, navEl, dot, connLabel, themeBtn, privBtn, bellCount, searchInput, sidebar };
  clear(root, el);
  applyPrefs();

  onStatus(({ status, lastSync }) => {
    dot.className = "dot " + (status === "online" ? "ok" : status === "connecting" ? "warn" : "bad");
    const t = lastSync ? ` · ${fmtTime(lastSync)}` : "";
    connLabel.textContent = status === "online" ? `Sincronizado${t}` : status === "connecting" ? "Conectando…" : `Sem conexão${t}`;
    conn.title = status === "online" ? "Conectado ao servidor — clique para sincronizar agora" : "Sem conexão com o servidor. Os dados exibidos podem estar desatualizados.";
  });
}

async function openNotifications() {
  const { openNotificationsPanel } = await import("./views/calendar.js");
  openNotificationsPanel(refreshCounts);
}

export async function refreshCounts() {
  try {
    const [n, d] = await Promise.all([get("/api/notifications?limit=1"), get("/api/dashboard")]);
    setBadge(shell.bellCount, n.unread);
    const pr = d.pending_review || {};
    const review = (pr.legacy_records || 0) + (pr.contracts_legal_review || 0) + (pr.contracts_disputed || 0);
    setBadge(shell.navEl.querySelector('[data-count="conferencia"]'), review);
    setBadge(shell.navEl.querySelector('[data-count="importacoes"]'), pr.imports_in_review || 0);
  } catch { /* contadores são informativos */ }
}
function setBadge(el, n) { if (!el) return; el.textContent = n > 99 ? "99+" : String(n || ""); el.classList.toggle("hidden", !n); }

// ---------------------------------------------------------------- roteamento
function parseHash() {
  const raw = location.hash.replace(/^#/, "") || "/";
  const [path, q] = raw.split("?");
  return { path, query: new URLSearchParams(q || "") };
}

export function navigate(hash) { if (location.hash === hash) render(); else location.hash = hash; }

async function render() {
  if (!app.me || !shell) return;
  const { path, query } = parseHash();
  const route = ROUTES.find((r) => r.path.test(path));
  if (!route) { location.hash = "#/"; return; }
  const params = path.match(route.path).slice(1);
  shell.navEl.querySelectorAll("a").forEach((a) => a.classList.toggle("active", a.dataset.nav === route.nav));
  if (current.cleanup) { try { current.cleanup(); } catch { /* */ } }
  current = { cleanup: null, view: route.view, entities: null, pending: false };
  const content = shell.content;
  const token = Symbol();
  current.token = token;
  clear(content, h("div", { class: "loading-block" }, h("div", { class: "skeleton" }), h("div", { class: "skeleton" }), h("div", { class: "skeleton" })));
  // cada renderização desenha num contêiner próprio; se outra navegação começou no meio, o resultado antigo é descartado
  const viewEl = h("div", { class: "view" });
  try {
    const mod = await import(`./views/${route.view}.js`);
    if (current.token !== token) return;
    current.entities = mod.entities || null;
    let first = true;
    const swap = () => { if (first && current.token === token) { first = false; clear(content, viewEl); } };
    const obs = new MutationObserver(swap);
    obs.observe(viewEl, { childList: true });
    const cleanup = await mod.render({ el: viewEl, params, query, sub: route.sub, app });
    obs.disconnect();
    if (current.token !== token) { if (cleanup) try { cleanup(); } catch { /* */ } return; }
    swap();
    current.cleanup = cleanup || null;
  } catch (e) {
    if (current.token !== token) return;
    clear(content, h("div", { class: "notice bad" }, icon("alert"), h("div", null, e.message || "Falha ao carregar a tela.")));
  }
  content.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

// mudanças feitas pelo outro administrador
const ENTITY_NAMES = { client: "um cliente", contract: "um contrato", payment: "um pagamento", document: "um documento", import: "uma importação", legacy: "um registro em conferência", event: "a agenda", template: "um modelo de mensagem", communication: "uma mensagem", settings: "as configurações", backup: "os backups", user: "um acesso" };
onChanges((events) => {
  const others = events.filter((e) => e.by_id && app.me && e.by_id !== app.me.id);
  if (others.length) {
    const e = others[others.length - 1];
    toast(`${e.by || "O outro administrador"} atualizou ${ENTITY_NAMES[e.entity] || "dados"}${others.length > 1 ? ` (+${others.length - 1})` : ""}.`, "info");
  }
  refreshCounts();
  const touched = new Set(events.map((e) => e.entity));
  const relevant = touched.has("*") || !current.entities || current.entities.some((x) => touched.has(x));
  if (!relevant || !others.length && !touched.has("*")) return; // as próprias ações já atualizam a tela
  if (modalOpen()) current.pending = true; // não atrapalha quem está preenchendo um formulário
  else render();
});
document.addEventListener("bck:modal-closed", () => { if (current.pending && !modalOpen()) { current.pending = false; render(); } });

// ---------------------------------------------------------------- sessão
async function enterApp() {
  app.me = await get("/api/auth/me");
  app.prefs = app.me.preferences || {};
  if (app.me.must_change_password) {
    const { renderForcedChange } = await import("./views/auth.js");
    renderForcedChange(root, app, enterApp);
    applyPrefs();
    return;
  }
  buildShell();
  startSync();
  refreshCounts();
  render();
  maybeInstallTip();
}

export async function logout() {
  try { await post("/api/auth/logout"); } catch { /* mesmo sem rede, encerra localmente */ }
  endSession();
}
function endSession(reason) {
  stopSync();
  clearTokens();
  app.me = null;
  shell = null;
  showLogin(reason);
}
async function showLogin(reason) {
  const { renderLogin } = await import("./views/auth.js");
  hideSplash();
  renderLogin(root, { reason, onDone: enterApp });
}
onLogout((reason) => { if (app.me) endSession(reason); });

function hideSplash() {
  const s = document.getElementById("splash");
  if (!s) return;
  s.classList.add("fade");
  setTimeout(() => s.remove(), 300);
}

// dica de instalação no iPhone (Safari não mostra botão automático)
function maybeInstallTip() {
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
  const standalone = window.navigator.standalone || matchMedia("(display-mode: standalone)").matches;
  if (!ios || standalone || localStorage.getItem("bck.installTip")) return;
  const tip = h("div", { class: "notice mb install-tip" }, icon("info"),
    h("div", { class: "grow" }, h("strong", null, "Instale o BCK Finance no iPhone"),
      h("ol", null, h("li", null, "Toque em Compartilhar (quadrado com seta) no Safari."), h("li", null, "Escolha “Adicionar à Tela de Início”."), h("li", null, "Abra pelo ícone para receber notificações.")),
    ),
    h("button", { class: "btn sm", onclick: () => { localStorage.setItem("bck.installTip", "1"); tip.remove(); } }, "Entendi"));
  shell.content.prepend(tip);
}

// ---------------------------------------------------------------- início
async function boot() {
  document.documentElement.dataset.theme = localStorage.getItem("bck.theme") || "dark";
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  window.addEventListener("hashchange", render);
  if (!hasSession()) return showLogin();
  try {
    await refresh();
    await enterApp();
  } catch (e) {
    if (e.status === 0 && hasSession()) {
      clear(root, h("div", { class: "auth-form" }, h("div", { class: "card pad" },
        h("h1", null, "Sem conexão"), h("p", { class: "muted" }, "Não foi possível falar com o servidor do BCK Finance. Nenhum dado é guardado neste aparelho sem conexão."),
        h("button", { class: "btn primary", onclick: () => location.reload() }, icon("refresh"), "Tentar novamente"))));
    } else {
      clearTokens();
      return showLogin();
    }
  } finally {
    hideSplash();
  }
}

boot();
