// Cliente da API do BCK Finance: tokens, renovação automática, idempotência e downloads.
//
// - O token de acesso (15 min) fica só na memória.
// - O token de renovação fica no localStorage deste aparelho; é opaco, rotacionado a cada uso
//   e pode ser revogado pelo outro administrador em Configurações › Sessões.
// - Pagamentos e contratos usam Idempotency-Key: se a conexão cair no meio do envio e o
//   usuário tentar de novo, o servidor devolve o mesmo registro em vez de duplicar.

const RT_KEY = "bck.rt";
let accessToken = null;
let refreshing = null;
const listeners = { logout: [] };

export class ApiError extends Error {
  constructor(status, message, detail) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.code = detail && typeof detail === "object" ? detail.code : undefined;
  }
}

export function onLogout(fn) { listeners.logout.push(fn); }
export function hasSession() { return !!localStorage.getItem(RT_KEY); }
export function getAccessToken() { return accessToken; }

export function setTokens(t) {
  accessToken = t.access_token;
  if (t.refresh_token) localStorage.setItem(RT_KEY, t.refresh_token);
}

export function clearTokens() {
  accessToken = null;
  localStorage.removeItem(RT_KEY);
}

export function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  return [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
}

function messageOf(status, body) {
  const d = body && body.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && d.message) return d.message;
  if (Array.isArray(d)) return d.map((x) => x.msg).join("; ");
  if (status === 0) return "Sem conexão com o servidor. Verifique a internet e tente de novo.";
  if (status >= 500) return "O servidor encontrou um problema. Tente novamente em instantes.";
  return "Não foi possível concluir a operação.";
}

export async function refresh() {
  const rt = localStorage.getItem(RT_KEY);
  if (!rt) throw new ApiError(401, "Sessão encerrada");
  if (!refreshing) {
    refreshing = (async () => {
      let res;
      try {
        res = await fetch("/api/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: rt }) });
      } catch {
        throw new ApiError(0, messageOf(0));
      }
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          clearTokens();
          listeners.logout.forEach((f) => f("expired"));
        }
        throw new ApiError(res.status, messageOf(res.status, body), body && body.detail);
      }
      setTokens(body);
      return body;
    })().finally(() => { refreshing = null; });
  }
  return refreshing;
}

async function raw(method, path, { body, form, headers = {}, retry = true } = {}) {
  if (!accessToken && localStorage.getItem(RT_KEY) && !path.startsWith("/api/auth/login") && !path.startsWith("/api/auth/mfa")) {
    await refresh();
  }
  const h = { ...headers };
  if (accessToken) h.Authorization = "Bearer " + accessToken;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { h["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(path, { method, headers: h, body: payload, cache: "no-store" });
  } catch {
    throw new ApiError(0, messageOf(0));
  }
  if (res.status === 401 && retry && localStorage.getItem(RT_KEY) && !path.startsWith("/api/auth/")) {
    await refresh();
    return raw(method, path, { body, form, headers, retry: false });
  }
  return res;
}

export async function api(method, path, opts = {}) {
  const res = await raw(method, path, opts);
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("json") ? await res.json().catch(() => null) : await res.text();
  if (!res.ok) throw new ApiError(res.status, messageOf(res.status, data), data && data.detail);
  return data;
}

export const get = (p) => api("GET", p);
export const post = (p, body, headers) => api("POST", p, { body, headers });
export const put = (p, body) => api("PUT", p, { body });
export const patch = (p, body) => api("PATCH", p, { body });
export const del = (p) => api("DELETE", p);
export const upload = (p, form) => api("POST", p, { form });

export function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") u.set(k, v);
  const s = u.toString();
  return s ? "?" + s : "";
}

/** Baixa um arquivo autenticado e entrega ao navegador (no iPhone abre a visualização de compartilhamento). */
export async function download(path, fallbackName = "arquivo") {
  const res = await raw("GET", path);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, messageOf(res.status, body), body && body.detail);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  let name = fallbackName;
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd);
  if (m) name = decodeURIComponent(m[1]);
  const file = new File([blob], name, { type: blob.type });
  // iPhone (Safari/PWA): a folha de compartilhamento permite salvar em Arquivos ou enviar
  if (navigator.canShare && /iPhone|iPad|iPod/.test(navigator.userAgent) && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file], title: name }); return; } catch (e) { if (e.name === "AbortError") return; }
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
