/* Service worker. Собирается Django (kuhiston/pwa.py): список файлов и версия
   берутся из манифеста статики, поэтому кэш обновляется сам при каждом релизе. */
const VERSION = "{{ config.version|escapejs }}";
const ASSETS = [{% for url in config.assets %}"{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %}];
const PAGES = [{% for url in config.pages %}"{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %}];
const OFFLINE_PAGES = { {% for code, url in config.offline_pages.items %}{{ code }}: "{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %} };
const DEFAULT_LANGUAGE = "{{ config.default_language|escapejs }}";
const NEWS = { title: "{{ config.name|escapejs }}" };
{% verbatim %}
const SHELL = `kuh-shell-${VERSION}`;
const PAGES_CACHE = "kuh-pages-v1";
const DATA_CACHE = "kuh-data-v1";
const MAP_CACHE = "kuh-map-v1";
const SAVED_CACHE = "kuh-saved-v1"; // скачанное кнопкой: обновляет app.js, выход из аккаунта его не трогает
const PUSH_CACHE = "kuh-push-v1"; // время последнего показанного уведомления
const KEEP = new Set([SHELL, PAGES_CACHE, DATA_CACHE, MAP_CACHE, SAVED_CACHE, PUSH_CACHE]);
const MAX_MAP_ENTRIES = 1500;
const NETWORK_TIMEOUT = 5000;

// Только общедоступные страницы: кабинеты, заявки и формы в кэш не попадают.
const PUBLIC_PAGE = /^\/([a-z]{2}\/)?((places|routes)\/(\d+\/)?|plan\/|roads\/|before\/|start\/|me\/|sos\/|offline\/)?$/;
const PUBLIC_API = /^(\/[a-z]{2})?\/api\/(places\/(\d+\/(weather\/)?)?|categories\/|routes\/(\d+\/)?|offline\/regions\/)$/;

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const shell = await caches.open(SHELL);
    await shell.addAll(ASSETS);
    const pages = await caches.open(PAGES_CACHE);
    await Promise.all(PAGES.map(async (url) => {
      const response = await fetch(url, { credentials: "omit", cache: "reload" });
      if (response.ok) await pages.put(url, response);
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    const needed = await neededShells(names);
    await Promise.all(names.filter((n) => /^kuh/.test(n) && !KEEP.has(n) && !needed.has(n)).map((n) => caches.delete(n)));
    await self.clients.claim();
  })());
});

/* Страница, сохранённая до обновления сайта, просит старые скрипты и стили. Пока она лежит
   в телефоне, их не удаляем: иначе в горах она откроется сломанной. */
async function neededShells(names) {
  const needed = new Set();
  const shells = names.filter((n) => n.startsWith("kuh-shell-") && n !== SHELL);
  if (!shells.length) return needed;
  const html = [];
  for (const name of [PAGES_CACHE, SAVED_CACHE]) {
    const cache = await caches.open(name);
    for (const key of await cache.keys()) {
      const page = await cache.match(key);
      if (page?.headers.get("Content-Type")?.includes("text/html")) html.push(await page.text());
    }
  }
  for (const name of shells) {
    const files = (await (await caches.open(name)).keys()).map((key) => new URL(key.url).pathname);
    if (files.some((file) => !ASSETS.includes(file) && html.some((text) => text.includes(file)))) needed.add(name);
  }
  return needed;
}

function offlinePage(pathname) {
  const code = pathname.split("/")[1];
  return caches.match(OFFLINE_PAGES[code] || OFFLINE_PAGES[DEFAULT_LANGUAGE]);
}

function withTimeout(promise) {
  return Promise.race([
    promise,
    new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), NETWORK_TIMEOUT)),
  ]);
}

/* Сначала сеть; обрыв, ошибка сервера или долгое ожидание — сохранённая копия. */
async function networkFirst(request, cacheName, key) {
  const cache = await caches.open(cacheName);
  const network = fetch(request).then(async (response) => {
    if (response.ok && !response.redirected) {
      const copy = response.clone();
      await response.clone().arrayBuffer(); // дочитываем: на плохой связи ответ обрывается посередине
      cache.put(key, copy).catch(() => {});
    }
    return response;
  });
  const saved = async () => (await cache.match(key)) || caches.match(key);
  try {
    const response = await withTimeout(network);
    return response.status < 500 ? response : (await saved()) || response;
  } catch (error) {
    return (await saved()) || network; // копии нет — ждём сеть до конца, даже если она медленная
  }
}

async function cacheFirst(request, cacheName, key) {
  const cache = await caches.open(cacheName);
  const cached = (await cache.match(key)) || (await caches.match(key));
  // Копия из старой версии сайта без права на чтение: браузер не сможет сверить её подпись.
  if (cached && (cached.type !== "opaque" || request.mode === "no-cors")) return cached;
  const response = await fetch(request);
  if (response.ok) cache.put(key, response.clone());
  return response;
}

/* Карта: сохраняем то, что пользователь сам посмотрел. Массово выкачивать
   тайлы условия MapTiler запрещают, а личный кэш на устройстве разрешают.
   Ключ — адрес без параметров: SDK дописывает к каждому запросу номер сессии. */
async function mapResource(request, url) {
  const key = url.origin + url.pathname;
  const isStyle = url.pathname.endsWith(".json");
  if (isStyle) return networkFirst(request, MAP_CACHE, key);
  const response = await cacheFirst(request, MAP_CACHE, key);
  if (Math.random() < 0.02) trimMapCache();
  return response;
}

async function trimMapCache() {
  const cache = await caches.open(MAP_CACHE);
  const keys = await cache.keys();
  await Promise.all(keys.slice(0, Math.max(keys.length - MAX_MAP_ENTRIES, 0)).map((k) => cache.delete(k)));
}

/* Сигнал пустой: ни Google, ни Apple не знают, что случилось. Подробности спрашиваем у своего сервера. */
async function showNews() {
  let news = [{ title: NEWS.title, body: "", url: "/", tag: "news", icon: "", at: 0 }];
  try {
    const response = await withTimeout(fetch("/push/latest/", { credentials: "include" }));
    if (response.ok) ({ news } = await response.json());
  } catch { /* связи хватило только на сигнал */ }
  const memory = await caches.open(PUSH_CACHE);
  const seen = Number(await (await memory.match("/push/seen"))?.text()) || 0;
  const fresh = news.filter((item) => item.at > seen);
  // Всё уже показано прошлым сигналом: браузер требует показать хоть что-то, повторяем последнее без звука.
  const show = fresh.length ? fresh : news.slice(-1);
  await Promise.all(show.map((item) => self.registration.showNotification(item.title, {
    body: item.body, icon: item.icon, badge: item.icon, tag: item.tag, renotify: fresh.length > 0 || !item.at, data: { url: item.url },
  })));
  await memory.put("/push/seen", new Response(String(Math.max(seen, ...news.map((item) => item.at)))));
}

self.addEventListener("push", (event) => event.waitUntil(showNews()));

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = new URL(event.notification.data?.url || "/", self.location.origin).href;
  event.waitUntil((async () => {
    const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const page = pages.find((client) => client.url === url);
    return page ? page.focus() : self.clients.openWindow(url);
  })());
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (url.hostname === "cdn.maptiler.com") {
    event.respondWith(cacheFirst(request, MAP_CACHE, url.origin + url.pathname));
    return;
  }
  if (url.hostname === "api.maptiler.com") {
    event.respondWith(mapResource(request, url));
    return;
  }
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/media/")) {
    event.respondWith(cacheFirst(request, DATA_CACHE, url.pathname));
    return;
  }
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(caches.match(request, { ignoreSearch: true }).then((cached) => cached || fetch(request)));
    return;
  }
  if (request.mode === "navigate") {
    if (PUBLIC_PAGE.test(url.pathname)) {
      event.respondWith(networkFirst(request, PAGES_CACHE, url.pathname).catch(() => offlinePage(url.pathname)));
    } else {
      event.respondWith(fetch(request).catch(() => offlinePage(url.pathname)));
    }
    return;
  }
  if (PUBLIC_API.test(url.pathname)) {
    event.respondWith(networkFirst(request, DATA_CACHE, url.pathname + url.search));
  }
});
{% endverbatim %}