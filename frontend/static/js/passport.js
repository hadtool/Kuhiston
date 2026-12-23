/* Паспорт путешественника: штампы, прогресс по регионам, значки и список желаний. */
(() => {
  "use strict";
  const T = Kuh.readJson("page-strings");
  const regions = Kuh.readJson("regions");
  const esc = Kuh.escapeHtml;
  const el = (id) => document.getElementById(id);
  const COLORS = { historical: "#8a5a44", nature: "#1b6f80", culture: "#7d4460", religious: "#4f5791", hot_spring: "#3a7a70" };
  let places = [];

  const BADGES = [
    [T.badge_first, (v) => v.length >= 1],
    [T.badge_five, (v) => v.length >= 5],
    [T.badge_history, (v) => v.filter((p) => p.category_code === "historical").length >= 5],
    [T.badge_high, (v) => v.some((p) => p.elevation_m >= 3000)],
    [T.badge_roof, (v) => v.some((p) => p.elevation_m >= 4000)],
    [T.badge_regions, (v) => {
      const total = new Set(places.map((p) => p.region_code).filter(Boolean));
      return total.size > 0 && new Set(v.map((p) => p.region_code).filter(Boolean)).size === total.size;
    }],
  ];

  function render() {
    const visits = Kuh.visited.all();
    const byId = new Map(places.map((p) => [p.id, p]));
    const visited = Kuh.visited.ids().map((id) => byId.get(id)).filter(Boolean);
    const wanted = Kuh.favorites.ids().map((id) => byId.get(id)).filter(Boolean);

    el("region-progress").innerHTML = regions.map((r) => {
      const all = places.filter((p) => p.region_code === r.code).length;
      if (!all) return "";
      const done = visited.filter((p) => p.region_code === r.code).length;
      return `<div><label for="rp-${esc(r.code)}"><span>${esc(r.name)}</span><span>${done} ${esc(T.of)} ${all}</span></label>
        <progress id="rp-${esc(r.code)}" max="${all}" value="${done}"></progress></div>`;
    }).join("");

    el("badges").innerHTML = BADGES.map(([name, test]) => `<li class="${test(visited) ? "earned" : ""}">${esc(name)}</li>`).join("");

    el("stamps").innerHTML = visited.length
      ? visited.map((p) => `<a class="stamp" href="${Kuh.url("/places/")}${p.id}/" style="--stamp:${COLORS[p.category_code] || "#24365a"};--tilt:${(p.id * 37) % 17 - 8}deg">
          ${esc(p.name)}<small>${esc((visits[p.id] || "").split("-").reverse().join("."))}${p.elevation_m ? `<br>${p.elevation_m} ${esc(T.m)}` : ""}</small></a>`).join("")
      : `<p class="muted">${esc(T.empty_visited)}</p>`;

    el("favorites").innerHTML = wanted.length
      ? wanted.map((p) => `<li><a href="${Kuh.url("/places/")}${p.id}/">${esc(p.name)}</a><span class="muted">${esc(p.category)}</span></li>`).join("")
      : `<li class="muted">${esc(T.empty_fav)}</li>`;
    const link = el("plan-favorites");
    link.hidden = !wanted.length;
    link.search = `?must=${wanted.map((p) => p.id).join(",")}`;
  }

  Kuh.getJson(Kuh.url("/api/places/")).then((data) => {
    places = data;
    render();
    document.addEventListener("kuh:change", render);
  }).catch(() => {
    el("stamps").innerHTML = `<p class="muted">${esc(T.load_fail)}</p>`;
  });
})();
