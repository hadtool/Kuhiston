/* Service worker. Собирается Django (kuhiston/pwa.py): список файлов и версия
   берутся из манифеста статики, поэтому кэш обновляется сам при каждом релизе. */
const VERSION = "{{ config.version|escapejs }}";
const ASSETS = [{% for url in config.assets %}"{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %}];
const PAGES = [{% for url in config.pages %}"{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %}];
const OFFLINE_PAGES = { {% for code, url in config.offline_pages.items %}{{ code }}: "{{ url|escapejs }}"{% if not forloop.last %}, {% endif %}{% endfor %} };
const DEFAULT_LANGUAGE = "{{ config.default_language|escapejs }}";
{% verbatim %}
const SHELL = `kuh-shell-${VERSION}`;
const PAGES_CACHE = "kuh-pages-v1";
const DATA_CACHE = "kuh-data-v1";
const MAP_CACHE = "kuh-map-v1";
const KEEP = new Set([SHELL, PAGES_CACHE, DATA_CACHE, MAP_CACHE]);
const MAX_MAP_ENTRIES = 1500;
const NETWORK_TIMEOUT = 5000;

// Только общедоступные страницы: кабинеты, заявки и формы в кэш не попадают.
const PUBLIC_PAGE = /^\/([a-z]{2}\/)?((places|routes)\/(\d+\/)?|plan\/|roads\/|me\/|sos\/|offline\/)?$/;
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
    await Promise.all(names.filter((n) => /^kuh/.test(n) && !KEEP.has(n)).map((n) => caches.delete(n)));
    await self.clients.claim();
  })());
});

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

/* Сначала сеть, при неудаче — сохранённая копия. */
async function networkFirst(request, cacheName, key) {
  const cache = await caches.open(cacheName);
  const network = fetch(request).then((response) => {
    if (response.ok && !response.redirected) cache.put(key, response.clone());
    return response;
  });
  try {
    return await withTimeout(network);
  } catch (error) {
    const cached = await cache.match(key);
    if (cached) return cached;
    return network; // копии нет — ждём сеть до конца, даже если она медленная
  }
}

async function cacheFirst(request, cacheName, key) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(key);
  if (cached) return cached;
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