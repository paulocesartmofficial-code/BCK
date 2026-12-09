/* BCK Finance — service worker.
   Guarda SOMENTE a casca do aplicativo (HTML, CSS, JS, fontes e ícones) para abrir rápido e
   funcionar como app instalado. Nenhuma resposta da API (/api, /health, /ready) é armazenada:
   dados financeiros e de clientes nunca ficam no cache do navegador. */
const VERSION = "bck-shell-2.0.0-1";
const SHELL = [
  "/", "/index.html", "/manifest.webmanifest", "/assets/styles.css",
  "/assets/js/app.js", "/assets/js/api.js", "/assets/js/ui.js", "/assets/js/sync.js", "/assets/js/icons.js", "/assets/js/push.js",
  "/assets/js/views/auth.js", "/assets/js/views/dashboard.js", "/assets/js/views/clients.js",
  "/assets/js/views/contracts.js", "/assets/js/views/payments.js", "/assets/js/views/calendar.js",
  "/assets/js/views/imports.js", "/assets/js/views/review.js", "/assets/js/views/messages.js",
  "/assets/js/views/reports.js", "/assets/js/views/settings.js", "/assets/js/views/search.js",
  "/assets/img/logo-dark.svg", "/assets/img/logo-light.svg", "/assets/img/logo-mark.svg",
  "/fonts/InterVariable.woff2", "/icons/favicon.svg", "/icons/icon-192.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/health" || url.pathname === "/ready") return; // sempre rede
  // rede primeiro (pega atualizações), cache como reserva quando estiver sem conexão
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok && res.type === "basic") {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(e.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(e.request).then((r) => r || (e.request.mode === "navigate" ? caches.match("/index.html") : Response.error())))
  );
});

// ---------------------------------------------------------------- notificações push
// O conteúdo chega cifrado do servidor (RFC 8291) e só é exibido aqui, no aparelho.
self.addEventListener("push", (e) => {
  let data = {};
  try { data = e.data ? e.data.json() : {}; } catch { data = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(data.title || "BCK Finance", {
    body: data.body || "",
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    tag: data.tag || undefined,
    data: { url: data.url || "/#/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/#/";
  e.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        if (new URL(c.url).origin === location.origin) { c.focus(); return c.navigate ? c.navigate(url) : undefined; }
      }
      return self.clients.openWindow(url);
    })
  );
});
