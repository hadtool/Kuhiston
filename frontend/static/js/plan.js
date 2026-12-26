/* Планировщик: форма → /api/plan/ → дни, карта, профиль высот.
   Состояние целиком в адресной строке, поэтому ссылкой на план можно поделиться. */
(() => {
  "use strict";
  const T = Kuh.readJson("page-strings");
  const esc = Kuh.escapeHtml;
  const form = document.getElementById("plan-form");
  const result = document.getElementById("plan-result");
  const DAY_COLORS = ["#1b6f80", "#a4571c", "#4f5791", "#7d4460", "#3d7a43", "#8a5a10", "#24365a"];
  const dayColor = (day) => DAY_COLORS[(day - 1) % DAY_COLORS.length];
  const number = new Intl.NumberFormat(document.documentElement.lang);

  let plan = null;
  let planLang = "";  // на каком языке пришли названия
  let planQuery = ""; // с какими параметрами составлен план: форму после этого могли поменять
  let fixed = [];    // порядок мест, если пользователь правил план руками
  let must = [];     // обязательные места из ссылки (?must=)
  let skip = [];     // места, от которых отказались друзья (?skip=)
  let geo = null;    // "lat,lng" вместо города
  let map = null;
  let requestId = 0;
  let savedNote = ""; // показан сохранённый план, а не свежий ответ сервера

  /* Последний план остаётся на устройстве: он нужнее всего там, где нет связи. */
  const SAVED = "kuh.plan.v1";
  const lang = document.documentElement.lang;
  const TRIP = "kuh.trip.v1"; // поездка, которую сохранили кнопкой: новые планы её не затирают
  function readSaved(key) {
    try {
      return JSON.parse(localStorage.getItem(key));
    } catch {
      return null;
    }
  }
  const savedPlan = {
    /* Ровно тот план, который просят; иначе сохранённая кнопкой поездка; иначе последний открытый. */
    get(query) {
      const all = [readSaved(TRIP), readSaved(SAVED)].filter(Boolean);
      const same = all.filter((saved) => saved.query === query);
      return same.find((saved) => saved.lang === lang) || same[0] || all[0];
    },
    put(query, data) {
      if (!data.order.length) return;
      try {
        localStorage.setItem(SAVED, JSON.stringify({ query, lang, plan: data }));
      } catch { /* нет места: план просто не сохранится */ }
    },
  };

  /* ---------- форма ↔ адрес ---------- */
  function setGeo(value) {
    geo = value;
    form.elements.start.value = "geo";
  }

  function applyQuery(query) {
    const f = form.elements;
    const start = query.get("start");
    if (start?.includes(",")) setGeo(start);
    else if (start) f.start.value = start;
    if (query.get("days")) f.days.value = query.get("days");
    if (query.get("month")) f.month.value = query.get("month");
    if (query.get("pace")) f.pace.value = query.get("pace");
    if (!f.pace.value) f.pace.value = "normal";
    f.return.checked = query.get("return") !== "0";
    for (const name of ["interests", "difficulty"]) {
      const values = (query.get(name) || "").split(",");
      form.querySelectorAll(`[name=${name}]`).forEach((box) => { box.checked = values.includes(box.value); });
    }
    const ids = (name) => (query.get(name) || "").split(",").filter(Boolean).map(Number);
    must = ids("must");
    skip = ids("skip");
    fixed = ids("fixed");
  }

  function params() {
    const f = form.elements;
    const query = new URLSearchParams();
    query.set("start", f.start.value === "geo" && geo ? geo : f.start.value);
    query.set("days", f.days.value);
    query.set("month", f.month.value);
    query.set("pace", f.pace.value);
    query.set("return", f.return.checked ? "1" : "0");
    for (const name of ["interests", "difficulty"]) {
      const values = [...form.querySelectorAll(`[name=${name}]:checked`)].map((box) => box.value);
      if (values.length) query.set(name, values.join(","));
    }
    if (fixed.length) {
      query.set("fixed", fixed.join(","));
    } else {
      const ids = new Set([...must, ...(f.fav.checked ? Kuh.favorites.ids() : [])]);
      if (ids.size) query.set("must", [...ids].join(","));
      if (skip.length) query.set("skip", skip.join(","));
    }
    return query;
  }
  const url = (path) => `${path}?${params().toString().replaceAll("%2C", ",")}`;

  /* ---------- запрос ---------- */
  async function load() {
    const id = ++requestId;
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    result.setAttribute("aria-busy", "true");
    if (!plan) result.innerHTML = `<div class="plan-empty">${esc(T.loading)}</div>`;
    history.replaceState(null, "", url(location.pathname));
    const query = params().toString();
    try {
      const data = await Kuh.getJson(url(form.dataset.api));
      if (id !== requestId) return;
      plan = data;
      planQuery = query;
      planLang = lang;
      savedNote = "";
      savedPlan.put(query, data);
      render();
    } catch (error) {
      if (id !== requestId) return;
      // Отказ сервера по делу (4xx) показываем как есть; обрыв и поломка сервера — повод достать копию.
      const broken = !error.status || error.status >= 500;
      const saved = broken && savedPlan.get(query);
      if (saved) {
        showSaved(saved, T.saved_plan);
        return;
      }
      plan = null;
      const message = error.status === 429 ? T.busy : error.body?.error || T.error;
      result.innerHTML = `<div class="plan-empty">${esc(message)}</div>`;
    } finally {
      if (id === requestId) {
        button.disabled = false;
        result.removeAttribute("aria-busy");
      }
    }
  }

  function showSaved(saved, note) {
    plan = saved.plan;
    planQuery = saved.query;
    planLang = saved.lang;
    savedNote = note;
    applyQuery(new URLSearchParams(saved.query));
    history.replaceState(null, "", url(location.pathname));
    render();
  }

  /* ---------- в дорогу: файлы и карточка водителю ---------- */
  const visitsOf = (day) => day.events.filter((e) => e.kind === "visit");

  async function saveTrip(button) {
    const query = planQuery;
    const current = plan;
    button.disabled = true;
    Kuh.toast(T.saving);
    try {
      const cache = await caches.open(Kuh.SAVED_CACHE);
      const data = current.order.map((id) => Kuh.url(`/api/places/${id}/`));
      let missing = await Kuh.saveFiles(data);
      const saved = (await Promise.all(data.map((path) => cache.match(path)))).filter(Boolean);
      const files = (await Promise.all(saved.map((response) => response.json()))).flatMap(Kuh.placeFiles).filter((path) => !data.includes(path));
      files.push(...["/sos/", "/before/", "/plan/", "/roads/"].map(Kuh.url));
      missing += await Kuh.saveFiles(files);
      localStorage.setItem(TRIP, JSON.stringify({ query, lang: planLang, plan: current, files: [...data, ...files] }));
      Kuh.toast(missing ? T.missing.replace("%s", missing) : T.trip_saved);
    } catch (error) {
      Kuh.toast(error.name === "QuotaExceededError" ? T.storage_full : T.error);
    } finally {
      button.disabled = false;
      showTripState();
    }
  }

  /* Проверяем файлы на самом деле: браузер мог удалить кэш, чтобы освободить место. */
  async function showTripState() {
    const button = document.getElementById("plan-save");
    const trip = readSaved(TRIP);
    // Дороги или места с тех пор изменились — предлагаем сохранить заново.
    const same = trip && trip.lang === lang && trip.query === planQuery && JSON.stringify(trip.plan) === JSON.stringify(plan);
    if (!button || !same) return;
    const cache = await caches.open(Kuh.SAVED_CACHE);
    const found = await Promise.all(trip.files.map((path) => cache.match(path)));
    const missing = found.filter((response) => !response).length;
    button.lastChild.textContent = missing ? T.trip_retry.replace("%s", missing) : T.trip_ready;
  }

  /* Сервер кладёт в GPX линию дороги; без связи отдаём хотя бы точки — навигатор проложит путь сам. */
  function localGpx() {
    const points = plan.days.flatMap(visitsOf).map((e) => `<wpt lat="${e.lat}" lon="${e.lng}"><name>${esc(e.name)}</name></wpt>`);
    const file = new Blob([`<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Kuhiston" xmlns="http://www.topografix.com/GPX/1/1">${points.join("")}</gpx>`], { type: "application/gpx+xml" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "trip.gpx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  }

  /* Водитель может не знать языка туриста: названия на местном и на русском, крупно. */
  function openDriverCard(day) {
    const stops = visitsOf(day).map((e) => ({ names: e.local_names || [e.name], at: `${e.lat.toFixed(5)}, ${e.lng.toFixed(5)}` }));
    const dialog = document.createElement("dialog");
    dialog.className = "driver-card";
    dialog.setAttribute("aria-label", `${T.driver}: ${T.day} ${day.day}`);
    dialog.innerHTML = `<ol>${stops.map(({ names, at }) => `<li><b>${esc(names[0])}</b>${names[1] ? `<span>${esc(names[1])}</span>` : ""}<small>${at}</small></li>`).join("")}</ol>
      <div class="actions"><button class="btn" type="button" data-copy>${esc(T.copy)}</button><button class="btn ghost" type="button" data-close>${esc(T.close)}</button></div>`;
    dialog.querySelector("[data-copy]").addEventListener("click", () => {
      dialog.close(); // копирование запасным способом не работает из-под окна
      Kuh.copy(stops.map(({ names, at }, i) => `${i + 1}. ${names.join(" / ")}\nhttps://www.google.com/maps?q=${at.replace(" ", "")}`).join("\n"), T.driver_copied);
    });
    dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  /* ---------- вывод ---------- */
  function duration(minutes) {
    const h = Math.floor(minutes / 60);
    const m = Math.round(minutes % 60);
    return [h && `${h} ${T.h}`, (m || !h) && `${m} ${T.min}`].filter(Boolean).join(" ");
  }

  function warningsHtml() {
    const visits = new Map(plan.days.flatMap((d) => d.events).filter((e) => e.kind === "visit").map((e) => [e.place_id, e.name]));
    const items = plan.warnings.filter((w) => w.text).map((w) => w.text);
    const offSeason = plan.warnings.filter((w) => w.code === "season").map((w) => visits.get(w.place_id));
    if (offSeason.length) items.push(T.season_list.replace("%s", offSeason.join(", ")));
    if (plan.skipped.length) items.push(T.skipped.replace("%s", plan.skipped.map((s) => s.name).join(", ")));
    if (plan.days.length > plan.days_requested) items.push(T.over_days.replace("%s", plan.days.length));
    if (!fixed.length && plan.days.length < plan.days_requested) items.push(T.short_days.replace("%s", plan.days.length));
    if (plan.source === "fallback") items.push(T.fallback);
    if (savedNote) items.unshift(savedNote);
    return items.map((text) => `<p class="notice">${esc(text)}</p>`).join("");
  }

  function eventHtml(event, counter) {
    if (event.kind === "drive") {
      const label = (event.arrives ? T.drive_to : T.drive_partial).replace("%s", event.name);
      return `<li class="t-drive">${Kuh.icon("car")}<span>${esc(label)} · ${duration(event.minutes)} · ${number.format(Math.round(event.km))} ${T.km}</span></li>`;
    }
    const facts = [event.category, event.elevation_m && `${event.elevation_m} ${T.m}`, duration(event.minutes)].filter(Boolean);
    const index = counter - 1;
    return `<li>
      <span class="t-num">${counter}</span>
      <div class="t-body"><a href="${esc(event.url)}">${esc(event.name)}</a><small>${esc(facts.join(" · "))}</small>
        ${event.in_season ? "" : `<small class="t-warn">${esc(T.season)}</small>`}</div>
      <div class="t-tools">
        <button type="button" data-move="-1" data-index="${index}" title="${esc(T.up)}" aria-label="${esc(T.up)}: ${esc(event.name)}">${Kuh.icon("up")}</button>
        <button type="button" data-move="1" data-index="${index}" title="${esc(T.down)}" aria-label="${esc(T.down)}: ${esc(event.name)}">${Kuh.icon("down")}</button>
        <button type="button" data-remove="${index}" title="${esc(T.remove)}" aria-label="${esc(T.remove)}: ${esc(event.name)}">${Kuh.icon("x")}</button>
      </div></li>`;
  }

  function nightHtml(day) {
    if (!day.night) return "";
    const where = day.night.name ? T.night_at.replace("%s", day.night.name) : T.night_road;
    const height = day.night.elevation_m ? `, ${day.night.elevation_m} ${T.m}` : "";
    const warn = day.altitude_warning ? ` <strong class="t-warn">${esc(T.altitude)}</strong>` : "";
    const stay = day.night.booking_url ? ` <a href="${esc(day.night.booking_url)}">${esc(T.stay)}</a>` : "";
    return `<p class="night">🌙 ${esc(where + height)}${warn}${stay}</p>`;
  }

  /* В ссылке фиксируем порядок: у друга или гида откроется ровно этот план,
     даже если в каталог добавят новые места. */
  function sharedQuery() {
    const query = new URLSearchParams(planQuery);
    query.delete("must");
    query.delete("skip");
    query.set("fixed", plan.order.join(","));
    return query.toString().replaceAll("%2C", ",");
  }

  /* Для доски попутчиков: без точных координат дома — они остались бы в адресе и журналах сервера. */
  function publicQuery() {
    const query = new URLSearchParams(sharedQuery());
    if (query.get("start")?.includes(",")) query.delete("start");
    return query.toString().replaceAll("%2C", ",");
  }

  function roadsHtml() {
    if (!plan.roads?.length) return "";
    return `<section><h2 class="section-title">${esc(T.roads)}</h2><ul class="fav-list">${plan.roads.map((road) => `<li>
        <span>${esc(road.name)}</span><span class="badge${road.status ? ` road-${esc(road.status)}` : ""}">${esc(road.label)}${road.date ? ` · ${esc(road.date)}` : ""}</span></li>`).join("")}</ul>
      <p><a href="${esc(form.dataset.roads)}">${esc(T.roads_hint)}</a></p></section>`;
  }

  function helpersHtml() {
    if (!plan.helpers?.length) return "";
    const attached = encodeURIComponent(sharedQuery());
    return `<section class="helpers"><h2 class="section-title">${esc(T.helpers)}</h2><p class="muted">${esc(T.helpers_hint)}</p>
      <div class="grid">${plan.helpers.map((h) => `<div class="card">
        <span class="badge">${esc(h.category)}</span><h3>${esc(h.name)}</h3>
        <p class="muted">${esc(T.covers.replace("%s", h.covers))}${h.price ? ` · ${esc(h.price)}` : ""}</p>
        <a class="btn small" href="${esc(h.url)}?plan=${attached}#request">${esc(T.send_plan)}<span class="visually-hidden">: ${esc(h.name)}</span></a>
      </div>`).join("")}</div></section>`;
  }

  /* Профиль поездки: высота каждой остановки по накопленным километрам. */
  function profileHtml() {
    const points = [];
    let km = 0;
    let counter = 0;
    plan.days.forEach((day) => day.events.forEach((event) => {
      if (event.kind === "drive") km += event.km;
      else {
        counter += 1;
        if (event.elevation_m != null) points.push({ km, h: event.elevation_m, day: day.day, n: counter, name: event.name });
      }
    }));
    if (points.length < 3 || km < 30) return "";
    const W = 700, H = 170, left = 46, right = 14, top = 18, bottom = 26;
    const maxH = Math.max(1000, Math.ceil(Math.max(...points.map((p) => p.h)) / 1000) * 1000);
    const x = (v) => left + (v / km) * (W - left - right);
    const y = (v) => H - bottom - (v / maxH) * (H - top - bottom);
    const step = maxH > 3000 ? 1000 : 500;
    let grid = "";
    for (let h = 0; h <= maxH; h += step) {
      const danger = h === 3000;
      grid += `<line x1="${left}" x2="${W - right}" y1="${y(h)}" y2="${y(h)}" stroke="${danger ? "#a93226" : "#e6dfd1"}" ${danger ? 'stroke-dasharray="4 4"' : ""}/>
        <text x="${left - 7}" y="${y(h) + 4}" text-anchor="end">${h}</text>`;
    }
    const line = points.map((p) => `${x(p.km).toFixed(1)},${y(p.h).toFixed(1)}`);
    const area = `${x(points[0].km)},${y(0)} ${line.join(" ")} ${x(points.at(-1).km)},${y(0)}`;
    const dots = points.map((p) => `<circle cx="${x(p.km)}" cy="${y(p.h)}" r="5" fill="${dayColor(p.day)}" stroke="#fff" stroke-width="1.5"><title>${p.n}. ${esc(p.name)}: ${p.h} ${T.m}</title></circle>`).join("");
    return `<svg class="profile" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(T.max_elevation)}: ${plan.totals.max_elevation_m} ${T.m}">
      ${grid}<polygon points="${area}" fill="#24365a" opacity=".12"/><polyline points="${line.join(" ")}" fill="none" stroke="#24365a" stroke-width="2"/>${dots}
      <text x="${W - right}" y="${H - 7}" text-anchor="end">${number.format(Math.round(km))} ${T.km}</text></svg>`;
  }

  function render() {
    map?.remove();
    map = null;
    if (!plan.order.length) {
      result.innerHTML = `${plan.skipped?.length ? warningsHtml() : ""}<div class="plan-empty">${esc(T.empty)}</div>`;
      return;
    }
    const { totals } = plan;
    const facts = [
      [T.places, totals.places],
      [T.distance, `${number.format(totals.km)} ${T.km}`],
      [T.driving, duration(totals.drive_min)],
      totals.max_elevation_m != null && [T.max_elevation, `${number.format(totals.max_elevation_m)} ${T.m}`],
      totals.fees > 0 && [T.fees, `${number.format(totals.fees)} ${totals.currency}`],
    ].filter(Boolean);
    let counter = 0;
    result.innerHTML = `
      <dl class="plan-totals">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
      ${warningsHtml()}
      <div class="plan-map" id="plan-map"></div>
      ${profileHtml()}
      <div class="plan-tools">
        <button class="btn" type="button" id="plan-share">${Kuh.icon("share")}${esc(form.dataset.shareLabel)}</button>
        ${"caches" in window ? `<button class="btn ghost" type="button" id="plan-save">${Kuh.icon("offline")}${esc(T.save_trip)}</button>` : ""}
        <a class="btn ghost" id="plan-gpx" href="${esc(url(form.dataset.gpx))}" download>${Kuh.icon("offline")}GPX</a>
        <a class="btn ghost" href="${esc(form.dataset.together)}?plan=${encodeURIComponent(publicQuery())}">${esc(T.together)}</a>
        <a class="btn ghost" href="${esc(form.dataset.companions)}?plan=${encodeURIComponent(publicQuery())}">${esc(T.companions)}</a>
        <button class="btn ghost" type="button" data-print>${esc(form.dataset.printLabel)}</button>
      </div>
      ${plan.days.map((day) => `
        <section class="day" style="--day-color:${dayColor(day.day)}">
          <div class="day__head"><h2>${esc(T.day)} ${day.day}</h2>${day.drive_min ? `<span>${duration(day.drive_min)} · ${number.format(Math.round(day.drive_km))} ${T.km}</span>` : ""}</div>
          <ol class="timeline">${day.events.map((event) => eventHtml(event, event.kind === "visit" ? ++counter : 0)).join("")}</ol>
          ${nightHtml(day)}
          ${visitsOf(day).length ? `<p class="t-driver"><button class="btn small ghost" type="button" data-driver="${day.day}">${esc(T.driver)}<span class="visually-hidden">: ${esc(T.day)} ${day.day}</span></button></p>` : ""}
        </section>`).join("")}
      ${roadsHtml()}
      ${helpersHtml()}`;
    document.getElementById("plan-share").addEventListener("click", () => {
      Kuh.share(`${location.origin}${location.pathname}?${sharedQuery()}`, document.title, T.copied);
    });
    document.getElementById("plan-save")?.addEventListener("click", (event) => saveTrip(event.currentTarget));
    document.getElementById("plan-gpx").addEventListener("click", (event) => {
      if (navigator.onLine && !savedNote) return;
      event.preventDefault();
      localGpx();
    });
    showTripState();
    renderMap();
  }

  /* ---------- карта ---------- */
  function renderMap() {
    const container = document.getElementById("plan-map");
    const apiKey = result.dataset.maptilerKey;
    if (!window.maptilersdk || !apiKey) {
      container.remove();
      return;
    }
    const sdk = window.maptilersdk;
    const current = plan;
    const stops = current.days.flatMap((d) => d.events.filter((e) => e.kind === "visit").map((e) => ({ ...e, day: d.day })));
    const bounds = new sdk.LngLatBounds();
    [current.start, ...stops].forEach((p) => bounds.extend([p.lng, p.lat]));
    map = new sdk.Map({
      container, apiKey, style: sdk.MapStyle.STREETS, bounds, fitBoundsOptions: { padding: 50, maxZoom: 13 },
      navigationControl: "top-right", geolocateControl: false, cooperativeGestures: true,
    });
    const own = map;
    const marker = (text, color, title) => {
      const node = document.createElement("div");
      node.className = "day-marker";
      node.style.background = color;
      node.textContent = text;
      node.title = title;
      return node;
    };
    new sdk.Marker({ element: marker("⚑", "#1a2740", current.start.name) }).setLngLat([current.start.lng, current.start.lat]).addTo(map);
    stops.forEach((s, i) => new sdk.Marker({ element: marker(i + 1, dayColor(s.day), s.name) }).setLngLat([s.lng, s.lat]).addTo(map));

    map.on("load", async () => {
      const points = [current.start, ...stops, ...(current.return_to_start ? [current.start] : [])];
      const straight = points.slice(1).map((p, i) => [[points[i].lng, points[i].lat], [p.lng, p.lat]]);
      const feature = (coordinates, i) => ({
        type: "Feature",
        properties: { color: stops[i] ? dayColor(stops[i].day) : "#5a6478" },
        geometry: { type: "LineString", coordinates },
      });
      own.addSource("trip", { type: "geojson", data: { type: "FeatureCollection", features: straight.map(feature) } });
      own.addLayer({
        id: "trip", type: "line", source: "trip",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": ["get", "color"], "line-width": 4, "line-opacity": 0.85 },
      });
      // Сначала прямые линии, потом настоящие дороги: на медленной сети карта не пустует.
      try {
        const query = points.slice(0, 40).map((p) => `${p.lat},${p.lng}`).join(";");
        const path = await Kuh.getJson(Kuh.url(`/api/route/path/?points=${query}`));
        if (own !== map || path.source !== "osrm") return;
        const lines = straight.map((line, i) => path.legs[i]?.coordinates ?? line);
        own.getSource("trip").setData({ type: "FeatureCollection", features: lines.map(feature) });
      } catch { /* остаются прямые линии */ }
    });
  }

  /* ---------- события ---------- */
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (form.elements.start.value === "geo" && !geo && !(await useLocation())) return;
    fixed = [];
    load().then(() => {
      if (matchMedia("(max-width: 900px)").matches) result.scrollIntoView({ behavior: "smooth" });
    });
  });

  async function useLocation() {
    try {
      const { coords } = await Kuh.locate();
      geo = `${coords.latitude.toFixed(4)},${coords.longitude.toFixed(4)}`;
      return true;
    } catch {
      Kuh.toast(T.geo_fail);
      form.elements.start.value = "dushanbe";
      return false;
    }
  }
  form.elements.start.addEventListener("change", () => {
    geo = null;
    if (form.elements.start.value === "geo") useLocation();
  });

  form.querySelectorAll("[data-step]").forEach((button) => button.addEventListener("click", () => {
    const input = form.elements.days;
    input.value = Math.min(Math.max((Number(input.value) || 1) + Number(button.dataset.step), Number(input.min)), Number(input.max));
  }));

  result.addEventListener("click", (event) => {
    const driver = event.target.closest("[data-driver]");
    if (driver) openDriverCard(plan.days.find((d) => d.day === Number(driver.dataset.driver)));
    const button = event.target.closest("[data-move], [data-remove]");
    if (!button || !plan) return;
    const order = [...plan.order];
    if (button.dataset.remove !== undefined) {
      const [removed] = order.splice(Number(button.dataset.remove), 1);
      must = must.filter((id) => id !== removed);
    } else {
      const from = Number(button.dataset.index);
      const to = from + Number(button.dataset.move);
      if (to < 0 || to >= order.length) return;
      [order[from], order[to]] = [order[to], order[from]];
    }
    if (!order.length) {
      fixed = [];
      plan = { order: [], skipped: [], warnings: [], days: [] };
      render();
      return;
    }
    fixed = order;
    load();
  });

  function syncFavorites() {
    const count = Kuh.favorites.ids().length;
    document.getElementById("fav-count").textContent = count;
    document.getElementById("fav-row").hidden = !count;
  }
  document.addEventListener("kuh:change", syncFavorites);
  syncFavorites();
  const query = new URLSearchParams(location.search);
  applyQuery(query);
  if (query.size > 0 || (!navigator.onLine && savedPlan.get())) load();
  else if (savedPlan.get()) {
    result.firstElementChild.insertAdjacentHTML("beforeend", `<p><button class="btn ghost" type="button" id="open-saved">${esc(T.open_saved)}</button></p>`);
    document.getElementById("open-saved").addEventListener("click", () => showSaved(savedPlan.get(), T.saved_opened));
  }
})();
