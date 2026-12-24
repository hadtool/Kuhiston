/* «Кто где сейчас»: точки на своей карте-картинке, список и отметка.
   Ближайшее место ищем прямо в телефоне: координаты уходят на сервер, только если добавить точку для близких. */
(() => {
  "use strict";
  const live = document.getElementById("live");
  const T = Kuh.readJson("page-strings");
  const language = document.documentElement.lang;
  const $ = (id) => document.getElementById(id);

  /* ---------- карта ---------- */
  // Та же проекция, в которой нарисован контур (_outline.html).
  const WEST = 67.18328, NORTH = 41.19509, KX = 77.8243, KY = 100, WIDTH = 632, HEIGHT = 467;
  const REFRESH = 5 * 60 * 1000;
  const SVG = "http://www.w3.org/2000/svg";
  const name = (item) => item.names[language] || item.names.ru;

  function dot(item, className, radius) {
    const [lat, lng] = item.point;
    const x = (lng - WEST) * KX, y = (NORTH - lat) * KY;
    if (x < 0 || y < 0 || x > WIDTH || y > HEIGHT) return null; // другая страна: останется в списке
    const group = document.createElementNS(SVG, "g");
    group.setAttribute("class", className);
    group.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
    const circle = document.createElementNS(SVG, "circle");
    circle.setAttribute("r", radius);
    const text = document.createElementNS(SVG, "text");
    text.textContent = item.people;
    const title = document.createElementNS(SVG, "title");
    title.textContent = `${name(item)}: ${item.people}`;
    group.append(title, circle, text);
    return group;
  }

  function list(id, items, row) {
    const box = $(id);
    box.hidden = !items.length;
    box.querySelector("ul").replaceChildren(...items.map((item) => {
      const li = document.createElement("li");
      const count = document.createElement("span");
      count.className = "badge";
      count.textContent = item.people;
      li.append(row(item), count);
      return li;
    }));
  }

  function show(data) {
    const size = (item) => 13 + 4 * Math.log10(parseInt(item.people, 10));
    // Области — кольцом под точками мест, чтобы числа не спорили друг с другом.
    const lonely = data.regions.filter((region) => region.yesterday || !data.places.length);
    $("live-dots").replaceChildren(...[
      ...lonely.map((item) => dot(item, "live-region", size(item) + 6)),
      ...[...data.places].reverse().map((item) => dot(item, "live-place", size(item))),
    ].filter(Boolean));
    list("live-places", data.places, (item) => {
      const link = document.createElement("a");
      link.href = live.dataset.placeUrl.replace("/0/", `/${item.id}/`);
      link.textContent = name(item);
      return link;
    });
    list("live-regions", data.regions, (item) => {
      const span = document.createElement("span");
      span.textContent = name(item) + (item.yesterday ? ` (${T.yesterday})` : "");
      return span;
    });
    $("live-example").hidden = !data.example;
    const time = new Date(data.updated).toLocaleTimeString(language, { hour: "2-digit", minute: "2-digit" });
    $("live-status").textContent = data.regions.length ? `${T.updated} ${time}` : T.empty;
  }

  let loadedAt = 0;
  async function load() {
    loadedAt = Date.now();
    try {
      const response = await fetch(live.dataset.api);
      if (!response.ok) throw new Error(response.status);
      show(await response.json());
    } catch {
      if (!$("live-dots").childElementCount) $("live-status").textContent = T.fail;
    }
  }
  load();
  // Обновляем только открытую вкладку: спрятанные не должны нагружать сайт.
  setInterval(() => document.hidden || load(), REFRESH);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - loadedAt > REFRESH) load();
  });

  /* ---------- отметка ---------- */
  const form = $("checkin");
  if (!form) return;
  const place = form.elements.place;
  const point = form.elements.point;
  const near = $("live-near");
  const share = $("live-point");
  const hint = $("live-hint");
  const catalog = Kuh.readJson("live-catalog");

  function km([lat, lng], here) {
    const dy = (lat - here.latitude) * 111;
    const dx = (lng - here.longitude) * 111 * Math.cos((lat * Math.PI) / 180);
    return Math.hypot(dx, dy);
  }
  function locate(button, done) {
    button.disabled = true;
    hint.textContent = T.searching;
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => { button.disabled = false; done(coords); },
      () => { button.disabled = false; hint.textContent = T.no_location; },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 },
    );
  }
  if (navigator.geolocation) near.hidden = share.hidden = false;
  near.addEventListener("click", () => locate(near, (here) => {
    const [best] = catalog.map((item) => ({ ...item, km: km(item.point, here) })).sort((a, b) => a.km - b.km);
    if (!best) return;
    // Дальше 30 км — это уже не «я здесь».
    if (best.km > 30) { hint.textContent = T.far; return; }
    place.value = best.id;
    hint.textContent = `${best.name}: ${best.km.toFixed(1)} ${T.km}`;
  }));
  share.addEventListener("click", () => {
    if (point.value) {
      point.value = "";
      share.setAttribute("aria-pressed", "false");
      hint.textContent = T.point_off;
      return;
    }
    locate(share, (here) => {
      point.value = `${here.latitude.toFixed(6)},${here.longitude.toFixed(6)}`;
      share.setAttribute("aria-pressed", "true");
      hint.textContent = T.point_on;
    });
  });
  $("family-copy")?.addEventListener("click", () => Kuh.copy($("family-url").value, T.copied));
})();
