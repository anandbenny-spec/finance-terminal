// The site's one service worker: it shows the admin's phone alerts (web/ops/alerts/) and opens the page a tap asks for.
// It keeps nothing for offline use and answers no page request, so the installed app can't show saved figures as current
// (CLAUDE.md §1, accuracy rule). Only the switch on /admin registers it (lib/admin/phone-alerts.ts).
self.addEventListener("push", (event) => {
  let m = {};
  try {
    m = event.data.json();
  } catch {
    // Browsers expect something to be shown for every message, so an unreadable one still says where to look.
  }
  const title = typeof m.title === "string" && m.title ? m.title : "Something changed on the site";
  event.waitUntil(
    self.registration.showNotification(title, {
      body: typeof m.body === "string" ? m.body : "",
      tag: typeof m.tag === "string" ? m.tag : undefined,
      icon: "/app-icon-192.png",
      data: { path: typeof m.path === "string" ? m.path : "/" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const site = self.location.origin;
  const url = new URL(event.notification.data?.path ?? "/", site);
  event.waitUntil(self.clients.openWindow(url.origin === site ? url.href : site));
});
