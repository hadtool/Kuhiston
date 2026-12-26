/* Уведомления на телефон. Разрешение просим только по нажатию: запрос при входе все отклоняют. */
(() => {
  "use strict";
  const box = document.getElementById("push");
  if (!box) return;
  const show = (state) => {
    box.hidden = false;
    box.querySelectorAll("[data-state]").forEach((part) => { part.hidden = part.dataset.state !== state; });
  };
  const isApple = /iPhone|iPad/.test(navigator.userAgent);
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    if (isApple) show("install");
    return;
  }

  async function post(url, endpoint) {
    const response = await fetch(url, {
      method: "POST", headers: { "X-CSRFToken": Kuh.csrfToken() }, body: new URLSearchParams({ endpoint }),
    });
    if (!response.ok) throw new Error(response.status);
  }
  const bytes = (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (char) => char.charCodeAt(0));
  const same = (a, b) => a && a.byteLength === b.byteLength && new Uint8Array(a).every((value, i) => value === b[i]);

  // Служба уведомлений на плохой связи может молчать без конца.
  const inTime = (promise) => Promise.race([promise, new Promise((_, no) => setTimeout(() => no(new Error("timeout")), 20e3))]);
  const buttons = box.querySelectorAll("button");
  const busy = (is) => buttons.forEach((button) => { button.disabled = is; });

  async function turnOn() {
    busy(true);
    try {
      if (await Notification.requestPermission() !== "granted") {
        show(Notification.permission === "denied" ? "denied" : "off");
        return;
      }
      const worker = await navigator.serviceWorker.ready;
      const key = bytes((await Kuh.getJson(box.dataset.key)).key);
      let device = await worker.pushManager.getSubscription();
      if (device && !same(device.options.applicationServerKey, key)) { // у сайта сменился ключ
        await device.unsubscribe();
        device = null;
      }
      device ||= await inTime(worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
      await post(box.dataset.save, device.endpoint);
      show("on");
    } catch (error) {
      console.warn("push:", error);
      show("fail");
    } finally {
      busy(false);
    }
  }

  async function turnOff() {
    busy(true);
    try {
      const device = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
      if (device) {
        await post(box.dataset.remove, device.endpoint);
        await device.unsubscribe();
      }
      show("off");
    } catch {
      show("fail-off");
    } finally {
      busy(false);
    }
  }

  document.getElementById("push-on").addEventListener("click", turnOn);
  document.getElementById("push-again").addEventListener("click", turnOn);
  document.getElementById("push-off").addEventListener("click", turnOff);
  document.getElementById("push-off-again").addEventListener("click", turnOff);

  if (Notification.permission === "denied") show("denied");
  else navigator.serviceWorker.ready.then((worker) => worker.pushManager.getSubscription()).then((device) => {
    // Подписка есть, но человек мог войти заново: сообщаем серверу ещё раз.
    if (device && Notification.permission === "granted") turnOn();
    else show("off");
  }).catch(() => {});
})();
