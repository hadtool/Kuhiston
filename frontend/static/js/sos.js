/* SOS: координаты со спутников, копирование и СМС. Сеть не нужна. */
(() => {
  "use strict";
  const T = Kuh.readJson("page-strings");
  const output = document.getElementById("coords");
  const info = document.getElementById("coords-info");
  const copyButton = document.getElementById("btn-copy");
  const sms = document.getElementById("btn-sms");

  document.getElementById("btn-coords").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    info.textContent = T.locating;
    try {
      const { coords } = await Kuh.locate();
      const text = `${coords.latitude.toFixed(5)}, ${coords.longitude.toFixed(5)}`;
      const details = [T.accuracy.replace("%s", Math.round(coords.accuracy))];
      if (coords.altitude != null) details.push(T.altitude.replace("%s", Math.round(coords.altitude)));
      output.textContent = text;
      info.textContent = details.join(" · ");
      sms.href = `sms:?&body=${encodeURIComponent(T.message.replace("%s", text))}`;
      copyButton.onclick = () => Kuh.copy(text, T.copied);
      copyButton.hidden = sms.hidden = false;
    } catch {
      info.textContent = T.fail;
    } finally {
      button.disabled = false;
    }
  });
})();
