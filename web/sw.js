// Minimal service worker: makes the page installable; everything goes to the network (state must stay fresh).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    "<!doctype html><meta charset=utf-8><title>Routines</title><body style='font:16px system-ui;padding:40px;background:#000;color:#f5f5f7'>" +
    "Routines is not responding: the server is off or unreachable.",
    {headers: {"Content-Type": "text/html; charset=utf-8"}})));
});
