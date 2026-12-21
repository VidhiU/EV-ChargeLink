self.addEventListener("push", (event) => {
  let message = {};
  try {
    message = event.data?.json() ?? {};
  } catch {
    // A generic alert is still useful if the payload is unavailable.
  }
  const title = typeof message.title === "string" ? message.title : "ChargeLink notification";
  const body = typeof message.body === "string" ? message.body : "Open ChargeLink to view the update.";
  event.waitUntil(self.registration.showNotification(title, {
    body,
    tag: typeof message.id === "string" ? message.id : "chargelink-update",
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const inbox = new URL("/account/notifications", self.location.origin).href;
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const existing = windows.find((client) => client.url === inbox);
    if (existing) await existing.focus();
    else await self.clients.openWindow(inbox);
  })());
});
