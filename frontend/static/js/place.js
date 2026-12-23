/* Страница места: погода и форма отзыва. */
(() => {
  "use strict";
  const T = Kuh.readJson("page-strings");

  const card = document.getElementById("weather-card");
  const list = document.getElementById("weather");
  // Прогноз грузим, когда карточка видна: меньше запросов к внешнему сервису.
  new IntersectionObserver((entries, observer) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    observer.disconnect();
    Kuh.getJson(card.dataset.url).then(({ days }) => {
      list.innerHTML = days.map((d) => `
        <li title="${Kuh.escapeHtml(d.label)}${d.precipitation_mm ? `, ${d.precipitation_mm} ${T.mm}` : ""}">
          ${Kuh.escapeHtml(d.weekday)}
          <span class="weather__icon" role="img" aria-label="${Kuh.escapeHtml(d.label)}">${d.icon}</span>
          <b>${d.t_max}°</b><span class="weather__min">${d.t_min}°</span>
        </li>`).join("");
    }).catch(() => {
      list.outerHTML = `<p class="muted">${Kuh.escapeHtml(T.weather_fail)}</p>`;
    });
  }).observe(card);

  document.getElementById("review-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const rating = Number(form.elements.rating.value);
    if (!rating) {
      Kuh.toast(T.review_pick);
      return;
    }
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const response = await fetch(form.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": Kuh.csrfToken() },
        body: JSON.stringify({ rating, text: form.elements.text.value }),
      });
      if (!response.ok) throw new Error(response.status);
      Kuh.toast(T.review_saved);
      setTimeout(() => location.reload(), 900);
    } catch {
      Kuh.toast(T.review_fail);
      button.disabled = false;
    }
  });
})();
