// Central de configurações: conta, segurança, administradores, notificações, empresa, backups, sistema e auditoria.
import { get, post, put, del, qs } from "../api.js";
import {
  h, clear, icon, fmtDateTime, fmtBytes, pageHead, card, empty, notice, table, tabs, pager, kv, modal, confirmDialog, field, busy, toast, showError,
} from "../ui.js";
import { app, applyPrefs, setPref } from "../app.js";
import { passwordForm, passwordHints } from "./auth.js";
import { pushState, enablePush, disablePush } from "../push.js";

export const entities = ["settings", "backup", "user"];

let tab = "conta";
let auditPage = 1;

export async function render({ el }) {
  const reload = () => render({ el });
  const panels = { conta, seguranca, admins, notificacoes, empresa, backups, sistema, auditoria };
  const body = await panels[tab](reload);
  clear(el,
    pageHead("Configurações"),
    tabs([["conta", "Conta"], ["seguranca", "Segurança"], ["admins", "Administradores"], ["notificacoes", "Notificações"], ["empresa", "Empresa"], ["backups", "Backups"], ["sistema", "Sistema"], ["auditoria", "Auditoria"]], tab, (k) => { tab = k; reload(); }),
    body);
}

// ---------------------------------------------------------------- conta
async function conta() {
  const me = await get("/api/auth/me");
  const theme = (app.prefs.theme || "dark");
  return h("div", { class: "grid half" },
    card("Meus dados", kv([["Nome", me.full_name], ["Apelido", me.nickname], ["Usuário", me.username], ["Perfil", "Administrador"], ["Senha alterada em", fmtDateTime(me.password_changed_at)], ["Verificação em duas etapas", me.totp_enabled ? h("span", { class: "badge ok" }, "Ativa") : h("span", { class: "badge warn" }, "Desativada")]])),
    card("Aparência e privacidade", h("div", { class: "grid" },
      h("div", { class: "row-flex" }, h("span", { class: "grow" }, "Tema"),
        h("button", { class: "btn sm" + (theme === "dark" ? " primary" : ""), onclick: () => { setPref("theme", "dark"); render0(); } }, icon("moon"), "Escuro"),
        h("button", { class: "btn sm" + (theme === "light" ? " primary" : ""), onclick: () => { setPref("theme", "light"); render0(); } }, icon("sun"), "Claro")),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!app.prefs.hide_values, onchange: (e) => setPref("hide_values", e.target.checked) }), "Ocultar valores financeiros ao abrir (útil em público)"),
      h("small", null, "Preferências salvas na sua conta e aplicadas em todos os seus aparelhos."))),
    card("Trocar senha", passwordForm({ username: me.username, onSaved: async () => { toast("Senha alterada. As outras sessões foram encerradas.", "ok"); } })));
}
function render0() { applyPrefs(); document.getElementById("content") && window.dispatchEvent(new HashChangeEvent("hashchange")); }

// ---------------------------------------------------------------- segurança
async function seguranca(reload) {
  const [me, sessions, log] = await Promise.all([get("/api/auth/me"), get("/api/auth/sessions"), get("/api/auth/access-log?limit=40")]);
  const twofa = me.totp_enabled
    ? h("div", { class: "grid" }, notice("A verificação em duas etapas está ativa nesta conta.", "ok"),
      h("button", { class: "btn danger", onclick: () => disable2fa(reload) }, "Desativar 2FA"))
    : h("div", { class: "grid" }, notice("Ative a verificação em duas etapas: além da senha, o login pede um código do aplicativo autenticador (Google Authenticator, Microsoft Authenticator, 1Password, Authy ou o próprio app Senhas do iPhone).", "warn"),
      h("button", { class: "btn primary", onclick: () => setup2fa(reload) }, icon("shield"), "Ativar 2FA"));
  return h("div", { class: "grid" },
    card("Verificação em duas etapas (2FA)", twofa),
    card("Sessões ativas", table([
      { label: "Aparelho", render: (s) => h("div", null, h("div", null, s.device_name || "Aparelho", s.current ? h("span", { class: "badge gold ml" }, "Este aparelho") : null), h("small", { class: "ellipsis block" }, s.user_agent || "")) },
      { label: "IP", render: (s) => s.ip || "—" }, { label: "Entrou", render: (s) => fmtDateTime(s.created_at) }, { label: "Último uso", render: (s) => fmtDateTime(s.last_used_at) },
      { label: "", render: (s) => (s.current ? null : h("button", { class: "btn sm danger", onclick: (e) => busy(e.currentTarget, async () => { await del(`/api/auth/sessions/${s.id}`); toast("Sessão encerrada.", "ok"); reload(); }) }, "Encerrar")) },
    ], sessions)),
    card("Histórico de acessos", table([
      { label: "Quando", render: (a) => fmtDateTime(a.created_at) }, { label: "Usuário", render: (a) => a.username },
      { label: "Resultado", render: (a) => h("span", { class: "badge " + (a.success ? "ok" : "bad") }, a.success ? "Sucesso" : "Falhou") },
      { label: "Detalhe", render: (a) => a.reason || "—" }, { label: "IP", render: (a) => a.ip || "—" },
    ], log)));
}

async function setup2fa(reload) {
  let s;
  try { s = await post("/api/auth/2fa/setup"); } catch (e) { showError(e); return; }
  const code = h("input", { inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code", placeholder: "000000" });
  const err = h("div");
  const btn = h("button", { class: "btn primary", type: "button" }, "Confirmar e ativar");
  const m = modal({
    title: "Ativar verificação em duas etapas",
    body: [
      h("p", null, "1. No aplicativo autenticador, adicione uma conta lendo o QR code (no iPhone, toque e segure a imagem ou use “Configurar código manualmente”)."),
      h("img", { class: "qr", src: s.qr_png, alt: "QR code para o aplicativo autenticador" }),
      h("small", null, "Chave manual: ", h("code", { class: "mono" }, s.secret)),
      h("a", { class: "btn sm", href: s.otpauth_uri }, "Abrir no app autenticador deste aparelho"),
      h("p", null, "2. Digite o código de 6 dígitos que aparece no aplicativo:"),
      err, code,
    ],
    foot: h("div", { class: "actions" }, btn),
  });
  btn.onclick = () => busy(btn, async () => {
    try {
      const r = await post("/api/auth/2fa/enable", { code: code.value.trim() });
      m.close();
      showRecoveryCodes(r.recovery_codes);
      reload();
    } catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

function showRecoveryCodes(codes) {
  modal({
    title: "Guarde seus códigos de recuperação",
    body: [
      notice("Cada código funciona uma única vez, se você perder o celular com o autenticador. Guarde num lugar seguro (por exemplo, no gerenciador de senhas). Eles não serão mostrados de novo.", "warn"),
      h("div", { class: "codes" }, codes.map((c) => h("span", null, c))),
      h("button", { class: "btn", type: "button", onclick: async (e) => { try { await navigator.clipboard.writeText(codes.join("\n")); toast("Códigos copiados.", "ok"); } catch { toast("Não foi possível copiar; anote manualmente.", "bad"); } e.currentTarget.blur(); } }, "Copiar códigos"),
    ],
  });
}

function disable2fa(reload) {
  const pwd = h("input", { type: "password", autocomplete: "current-password" });
  const code = h("input", { inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code" });
  const err = h("div");
  const btn = h("button", { class: "btn danger", type: "button" }, "Desativar");
  const m = modal({ title: "Desativar 2FA", body: [notice("Sua conta ficará protegida apenas pela senha.", "warn"), err, field("Senha atual", pwd), field("Código do autenticador", code)], foot: h("div", { class: "actions" }, btn) });
  btn.onclick = () => busy(btn, async () => {
    try { await post("/api/auth/2fa/disable", { password: pwd.value, code: code.value.trim() }); m.close(); toast("2FA desativado.", "info"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

// ---------------------------------------------------------------- administradores
async function admins(reload) {
  const list = await get("/api/auth/admins");
  return h("div", { class: "grid" },
    notice("Não existe cadastro público. Os administradores são criados na instalação do servidor. Se um administrador esquecer a senha, o outro pode definir uma senha temporária aqui; ela precisa ser trocada no próximo acesso.", "info"),
    card("Administradores", table([
      { label: "Nome", render: (u) => `${u.full_name}${u.nickname ? ` (${u.nickname})` : ""}` }, { label: "Usuário", render: (u) => u.username },
      { label: "2FA", render: (u) => h("span", { class: "badge " + (u.totp_enabled ? "ok" : "warn") }, u.totp_enabled ? "Ativo" : "Desativado") },
      { label: "Situação", render: (u) => h("span", { class: "badge " + (u.is_active ? "ok" : "") }, u.is_active ? "Ativo" : "Inativo") },
      { label: "", render: (u) => (u.id === app.me.id ? h("small", null, "Você") : h("button", { class: "btn sm", onclick: () => resetPeer(u, reload) }, icon("key"), "Senha temporária")) },
    ], list)));
}

function resetPeer(u, reload) {
  const mine = h("input", { type: "password", autocomplete: "current-password" });
  const temp = h("input", { type: "text", autocomplete: "off" });
  const err = h("div");
  const btn = h("button", { class: "btn primary", type: "button" }, "Definir senha temporária");
  const m = modal({
    title: `Senha temporária para ${u.nickname || u.full_name}`,
    body: [notice("Todas as sessões dessa pessoa serão encerradas. Passe a senha temporária pessoalmente ou por um canal seguro.", "warn"), err, field("Sua senha (confirmação)", mine), field("Senha temporária para o outro administrador", temp), h("small", null, "Mínimo de 10 caracteres, com maiúsculas, minúsculas e números.")],
    foot: h("div", { class: "actions" }, btn),
  });
  btn.onclick = () => busy(btn, async () => {
    const p = passwordHints(temp.value, u.username);
    if (p.length) { clear(err, notice("A senha temporária precisa: " + p.join(", ") + ".", "bad")); return; }
    try { await post(`/api/auth/admins/${u.id}/reset-password`, { my_password: mine.value, temporary_password: temp.value }); m.close(); toast("Senha temporária definida.", "ok"); reload(); }
    catch (e) { clear(err, notice(e.message, "bad")); }
  });
}

// ---------------------------------------------------------------- notificações
async function notificacoes(reload) {
  const [st, cfg] = await Promise.all([pushState(), get("/api/push/config").catch(() => null)]);
  const here = {
    enabled: h("div", { class: "grid" }, notice("Este aparelho recebe notificações.", "ok"), h("div", { class: "row-flex" },
      h("button", { class: "btn", onclick: (e) => busy(e.currentTarget, async () => { try { const r = await post("/api/push/test"); toast(r.sent ? `Notificação de teste enviada para ${r.sent} aparelho(s).` : "Não foi possível entregar: " + r.errors.join("; "), r.sent ? "ok" : "bad", 7000); } catch (er) { showError(er); } }) }, icon("bell"), "Enviar teste"),
      h("button", { class: "btn danger", onclick: (e) => busy(e.currentTarget, async () => { await disablePush(); reload(); }) }, "Desativar neste aparelho"))),
    available: h("div", { class: "grid" }, h("p", null, "Receba lembretes de compromissos, resumo de vencimentos do dia, avisos de backup e de importações concluídas — mesmo com o app fechado."),
      h("button", { class: "btn primary", onclick: (e) => busy(e.currentTarget, async () => { try { await enablePush(); toast("Notificações ativadas.", "ok"); reload(); } catch (er) { showError(er); } }) }, icon("bell"), "Ativar neste aparelho")),
    needs_install: h("div", { class: "notice info install-tip" }, icon("info"), h("div", null, h("strong", null, "No iPhone, instale o app primeiro"),
      h("ol", null, h("li", null, "Abra este endereço no Safari."), h("li", null, "Toque em Compartilhar e escolha “Adicionar à Tela de Início”."), h("li", null, "Abra o BCK Finance pelo ícone e volte a esta tela para ativar.")),
      h("small", null, "Requer iOS 16.4 ou mais recente."))),
    denied: notice("As notificações estão bloqueadas para este app. No iPhone: Ajustes › Notificações › BCK Finance. No computador: ícone de cadeado na barra de endereço.", "warn"),
    unsupported: notice(st.reason || "Este navegador não oferece notificações push.", "info"),
  }[st.state];
  return h("div", { class: "grid half" },
    card("Este aparelho", here),
    card("Meus aparelhos inscritos", cfg && cfg.devices.length ? table([
      { label: "Aparelho", render: (d) => d.device_name || d.endpoint_host }, { label: "Desde", render: (d) => fmtDateTime(d.created_at) },
      { label: "Última entrega", render: (d) => (d.last_success_at ? fmtDateTime(d.last_success_at) : "—") },
      { label: "", render: (d) => h("button", { class: "btn sm danger", onclick: (e) => busy(e.currentTarget, async () => { await del(`/api/push/devices/${d.id}`); reload(); }) }, "Remover") },
    ], cfg.devices) : empty("Nenhum aparelho inscrito.", "bell")));
}

// ---------------------------------------------------------------- empresa
async function empresa() {
  const s = await get("/api/settings");
  const c = s.company || {};
  const f = {
    name: h("input", { value: c.name || "" }), document: h("input", { value: c.document || "", placeholder: "CNPJ ou CPF (aparece nos recibos)" }),
    phone: h("input", { value: c.phone || "", type: "tel" }), receipt_footer: h("textarea", { rows: 3 }, c.receipt_footer || ""),
  };
  const btn = h("button", { class: "btn primary", type: "button" }, "Salvar");
  btn.onclick = () => busy(btn, async () => {
    try { await put("/api/settings/company", { value: Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value.trim()])) }); toast("Dados da empresa salvos.", "ok"); }
    catch (e) { showError(e); }
  });
  return card("Dados que aparecem em recibos, extratos e mensagens", h("div", { class: "grid" },
    h("div", { class: "form-grid" }, field("Nome", f.name), field("Documento", f.document), field("Telefone", f.phone), field("Rodapé dos recibos", f.receipt_footer, "full")),
    h("div", { class: "actions" }, btn)));
}

// ---------------------------------------------------------------- backups
async function backups(reload) {
  const [b, sys] = await Promise.all([get("/api/backups"), get("/api/system/status")]);
  const st = (x) => ({ ok: ["Concluído", "ok"], running: ["Em andamento", "info"], failed: ["Falhou", "bad"], interrupted: ["Interrompido", "warn"] }[x] || [x, ""]);
  return h("div", { class: "grid" },
    h("div", { class: "grid kpis" },
      h("div", { class: "card kpi" + (sys.backup_overdue ? " alert" : "") }, h("div", { class: "label" }, "Último backup válido"), h("div", { class: "value small" }, sys.last_backup_ok ? fmtDateTime(sys.last_backup_ok) : "Nenhum")),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Criptografia"), h("div", { class: "value small" }, sys.encryption_configured ? "Ativa (age)" : "NÃO configurada")),
      h("div", { class: "card kpi" }, h("div", { class: "label" }, "Cópia fora do servidor"), h("div", { class: "value small" }, sys.offsite_configured ? "Configurada" : "NÃO configurada"))),
    !sys.offsite_configured ? notice("Os backups estão só neste servidor. Configure uma cópia externa (rclone) conforme o manual de instalação: se o servidor for perdido, os backups locais vão junto.", "bad") : null,
    !sys.encryption_configured ? notice("Os backups não estão sendo criptografados. Configure BACKUP_AGE_RECIPIENT conforme o manual.", "bad") : null,
    notice("Um backup só é marcado como válido depois que a restauração de teste (automática, num banco separado) confere a contagem de registros.", "info"),
    h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: (e) => busy(e.currentTarget, async () => { const r = await post("/api/backups/request"); toast(r.message, "ok"); setTimeout(reload, 1500); }) }, icon("refresh"), "Fazer backup agora")),
    card(`Histórico${b.pending_requests ? ` · ${b.pending_requests} na fila` : ""}`, b.items.length ? table([
      { label: "Início", render: (x) => fmtDateTime(x.started_at) }, { label: "Tipo", render: (x) => ({ daily: "Diário", manual: "Manual", pre_update: "Antes de atualização" }[x.kind] || x.kind) },
      { label: "Situação", render: (x) => { const [l, c] = st(x.status); return h("span", { class: "badge " + c, title: x.error || "" }, l); } },
      { label: "Verificado", render: (x) => (x.verified ? h("span", { class: "badge ok", title: x.verify_details || "" }, "Restauração OK") : h("span", { class: "badge" }, "—")) },
      { label: "Cópia externa", render: (x) => x.offsite_status || "—" }, { label: "Tamanho", render: (x) => fmtBytes(x.size) },
    ], b.items) : empty("Nenhum backup ainda.", "server")));
}

// ---------------------------------------------------------------- sistema
async function sistema() {
  const s = await get("/api/system/status");
  const ok = (v, a, b) => h("span", { class: "badge " + (v ? "ok" : "bad") }, v ? a : b);
  return h("div", { class: "grid half" },
    card("Servidor", kv([
      ["Versão", s.version], ["Ambiente", s.environment], ["Fuso horário", s.timezone], ["Hora do servidor", fmtDateTime(s.server_time)],
      ["Banco de dados", h("span", null, ok(s.database.status === "ok", "Online", "Indisponível"), " ", h("small", null, fmtBytes(s.database.size_bytes)))],
      ["Serviço de tarefas", h("span", null, ok(s.worker.status === "ok", "Funcionando", "Parado"), " ", h("small", null, s.worker.last ? `último sinal ${fmtDateTime(s.worker.last)}` : ""))],
      ["Serviço de backup", h("span", null, ok(s.backup_service.status === "ok", "Funcionando", "Parado"), " ", h("small", null, s.backup_service.last ? `último sinal ${fmtDateTime(s.backup_service.last)}` : ""))],
      ["Disco", `${String(s.disk.percent_used).replace(".", ",")}% usado · ${fmtBytes(s.disk.free)} livres`],
      ["Aparelhos sincronizando agora", String(s.sync_clients)],
    ])),
    card("Regras financeiras", h("div", { class: "grid" }, kv([
      ["Juros", "Somente simples, sem capitalização"], ["Teto mensal configurado", `${String(s.legal_max_monthly_rate).replace(".", ",")}% ao mês`],
      ["Acima do teto", "Contrato vai para conferência jurídica, sem lembretes nem mensagens"], ["Multas automáticas", "Não existem"],
    ]), notice("O teto é definido pela variável LEGAL_MAX_MONTHLY_RATE no servidor. Confirme o limite aplicável ao seu caso com um advogado.", "info"))));
}

// ---------------------------------------------------------------- auditoria
const ACTIONS = { create: "criou", update: "alterou", archive: "arquivou", unarchive: "reativou", reverse: "estornou", status: "mudou a situação de", correct: "corrigiu", upload: "anexou", download: "baixou", export: "exportou", commit: "importou", revert: "desfez", review: "revisou", confirm: "confirmou", cancel: "cancelou", request: "solicitou", password_changed: "trocou a senha", login: "entrou" };
async function auditoria(reload) {
  const r = await get("/api/audit" + qs({ page: auditPage, page_size: 50 }));
  return h("div", { class: "grid" },
    notice("Registro permanente de todas as ações dos administradores, com valores antes e depois.", "info"),
    card(null, r.items.length ? table([
      { label: "Quando", render: (a) => fmtDateTime(a.at) }, { label: "Quem", render: (a) => a.who || "Sistema" },
      { label: "Ação", render: (a) => `${ACTIONS[a.action] || a.action} ${a.entity_type}` }, { label: "Motivo", render: (a) => h("small", null, a.reason || "—") },
      { label: "", render: (a) => (a.before || a.after ? h("button", { class: "btn sm", onclick: () => modal({ title: "Detalhes da ação", wide: true, body: [a.before ? h("div", null, h("h3", null, "Antes"), h("pre", { class: "json" }, JSON.stringify(a.before, null, 2))) : null, a.after ? h("div", null, h("h3", null, "Depois"), h("pre", { class: "json" }, JSON.stringify(a.after, null, 2))) : null, h("small", null, `IP ${a.ip || "—"}`)] }) }, "Ver") : null) },
    ], r.items) : empty("Nenhum registro.")),
    pager(auditPage, 50, r.total, (p) => { auditPage = p; reload(); }));
}

export { confirmDialog };
