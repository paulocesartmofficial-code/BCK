// Notificações Web Push neste aparelho (iPhone: iOS 16.4+ com o app na Tela de Início).
import { get, post } from "./api.js";

const ios = () => /iPhone|iPad|iPod/.test(navigator.userAgent);
const standalone = () => window.navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;

function keyBytes(b64) {
  const s = (b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
}

export async function pushState() {
  if (!("serviceWorker" in navigator)) return { state: "unsupported", reason: "Este navegador não oferece notificações." };
  if (!("PushManager" in window) || !("Notification" in window)) {
    if (ios() && !standalone()) return { state: "needs_install" };
    return { state: "unsupported", reason: "Este navegador não oferece notificações push." };
  }
  if (Notification.permission === "denied") return { state: "denied" };
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  return { state: sub && Notification.permission === "granted" ? "enabled" : "available" };
}

/** Precisa ser chamada a partir de um toque do usuário (exigência do iOS). */
export async function enablePush() {
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Permissão de notificação não concedida.");
  const cfg = await get("/api/push/config");
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (sub) {
    // se a chave do servidor mudou, refaz a inscrição
    const cur = sub.options && sub.options.applicationServerKey ? new Uint8Array(sub.options.applicationServerKey) : null;
    const want = keyBytes(cfg.public_key);
    if (!cur || cur.length !== want.length || cur.some((b, i) => b !== want[i])) { await sub.unsubscribe(); sub = null; }
  }
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(cfg.public_key) });
  const json = sub.toJSON();
  const dev = ios() ? "iPhone · App instalado" : /Android/.test(navigator.userAgent) ? "Android" : /Windows/.test(navigator.userAgent) ? "Windows" : /Mac/.test(navigator.userAgent) ? "Mac" : "Navegador";
  await post("/api/push/subscribe", { endpoint: json.endpoint, keys: json.keys, device_name: dev });
}

export async function disablePush() {
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  if (sub) {
    await post("/api/push/unsubscribe", { endpoint: sub.endpoint }).catch(() => {});
    await sub.unsubscribe();
  }
}
