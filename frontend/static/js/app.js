/* Общее для всех страниц: избранное и «паспорт», уведомления, офлайн, service worker.
   Избранное и посещённые места лежат в localStorage — работают без регистрации и без сети. */
window.Kuh = (() => {
  "use strict";

  const FAVORITES = "kuh.fav.v1";
  const VISITED = "kuh.visited.v1";
  const PAGES_CACHE = "kuh-pages-v1"; // то же имя, что в sw.js

  // Приставка языка в адресах: "" для русского, "/en", "/tg".
  const base = (document.documentElement.dataset.home || "/").replace(/\/$/, "");
  const url = (path) => base + path;

  function readJson(id) {
    try {
      return JSON.parse(document.getElementById(id)?.textContent || "{}");
    } catch {
      return {};
    }
  }
  const strings = readJson("app-strings");

  // Обработчики живут здесь, а не в разметке: политика безопасности запрещает скрипты внутри страниц.
  document.addEventListener("change", (event) => event.target.closest("[data-autosubmit]")?.form.submit());
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-print]")) print();
    const source = event.target.closest("[data-copy]")?.dataset.copy;
    if (source) copy(document.getElementById(source).value, strings.copied);
  });

  /* ---------- хранилище: id места → дата отметки ---------- */
  function read(key) {
    try {
      const value = JSON.parse(localStorage.getItem(key));
      return value && typeof value === "object" && !Array.isArray(value) ? value : {};
    } catch {
      return {};
    }
  }
  function today() { // по местному времени: toISOString до 5 утра дал бы вчерашний день
    const now = new Date();
    return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  }
  function store(key) {
    return {
      all: () => read(key),
      ids: () => Object.keys(read(key)).map(Number),
      has: (id) => String(id) in read(key),
      toggle(id) {
        const data = read(key);
        const added = !(id in data);
        if (added) data[id] = today();
        else delete data[id];
        try {
          localStorage.setItem(key, JSON.stringify(data));
        } catch { /* приватный режим: отметка проживёт до перезагрузки */ }
        document.dispatchEvent(new CustomEvent("kuh:change"));
        return added;
      },
    };
  }
  const favorites = store(FAVORITES);
  const visited = store(VISITED);

  /* ---------- уведомления ---------- */
  let toastTimer;
  function toast(text) {
    let node = document.querySelector(".toast");
    if (!node) {
      node = document.createElement("div");
      node.className = "toast";
      node.setAttribute("role", "status");
      document.body.append(node);
    }
    node.textContent = text;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
  }

  /* ---------- кнопки «в избранное» и «я здесь был» ---------- */
  function syncButtons(root = document) {
    root.querySelectorAll("[data-fav]").forEach((b) => b.setAttribute("aria-pressed", favorites.has(b.dataset.fav)));
    root.querySelectorAll("[data-visited]").forEach((b) => b.setAttribute("aria-pressed", visited.has(b.dataset.visited)));
  }

  document.addEventListener("click", (event) => {
    const fav = event.target.closest("[data-fav]");
    const visit = event.target.closest("[data-visited]");
    if (fav) toast(favorites.toggle(fav.dataset.fav) ? strings.favAdded : strings.favRemoved);
    else if (visit) toast(visited.toggle(visit.dataset.visited) ? strings.visited : strings.unvisited);
    else if (event.target.closest("[data-share]")) {
      const { share: address, shareTitle } = event.target.closest("[data-share]").dataset;
      share(address ? new URL(address, location.origin).href : location.href.split("#")[0], shareTitle || document.title);
    }
  });
  document.addEventListener("kuh:change", () => syncButtons());
  window.addEventListener("storage", () => document.dispatchEvent(new CustomEvent("kuh:change")));

  /* ---------- мелочи ---------- */
  async function copy(text, message) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    toast(message || strings.copied);
  }

  async function share(url, title, message) {
    if (navigator.share && matchMedia("(pointer: coarse)").matches) {
      try {
        await navigator.share({ url, title });
      } catch { /* пользователь закрыл окно */ }
      return;
    }
    copy(url, message);
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  }

  function icon(name) {
    return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  }

  /* timeout: в горах связь часто «есть», но ответа не дождаться. */
  async function getJson(url, timeout = 25000) {
    const response = await fetch(url, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout?.(timeout) });
    if (!response.ok) {
      const error = new Error(`HTTP ${response.status}`);
      error.status = response.status;
      error.body = await response.json().catch(() => ({}));
      throw error;
    }
    return response.json();
  }

  function csrfToken() {
    return document.cookie.match(/csrftoken=([^;]+)/)?.[1]
      || document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
  }

  function locate() {
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) {
        reject(new Error("no geolocation"));
        return;
      }
      navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, timeout: 20000, maximumAge: 30000 });
    });
  }

  /* ---------- скачивание в телефон ---------- */
  const SAVED_CACHE = "kuh-saved-v1"; // то же имя, что в sw.js
  const pathOf = (address) => new URL(address, location.origin).pathname;

  function placeFiles(place) {
    const photos = place.photos.flatMap((photo) => [photo.url, photo.thumb_url]).filter(Boolean);
    return [...new Set([place.url, url(`/api/places/${place.id}/`), ...photos].map(pathOf))];
  }

  /* Возвращает, сколько файлов скачать не удалось: «сохранено» говорим, только когда сохранено всё. */
  async function saveFiles(paths) {
    const cache = await caches.open(SAVED_CACHE);
    // Без cookies, чтобы в сохранённые страницы не попало имя пользователя.
    const options = { credentials: "omit", headers: { "Accept-Language": document.documentElement.lang } };
    const queue = [...new Set(paths)];
    let missing = 0;
    async function worker() {
      while (queue.length) {
        const path = queue.shift();
        try {
          if (path.startsWith("/media/") && await cache.match(path)) continue; // при повторе не качаем фото заново
          const response = await fetch(path, { ...options, signal: AbortSignal.timeout?.(40000) });
          if (!response.ok || response.redirected) throw new Error(`HTTP ${response.status}`);
          await cache.put(path, response);
        } catch (error) {
          if (error.name === "QuotaExceededError") throw error;
          missing += 1;
        }
      }
    }
    await Promise.all([worker(), worker(), worker(), worker()]);
    return missing;
  }

  /* ---------- сеть и офлайн ---------- */
  const strip = document.getElementById("offline-strip");
  function syncOnline() {
    if (strip) strip.hidden = navigator.onLine;
  }
  window.addEventListener("online", syncOnline);
  window.addEventListener("offline", syncOnline);

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch((error) => console.warn("service worker:", error));
    // Старый worker из /static/js/ ничего не обслуживал — убираем за собой.
    navigator.serviceWorker.getRegistrations().then((all) => all.forEach((r) => {
      if (new URL(r.scope).pathname === "/static/js/") r.unregister();
    })).catch(() => {});
  }
  if ("caches" in window) {
    // После выхода в кэше не должно остаться страниц с именем пользователя.
    document.querySelector('form[action*="logout"]')?.addEventListener("submit", () => {
      caches.delete(PAGES_CACHE);
      localStorage.removeItem("kuh.lang"); // следующая страница заново сохранит SOS
    });
    // Сменился язык или был выход — обновляем страницы, которые нужны без сети.
    const language = document.documentElement.lang;
    if (localStorage.getItem("kuh.lang") !== language) {
      Promise.all(["/sos/", "/me/", "/offline/", "/plan/"].map(async (path) => {
        const response = await fetch(url(path));
        if (response.ok) await (await caches.open(PAGES_CACHE)).put(url(path), response);
      })).then(() => localStorage.setItem("kuh.lang", language)).catch(() => {});
    }
  }

  syncOnline();
  syncButtons();
  return { url, favorites, visited, toast, copy, share, escapeHtml, icon, getJson, csrfToken, locate, readJson, syncButtons, placeFiles, saveFiles, SAVED_CACHE };
})();
