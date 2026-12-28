// Minimal service worker: makes the page installable; everything goes to the network (state must stay fresh).
// VERSION changes when the page and the server change their exchanges: open and installed apps then reload, so that
// an earlier script never reads newer answers.
const VERSION = "routines-3";
let replaces = false;
self.addEventListener("install", () => { replaces = !!self.registration.active; self.skipWaiting(); });
self.addEventListener("activate", e => e.waitUntil((async () => {
  await Promise.all((await caches.keys()).filter(k => k !== VERSION).map(k => caches.delete(k)));
  await self.clients.claim();
  if (replaces) for (const c of await self.clients.matchAll({type: "window"})) c.navigate(c.url).catch(() => {});
})()));
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    "<!doctype html><meta charset=utf-8><meta name=color-scheme content=dark><title>Routines</title><body style='font:16px system-ui;padding:40px'>" +
    "Routines is not responding: the server is off or unreachable.",
    {headers: {"Content-Type": "text/html; charset=utf-8"}})));
});
