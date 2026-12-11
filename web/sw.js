// Nightdesk's service worker: shows push notifications and opens the page when one is tapped.
// It caches nothing and holds no data.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { body: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.title || "Nightdesk", {
    body: d.body || "", tag: d.tag || "nightdesk", renotify: true,
    icon: "/static/icon-192.png", badge: "/static/icon-192.png", data: { url: d.url || "/" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  let url = new URL("/", self.location.origin);
  try { const u = new URL((e.notification.data && e.notification.data.url) || "/", self.location.origin);
    if (u.origin === self.location.origin) url = u; } catch (_) {}
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) {
      if (new URL(c.url).origin === self.location.origin) { c.postMessage({ nightdesk: "open", hash: url.hash }); return c.focus(); }
    }
    return self.clients.openWindow(url.href);
  }));
});
