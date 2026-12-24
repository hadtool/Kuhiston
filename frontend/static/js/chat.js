/* Разговор: новые сообщения приходят опросом, фото уменьшаем в телефоне до отправки —
   в горах каждый мегабайт на счету. Без скрипта форма отправляется обычным способом. */
(() => {
  "use strict";
  const chat = document.getElementById("chat");
  const T = Kuh.readJson("page-strings");
  const $ = (id) => document.getElementById(id);
  const log = $("chat-log"), form = $("chat-form"), hint = $("chat-hint"), text = $("chat-text");
  const { photo, point, nonce } = form.elements;
  const extras = $("chat-extras");
  const MAX_SIDE = 1280;
  let last = Number(chat.dataset.last);
  let picture = null;
  let busy = false;

  // Держимся у последнего сообщения, пока человек сам не прокрутил вверх. Фото растягивает переписку уже после показа.
  let atEnd = true;
  const toEnd = () => { log.scrollTop = log.scrollHeight; atEnd = true; };
  log.addEventListener("scroll", () => { atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 60; });
  log.addEventListener("load", () => atEnd && toEnd(), true);
  toEnd();
  /* Номер принадлежит содержимому: повтор той же отправки его сохраняет, а исправленный текст уходит под новым.
     Иначе при потерянном ответе сервер принял бы новый текст за старое сообщение. */
  let numbered = {};
  function number() {
    const content = { text: text.value, picture, point: point.value };
    if (Object.keys(content).some((key) => content[key] !== numbered[key])) {
      numbered = content;
      nonce.value = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
    }
    return numbered;
  }

  function show(data) {
    // Ответы на опрос и на отправку могут прийти вперемешку: одно и то же дважды не показываем.
    if (data.last > last) {
      const follow = atEnd;
      log.insertAdjacentHTML("beforeend", data.html);
      last = data.last;
      if (follow) toEnd();
      lively = Date.now();
    }
    $("chat-name").textContent = data.name;
    $("chat-waiting").hidden = !data.waiting || data.blocked;
    $("chat-blocked").hidden = !data.blocked;
    form.hidden = data.waiting || data.blocked;
    extras.hidden = !data.is_open;
  }

  /* ---------- опрос: часто, пока идёт разговор, и редко в тишине ---------- */
  let lively = Date.now(), timer;
  function schedule() {
    clearTimeout(timer);
    if (document.hidden) return;
    const quiet = Date.now() - lively;
    timer = setTimeout(poll, quiet < 2 * 60e3 ? 5e3 : quiet < 10 * 60e3 ? 15e3 : 60e3);
  }
  async function poll() {
    const asked = last;
    if (!busy) {
      try {
        const response = await fetch(`${chat.dataset.feed}?after=${asked}`);
        if (response.redirected || response.status === 404) { location.reload(); return; }
        if (response.ok) {
          const data = await response.json();
          if (asked === last && !busy) show(data);
        }
      } catch { /* нет связи: спросим ещё раз позже */ }
    }
    schedule();
  }
  document.addEventListener("visibilitychange", () => (document.hidden ? clearTimeout(timer) : poll()));
  schedule();

  /* ---------- отправка ---------- */
  async function send() {
    if (busy) return;
    if (!picture && !point.value && !text.value.trim()) return;
    const sent = number();
    const data = new FormData(form);
    data.delete("photo");
    if (picture) data.append("photo", picture, "photo.jpg");
    data.append("after", last);
    busy = true;
    hint.textContent = T.sending;
    try {
      const response = await fetch(location.pathname, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" } });
      const answer = await response.json();
      if (answer.error) {
        hint.textContent = answer.error;
        point.value = "";
        return;
      }
      // Пока сообщение уходило, человек мог начать следующее: стираем только отправленное.
      if (text.value === sent.text) text.value = "";
      if (picture === sent.picture) picture = null;
      point.value = "";
      numbered = {};
      hint.textContent = picture ? T.photo_ready : "";
      grow();
      show(answer);
      toEnd();
    } catch {
      hint.textContent = T.offline;
    } finally {
      busy = false;
      lively = Date.now();
      schedule();
    }
  }
  form.addEventListener("submit", (event) => { event.preventDefault(); send(); });
  // На компьютере Enter отправляет, на телефоне переносит строку.
  text.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && matchMedia("(pointer: fine)").matches) {
      event.preventDefault();
      send();
    }
  });
  function grow() {
    text.style.height = "auto";
    text.style.height = `${Math.min(text.scrollHeight + 2, 160)}px`;
  }
  text.addEventListener("input", grow);

  let chosen = 0; // большие фото уменьшаются не в том порядке, в каком их выбрали
  photo.addEventListener("change", async () => {
    const [file] = photo.files;
    if (!file) return;
    const turn = ++chosen;
    picture = null;
    hint.textContent = "";
    try {
      const image = await createImageBitmap(file);
      const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(image.width * scale);
      canvas.height = Math.round(image.height * scale);
      canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
      const small = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.75));
      if (turn !== chosen) return;
      picture = small;
      hint.textContent = T.photo_ready;
    } catch {
      if (turn === chosen) hint.textContent = T.photo_bad;
    } finally {
      if (turn === chosen) photo.value = ""; // тот же снимок можно выбрать ещё раз
    }
  });

  const share = $("chat-point");
  if (navigator.geolocation) share.hidden = false;
  share.addEventListener("click", () => {
    if (!confirm(T.confirm_point)) return;
    hint.textContent = T.searching;
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      point.value = `${coords.latitude.toFixed(6)},${coords.longitude.toFixed(6)}`;
      send();
    }, () => { hint.textContent = T.no_location; }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 60000 });
  });
})();
