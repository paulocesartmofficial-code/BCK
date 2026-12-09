// Sincronização em tempo real entre os administradores.
// WebSocket para avisos instantâneos; ao reconectar, busca no servidor tudo o que mudou
// desde o último evento visto (/api/sync/changes?since=), então nada se perde numa queda.
import { get, getAccessToken, refresh } from "./api.js";

const state = { ws: null, status: "offline", lastId: 0, lastSync: null, attempts: 0, timer: null, ping: null, stopped: true };
const subs = { status: new Set(), changes: new Set() };

export const syncState = () => ({ status: state.status, lastSync: state.lastSync });
export function onStatus(fn) { subs.status.add(fn); fn(syncState()); return () => subs.status.delete(fn); }
export function onChanges(fn) { subs.changes.add(fn); return () => subs.changes.delete(fn); }

function setStatus(s) {
  state.status = s;
  subs.status.forEach((f) => f(syncState()));
}
function deliver(events) {
  state.lastSync = new Date();
  if (events.length) subs.changes.forEach((f) => f(events));
  setStatus(state.status);
}

async function catchUp() {
  const r = await get(`/api/sync/changes?since=${state.lastId}`);
  const events = r.reset && state.lastId > 0 ? [{ entity: "*", action: "reset" }] : r.events || [];
  state.lastId = r.last_id || state.lastId;
  deliver(events);
}

function schedule() {
  if (state.stopped) return;
  clearTimeout(state.timer);
  const delay = Math.min(30000, 1000 * 2 ** Math.min(state.attempts, 5)) + Math.random() * 500; // recuo progressivo
  state.attempts++;
  state.timer = setTimeout(connect, delay);
}

async function connect() {
  if (state.stopped) return;
  if (!navigator.onLine) { setStatus("offline"); return; }
  setStatus("connecting");
  try {
    if (!getAccessToken()) await refresh();
    await catchUp();
  } catch {
    setStatus("offline");
    schedule();
    return;
  }
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/sync/ws`);
  state.ws = ws;
  ws.onopen = () => ws.send(JSON.stringify({ token: getAccessToken() }));
  ws.onmessage = (m) => {
    let msg; try { msg = JSON.parse(m.data); } catch { return; }
    if (msg.type === "hello") {
      state.attempts = 0;
      setStatus("online");
      clearInterval(state.ping);
      state.ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
      if (msg.last_id > state.lastId) catchUp().catch(() => {});
    } else if (msg.type === "changes") {
      const fresh = (msg.events || []).filter((e) => e.id > state.lastId);
      state.lastId = Math.max(state.lastId, msg.last_id || 0);
      deliver(fresh);
    } else if (msg.type === "error") {
      ws.close();
    }
  };
  ws.onclose = () => {
    clearInterval(state.ping);
    if (state.ws === ws) state.ws = null;
    if (!state.stopped) { setStatus("offline"); schedule(); }
  };
  ws.onerror = () => ws.close();
}

export function startSync() {
  if (!state.stopped) return;
  state.stopped = false;
  state.attempts = 0;
  connect();
}
export function stopSync() {
  state.stopped = true;
  clearTimeout(state.timer);
  clearInterval(state.ping);
  if (state.ws) state.ws.close();
  state.ws = null;
  state.lastId = 0;
  setStatus("offline");
}
/** Força conferência imediata (botão "sincronizar agora" e volta do segundo plano). */
export function syncNow() {
  if (state.stopped) return;
  if (state.ws && state.ws.readyState === 1) catchUp().catch(() => {});
  else { clearTimeout(state.timer); state.attempts = 0; connect(); }
}

window.addEventListener("online", () => syncNow());
window.addEventListener("offline", () => setStatus("offline"));
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") syncNow(); });
