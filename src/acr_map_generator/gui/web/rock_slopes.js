// Terrain: Rocky slopes ([rock_slopes] in the stage file; core/rock_slopes.py, process/rock_slopes.py). Which of the
// steep slopes beside the road are rock: how steep and how high a face has to be, and the seed that picks among them,
// seen on the map as the view "Rock" (the switch over it: builds/rock_slopes.py); and whether the build uses it, how the
// rock looks and the loose rocks under it. Each change goes into the stage's Terrain draft (the stage file on Save)
// and the view is made again. terrain.render calls rockSlopes.render, the view's fillLidar rockSlopes.shown, Ground look
// rockSlopes.used. Uses the globals of app.js and the files loaded after it (api, el, $, state, terrain, viewCache, ...).
"use strict";

const rockSlopes = { label: null, data: null, view: null, asked: 0 };
const ROCK_COLOURS = { rock: "rgb(224,72,40)", steep: "rgb(64,120,255)" }; // builds/rock_slopes.py's

const ROCK_VIEW_KEYS = ["min_slope_deg", "min_height_m", "half_height_m", "seed"]; // core/rock_slopes.WHERE: the map's view follows them

rockSlopes.on = () => terrain.show === "rock" && terrain.canShow("rock");

// the build makes the rock where the map shows it (native_ground.js draws its choices by this)
rockSlopes.used = () => !!(rockSlopes.data && rockSlopes.data.config.enabled);

rockSlopes.render = function (o) {
  if (!o) return;
  if (rockSlopes.label !== o.label) {
    Object.assign(rockSlopes, { label: o.label, data: null, view: null });
    rockSlopes.load(o);
  }
  rockSlopes.draw();
};

rockSlopes.load = async function (o) {
  try {
    const d = await api("rock_slopes", o.label);
    if (rockSlopes.label !== o.label) return;
    rockSlopes.data = d;
    nativeGround.draw();
  } catch (e) {
    if (rockSlopes.label === o.label) $("terrain-rock").replaceChildren(el("div", { className: "warning small", textContent: e.message }));
    return;
  }
  rockSlopes.draw();
};

rockSlopes.set = async function (change) {
  const o = state.stage;
  if (!o) return;
  const asked = ++rockSlopes.asked;
  try {
    const d = await api("set_rock_slopes", o.label, change);
    terrain.markUnsaved(o);
    if (rockSlopes.label === o.label) rockSlopes.data = d;
  } catch (e) {
    reportError(e.message);
    rockSlopes.draw(); // the control back to what the stage has
    return;
  }
  rockSlopes.draw();
  if ("enabled" in change) nativeGround.draw();
  if (!Object.keys(change).some((k) => ROCK_VIEW_KEYS.includes(k))) return setStatus(t("terrain.rock.status", { stage: shown(o) }));
  delete viewCache.got[`rock_slopes_view|${o.label}`];
  if (rockSlopes.on()) {
    // the new pictures asked for before the old ones go, so the map does not flash; the last change's only
    try {
      setStatus(t("terrain.rock.finding", { stage: shown(o) }));
      const v = await api("rock_slopes_view", o.label);
      if (asked !== rockSlopes.asked) return;
      viewCache.got[`rock_slopes_view|${o.label}`] = v;
      if (state.stage === o && rockSlopes.on()) fillLidar("rock");
    } catch (e) {
      if (asked === rockSlopes.asked) reportError(e.message);
      return;
    }
  }
  setStatus(t("terrain.rock.status", { stage: shown(o) }));
};

// the view is on the map: its figures in the panel and the legend
rockSlopes.shown = function (o, v) {
  if (rockSlopes.label !== o.label) return;
  rockSlopes.view = v;
  terrain.legend();
  rockSlopes.draw();
};

const rockHa = (m2) => `${(m2 / 10000).toFixed(m2 < 100000 ? 2 : 1)} ha`;

// its rows in the map's legend (terrain.legend)
rockSlopes.legend = function () {
  const v = rockSlopes.view;
  if (!rockSlopes.on() || !v || !v.exists) return [];
  return [
    legendRow(ROCK_COLOURS.rock, t("terrain.rock.legend.rock", { area: rockHa(v.rock_m2) })),
    legendRow(ROCK_COLOURS.steep, t("terrain.rock.legend.steep", { area: rockHa(v.steep_m2 - v.rock_m2) })),
    el("div", { className: "muted", textContent: t("terrain.rock.legend.near", { m: v.near_m }) }),
  ];
};

rockSlopes.draw = function () {
  const box = $("terrain-rock");
  const d = rockSlopes.data;
  if (!d) {
    box.replaceChildren(el("div", { className: "muted small", textContent: t("terrain.rock.reading") }));
    return;
  }
  const c = d.config;
  if (!d.file) {
    box.replaceChildren(el("p", { className: "muted small", textContent: t("terrain.ground.noFile") }));
    return;
  }
  const range = (key, label, title, min, max, step, unit) => {
    const out = el("output", { textContent: `${c[key]}${unit}` });
    const i = el("input", { type: "range", min, max, step, value: c[key], title });
    i.oninput = () => (out.textContent = `${i.value}${unit}`);
    i.onchange = () => rockSlopes.set({ [key]: Number(i.value) });
    return el("div", { className: "row tight", title }, el("span", { className: "adv-label", textContent: label }), i, out);
  };
  const can = terrain.canShow("rock");
  const show = el("input", { type: "checkbox", checked: rockSlopes.on(), disabled: !can });
  show.onchange = () => terrain.setShow(show.checked ? "rock" : "");
  const [sLo, sHi] = d.ranges.min_slope_deg;
  const use = el("input", { type: "checkbox", checked: c.enabled });
  use.onchange = () => rockSlopes.set({ enabled: use.checked });
  const useTitle = t("terrain.rock.use.title");
  // half the faces at a height above the one none is under (the stage file refuses it otherwise)
  const rows = [
    el("div", { className: "row tight", title: useTitle }, el("label", {}, use, ` ${t("terrain.rock.use")}`)),
    el("p", { className: "muted small", textContent: t("terrain.rock.use.what") }),
    el("p", { className: "muted small", textContent: t("terrain.rock.use.build") }),
    el("div", { className: "row tight", title: t("terrain.rock.show.title") }, el("label", {}, show, ` ${t(can ? "terrain.rock.show" : "terrain.rock.showBuild")}`)),
    range("min_slope_deg", t("terrain.rock.steeper"), t("terrain.rock.steeper.title"), sLo, sHi, 1, "°"),
    range("min_height_m", t("terrain.rock.lowest"), t("terrain.rock.lowest.title"), d.ranges.min_height_m[0], Math.min(d.ranges.min_height_m[1], c.half_height_m - 0.5), 0.5, " m"),
    range("half_height_m", t("terrain.rock.half"), t("terrain.rock.half.title"), Math.max(d.ranges.half_height_m[0], c.min_height_m + 0.5), 20, 0.5, " m"),
  ];
  const seed = el("input", { type: "number", min: d.ranges.seed[0], max: d.ranges.seed[1], step: 1, value: c.seed, title: t("terrain.rock.seed.title") });
  seed.onchange = () => seed.checkValidity() && rockSlopes.set({ seed: Number(seed.value) });
  const shuffle = el("button", { type: "button", textContent: t("terrain.rock.shuffle"), title: t("terrain.rock.shuffle.title") });
  shuffle.onclick = () => rockSlopes.set({ seed: Math.floor(Math.random() * 1000000) });
  const defaults = el("button", { type: "button", textContent: t("terrain.rock.defaults"), title: t("terrain.rock.defaults.title") });
  defaults.onclick = () => rockSlopes.set(Object.fromEntries(Object.keys(d.defaults).filter((k) => k !== "enabled").map((k) => [k, null])));
  rows.push(el("div", { className: "row tight" }, el("span", { className: "adv-label", textContent: t("terrain.rock.seed") }), seed, shuffle, defaults));
  if (c.enabled) {
    const pick = (key, label, title) => {
      const s = el("select", { title });
      for (const [value, text] of Object.entries(d.choices[key])) s.append(el("option", { value, textContent: text }));
      s.value = c[key];
      s.onchange = () => rockSlopes.set({ [key]: s.value });
      rows.push(el("label", { className: "field", title }, label, s));
    };
    pick("look", t("terrain.rock.look"), t("terrain.rock.look.title"));
    pick("relief", t("terrain.rock.relief"), t("terrain.rock.relief.title"));
    pick("foot_rocks", t("terrain.rock.loose"), t("terrain.rock.loose.title"));
    pick("big_rocks", t("terrain.rock.big"), t("terrain.rock.big.title"));
  }
  box.replaceChildren(...rows);
};
