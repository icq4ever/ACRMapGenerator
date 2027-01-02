// Test play (8 · Install): the game opened straight at the service park of an installed stage (install/play.py), without
// its logos and menus. A dialog asks for the variant, the car, the weather, the start time and how wet the road is, filled
// in with the choice made last; the job runs as Install's do (install.js: startInstallJob, install_status).
"use strict";

const testPlay = {
  s: null, // test_play_options() of the stage the dialog is open for
};

const isSnow = (w) => testPlay.s.snow.includes(w);

function playTime(h) {
  const m = Math.round(h * 60);
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
}
function wetWord(wet, snow) {
  return t(`play.${snow ? "snow" : "wet"}.${wet < 0.1 ? "low" : wet < 0.5 ? "mid" : "high"}`);
}

// the cars by group; one of a class the app does not know (new in the game) under Other
function fillPlayCars(cars, chosen) {
  const text = (c) => [`${c.make} ${c.name}`, c.year, t("play.power", { hp: c.hp }), ...(c.drive ? [t(`play.drive.${c.drive}`)] : [])].join(" · ");
  const groups = [...new Set(cars.map((c) => c.group || "other"))];
  $("play-car").replaceChildren(
    ...groups.map((g) =>
      el(
        "optgroup",
        { label: t(`play.group.${g}`) },
        ...cars.filter((c) => (c.group || "other") === g).map((c) => el("option", { value: c.id, textContent: text(c) }))
      )
    )
  );
  $("play-car").value = cars.some((c) => c.id === chosen) ? chosen : cars[0].id;
  drawPlayPreferred();
}
// ticked while the car shown is the preferred one: another car picked for once leaves it as it is
const drawPlayPreferred = () => ($("play-prefer").checked = $("play-car").value === testPlay.s.preferred);
// kept at once, whether the stage is played now or not
async function preferPlayCar() {
  const s = testPlay.s;
  try {
    s.preferred = await api("test_play_prefer", $("play-prefer").checked ? $("play-car").value : null);
  } catch (e) {
    reportError(e.message);
  }
  if (testPlay.s === s) drawPlayPreferred();
}

// the sliders' words; with a snowy weather the road's is how much snow lies on it
function drawPlayValues() {
  const snow = isSnow($("play-weather").value);
  $("play-hour-v").textContent = playTime(+$("play-hour").value);
  $("play-wet-name").textContent = t(snow ? "play.snow" : "play.wet");
  $("play-wet-v").textContent = wetWord(+$("play-wet").value, snow);
}

async function openTestPlay(o) {
  const d = $("play-dialog");
  if (d.open) return;
  let s;
  try {
    s = await api("test_play_options", o.label);
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (d.open || anyJob()) return; // pressed twice, or a job started meanwhile
  testPlay.s = s;
  const c = s.choice, row = installRow(o) || {};
  $("play-heading").textContent = t("play.heading", { stage: [shown(o), row.name].filter((x, i, a) => x && a.indexOf(x) === i).join(" · ") });
  const there = inst.states.remote; // the game on another PC
  $("play-there").hidden = !there;
  $("play-there").textContent = there ? t("play.there", { name: there.name }) : "";
  $("play-variant").replaceChildren(...s.variants.map((v) => el("option", { value: v.name, textContent: v.label || t("route.variants.full") })));
  $("play-variant").value = c.variant;
  $("play-variant-row").hidden = s.variants.length < 2;
  fillPlayCars(s.cars, c.car);
  $("play-weather").replaceChildren(...s.weathers.map((w) => el("option", { value: w, textContent: t(`play.weather.${w}`) })));
  $("play-weather").value = c.weather;
  $("play-hour").value = c.hour;
  $("play-wet").value = c.wet;
  drawPlayValues();
  d.returnValue = "";
  d.addEventListener(
    "close",
    () => {
      if (d.returnValue !== "play") return;
      startInstallJob("test_play", o.label, {
        variant: $("play-variant").value,
        car: $("play-car").value,
        weather: $("play-weather").value,
        hour: +$("play-hour").value,
        wet: +$("play-wet").value,
      });
    },
    { once: true }
  );
  d.showModal();
  $("play-go").focus(); // the same again: Test play, Enter
  // the installed game's own cars, once read (the first time, and after an update: some seconds)
  try {
    const cars = await api("test_play_cars");
    if (d.open && testPlay.s === s && JSON.stringify(cars) !== JSON.stringify(s.cars)) fillPlayCars(cars, $("play-car").value);
  } catch (e) {
    reportError(e.message);
  }
}

// a test play that ended well: the game opened at the stage, or, not checked with this version of it, with its menus
// (install/jobs.py NOT_CHECKED)
const playedWithMenus = (j) => j.kind === "play" && j.state === "done" && [4, 5].includes(j.exit_code);

window.addEventListener("pywebviewready", () => {
  $("play-cancel").onclick = () => $("play-dialog").close("cancel");
  for (const id of ["play-weather", "play-hour", "play-wet"]) $(id).oninput = drawPlayValues;
  $("play-car").onchange = drawPlayPreferred;
  $("play-prefer").onchange = preferPlayCar;
});
