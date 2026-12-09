// Entrada: login, segundo fator (2FA) e troca obrigatória da senha inicial.
import { post, setTokens } from "../api.js";
import { h, clear, icon, busy, notice, field } from "../ui.js";

function deviceName() {
  const ua = navigator.userAgent;
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android" : /Windows/.test(ua) ? "Windows" : /Mac/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "Aparelho";
  const br = /Edg\//.test(ua) ? "Edge" : /CriOS|Chrome\//.test(ua) ? "Chrome" : /FxiOS|Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Navegador";
  const pwa = window.navigator.standalone || matchMedia("(display-mode: standalone)").matches;
  return `${os} · ${pwa ? "App instalado" : br}`;
}

function layout(formEl) {
  return h("div", { class: "auth" },
    h("div", { class: "auth-brand" },
      h("div", null,
        h("img", { src: "/assets/img/logo-dark.svg", alt: "BCK Finance", dataset: { logo: "1" } }),
        h("p", null, "Gestão de clientes, contratos e recebimentos com registro completo de cada operação."),
        h("ul", null,
          h("li", null, "Sincronização em tempo real entre administradores"),
          h("li", null, "Recibos, extratos e relatórios com a sua marca"),
          h("li", null, "Backups criptografados e verificados"),
          h("li", null, "Acesso protegido com senha individual e 2FA"))),
      h("small", { class: "foot" }, "Acesso restrito aos administradores cadastrados na instalação.")),
    h("div", { class: "auth-form" }, formEl));
}

function errorBox() {
  const box = h("div", { class: "hidden" });
  return {
    el: box,
    show(msg) { clear(box, notice(msg, "bad")); box.classList.remove("hidden"); },
    hide() { box.classList.add("hidden"); },
  };
}

export function renderLogin(root, { reason, onDone }) {
  const err = errorBox();
  const user = h("input", { name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: "false", required: true });
  const pass = h("input", { name: "password", type: "password", autocomplete: "current-password", required: true });
  const show = h("button", { type: "button", class: "btn ghost sm", onclick: () => { pass.type = pass.type === "password" ? "text" : "password"; } }, "Mostrar senha");
  const btn = h("button", { class: "btn primary", type: "submit" }, "Entrar");
  const form = h("form", { novalidate: true },
    h("div", null, h("h1", null, "Entrar"), h("small", null, "Use o usuário e a senha definidos para você.")),
    reason === "expired" ? notice("Sua sessão terminou ou foi encerrada em outro aparelho. Entre novamente.", "warn") : null,
    err.el,
    field("Usuário", user),
    field("Senha", pass),
    h("div", { class: "row-flex" }, show),
    btn,
    h("small", null, "Esqueceu a senha? Peça ao outro administrador para gerar uma senha temporária em Configurações › Administradores, ou use o comando de recuperação no servidor (manual de instalação)."));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    err.hide();
    if (!user.value.trim() || !pass.value) { err.show("Informe usuário e senha."); return; }
    busy(btn, async () => {
      try {
        const r = await post("/api/auth/login", { username: user.value.trim().toLowerCase(), password: pass.value, device_name: deviceName() });
        if (r.mfa_required) return renderMfa(root, r.mfa_token, onDone);
        setTokens(r);
        await onDone();
      } catch (ex) {
        err.show(ex.message);
        pass.select();
      }
    });
  });
  clear(root, layout(form));
  setTimeout(() => user.focus(), 50);
}

function renderMfa(root, mfaToken, onDone) {
  const err = errorBox();
  let useRecovery = false;
  const code = h("input", { name: "code", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "6", pattern: "[0-9]*", required: true });
  const label = h("span", null, "Código de 6 dígitos do aplicativo autenticador");
  const toggle = h("button", { type: "button", class: "btn ghost sm" }, "Usar código de recuperação");
  toggle.onclick = () => {
    useRecovery = !useRecovery;
    label.textContent = useRecovery ? "Código de recuperação (uso único)" : "Código de 6 dígitos do aplicativo autenticador";
    code.inputMode = useRecovery ? "text" : "numeric";
    code.maxLength = useRecovery ? 20 : 6;
    code.value = "";
    toggle.textContent = useRecovery ? "Usar o aplicativo autenticador" : "Usar código de recuperação";
    code.focus();
  };
  const btn = h("button", { class: "btn primary", type: "submit" }, "Confirmar");
  const form = h("form", { novalidate: true },
    h("div", null, h("h1", null, "Verificação em duas etapas"), h("small", null, "Abra o aplicativo autenticador e digite o código atual.")),
    err.el,
    h("label", { class: "field" }, label, code),
    h("div", { class: "row-flex" }, toggle),
    btn,
    h("button", { type: "button", class: "btn ghost", onclick: () => location.reload() }, "Voltar"));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    err.hide();
    const v = code.value.trim();
    if (!v) return;
    busy(btn, async () => {
      try {
        const body = { mfa_token: mfaToken, device_name: deviceName() };
        if (useRecovery) body.recovery_code = v; else body.code = v;
        const r = await post("/api/auth/mfa", body);
        setTokens(r);
        await onDone();
      } catch (ex) {
        err.show(ex.status === 401 && /expir/i.test(ex.message) ? "O tempo para digitar o código acabou. Volte e entre novamente." : ex.message);
        code.select();
      }
    });
  });
  clear(root, layout(form));
  setTimeout(() => code.focus(), 50);
}

export function passwordHints(pwd, username) {
  const p = [];
  if (pwd.length < 10) p.push("mínimo de 10 caracteres");
  if (pwd.toLowerCase() === pwd || pwd.toUpperCase() === pwd) p.push("misture maiúsculas e minúsculas");
  if (!/\d/.test(pwd)) p.push("inclua um número");
  if (username && pwd.toLowerCase().includes(username.toLowerCase())) p.push("não use o nome de usuário");
  return p;
}

/** Formulário de troca de senha reutilizado no primeiro acesso e em Configurações. */
export function passwordForm({ username, onSaved, submitLabel = "Salvar nova senha" }) {
  const err = errorBox();
  const cur = h("input", { type: "password", autocomplete: "current-password", required: true });
  const n1 = h("input", { type: "password", autocomplete: "new-password", required: true });
  const n2 = h("input", { type: "password", autocomplete: "new-password", required: true });
  const hint = h("small", null, "Mínimo de 10 caracteres, com maiúsculas, minúsculas e números.");
  n1.addEventListener("input", () => {
    const p = passwordHints(n1.value, username);
    hint.textContent = n1.value ? (p.length ? "Falta: " + p.join(", ") : "Senha adequada.") : "Mínimo de 10 caracteres, com maiúsculas, minúsculas e números.";
  });
  const btn = h("button", { class: "btn primary", type: "submit" }, submitLabel);
  const form = h("form", { novalidate: true, class: "grid" }, err.el,
    field("Senha atual", cur), field("Nova senha", n1), hint, field("Repita a nova senha", n2), btn);
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    err.hide();
    const p = passwordHints(n1.value, username);
    if (p.length) return err.show("A nova senha precisa: " + p.join(", ") + ".");
    if (n1.value !== n2.value) return err.show("As duas senhas novas não são iguais.");
    busy(btn, async () => {
      try {
        const r = await post("/api/auth/change-password", { current_password: cur.value, new_password: n1.value });
        if (r && r.access_token) setTokens(r);
        form.reset();
        await onSaved();
      } catch (ex) { err.show(ex.message); }
    });
  });
  return form;
}

export function renderForcedChange(root, app, onDone) {
  const form = passwordForm({
    username: app.me.username,
    submitLabel: "Definir senha e continuar",
    onSaved: onDone,
  });
  clear(root, layout(h("div", { class: "grid" },
    h("div", null, h("h1", null, `Olá, ${app.me.nickname || app.me.full_name}`), h("small", null, "Por segurança, troque a senha inicial definida na instalação antes de continuar.")),
    notice("Depois da troca, ative a verificação em duas etapas em Configurações › Segurança.", "info"),
    form)));
}

export { icon };
