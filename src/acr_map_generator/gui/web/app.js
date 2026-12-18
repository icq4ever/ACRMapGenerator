// ACR Map Generator GUI page. Talks to Python through window.pywebview.api (gui/api.py).
//
// A route file is shown as a tree (location > stages > line and placemarks) and all its stages on the map at
// once ("overview"). Selecting a stage matches it to OSM roads (preview) and draws its route by surface on top.
//
// The page is plain scripts sharing one global scope, loaded in index.html's order: i18n.js (t(), the app's text in
// its language), app.js (the state, the map),
// helpers.js (api, el, the log, the side panel: early, as the files after it use them as they load), map_tools.js
// (tape measure, place search), view.js (the map's toggles, tools, keys; stage colours and names), project.js (the
// tree and overview), fetch.js, stage.js (one stage), sideroads.js, marks.js (placemarks), points.js (the route's points, to
// drag), variants.js (the stage's other ways to drive it), line.js (the drawn line, drawing a new stage), steps.js (the steps, projects), wiring.js; then edges.js, build.js and each step's own file.
// A function declared in a later file does not exist yet while an earlier one loads: call it from code that runs
// later (a handler, a method), not at the top of a file.
"use strict";

const $ = (id) => document.getElementById(id);
function reportError(msg) {
  try {
    window.pywebview && window.pywebview.api.page_error(String(msg));
  } catch (_) {}
  const s = document.getElementById("status");
  // in the language chosen once its text is in (an error can come before)
  if (s) s.textContent = window.i18next && i18next.isInitialized ? t("map.error", { msg }) : "Error: " + msg;
}
window.addEventListener("error", (e) => {
  // not a fault: a size changed by a ResizeObserver's own callback is drawn in the next frame, and the browser says so
  if (/^ResizeObserver loop/.test(e.message)) return;
  reportError(`${e.message} (${e.filename}:${e.lineno})`);
});
window.addEventListener("unhandledrejection", (e) =>
  reportError(e.reason && e.reason.stack ? e.reason.stack : e.reason)
);

const state = {
  info: null,
  file: null, // open_file() result
  outlines: [], // per stage: label, stage_id, exists, line, length_km, trace, marks
  visible: new Set(), // stage labels shown on the map
  stage: null, // selected outline
  preview: null,
  matched: {}, // stage label -> route on OSM roads (lon, lat), once matched
  matching: 0, // bumps when a new file is opened: stops an old background run
  opts: { gravel: "GravelHard" },
  edit: false, // placemarks of the selected stage can be moved, deleted, added
  lineEdit: false, // the selected stage's drawn line can be reshaped
  linePoints: false, // ... by the route's points (P: points.js), not the line's own (L)
  undo: {}, // stage label -> earlier placemark lists, lines, side roads (Ctrl+Z)
  redo: {}, // stage label -> what Ctrl+Z undid (Ctrl+Y / Ctrl+Shift+Z), until the next edit
  stepNo: 1, // the app opens on Route (STEP.route)
};
// the steps, in their order: the number is the step's place (its button, Ctrl+1 to Ctrl+8)
const STEP = { route: 1, terrain: 2, props: 3, notes: 4, replay: 5, menu: 6, build: 7, install: 8 };
// Terrain and Props are one editor (terrain.js): the same stage, map and Terrain draft, each with its part of the panel
const onTerrainStep = (n = state.stepNo) => n === STEP.terrain || n === STEP.props;

const TIMING_COLORS = { start: "#2e9d47", split: "#e08a00", finish: "#d93025", stop: "#8e44ad" };
const RUN_COLOR = "#8a9099";
const STAGE_COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46a5a5", "#f032e6", "#9a6324", "#808000", "#000075"];

// --- map ---
const MAX_ZOOM = 22; // closer than the tiles go (19): to place points on a hairpin; the tiles are enlarged
// the zoom range set here, not taken from the layers: a background made of layers with ranges of their own (the aerial
// one: the OSM map up to zoom 10 under it) would otherwise pull the map out as they are added one by one;
// no zoom on double-click: double-click edits (rounds a vertex, ends a line) and zooming in by mistake loses the place
// what is under the mouse stays in sight: a tooltip at its side stands clear of it and of the pointer (one with a
// direction of its own, a label, stays where that puts it)
const TIP_CLEAR = 22; // px, and Leaflet's own 6
L.Tooltip.addInitHook(function () {
  if (this.options.direction === "auto" && !L.point(this.options.offset).x) this.options.offset = [TIP_CLEAR, 0];
});
const map = L.map("map", { zoomControl: true, minZoom: 0, maxZoom: MAX_ZOOM, doubleClickZoom: false }).setView([46.5, 2.5], 6);
// a tile that failed (the server busy a moment, the connection dropped) is asked for again, up to 3 times, 1, 2 and
// 3 s later: Leaflet leaves it grey otherwise until the map moves
const TILE_RETRIES = 3;
L.TileLayer.addInitHook(function () {
  this.on("tileerror", (e) => {
    const tile = e.tile,
      n = (tile._retries || 0) + 1;
    if (tile.tagName !== "IMG") return; // a tile drawn on a canvas (clipped: a national layer) retries in createTile
    if (n > TILE_RETRIES) return;
    tile._retries = n;
    setTimeout(() => {
      if (!tile.isConnected) return; // gone from the map meanwhile
      const url = this.getTileUrl(e.coords);
      tile.src = "";
      tile.src = url;
    }, 1000 * n);
  });
});
const bases = {
  OpenStreetMap: L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxNativeZoom: 19, // the last level the server has; past it the tiles are enlarged
    maxZoom: MAX_ZOOM,
    attribution: "© OpenStreetMap contributors",
  }),
  // the best imagery there is: a country's own aerial where there is one, over Sentinel-2 (10 m, made by the app
  // from zoom 11: gui/satellite.py) elsewhere; zoomed out further, the OSM map under them. The imagery is added once
  // the app gives it (addBackgrounds)
  "Aerial / satellite": L.layerGroup([
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 10, zIndex: 0, attribution: "© OpenStreetMap contributors" }),
  ]),
};
bases.OpenStreetMap.addTo(map);
// a country's own backgrounds (the imagery providers' map layers, sources/imagery/), listed while the map's centre
// is inside the country's border (core/borders.py)
const NATIONAL = {}; // name -> its area: {boxes, contains(latlng)}
const SHARPEST = []; // a country's sharpest aerial imagery: what B shows there
// a country's sharpest aerial in "Aerial / satellite", there only while the view overlaps its area (else its
// attribution would show far from it): [layer, area]
const OVER_SATELLITE = [];
// a background's name in the layers menu: the app's own ones in the language chosen, a country's as its provider names it
const baseLabel = (name) => (name === "Aerial / satellite" ? t("map.base.aerial") : name);
const shownBases = () => Object.keys(bases).filter((n) => !NATIONAL[n] || NATIONAL[n].contains(map.getCenter()));
// whether a point is inside a border (a GeoJSON MultiPolygon, lon/lat): even-odd over each polygon's rings
function inBorder(geom, ll) {
  const x = ll.lng,
    y = ll.lat;
  return geom.coordinates.some((poly) => {
    let inside = false;
    for (const ring of poly)
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [xi, yi] = ring[i],
          [xj, yj] = ring[j];
        if (yi > y !== yj > y && x < xi + ((y - yi) * (xj - xi)) / (yj - yi)) inside = !inside;
      }
    return inside;
  });
}
// a provider's area: its border's polygons (each with its box), else its envelope
function nationalArea(envelope, geom) {
  const [west, south, east, north] = envelope;
  const env = L.latLngBounds([south, west], [north, east]);
  if (!geom) return { boxes: [env], contains: (ll) => env.contains(ll), intersects: (b) => b.intersects(env) };
  const boxes = geom.coordinates.map((poly) => L.latLngBounds(poly[0].map(([lng, lat]) => [lat, lng])));
  return {
    boxes,
    parts: geom.coordinates.map((rings, i) => ({ box: boxes[i], rings })),
    contains: (ll) => boxes.some((b) => b.contains(ll)) && inBorder(geom, ll),
    intersects: (b) => boxes.some((x) => b.intersects(x)),
  };
}
// a national layer's tiles cut to its border (options.parts): a server fills the part of a tile outside its country
// white (IGN beyond France), which would cover the next country's imagery and Sentinel-2's
function clipped(Base) {
  return Base.extend({
    createTile(coords, done) {
      const parts = this.options.parts;
      if (!parts) return Base.prototype.createTile.call(this, coords, done);
      const size = this.getTileSize();
      const canvas = L.DomUtil.create("canvas");
      canvas.width = size.x;
      canvas.height = size.y;
      // the border in the tile's pixels, now while the layer is on the map (it may be off once the image comes)
      const tile = this._tileCoordsToBounds(coords);
      const origin = coords.scaleBy(size);
      const rings = [];
      for (const p of parts)
        if (p.box.intersects(tile))
          for (const ring of p.rings) rings.push(ring.map(([lng, lat]) => this._map.project([lat, lng], coords.z).subtract(origin)));
      const img = new Image();
      let tries = 0;
      img.onerror = (e) => {
        // asked for again 1, 2 and 3 s later, as the plain tiles (the hook above), then left grey: the canvas has no
        // src to set again, so before, a national tile that failed once (IGN busy a moment) stayed grey
        if (++tries > TILE_RETRIES) return done(e, canvas);
        setTimeout(() => {
          if (canvas.isConnected) img.src = this.getTileUrl(coords); // not when the tile left the map meanwhile
        }, 1000 * tries);
      };
      img.onload = () => {
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, size.x, size.y);
        ctx.globalCompositeOperation = "destination-in"; // keep the image inside the border only
        ctx.beginPath();
        for (const ring of rings) ring.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y)));
        ctx.fill("evenodd");
        done(null, canvas);
      };
      img.src = this.getTileUrl(coords);
      return canvas;
    },
  });
}
const ClippedTiles = clipped(L.TileLayer);
const ClippedWms = clipped(L.TileLayer.WMS);
// a background's tile layer by how its server numbers tiles (registry.MapLayer.scheme)
function nationalLayer(n, opts) {
  if (n.scheme === "wms")
    return new ClippedWms(n.url, { ...opts, layers: n.layer, format: "image/jpeg", version: "1.3.0" });
  if (n.scheme === "nrw") // zoom counted from 5, two digits
    return new ClippedTiles(n.url.replace("{z}", "{zz}"), { ...opts, zz: (d) => String(d.z - 5).padStart(2, "0") });
  return new ClippedTiles(n.url, { ...opts, tms: n.scheme === "tms" });
}
// the imagery backgrounds the app gives (pywebviewready): Sentinel-2, and each country's own over it in its area
async function addBackgrounds() {
  const b = await window.pywebview.api.backgrounds();
  if (!b || b.error) return;
  const sat = b.satellite;
  bases["Aerial / satellite"].addLayer(
    L.tileLayer(sat.url, {
      minZoom: sat.min_zoom,
      maxNativeZoom: sat.native_zoom, // about 10 m per pixel: Sentinel-2's own; closer, the tiles are enlarged
      maxZoom: MAX_ZOOM,
      zIndex: 1,
      attribution: sat.attribution,
    }),
  );
  for (const n of b.national) {
    const area = nationalArea(n.envelope, n.border && b.borders[n.border]);
    const [west, south, east, north] = n.envelope;
    // tiles asked for only over the provider's envelope
    const opts = {
      maxNativeZoom: n.max_native_zoom,
      maxZoom: MAX_ZOOM,
      bounds: L.latLngBounds([south, west], [north, east]),
      attribution: n.attribution,
      parts: area.parts, // its tiles cut to the border
    };
    bases[n.name] = nationalLayer(n, opts);
    NATIONAL[n.name] = area;
    if (n.sharpest) {
      SHARPEST.push(n.name);
      OVER_SATELLITE.push([nationalLayer(n, { ...opts, zIndex: 2 }), area]);
    }
  }
  listNational();
}
const layers = {
  overview: L.layerGroup().addTo(map), // every visible stage as drawn
  osm: L.layerGroup(), // OSM surfaces of the selected stage
  route: L.layerGroup().addTo(map), // the selected stage's route by surface
  marks: L.layerGroup().addTo(map), // the selected stage's placemarks
  drawn: L.layerGroup(), // the selected stage's line as drawn (off by default)
  variant: L.layerGroup().addTo(map), // the variant picked in Route's list, with its start and finish (variants.js)
  side: L.layerGroup().addTo(map), // the selected stage's side roads (its sideRoads folder, or filled in from OSM)
};
const highlight = L.layerGroup().addTo(map); // the stretch a clicked warning is about (not a toggle)
const lineLayer = L.layerGroup().addTo(map); // the drawn line with its handles while it is edited
// its own pane, above the route lines (overlayPane 400) and below the markers (600): redrawn routes stay under it
map.createPane("lineEdit").style.zIndex = 450;
map.createPane("car").style.zIndex = 640; // where the car is (Pacenotes): over the calls' labels (markers, 600)
