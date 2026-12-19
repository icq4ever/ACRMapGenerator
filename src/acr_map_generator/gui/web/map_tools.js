"use strict";
// --- tape measure ---
const measure = {
  on: false,
  points: [], // {latlng, km}: km along the selected route when snapped to it, else null
  layer: L.layerGroup().addTo(map),
  rubber: null,
  toggle() {
    this.on ? this.finish() : this.start();
  },
  start() {
    this.clear(); // each D a new measure
    this.on = true;
    map.getContainer().classList.add("measuring");
    updateTools();
    setStatus(t("map.measure.start"));
  },
  finish() {
    this.on = false;
    map.getContainer().classList.remove("measuring");
    if (this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
    updateTools();
    setStatus(this.points.length > 1 ? t("map.measure.done") : "");
    if (this.points.length < 2) this.clear();
  },
  escape() {
    if (this.on) this.finish();
    else this.clear();
  },
  clear() {
    this.points = [];
    this.layer.clearLayers();
  },
  undo() {
    this.points.pop();
    this.draw();
    if (!this.points.length && this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
  },
  snap(latlng) {
    // nearest point of the selected stage's route, if within 15 px
    const p = state.preview;
    if (!p) return { latlng, km: null };
    const cum = cumulativeKm(p.route);
    const at = map.latLngToLayerPoint(latlng);
    let best = -1,
      bd = Infinity;
    p.route.forEach((c, j) => {
      const d = map.latLngToLayerPoint(ll(c)).distanceTo(at);
      if (d < bd) (bd = d), (best = j);
    });
    return bd <= 15 ? { latlng: L.latLng(ll(p.route[best])), km: cum[best] } : { latlng, km: null };
  },
  add(latlng) {
    this.points.push(this.snap(latlng));
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    const pts = this.points;
    if (!pts.length) return;
    let total = 0;
    L.polyline(pts.map((q) => q.latlng), { color: "#111", weight: 5, opacity: 0.35 }).addTo(this.layer);
    L.polyline(pts.map((q) => q.latlng), { color: "#fff", weight: 2, dashArray: "6 5" }).addTo(this.layer);
    pts.forEach((q, i) => {
      L.circleMarker(q.latlng, { radius: q.km != null ? 6 : 4, color: "#111", weight: 2, fillColor: q.km != null ? "#ffd400" : "#fff", fillOpacity: 1 }).addTo(this.layer);
      if (i === 0) return;
      const a = pts[i - 1];
      const d = map.distance(a.latlng, q.latlng);
      total += d;
      const along = a.km != null && q.km != null ? Math.abs(q.km - a.km) * 1000 : null;
      const text =
        (along != null ? `${t("map.measure.along", { d: fmtM(along) })} · ` : "") +
        t("map.measure.straight", { d: fmtM(d) }) +
        (i > 1 ? `<br>${t("map.measure.total", { d: fmtM(total) })}` : "");
      // the label is a marker of its own (permanent tooltips can outlive their layer)
      L.marker(q.latlng, {
        interactive: false,
        icon: L.divIcon({ className: "", html: `<div class="measure-label">${text}</div>`, iconSize: null, iconAnchor: [0, 0] }),
      }).addTo(this.layer);
    });
  },
};
function fmtM(m) {
  return m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
}
map.on("click", (e) => measure.on && !drawing.on && measure.add(e.latlng));
// measuring: a right-click takes the last point away (the map's own right-click menus wait)
map.on("contextmenu", (e) => {
  if (!measure.on || drawing.on) return;
  L.DomEvent.stop(e);
  measure.undo();
});
map.on("mousemove", (e) => {
  if (!measure.on || !measure.points.length) return;
  const last = measure.points[measure.points.length - 1].latlng;
  const q = measure.snap(e.latlng).latlng;
  if (!measure.rubber) measure.rubber = L.polyline([last, q], { color: "#fff", weight: 2, dashArray: "2 6", interactive: false }).addTo(map);
  measure.rubber.setLatLngs([last, q]);
  measure.rubber.bindTooltip(fmtM(map.distance(last, q)), { sticky: true, className: "measure-label" }).openTooltip(q);
});
// the layers box: backgrounds and OSM's surfaces (R and M toggle the route and the placemarks); Build adds what it
// shows (build.js)
// the built stage's LiDAR pictures under the route (Route): what Build shows, once the stage was built
map.createPane("lidar").style.zIndex = 350; // above the background (200), under the lines (overlayPane 400)
// title: its name's key (map.json), t() when shown
const LIDAR = {
  terrain: { title: "map.lidar.terrain", api: "terrain_view", opacity: 1 },
  canopy: { title: "map.lidar.canopy", api: "canopy_view", opacity: 1 },
  cover: { title: "map.lidar.cover", api: "land_cover_view", opacity: 1 },
  pointcloud: { title: "map.lidar.pointcloud", api: "pointcloud_view", opacity: 0.9 },
  surface: { title: "map.lidar.surface", api: "surface_view", opacity: 1 },
  rock: { title: "map.lidar.rock", api: "rock_slopes_view", opacity: 1 },
  ir: { title: "map.lidar.ir", api: "ir_view", opacity: 1 },
};
const lidarLayers = Object.fromEntries(Object.keys(LIDAR).map((k) => [k, L.layerGroup()]));
// the built stage's views from Python (their tiles, the Stage IR), per view and stage: asked once and kept, for the
// pictures under the route here and Build's views alike, until a build or a fetch makes them again (clear)
const viewCache = {
  got: {}, // "api name|label" -> the view
  async get(name, o, saying) {
    const key = `${name}|${o.label}`;
    if (!this.got[key]) {
      if (saying) setStatus(t("map.lidar.loading", { stage: shown(o), what: saying }));
      try {
        this.got[key] = await api(name, o.label);
      } finally {
        if (saying) setStatus("");
      }
    }
    return this.got[key];
  },
  clear() {
    this.got = {};
  },
};
// the land cover view's rows in the legend (Route, Terrain, Props) while it shows: its classes with their hectares
const landCover = {
  view: null, // land_cover_view() of the stage shown
  rows() {
    const v = this.view;
    if (!v || !map.hasLayer(lidarLayers.cover)) return [];
    return [
      el("div", { className: "legend-head", textContent: t("map.cover.head"), title: t("map.cover.head.title", { source: v.title, band: v.band_m }) }),
      ...v.classes.map((c) => legendRow(c.color, t("map.cover.ha", { what: t(`map.cover.${c.class}`), ha: c.ha }))),
      el("div", { className: "muted", textContent: t(v.classes.length ? "map.cover.rest" : "map.cover.nothing") }),
      ...(v.failed ? [el("div", { className: "muted", textContent: t("map.cover.failed") })] : []),
    ];
  },
  show(v) {
    this.view = v;
    this.legend();
  },
  // the step's legend again: the view turned on or off
  legend() {
    if (onTerrainStep()) terrain.legend();
    else if (state.stepNo === STEP.route && state.stage && state.preview) drawLegend(state.preview, true);
  },
};
async function fillLidar(kind) {
  const g = lidarLayers[kind];
  g.clearLayers();
  const o = state.stage;
  if (kind === "cover") landCover.view = null; // another stage's until this one's is here
  if (!o || !map.hasLayer(g)) return;
  let v;
  try {
    v = await viewCache.get(LIDAR[kind].api, o, t(LIDAR[kind].title));
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || !map.hasLayer(g)) return;
  if (!v.exists)
    return setStatus(t(VIEW_BUILT.includes(kind) ? "map.lidar.noneBuild" : "map.lidar.noneFetch", { stage: shown(o), what: t(LIDAR[kind].title) }));
  g.clearLayers(); // asked for twice at once (shown on the map, then filled): the pictures once
  if (kind === "ir") return drawIr(v, g);
  if (kind === "cover") landCover.show(v);
  if (kind === "rock") rockSlopes.shown(o, v); // its legend and figures
  for (const t of v.tiles) L.imageOverlay(v.version ? `${t.url}?v=${v.version}` : t.url, [t.south_west, t.north_east], { opacity: LIDAR[kind].opacity, interactive: false, pane: "lidar" }).addTo(g);
}
function fillAllLidar() {
  for (const k of Object.keys(LIDAR)) if (map.hasLayer(lidarLayers[k])) fillLidar(k);
  if (state.route3d && state.stepNo === STEP.route) set3d(true); // the stage selected now
}
// named here by their keys: labelLayers gives them their names in the language chosen
const layersControl = L.control
  .layers(Object.fromEntries(shownBases().map((n) => [n, bases[n]])), { "map.layers.osm": layers.osm, ...Object.fromEntries(Object.entries(LIDAR).map(([k, d]) => [d.title, lidarLayers[k]])) })
  .addTo(map);
// the layers menu's names in the language chosen (a background is still known by its own name: baseName, bases)
function labelLayers() {
  for (const l of layersControl._layers) {
    const base = Object.keys(bases).find((n) => bases[n] === l.layer);
    const kind = Object.keys(LIDAR).find((k) => lidarLayers[k] === l.layer);
    l.name = base ? baseLabel(base) : l.layer === layers.osm ? t("map.layers.osm") : kind ? t(LIDAR[kind].title) : l.name;
  }
  layersControl._update();
  layersControl._layersLink.title = t("map.layers.title"); // Leaflet's own words
  map.zoomControl._zoomInButton.title = t("map.zoom.in");
  map.zoomControl._zoomOutButton.title = t("map.zoom.out");
}
onLanguage(labelLayers);
map.zoomControl.setPosition("topright"); // + and − under the layers button; the top left is the search's and the tools'
// the switch over the map (Route): one LiDAR picture at a time, or none; the layers menu stays in step with it
// and 3D, over the map like Build's
function setRouteView(kind) {
  for (const k of Object.keys(LIDAR)) {
    if (k === kind) lidarLayers[k].addTo(map);
    else map.removeLayer(lidarLayers[k]);
  }
  const was = state.route3d;
  state.route3d = kind === "3d";
  if (state.route3d || was) set3d(state.route3d);
  if (was && !state.route3d) loadFetchChecks(); // the elevation graph the 3D view hid, drawn again
  syncRouteViews();
}
function syncRouteViews() {
  for (const b of document.querySelectorAll("#route-views button")) {
    const k = b.dataset.lidar;
    const on = k === "3d" ? state.route3d : k ? map.hasLayer(lidarLayers[k]) : !state.route3d && !Object.values(lidarLayers).some((g) => map.hasLayer(g));
    b.classList.toggle("on", !!on);
  }
}
for (const b of document.querySelectorAll("#route-views button")) b.onclick = () => setRouteView(b.dataset.lidar);
onLanguage(() => updateRouteViews()); // their titles say why one is off (fetch.js)
map.on("overlayremove", syncRouteViews);
map.on("overlayremove", (e) => e.layer === lidarLayers.cover && landCover.legend());
map.on("overlayadd", syncRouteViews);
map.on("overlayadd", (e) => {
  for (const k of Object.keys(LIDAR)) if (e.layer === lidarLayers[k]) {
    if (!state.stage) setStatus(t("map.lidar.selectStage"));
    fillLidar(k);
  }
});
L.control.scale({ imperial: false }).addTo(map);
// the map itself, not the box around it: the stage file beside it makes only the map narrower
new ResizeObserver(() => map.invalidateSize()).observe($("map"));
// the legend is a map control: in the bottom right corner, over the attribution, away from the tools on the left
const legendControl = L.control({ position: "bottomright" });
legendControl.onAdd = () => {
  const d = $("legend");
  L.DomEvent.disableClickPropagation(d);
  return d;
};
legendControl.addTo(map);

// --- finding a place (Ctrl+F): a name looked up in OSM's Nominatim on Enter (never while typing: its usage policy),
// or a position typed in ("58.03, 26.48"); the map goes there, a list when there are several ---
const placeSearch = {
  box: null,
  input: null,
  list: null,
  pin: null,
  async run() {
    const text = this.input.value.trim();
    if (!text) return;
    this.list.replaceChildren(el("div", { className: "muted", textContent: t("map.search.searching") }));
    this.list.hidden = false;
    let r;
    try {
      r = await api("search_place", text);
    } catch (e) {
      r = { error: e.message };
    }
    if (r.error) return this.list.replaceChildren(el("div", { className: "error", textContent: r.error }));
    const found = r.places || [];
    if (!found.length) return this.list.replaceChildren(el("div", { className: "muted", textContent: t("map.search.none", { text }) }));
    if (found.length === 1) return this.go(found[0]);
    this.list.replaceChildren(
      ...found.map((p) => {
        const b = el("button", { className: "place", textContent: p.name, title: p.kind || "" });
        b.onclick = () => this.go(p);
        return b;
      })
    );
  },
  go(p) {
    this.list.hidden = true;
    if (p.bbox) {
      const [s, w, n, e] = p.bbox;
      map.fitBounds([[s, w], [n, e]], { maxZoom: 15 });
    } else map.setView([p.lat, p.lon], Math.max(map.getZoom(), 14));
    if (this.pin) map.removeLayer(this.pin);
    this.pin = L.circleMarker([p.lat, p.lon], { radius: 6, color: "#fff", weight: 2, fillColor: "#e53935", fillOpacity: 1, interactive: false })
      .bindTooltip(p.name.split(",")[0], { permanent: true, direction: "right", className: "mark-label" })
      .addTo(map);
    setTimeout(() => {
      if (this.pin) map.removeLayer(this.pin);
      this.pin = null;
    }, 8000);
    setStatus(`${p.name}`);
  },
  focus() {
    this.input.focus();
    this.input.select();
  },
  // shown in Route only: elsewhere it would sit over the 3D view's layer toggles (#279)
  show(on) {
    if (!this.box) return;
    this.box.hidden = !on;
    if (!on) {
      this.list.hidden = true;
      this.input.blur();
    }
  },
};
// top left, level with the view switch; the map's tools under it
const SearchControl = L.Control.extend({
  options: { position: "topleft" },
  onAdd() {
    const box = el("div", { className: "place-search" });
    const input = el("input", { type: "search", spellcheck: false });
    const label = () => Object.assign(input, { placeholder: t("map.search.placeholder"), title: t("map.search.title") });
    label();
    onLanguage(label);
    const list = el("div", { className: "place-list" });
    list.hidden = true;
    input.onkeydown = (e) => {
      if (e.key === "Enter") placeSearch.run();
      else if (e.key === "Escape") {
        list.hidden = true;
        input.blur();
      }
      e.stopPropagation(); // the map's keys (R, M, E...) are not for this box
    };
    input.onsearch = () => !input.value && (list.hidden = true); // the clear (×) button
    box.append(input, list);
    L.DomEvent.disableClickPropagation(box);
    L.DomEvent.disableScrollPropagation(box);
    Object.assign(placeSearch, { box, input, list });
    return box;
  },
});
new SearchControl().addTo(map);
