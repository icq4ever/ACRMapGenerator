"use strict";
// --- the map legend's boxes (#280): the same six, in this order and look, in Terrain, Props, Pacenotes and Build:
// side roads, trees and buildings, surfaces, road edges drawn, along the road, rally items. Each shows or hides what it
// names on the map; one with nothing to show stays out. One setting each (view[...], kept), shared by the four steps
// and the 3D view: what is off in one is off in the others. What a step does not draw itself (it is changed in another
// step) is drawn here, read only: the props along the road and the rally items in Pacenotes and Build, the rally items
// in Terrain, the side roads in Pacenotes. Props has one more: the stage's start, finish and stop. Build's legend keeps its own rows (the road, its views'): the boxes go under
// them, its side roads' row (Build edits them) the first box.

const BOX_KEYS = { side: "mapSideRoads", scenery: "mapScenery", surfaces: "mapSurfaces", edges: "roadEdges", props: "mapProps", rally: "mapRally", timing: "mapTiming" };
// one step's settings in an older app, carried over (the props along the road were off in Pacenotes only: not those)
for (const [k, old] of [
  ["mapSideRoads", "terrainSideRoads"],
  ["mapSurfaces", "noteSurfaces"],
  ["mapRally", "notesRally"],
])
  if (view[k] === undefined && view[old] !== undefined) view[k] = view[old];
// each shown unless turned off
const boxOn = (name) => view[BOX_KEYS[name]] !== false;

map.createPane("boxes").style.zIndex = 450; // above the lines (overlay 400), under the markers and labels (600)
const boxes = {
  layer: L.layerGroup().addTo(map),
  label: null, // the stage the views below are of
  props: null, // roadside_view, built
  rally: null, // rally_view, enabled with objects
};
const onBoxStep = (n = state.stepNo) => onTerrainStep(n) || n === STEP.notes || n === STEP.replay || n === STEP.build;

// the stage's props and rally items as saved (Props changes them: read again on each step's stage), and the side roads
// in Pacenotes (Route's preview: Terrain and Build read it themselves)
boxes.load = async function (o) {
  if (boxes.label !== o.label) Object.assign(boxes, { label: o.label, props: null, rally: null });
  boxes.draw();
  // in Pacenotes and Build, the rally items of the variant picked (the list under the stage), with those of every drive (#530)
  const step = state.stepNo;
  const drive = boxes.byDrive(step) ? variants.name() : null;
  const [v, d] = await Promise.all([api("roadside_view", o.label).catch(() => null), api("rally_view", o.label, drive).catch(() => null)]);
  if (state.stage !== o || state.stepNo !== step || (boxes.byDrive(step) ? variants.name() : null) !== drive) return; // asked again since
  boxes.props = v && v.built ? v : null;
  const any = d && [...(d.objects || []), ...(d.shared || []), ...(d.others || [])].length;
  boxes.rally = d && d.config && d.config.enabled && any ? d : null;
  if (terrain.sceneryFor !== o && onBoxStep()) terrain.loadScenery(o); // the trees and buildings' box (it calls boxes.legend)
  boxes.draw();
  boxes.legend();
  if (state.stepNo === STEP.notes && !(state.preview && state.preview.label === o.label)) {
    try {
      const p = await api("preview", o.label, state.opts);
      if (state.stage !== o || state.stepNo !== STEP.notes) return;
      state.preview = p;
      boxes.draw();
      boxes.legend();
    } catch (_) {} // its roads not matched (no route file yet): no side roads' box
  }
};

// what each box counts, as the step has it now
boxes.sideRoads = function () {
  const p = onTerrainStep() ? terrain.preview : state.preview;
  const o = state.stage;
  return o && p && p.label === o.label && p.side_roads && p.side_roads.roads.length ? p.side_roads.roads : null;
};
boxes.propRuns = function () {
  const v = onTerrainStep() && terrain.view && terrain.view.built && terrain.lookFor === state.stage ? terrain.view : boxes.label === (state.stage || {}).label ? boxes.props : null;
  return { v, runs: ((v && v.runs) || []).filter((r) => r.from_m !== null && !r.off_road && PART_KINDS.props.includes(r.kind)) };
};
boxes.rallyItems = function () {
  const o = state.stage;
  if (!o) return [];
  if (state.stepNo === STEP.props && rally.label === o.label && rally.data) return rally.on() ? rally.data.objects : [];
  return boxes.label === o.label && boxes.rally ? [...boxes.rally.objects, ...(boxes.rally.shared || [])] : [];
};
// the steps whose boxes show the variant picked: its own rally items, the rest faded (#530)
boxes.byDrive = (n = state.stepNo) => n === STEP.notes || n === STEP.replay || n === STEP.build;
// how much one is seen in Pacenotes and Build with a variant picked: its own and what every drive shares by its road,
// fully; the rest, the full stage's and the other variants' own, faded (#530)
boxes.seen = function (it) {
  const r = boxes.rally;
  const L_ = boxes.props && boxes.props.line;
  if (!boxes.byDrive() || !r || !r.drive || !L_) return 1;
  if ((r.others || []).includes(it)) return 0.3;
  if (!(r.shared || []).includes(it)) return 1;
  const [lon, lat] = it.line ? it.line[it.line.length >> 1] : it.at;
  return variants.insideAt(L_, lon, lat) ? 1 : 0.3;
};
// the start, finish and stop placemarks, in Props: the rally items stand around them; a variant's own while its rally
// items are shown (the list under the stage)
boxes.timing = function () {
  if (!state.stage || state.stepNo !== STEP.props) return [];
  const v = rally.driveShown();
  if (v) return ["start", "finish", "stop"].filter((n) => v.points[n]).map((n) => ({ timing: n, lon: v.points[n][0], lat: v.points[n][1], name: v.title }));
  return state.stage.marks.filter((m) => ["start", "finish", "stop"].includes(m.timing));
};
boxes.edgesDrawn = () => !!(state.stage && edgeEdit.label === state.stage.label && edgeEdit.drawn.some((e) => e.vertices));
boxes.surfacesShown = function () {
  const o = state.stage;
  if (!o) return false;
  if (onTerrainStep()) return !!(terrain.preview && terrain.preview.label === o.label && terrain.stretches().length);
  if (state.stepNo === STEP.notes) return !!(notes.view && notes.view.built && (notes.view.surfaces || []).length);
  if (state.stepNo === STEP.build) return !!(build.road.group && build.road.v && build.road.v.built && state.preview && state.preview.label === o.label && state.preview.segments);
  return false;
};

// --- the rows ---
function boxRow(name, swatch, text, title) {
  const box = el("input", { type: "checkbox", id: `legend-box-${name}`, checked: boxOn(name) });
  box.onchange = () => {
    view[BOX_KEYS[name]] = box.checked;
    saveView();
    boxes.apply(name);
  };
  return el("label", { className: "legend-toggle", title }, box, swatch, el("span", { textContent: text }));
}
const boxSwatch = (style) => el("span", { className: "swatch", style });

boxes.rows = function () {
  if (!state.stage || !onBoxStep()) return [];
  const rows = [];
  const sr = boxes.sideRoads();
  if (state.stepNo === STEP.build) {
    if (build.sideDrawn) rows.push(junctionRow(build.view)); // Build's own: it edits them
  } else if (sr) rows.push(boxRow("side", boxSwatch(`background:${SIDE_COLOR}`), t("map.box.side", { n: sr.length }), t("map.box.side.title")));
  rows.push(terrain.sceneryLegend());
  if (boxes.surfacesShown())
    rows.push(boxRow("surfaces", boxSwatch("background:linear-gradient(90deg,#fbc02d 50%,#8d6e63 50%)"), t("map.box.surfaces"), t("map.box.surfaces.title")));
  if (boxes.edgesDrawn()) rows.push(boxRow("edges", boxSwatch(`background:${EDGE_COLOURS[2]}`), t("map.box.edges"), t("map.box.edges.title")));
  if (boxes.timing().length) {
    const { start, finish } = TIMING_COLORS;
    rows.push(boxRow("timing", boxSwatch(`background:linear-gradient(90deg,${start} 50%,${finish} 50%)`), t("map.box.timing"), t("map.box.timing.title")));
  }
  const { runs } = boxes.propRuns();
  if (runs.length) {
    const metres = Math.round(runs.reduce((a, r) => a + (r.to_m - r.from_m), 0));
    const sw = boxSwatch(`background:${ROADSIDE.guardrail.color};border:1px solid ${ROADSIDE.guardrail.casing}`);
    rows.push(boxRow("props", sw, t("map.box.props", { n: runs.length, metres }), t("map.box.props.title")));
  }
  const items = boxes.rallyItems();
  if (items.length) {
    const sw = boxSwatch("background:repeating-linear-gradient(90deg,#d50000 0 4px,#fff 4px 8px);border:1px solid #888");
    rows.push(boxRow("rally", sw, t("map.box.rally", { n: items.length }), t("map.box.rally.title")));
  }
  return rows.filter(Boolean);
};

// the step's legend made again (a box's count or presence changed), and the 3D view's toggles with it
boxes.legend = function () {
  const n = state.stepNo;
  if (onTerrainStep(n)) terrain.legend();
  else if (n === STEP.notes) notes.legend();
  else if (n === STEP.replay) replay.legend();
  else if (n === STEP.build) fillLegend();
  boxes.label3d();
};
// the 3D view's toggles in the map's words and counts (the selected stage's; without one, their names alone)
boxes.label3d = function () {
  const text = (id, s) => {
    const sp = document.querySelector(`#${id} span`);
    if (sp) sp.textContent = s;
  };
  const on = state.stage && onBoxStep();
  const v = terrain.sceneryView;
  const nt = ((v && v.trees && v.trees.length) || 0) + planting.count(),
    nb = terrain.buildingCount(v);
  text("v3-scenery", on && nt + nb && terrain.sceneryFor === state.stage ? t("map.box.scenery", { trees: nt, buildings: nb }) : t("map.v3.scenery"));
  const { runs } = on ? boxes.propRuns() : { runs: [] };
  const metres = Math.round(runs.reduce((a, r) => a + (r.to_m - r.from_m), 0));
  text("v3-roadside", runs.length ? t("map.box.props", { n: runs.length, metres }) : t("map.v3.roadside"));
  const items = on ? boxes.rallyItems() : [];
  text("v3-rally", items.length ? t("map.box.rally", { n: items.length }) : t("map.v3.rally"));
};
onLanguage(() => boxes.label3d()); // after the page's own words (data-i18n)

// a box turned on or off: what it names drawn again or shown or hidden, in the step and the 3D view
boxes.apply = function (name) {
  const n = state.stepNo;
  if (name === "scenery") terrain.applyScenery();
  else if (name === "edges") edgeEdit.applyShown();
  else if (onTerrainStep(n)) terrain.draw(); // its side roads, surfaces, props; Props' rally items
  else if (n === STEP.notes && name === "surfaces") notes.draw(); // the map's, the list's and the timeline's
  else if (n === STEP.build && name === "surfaces") fillRoad();
  else if (n === STEP.build && name === "side") redrawJunctions();
  if (n === STEP.notes || n === STEP.replay || n === STEP.build || n === STEP.terrain) boxes.draw();
  if (typeof window.applyBoxes3d === "function") window.applyBoxes3d();
  boxes.legend(); // the same box in another row of the legend (Build's Stage IR road edges)
};

// --- what this file draws, read only ---
// Props' start, finish and stop: Route's badges, held up on a pin, as the signs of the rules stand on the very place
// and would hide them. The pin stands on the road's centre line, as a placemark may lie beside it. Only the badge takes the mouse, and a click on it goes on to the map, to put an item there
const PIN_PX = 30;
// the place on the line as drawn (the built one, else the route) nearest to a placemark, [lat, lon]; a placemark far from
// its line stays where it is
function onCentreLine(m) {
  const v = terrain.view;
  const line = v && v.built ? v.line.lat.map((la, i) => [la, v.line.lon[i]]) : (state.stage.trace || []).map(([lon, lat]) => [lat, lon]);
  const R = 6371008.8,
    k = Math.PI / 180,
    cos = Math.cos(m.lat * k);
  const pts = line.map(([lat, lon]) => L.point((lon - m.lon) * k * R * cos, (lat - m.lat) * k * R));
  const at = L.point(0, 0);
  let best = null,
    bd = FAR_MARK_M;
  for (let i = 1; i < pts.length; i++) {
    const q = L.LineUtil.closestPointOnSegment(at, pts[i - 1], pts[i]);
    const d = q.distanceTo(at);
    if (d < bd) (bd = d), (best = q);
  }
  return best ? [m.lat + best.y / (k * R), m.lon + best.x / (k * R * cos)] : [m.lat, m.lon];
}
boxes.drawTiming = function (layer) {
  if (!boxOn("timing")) return;
  for (const m of boxes.timing()) {
    const b = badgeSpec(m);
    const [w, h] = b.size;
    const html = `<div class="badge ${b.cls}" style="height:${h}px">${b.text}</div><i style="height:${PIN_PX}px"></i>`;
    L.marker(onCentreLine(m), {
      icon: L.divIcon({ className: "timing-pin", html, iconSize: [w, h + PIN_PX], iconAnchor: [w / 2, h + PIN_PX] }),
      zIndexOffset: 1000,
      bubblingMouseEvents: true,
      keyboard: false,
    })
      .bindTooltip(`${markTitle(m)}<br><span class="muted">${t("map.box.timing.changed")}</span>`, { direction: "top", offset: [0, -h - PIN_PX], className: "mark-label" })
      .addTo(layer);
  }
};
boxes.draw = function () {
  boxes.layer.clearLayers();
  const n = state.stepNo,
    o = state.stage;
  if (!o || boxes.label !== o.label || !onBoxStep(n)) return;
  const away = n === STEP.notes || n === STEP.replay || n === STEP.build; // not drawn by the step itself
  if (n === STEP.notes && boxOn("side")) {
    for (const r of boxes.sideRoads() || []) {
      const pts = r.coords.map(ll);
      L.polyline(pts, { pane: "boxes", color: SIDE_COLOR, weight: 7, opacity: 0.9, interactive: false }).addTo(boxes.layer);
      L.polyline(pts, { pane: "boxes", color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: 3.5, opacity: 1, bubblingMouseEvents: true })
        .bindTooltip(t("terrain.sideRoad.tip", { name: r.name || t("terrain.sideRoad.noName"), surface: r.surface || t("terrain.sideRoad.noSurface") }), { sticky: true })
        .addTo(boxes.layer);
    }
  }
  if (away && boxOn("props")) {
    const { v, runs } = boxes.propRuns();
    // Pacenotes and Build with a variant picked: those all outside its road faded (#530)
    const span = boxes.byDrive(n) && v && v.line ? variants.span(v.line) : null;
    for (const r of runs) {
      const kind = ROADSIDE[r.kind];
      const pts = terrain.offsetLineOf(v, r.kind, r.side, r.from_m, r.to_m, r.offset_m);
      if (span && (r.to_m < span.a || r.from_m > span.b)) {
        L.polyline(pts, { pane: "boxes", color: kind.casing, weight: 5, opacity: 0.3, interactive: false }).addTo(boxes.layer);
        L.polyline(pts, { pane: "boxes", color: terrain.colour(r), weight: 3, opacity: 0.35, interactive: false }).addTo(boxes.layer);
        continue;
      }
      const [from, to] = span ? variants.drivenPart(v.line, r.from_m, r.to_m) : [r.from_m, r.to_m];
      // what it is on hover; a click goes on to the map (bubbles), so the road under it still takes a new call
      L.polyline(pts, { pane: "boxes", color: kind.casing, weight: 6, opacity: 0.9, bubblingMouseEvents: true })
        .bindTooltip(
          `${t("pacenotes.props.run", { name: kind.name, side: sideName(r.side), from: km(from / 1000), to: km(to / 1000), metres: Math.round(r.to_m - r.from_m) })}<br><span class="muted">${t("pacenotes.changedInProps")}</span>`,
          { sticky: true }
        )
        .addTo(boxes.layer);
      L.polyline(pts, { pane: "boxes", color: terrain.colour(r), weight: 3, opacity: 1, interactive: false, ...terrain.dash(r) }).addTo(boxes.layer);
    }
  }
  // the rally items, as seen in Props but only to look at: their name on hover, a click goes on to the map
  if ((away || n === STEP.terrain) && boxOn("rally")) {
    const faded = boxes.byDrive(n) && boxes.rally ? boxes.rally.others || [] : [];
    for (const it of [...boxes.rallyItems(), ...faded]) {
      const tip = `${RALLY[it.kind] ? RALLY[it.kind].name : it.kind}<br><span class="muted">${t("pacenotes.changedInProps")}</span>`;
      const opacity = boxes.seen(it);
      if (opacity < 1) {
        // another drive's, or away from this one's road: seen, no tip
        if (it.line) for (const l of rally.lineLook(it, it.line.map((p) => [p[1], p[0]]), { pane: "boxes", opacity })) l.addTo(boxes.layer);
        else if (RALLY[it.kind]) L.marker([it.at[1], it.at[0]], { pane: "boxes", icon: rally.icon(it, false), opacity, interactive: false, keyboard: false }).addTo(boxes.layer);
        continue;
      }
      if (it.line) {
        const pts = it.line.map((p) => [p[1], p[0]]);
        const look = rally.lineLook(it, pts, { pane: "boxes", interactive: true, bubblingMouseEvents: true });
        for (const l of look) l.bindTooltip(tip, { sticky: true }).addTo(boxes.layer);
      } else if (RALLY[it.kind]) {
        L.marker([it.at[1], it.at[0]], { pane: "boxes", icon: rally.icon(it, false), keyboard: false, bubblingMouseEvents: true }).bindTooltip(tip, { sticky: true }).addTo(boxes.layer);
      }
    }
  }
};
// the rally items are drawn at their size where the zoom shows it (rally.icon): drawn again as it changes
map.on("zoomend", () => boxOn("rally") && boxes.layer.getLayers().length && boxes.draw());
