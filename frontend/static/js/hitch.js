/* «Подставить ближайшее»: место ищем в самом телефоне, координаты на сервер не уходят. */
(() => {
  "use strict";
  const button = document.getElementById("hitch-near");
  const hint = document.getElementById("hitch-hint");
  const form = document.getElementById("hitch-form");
  const stops = Kuh.readJson("hitch-stops");
  const T = Kuh.readJson("page-strings");
  if (!navigator.geolocation || !stops.length) return;
  button.hidden = false;
  button.addEventListener("click", () => {
    hint.textContent = T.searching;
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      const km = ([lat, lng]) => Math.hypot((lat - coords.latitude) * 111, (lng - coords.longitude) * 111 * Math.cos((lat * Math.PI) / 180));
      const best = stops.reduce((a, b) => (km(b.point) < km(a.point) ? b : a));
      form.elements.start.value = best.key;
      hint.textContent = `${best.name}: ${Math.round(km(best.point))} ${T.km}`;
    }, () => { hint.textContent = T.no_location; }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
  });
  // «Прямо сейчас» — это всегда сегодня: лишнее поле прячем.
  const day = form.elements.day.closest(".field");
  const sync = () => { day.hidden = form.elements.part.value === "now"; };
  form.addEventListener("change", sync);
  sync();
})();
