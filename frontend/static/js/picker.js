/* Выбор точки: «я здесь», ближайший город или нажатие на карту.
   Поля широты и долготы остаются на странице: без карты и сети их можно заполнить вручную. */
(() => {
  "use strict";
  const picker = document.getElementById("point-picker");
  const lat = document.getElementById("id_latitude");
  const lng = document.getElementById("id_longitude");
  const elevation = document.getElementById("id_elevation_m");
  if (!picker || !lat || !lng) return;
  lat.closest(".field").before(picker);

  let map = null;
  let marker = null;
  const filled = () => lat.value !== "" && lng.value !== "" && Math.abs(lat.value) <= 90 && Math.abs(lng.value) <= 180;

  function showMarker() {
    if (!map || !filled()) return;
    const point = [Number(lat.value), Number(lng.value)].reverse();
    if (!marker) {
      marker = new window.maptilersdk.Marker({ color: "#c98a2c", draggable: true }).setLngLat(point).addTo(map);
      marker.getElement().setAttribute("role", "img"); // у div без роли подпись не читается
      marker.on("dragend", () => {
        const moved = marker.getLngLat();
        setPoint(moved.lat, moved.lng);
      });
    } else marker.setLngLat(point);
  }

  let measured = ""; // высота от GPS верна только для той точки, где её измерили
  function forgetElevation() {
    if (elevation && measured && elevation.value === measured) elevation.value = "";
    measured = "";
  }

  function setPoint(latitude, longitude, zoom) {
    forgetElevation();
    lat.value = Number(latitude).toFixed(6);
    lng.value = Number(longitude).toFixed(6);
    showMarker();
    if (zoom) map?.jumpTo({ center: [Number(longitude), Number(latitude)], zoom });
  }

  document.getElementById("btn-here").addEventListener("click", async () => {
    try {
      const { coords } = await Kuh.locate();
      setPoint(coords.latitude, coords.longitude, 15);
      if (elevation && coords.altitude != null) elevation.value = measured = String(Math.round(coords.altitude));
    } catch {
      Kuh.toast(picker.dataset.fail);
    }
  });
  document.getElementById("picker-city").addEventListener("change", (event) => {
    if (event.target.value) setPoint(...event.target.value.split(","), 12);
  });
  for (const input of [lat, lng]) {
    input.addEventListener("change", () => {
      forgetElevation();
      showMarker();
      if (filled()) map?.jumpTo({ center: [Number(lng.value), Number(lat.value)] });
    });
  }

  const container = document.getElementById("picker-map");
  if (!container) return;
  if (!window.maptilersdk) { // карта не загрузилась: остаются город, геолокация и ручной ввод
    container.remove();
    return;
  }
  const sdk = window.maptilersdk;
  const cities = [...document.querySelectorAll("#picker-city option")].map((o) => o.value).filter(Boolean)
    .map((value) => value.split(",").map(Number).reverse());
  const bounds = new sdk.LngLatBounds();
  cities.forEach((city) => bounds.extend(city));
  map = new sdk.Map({
    container, apiKey: picker.dataset.maptilerKey, style: sdk.MapStyle.STREETS,
    navigationControl: "top-right", geolocateControl: false, cooperativeGestures: true,
    ...(filled() ? { center: [Number(lng.value), Number(lat.value)], zoom: 13 }
      : cities.length ? { bounds, fitBoundsOptions: { padding: 40 } } : { center: [71, 38.8], zoom: 5 }),
  });
  map.on("click", (event) => setPoint(event.lngLat.lat, event.lngLat.lng));
  showMarker();
})();
