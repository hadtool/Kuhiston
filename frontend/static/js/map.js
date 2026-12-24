/* Карта мест: поиск, фильтры, карточка, маршруты, рельеф, офлайн-регионы. */
(() => {
  "use strict";

  const page = document.getElementById("map-page");
  if (!page) return;
  const T = Kuh.readJson("page-strings");
  const esc = Kuh.escapeHtml;
  const icon = Kuh.icon;
  const el = (id) => document.getElementById(id);
  const lang = document.documentElement.lang || "ru";
  const apiKey = page.dataset.maptilerKey || "";
  const number = new Intl.NumberFormat(lang, { maximumFractionDigits: 1 });
  const TERRAIN = "maptiler-terrain";
  const OFFLINE = "kuh.offline.v1.";

  function savedRegions() {
    const saved = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key.startsWith(OFFLINE)) continue;
      try {
        saved.push(JSON.parse(localStorage.getItem(key)));
      } catch { /* повреждённая запись */ }
    }
    return saved;
  }

  if (!apiKey) return; // в шаблоне показана заметка со ссылкой на список мест
  const sdk = window.maptilersdk;
  function showNotice(text, retry) {
    const notice = document.createElement("div");
    notice.id = "map-notice";
    notice.setAttribute("role", "status");
    notice.innerHTML = `<p>${esc(text)}</p><div class="actions">
      ${retry ? `<button type="button" class="btn">${esc(T.reload)}</button>` : ""}<a class="btn ghost" href="${Kuh.url("/places/")}">${esc(T.places_list)}</a></div>`;
    notice.querySelector("button")?.addEventListener("click", () => location.reload());
    page.append(notice);
    return notice;
  }
  if (!sdk) { // SDK не загрузился: нет сети и карту ещё не открывали
    const places = savedRegions().flatMap((b) => b.places);
    const notice = showNotice(T.request_error);
    if (places.length) {
      notice.insertAdjacentHTML("beforeend", `<h2>${esc(T.offline_saved_places)}</h2><ul class="list">${places.map((p) => `<li><a href="${esc(p.url)}">${esc(p.name)}</a></li>`).join("")}</ul>`);
    }
    return;
  }

  const state = {
    places: [],
    category: "",
    point: null,        // {lat, lng} — выбранная или найденная точка пользователя
    pointMarker: null,
    markers: new Map(), // id места → маркер
    routeMarkers: [],
    is3d: false,
    panel: null,        // какой режим открыт: place | near | routes | nav | offline
    navProfile: "driving",
  };

  /* ---------- карта ---------- */
  const languages = { ru: sdk.Language.RUSSIAN, en: sdk.Language.ENGLISH };
  const bounds = (page.dataset.bounds || "").split(",").filter(Boolean).map(Number); // все открытые места
  const map = new sdk.Map({
    container: "map",
    apiKey,
    style: sdk.MapStyle.STREETS,
    language: languages[lang] || sdk.Language.TAJIK || sdk.Language.LOCAL,
    ...(bounds.length === 4 ? { bounds, fitBoundsOptions: { padding: 40, maxZoom: 9 } } : { center: [69, 40], zoom: 5 }),
    minZoom: 4,
    maxZoom: 18,
    navigationControl: "top-right",
    geolocateControl: false, // своя кнопка «Где я» — она же задаёт точку старта
  });
  const mapReady = new Promise((resolve) => map.on("load", resolve));
  // Изредка SDK зависает на загрузке плиток и сам не восстанавливается (см. ISSUES.md).
  const SLOW_MAP_MS = 15000;
  const slowTimer = setTimeout(() => {
    const notice = showNotice(T.slow_map, true);
    mapReady.then(() => notice.remove());
  }, SLOW_MAP_MS);
  mapReady.then(() => clearTimeout(slowTimer));

  /* ---------- одна панель на все режимы ---------- */
  const panel = el("panel");
  const panelBody = el("panel-body");
  const panelButtons = { near: el("btn-near"), routes: el("btn-routes"), offline: el("btn-offline") };

  function openPanel(mode, html) {
    if (mode !== state.panel) clearRoute();
    state.panel = mode;
    panelBody.innerHTML = html;
    panel.hidden = false;
    panel.scrollTop = 0;
    for (const [name, button] of Object.entries(panelButtons)) button.setAttribute("aria-pressed", name === mode);
    if (mode !== "place") selectMarker(null);
    Kuh.syncButtons(panel);
  }
  function closePanel() {
    state.panel = null;
    panel.hidden = true;
    clearRoute();
    selectMarker(null);
    Object.values(panelButtons).forEach((b) => b.setAttribute("aria-pressed", "false"));
  }
  el("panel-close").addEventListener("click", closePanel);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) closePanel(); });

  /* Пользователь мог закрыть панель, пока шёл запрос, — тогда ответ не показываем. */
  let requestId = 0;
  async function request(mode, url) {
    const id = ++requestId;
    openPanel(mode, `<p class="muted">${esc(T.loading)}</p>`);
    try {
      const data = await Kuh.getJson(url);
      return id === requestId && state.panel === mode ? data : null;
    } catch (error) {
      console.error(url, error);
      if (id === requestId && state.panel === mode) panelBody.innerHTML = `<p>${esc(T.request_error)}</p>`;
      return null;
    }
  }

  /* ---------- места и маркеры ---------- */
  async function loadPlaces() {
    const query = state.point ? `?lat=${state.point.lat}&lng=${state.point.lng}` : "";
    try {
      state.places = await Kuh.getJson(Kuh.url(`/api/places/${query}`));
    } catch (error) {
      console.error("loadPlaces:", error);
      const saved = savedRegions().flatMap((bundle) => bundle.places || []);
      // Уже загруженный список полнее скачанных регионов — его не трогаем.
      if (!state.places.length) state.places = saved;
      if (!state.places.length) Kuh.toast(T.request_error);
    }
    renderMarkers();
  }

  function renderMarkers() {
    state.markers.forEach((marker) => marker.remove());
    state.markers.clear();
    state.places.filter((p) => !state.category || p.category_code === state.category).forEach((p) => {
      const node = document.createElement("button");
      node.type = "button";
      node.className = "place-dot";
      node.dataset.cat = p.category_code || "";
      node.title = p.name;
      node.setAttribute("aria-label", p.name);
      node.innerHTML = document.getElementById(`i-${p.category_code}`) ? icon(p.category_code) : icon("near");
      node.addEventListener("click", (event) => {
        event.stopPropagation();
        openPlace(p.id);
      });
      state.markers.set(p.id, new sdk.Marker({ element: node }).setLngLat([p.lng, p.lat]).addTo(map));
    });
  }
  function selectMarker(id) {
    state.markers.forEach((marker, key) => marker.getElement().classList.toggle("selected", key === id));
  }

  document.querySelectorAll("#category-bar .chip").forEach((chip) => chip.addEventListener("click", () => {
    document.querySelectorAll("#category-bar .chip").forEach((c) => c.setAttribute("aria-pressed", c === chip));
    state.category = chip.dataset.code;
    renderMarkers();
  }));

  /* ---------- карточка места ---------- */
  function flyToPlace(place) {
    const mobile = innerWidth <= 860;
    map.flyTo({
      center: [place.lng, place.lat],
      zoom: Math.max(map.getZoom(), 9),
      padding: mobile ? { bottom: page.clientHeight * 0.5, left: 0, top: 0, right: 0 } : { left: 380, top: 0, right: 0, bottom: 0 },
    });
  }

  async function openPlace(id, fly = false) {
    const query = state.point ? `?lat=${state.point.lat}&lng=${state.point.lng}` : "";
    let place;
    try {
      place = await Kuh.getJson(Kuh.url(`/api/places/${id}/${query}`));
    } catch {
      place = savedRegions().flatMap((b) => b.places || []).find((p) => p.id === id);
    }
    if (!place) {
      Kuh.toast(T.request_error);
      return;
    }
    const goodNow = (place.season_codes || []).includes(page.dataset.season);
    const facts = [
      [T.region, place.region],
      [T.elevation, place.elevation_m != null && `${place.elevation_m} ${T.m}`],
      [T.difficulty, place.access_difficulty],
      [T.seasons, place.recommended_seasons.join(", ")],
      [T.hours, place.opening_hours],
      [T.fee, Number(place.entrance_fee) > 0 && `${number.format(place.entrance_fee)} ${place.currency}`],
    ].filter(([, value]) => value);
    const meta = [
      place.category,
      place.rating != null && `★ ${number.format(place.rating)} (${place.reviews_count})`,
      place.distance_km != null && `${number.format(place.distance_km)} ${T.km}`,
    ].filter(Boolean);
    openPanel("place", `
      <h2>${esc(place.name)}</h2>
      <div class="panel__meta">${esc(meta.join(" · "))}${place.is_promoted ? ` · ★ ${esc(T.promoted)}` : ""}</div>
      ${goodNow ? `<div class="season">${esc(T.good_now)}</div>` : ""}
      ${place.photos.length ? `<div class="panel__photos">${place.photos.map((ph) => `<figure><img src="${esc(ph.url)}" alt="${esc(ph.caption || place.name)}" loading="lazy">${ph.credit ? `<figcaption>${esc(ph.credit)}</figcaption>` : ""}</figure>`).join("")}</div>` : ""}
      <p>${esc(place.description)}</p>
      <dl class="panel__facts">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      <div class="panel__actions">
        <button type="button" class="btn" id="place-nav">${icon("route")}${esc(T.nav_btn)}</button>
        <a class="btn ochre" href="${Kuh.url("/plan/")}?must=${place.id}">${esc(T.to_plan)}</a>
        <button type="button" class="btn ghost" data-fav="${place.id}">${icon("heart")}${esc(T.fav)}</button>
        <button type="button" class="btn ghost" data-visited="${place.id}">${icon("check")}${esc(T.been)}</button>
        <a class="btn ghost" href="${Kuh.url("/booking/")}?place=${place.id}">${esc(T.book_btn)}</a>
        <a class="btn ghost" href="${esc(place.url)}">${esc(T.more)}</a>
      </div>`);
    selectMarker(place.id);
    if (fly) flyToPlace(place);
    el("place-nav").addEventListener("click", () => navigateTo(place));
  }

  /* ---------- точка пользователя ---------- */
  function setPoint(point) {
    state.point = point;
    state.pointMarker?.remove();
    state.pointMarker = point && new sdk.Marker({ color: "#a93226" }).setLngLat([point.lng, point.lat]).addTo(map);
    el("user-marker-hint").hidden = !point;
    loadPlaces();
  }

  async function locate() {
    const button = el("btn-locate");
    button.setAttribute("aria-busy", "true");
    try {
      const { coords } = await Kuh.locate();
      setPoint({ lat: coords.latitude, lng: coords.longitude });
      return true;
    } catch {
      Kuh.toast(T.geo_fail);
      return false;
    } finally {
      button.removeAttribute("aria-busy");
    }
  }
  el("btn-locate").addEventListener("click", async () => {
    if (await locate()) map.flyTo({ center: [state.point.lng, state.point.lat], zoom: 11 });
  });

  map.on("click", (event) => {
    if (event.originalEvent.target !== map.getCanvas()) return; // клик по маркеру или кнопке
    if (state.point) setPoint(null);
    else setPoint({ lat: event.lngLat.lat, lng: event.lngLat.lng });
  });

  /* ---------- линии маршрутов ---------- */
  let routeVersion = 0;

  function clearRoute() {
    routeVersion += 1;
    state.routeMarkers.forEach((m) => m.remove());
    state.routeMarkers = [];
    if (map.getLayer("route")) map.removeLayer("route");
    if (map.getSource("route")) map.removeSource("route");
  }

  async function drawLines(lines) {
    const version = routeVersion;
    await mapReady;
    if (version !== routeVersion) return;
    const data = {
      type: "FeatureCollection",
      features: lines.map((coordinates) => ({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates } })),
    };
    const source = map.getSource("route");
    if (source) {
      source.setData(data);
      return;
    }
    map.addSource("route", { type: "geojson", data });
    map.addLayer({
      id: "route", type: "line", source: "route",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#a4571c", "line-width": 5, "line-opacity": 0.85 },
    });
  }

  function fitTo(points) {
    const bounds = new sdk.LngLatBounds();
    points.forEach((p) => bounds.extend(Array.isArray(p) ? p : [p.lng, p.lat]));
    const mobile = innerWidth <= 860;
    map.fitBounds(bounds, {
      maxZoom: 13,
      padding: mobile ? { top: 110, bottom: page.clientHeight * 0.6, left: 30, right: 80 } : { top: 80, bottom: 60, left: 430, right: 110 },
    });
  }

  /* Маршрут через точки: сразу прямыми, затем по дорогам, когда ответит сервер. */
  async function drawPath(points) {
    clearRoute();
    const version = routeVersion;
    points.forEach((p, i) => {
      if (!p.label) return;
      const node = document.createElement("div");
      node.className = "route-dot";
      node.textContent = p.label;
      state.routeMarkers.push(new sdk.Marker({ element: node, offset: [16, -16] }).setLngLat([p.lng, p.lat]).addTo(map));
    });
    fitTo(points);
    await drawLines(points.slice(1).map((p, i) => [[points[i].lng, points[i].lat], [p.lng, p.lat]]));
    try {
      const path = await Kuh.getJson(`/api/route/path/?points=${points.map((p) => `${p.lat},${p.lng}`).join(";")}`);
      if (version === routeVersion && path.source === "osrm") drawLines(path.legs.map((leg) => leg.coordinates));
    } catch { /* остаются прямые линии */ }
  }

  /* ---------- рядом ---------- */
  async function openNear() {
    const origin = state.point || map.getCenter();
    const data = await request("near", Kuh.url(`/api/route/simple/?lat=${origin.lat}&lng=${origin.lng}&limit=8`));
    if (!data) return;
    const ids = data.points.map((p) => p.id).join(",");
    panelBody.innerHTML = `<h2>${esc(T.near_title)}</h2>
      ${data.points.length ? `<ol class="list">${data.points.map((p, i) => `
        <li><button type="button" class="row" data-place="${p.id}"><span class="num">${i + 1}</span><span class="grow">${esc(p.name)}</span>
        <small>${number.format(p.distance_from_start_km)} ${esc(T.km)}</small></button></li>`).join("")}</ol>
        <div class="panel__actions"><a class="btn ochre wide" href="${Kuh.url("/plan/")}?start=${origin.lat.toFixed(4)},${origin.lng.toFixed(4)}&must=${ids}">${icon("route")}${esc(T.plan_these)}</a></div>`
      : `<p>${esc(T.no_places)}</p>`}`;
    if (data.points.length) fitTo([origin, ...data.points]);
  }

  /* ---------- готовые маршруты ---------- */
  async function openRoutes() {
    const routes = await request("routes", Kuh.url("/api/routes/"));
    if (!routes) return;
    panelBody.innerHTML = `<h2>${esc(T.routes_title)}</h2>
      ${routes.length ? `<ul class="list">${routes.map((r) => `
        <li><button type="button" class="row" data-route="${r.id}"><span class="grow">${esc(r.name)}</span>
        <small>${r.duration_days} ${esc(T.days)}</small></button></li>`).join("")}</ul>` : `<p>${esc(T.route_empty)}</p>`}
      <div class="panel__actions"><a class="btn ochre wide" href="${Kuh.url("/plan/")}">${icon("route")}${esc(T.own_plan)}</a></div>`;
  }

  async function openRoute(id) {
    const route = await request("routes", Kuh.url(`/api/routes/${id}/`));
    if (!route) return;
    let n = 0;
    const stops = route.days.flatMap((d) => d.stops);
    panelBody.innerHTML = `
      <h2>${esc(route.name)}</h2>
      <div class="panel__meta">${esc([route.region, `${route.duration_days} ${T.days}`, `${route.stops_count} ${T.points_noun}`].filter(Boolean).join(" · "))}</div>
      <p>${esc(route.description)}</p>
      ${route.days.map((d) => `<h3>${esc(T.day_label)} ${d.day}</h3><ol class="list">${d.stops.map((s) => `
        <li><button type="button" class="row" data-place="${s.place_id}"><span class="num">${++n}</span><span class="grow">${esc(s.place_name)}</span>
        ${s.minutes ? `<small>${s.minutes} ${esc(T.min)}</small>` : ""}</button></li>`).join("")}</ol>`).join("")}
      <div class="panel__actions">
        <a class="btn" href="${Kuh.url("/plan/")}?fixed=${stops.map((s) => s.place_id).join(",")}&days=${route.duration_days}&return=0&start=${stops[0] ? `${stops[0].lat},${stops[0].lng}` : ""}">${esc(T.edit_plan)}</a>
        <a class="btn ghost" href="${Kuh.url("/api/")}routes/${route.id}/gpx/" download>${esc(T.gpx)}</a>
      </div>`;
    if (stops.length > 1) drawPath(stops.map((s, i) => ({ lat: s.lat, lng: s.lng, label: String(i + 1) })));
  }

  /* ---------- навигация до места ---------- */
  async function navigateTo(place) {
    // Раньше без выбранной точки маршрут молча строился от центра карты.
    if (!state.point && !(await locate())) {
      Kuh.toast(T.pick_start);
      return;
    }
    const { point } = state;
    const data = await request("nav", Kuh.url(`/api/route/navigation/?start=${point.lat},${point.lng}&end=${place.lat},${place.lng}&profile=${state.navProfile}`));
    if (!data) return;
    const hours = Math.floor(data.duration_min / 60);
    const time = [hours && `${hours} ${T.h}`, `${data.duration_min % 60} ${T.min}`].filter(Boolean).join(" ");
    const profiles = [["driving", T.nav_driving], ["foot", T.nav_foot], ["bike", T.nav_bike]];
    panelBody.innerHTML = `
      <h2>${esc(place.name)}</h2>
      <div class="nav-profiles" role="group" aria-label="${esc(T.nav_transport)}">${profiles.map(([code, name]) => `<button type="button" data-profile="${code}" aria-pressed="${code === state.navProfile}">${esc(name)}</button>`).join("")}</div>
      <p class="nav-result">${esc(time)} · ${number.format(data.distance_km)} ${esc(T.km)}</p>
      ${data.source === "fallback" ? `<p>${esc(T.nav_fallback)}</p>` : `<p class="muted"><small>OSRM · © OpenStreetMap</small></p>`}
      <div class="panel__actions">
        <a class="btn ghost" href="geo:${place.lat},${place.lng}?q=${place.lat},${place.lng}(${encodeURIComponent(place.name)})">${esc(T.open_app)}</a>
        <button type="button" class="btn ghost" data-place="${place.id}">${esc(T.back)}</button>
      </div>`;
    panelBody.querySelectorAll("[data-profile]").forEach((button) => button.addEventListener("click", () => {
      state.navProfile = button.dataset.profile;
      navigateTo(place);
    }));
    drawLines([data.geometry.coordinates]);
    fitTo(data.geometry.coordinates);
  }

  panelBody.addEventListener("click", (event) => {
    const button = event.target.closest("[data-place], [data-route]");
    if (!button) return;
    if (button.dataset.place) openPlace(Number(button.dataset.place), true);
    else openRoute(button.dataset.route);
  });

  /* ---------- рельеф ---------- */
  el("btn-3d").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    state.is3d = !state.is3d;
    button.setAttribute("aria-pressed", state.is3d);
    await mapReady;
    if (!state.is3d) {
      map.setTerrain(null);
      map.easeTo({ pitch: 0 });
      return;
    }
    if (!map.getSource(TERRAIN)) {
      map.addSource(TERRAIN, {
        type: "raster-dem",
        url: `https://api.maptiler.com/tiles/terrain-rgb-v2/tiles.json?key=${encodeURIComponent(apiKey)}`,
      });
    }
    map.setTerrain({ source: TERRAIN, exaggeration: 1.2 });
    map.easeTo({ pitch: 60, zoom: Math.max(map.getZoom(), 10.5) });
  });

  /* ---------- поиск ---------- */
  const searchInput = el("search-input");
  const searchResults = el("search-results");
  // «Хисор», «Ҳисор» и «Hisor» должны находиться одинаково легко.
  const FOLD = { ғ: "г", ӣ: "и", қ: "к", ӯ: "у", ҳ: "х", ҷ: "ч", ё: "е", й: "и" };
  const fold = (text) => text.toLowerCase().replace(/[ғӣқӯҳҷёй]/g, (c) => FOLD[c]);
  let active = -1;

  function closeSearch() {
    searchResults.hidden = true;
    searchInput.setAttribute("aria-expanded", "false");
    active = -1;
  }
  function renderSearch() {
    const needle = fold(searchInput.value.trim());
    if (!needle) {
      closeSearch();
      return;
    }
    const found = state.places.filter((p) => (p.names || [p.name]).some((n) => fold(n).includes(needle))).slice(0, 8);
    active = -1;
    searchResults.innerHTML = found.length
      ? found.map((p) => `<li role="option" data-id="${p.id}">${esc(p.name)}<small>${esc(p.category)}</small></li>`).join("")
      : `<li class="muted">${esc(T.search_empty)}</li>`;
    searchResults.hidden = false;
    searchInput.setAttribute("aria-expanded", "true");
  }
  function pick(item) {
    if (!item?.dataset.id) return;
    closeSearch();
    searchInput.value = "";
    searchInput.blur();
    openPlace(Number(item.dataset.id), true);
  }
  searchInput.addEventListener("input", renderSearch);
  searchInput.addEventListener("focus", renderSearch);
  searchInput.addEventListener("keydown", (event) => {
    const items = [...searchResults.querySelectorAll("[data-id]")];
    if (event.key === "Escape") closeSearch();
    else if (event.key === "Enter") pick(items[Math.max(active, 0)]);
    else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!items.length) return;
      active = (active + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items.forEach((item, i) => item.setAttribute("aria-selected", i === active));
      items[active].scrollIntoView({ block: "nearest" });
    }
  });
  searchResults.addEventListener("mousedown", (event) => event.preventDefault()); // не терять фокус до клика
  searchResults.addEventListener("click", (event) => pick(event.target.closest("li")));
  searchInput.addEventListener("blur", closeSearch);

  /* ---------- офлайн-регионы ---------- */
  /* Сохраняем данные, страницы мест и фото региона. Карту отдельно не выкачиваем:
     условия MapTiler это запрещают, но просмотренные участки остаются в кэше сами.
     Возвращает число недокачанных файлов. */
  async function saveRegion(id) {
    const bundle = await Kuh.getJson(Kuh.url(`/api/offline/regions/${id}/`));
    const files = bundle.places.flatMap(Kuh.placeFiles);
    const remember = (missing) => localStorage.setItem(OFFLINE + bundle.region.code, JSON.stringify({ ...bundle, missing }));
    remember(files.length); // вкладку могут закрыть посреди скачивания
    const missing = "caches" in window ? await Kuh.saveFiles(files) : files.length;
    remember(missing);
    return missing;
  }

  async function removeRegion(code) {
    const bundle = savedRegions().find((b) => b.region.code === code);
    localStorage.removeItem(OFFLINE + code);
    if (!bundle || !("caches" in window)) return;
    let trip = null;
    try {
      trip = JSON.parse(localStorage.getItem("kuh.trip.v1")); // её пишет plan.js
    } catch { /* повреждённая запись */ }
    const needed = new Set(trip?.files); // общие с сохранённой поездкой файлы не трогаем
    const cache = await caches.open(Kuh.SAVED_CACHE);
    await Promise.all(bundle.places.flatMap(Kuh.placeFiles).filter((path) => !needed.has(path)).map((path) => cache.delete(path)));
  }

  async function openOffline() {
    openPanel("offline", `<h2>${esc(T.offline_btn)}</h2><p>${esc(T.offline_hint)}</p><ul class="list" id="offline-list"><li class="muted">${esc(T.loading)}</li></ul>`);
    const saved = savedRegions();
    let regions;
    try {
      regions = await Kuh.getJson(Kuh.url("/api/offline/regions/"));
    } catch {
      regions = saved.map((b) => b.region);
    }
    if (state.panel !== "offline") return;
    el("offline-list").innerHTML = regions.length ? regions.map((r) => {
      const copy = saved.find((b) => b.region.code === r.code);
      const has = copy && !copy.missing;
      return `<li><span>${esc(r.name)}<br><small>${esc(T.offline_places)}: ${r.places_count}</small>${copy?.missing ? `<br><small class="t-warn">${esc(T.offline_missing.replace("%s", copy.missing))}</small>` : ""}</span>
        <button type="button" class="btn small ${has ? "ghost" : "ochre"}" data-region="${r.id}" data-code="${esc(r.code)}" data-saved="${has ? 1 : ""}">${esc(has ? T.offline_remove : copy ? T.offline_retry : T.offline_download)}</button></li>`;
    }).join("") : `<li class="muted">${esc(T.offline_empty)}</li>`;
    el("offline-list").addEventListener("click", async (event) => {
      const button = event.target.closest("[data-region]");
      if (!button) return;
      button.disabled = true;
      try {
        if (button.dataset.saved) {
          await removeRegion(button.dataset.code);
        } else {
          button.textContent = T.offline_downloading;
          const missing = await saveRegion(button.dataset.region);
          Kuh.toast(missing ? T.offline_missing.replace("%s", missing) : T.offline_saved_ok);
        }
      } catch (error) {
        console.error("offline:", error);
        Kuh.toast(error.name === "QuotaExceededError" ? T.offline_storage_full : T.request_error);
      }
      if (state.panel === "offline") openOffline();
    });
  }

  /* ---------- кнопки панелей ---------- */
  const openers = { near: openNear, routes: openRoutes, offline: openOffline };
  for (const [mode, button] of Object.entries(panelButtons)) {
    button.addEventListener("click", () => (state.panel === mode ? closePanel() : openers[mode]()));
  }

  /* Новичку подсказываем, с чего начать. Закрыл или перешёл — больше не показываем. */
  const welcome = document.getElementById("first-visit");
  const WELCOME = "kuh.first.v1";
  const seen = () => { try { return localStorage.getItem(WELCOME); } catch { return "1"; } };
  const remember = () => { welcome.hidden = true; try { localStorage.setItem(WELCOME, "1"); } catch { /* приватный режим */ } };
  if (!seen() && !new URLSearchParams(location.search).has("place")) welcome.hidden = false;
  welcome.addEventListener("click", remember);

  window.addEventListener("online", loadPlaces);

  loadPlaces().then(() => {
    const id = Number(new URLSearchParams(location.search).get("place"));
    if (id) openPlace(id, true);
  });
})();
