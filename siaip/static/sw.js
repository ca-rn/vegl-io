/* Alarmio — service worker dell'app:
   mostra le notifiche push degli allarmi (iPhone dalla schermata Home, Android, PC)
   e al tocco apre l'allarme nella pagina. Nessuna cache: i dati devono essere sempre in tempo reale. */
"use strict";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (ev) => ev.waitUntil(self.clients.claim()));

function sameOrigin(url) {
  try {
    const u = new URL(url || "/", self.location.origin);
    return u.origin === self.location.origin ? u.href : self.location.origin + "/";
  } catch {
    return self.location.origin + "/";
  }
}

self.addEventListener("push", (ev) => {
  let d = {};
  try {
    d = ev.data ? ev.data.json() : {};
  } catch {
    d = { body: ev.data ? ev.data.text() : "" };
  }
  ev.waitUntil(self.registration.showNotification(d.title || "Alarmio", {
    body: d.body || "",
    tag: d.tag || "alarmio",
    renotify: true,
    requireInteraction: true,
    icon: "/static/icon-192.png",
    badge: "/static/icon-192.png",
    vibrate: [300, 120, 300, 120, 600],
    data: { url: sameOrigin(d.url) },
  }));
});

self.addEventListener("notificationclick", (ev) => {
  ev.notification.close();
  const url = sameOrigin(ev.notification.data && ev.notification.data.url);
  ev.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of wins) {
      if (new URL(c.url).origin === self.location.origin) {
        await c.focus();
        c.postMessage({ type: "open", url });
        return;
      }
    }
    await self.clients.openWindow(url);
  })());
});
