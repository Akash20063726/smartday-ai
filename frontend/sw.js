/* SmartDay AI Service Worker — System-Level Web Push Notifications & PWA */

self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  let payload = {
    title: "SmartDay AI Reminder",
    body: "You have an upcoming scheduled task or deadline.",
    tag: "smartday-reminder",
    url: "/dashboard.html",
    task_id: null,
    notification_id: null,
    notification_type: "reminder",
  };

  if (event.data) {
    try {
      const parsed = event.data.json();
      payload = { ...payload, ...parsed };
    } catch (e) {
      const txt = event.data.text();
      if (txt) payload.body = txt;
    }
  }

  const options = {
    body: payload.body,
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    tag: payload.tag || `smartday-${payload.notification_id || Date.now()}`,
    renotify: false,
    requireInteraction: payload.notification_type === "deadline" || payload.notification_type === "overdue",
    data: {
      url: payload.url || "/dashboard.html",
      task_id: payload.task_id || null,
      notification_id: payload.notification_id || null,
    },
  };

  event.waitUntil(
    self.registration.showNotification(payload.title || "SmartDay AI", options)
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = event.notification.data || {};
  const basePath = data.url || "/dashboard.html";
  const targetUrl = new URL(
    data.task_id ? `${basePath}?open_task=${encodeURIComponent(data.task_id)}` : basePath,
    self.location.origin
  ).href;

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windowClients) => {
      for (const client of windowClients) {
        if (client.url.startsWith(self.location.origin) && "focus" in client) {
          client.postMessage({
            type: "OPEN_TASK_FROM_PUSH",
            task_id: data.task_id,
            notification_id: data.notification_id,
          });
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});
