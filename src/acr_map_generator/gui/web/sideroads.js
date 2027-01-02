"use strict";
// --- side roads: the stage folder's sideRoads sub-folder (filled in from OSM until the file has one) ---
const SIDE_COLOR = "#ff8a3d";
// where the side roads come from (file, osm, edited), said (in the language chosen: when drawn)
const sideSource = (source) => (["file", "osm", "edited"].includes(source) ? t(`route.side.source.${source}`) : source);
// the tree's stage again when its preview says otherwise
async function outlineOf(o, p) {
  if (p.edited !== o.edited || !p.side_roads !== !o.side_roads || p.side_missing !== o.side_missing) await refreshOutline(o);
}
// what the list lacks, said when a change of the line made it grow: before the change, then once its preview is read
// (the count is not known in between, a second change included)
function keepMissing(o) {
  if (o.side_missing != null) o.lacked = o.side_missing;
}
function sayMissing(o) {
  if (state.stage === o && o.lacked != null && o.side_missing > o.lacked)
    setStatus(t("route.side.missing", { stage: shown(o), count: o.side_missing }));
}
function drawSideRoads(p) {
  layers.side.clearLayers();
  const sr = p && p.side_roads;
  if (!sr) return;
  (sr.zones || []).forEach((z, i) => {
    const poly = L.polygon(z.coords.map(ll), { color: SIDE_COLOR, weight: 2, dashArray: "6 4", fillOpacity: 0.07 })
      .bindTooltip(t("route.side.zoneLabel", { length: z.length_m }), { permanent: true, direction: "center", className: "zone-label" })
      .addTo(layers.side);
    poly.on("click", () => editZoneLength(i));
    poly.on("contextmenu", (e) => {
      L.DomEvent.stop(e);
      removeZone(i);
    });
  });
  sr.roads.forEach((r, i) => {
    const pts = r.coords.map(ll);
    const len = cumulativeKm(r.coords).at(-1) * 1000;
    const tip = `${t("route.side.tip", { name: r.name || t("route.side.noName"), surface: r.surface || t("route.side.noSurface"), length: len.toFixed(0), source: sideSource(sr.source) })}<br><b>${t("route.side.tipRemove")}</b>`;
    const sel = sideSelected() === i;
    // the selected one: a white glow under it, wider, until another is chosen
    if (sel) L.polyline(pts, { color: "#ffffff", weight: 16, opacity: 0.85, interactive: false }).addTo(layers.side);
    // an orange casing (a side road), its surface's colour inside
    L.polyline(pts, { color: SIDE_COLOR, weight: sel ? 9 : 7, opacity: 0.9, interactive: false }).addTo(layers.side);
    const line = L.polyline(pts, { color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: sel ? 5 : 3.5, opacity: 1 })
      .bindTooltip(tip, { sticky: true })
      .addTo(layers.side);
    line.on("click", (e) => {
      if (sideDraw.on) return; // drawing: the click is a point (the map takes it)
      L.DomEvent.stop(e);
      sideRoadPopup(e.latlng, i);
    });
    line.on("contextmenu", (e) => {
      L.DomEvent.stop(e);
      removeSideRoad(i);
    });
    L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: SIDE_COLOR, fillOpacity: 1, interactive: false }).addTo(layers.side);
  });
}
// the side roads drawn again after a change: on Route's map, or over Build's view (its junctions layer)
function redrawSideRoads(p, legend = true) {
  if (state.stepNo === STEP.build) return redrawJunctions();
  drawSideRoads(p);
  if (legend) drawLegend(p);
}

// the side road chosen in the tree or on the map: it stays marked on both until another is chosen
let sideSel = null; // {label, i}
function sideSelected() {
  return sideSel && state.stage && sideSel.label === state.stage.label ? sideSel.i : -1;
}
// the choice dropped (a click on the map elsewhere, Esc): nothing marked on the map or in the tree
function clearSideSelection() {
  if (!sideSel) return;
  sideSel = null;
  for (const n of document.querySelectorAll("#tree .node[data-side].sel")) n.classList.remove("sel");
  map.closePopup();
  if (state.preview) redrawSideRoads(state.preview, false);
}
map.on("click", () => {
  // a click on a side road stops before it gets here; while a tool takes clicks, the choice stays
  if (zone.on || sideDraw.on || state.edit || state.lineEdit || measure.on || drawing.on || isOn(() => edgeEdit.on)) return;
  clearSideSelection();
});

function selectSideRoad(i, zoom) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p || !p.side_roads || !p.side_roads.roads[i]) return;
  sideSel = { label: o.label, i };
  redrawSideRoads(p, false);
  const li = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (li) {
    // the stage and its sideRoads folder opened, so the row shows
    if (li.classList.contains("collapsed")) {
      li.classList.remove("collapsed");
      li.querySelector(".twisty").textContent = "▼";
    }
    const folder = li.querySelector(".node[data-side]")?.closest("ul")?.parentElement;
    if (folder && folder.classList.contains("collapsed")) {
      folder.classList.remove("collapsed");
      sideOpen.add(o.label);
      const tw = folder.querySelector(".twisty");
      if (tw) tw.textContent = "▼";
    }
    for (const n of li.querySelectorAll(".node[data-side]")) n.classList.toggle("sel", Number(n.dataset.side) === i);
    const n = li.querySelector(`.node[data-side="${i}"]`);
    if (n) n.scrollIntoView({ block: "nearest" });
  }
  if (zoom) map.fitBounds(L.latLngBounds(p.side_roads.roads[i].coords.map(ll)).pad(1.5), { maxZoom: 18 });
}

// a click on a side road on the map: every side road under the pointer (a fork, a shared stretch), each with its
// settings (surface, length, remove), in a popup there; the one clicked is chosen in the tree too
function sideRoadPopup(latlng, hit) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p || !p.side_roads) return;
  const at = map.latLngToLayerPoint(latlng);
  const near = p.side_roads.roads
    .map((r, i) => {
      const pts = r.coords.map((c) => map.latLngToLayerPoint(ll(c)));
      let d = Infinity;
      for (let k = 1; k < pts.length; k++) d = Math.min(d, L.LineUtil.pointToSegmentDistance(at, pts[k - 1], pts[k]));
      return { i, d };
    })
    .filter((x) => x.d <= 10 || x.i === hit)
    .map((x) => x.i);
  selectSideRoad(hit, false);
  const box = el("div", { className: "side-popup" });
  box.append(el("div", { className: "muted", textContent: near.length > 1 ? t("route.side.here", { count: near.length }) : t("route.side.one") }));
  for (const i of near) {
    const r = p.side_roads.roads[i];
    const m = cumulativeKm(r.coords).at(-1) * 1000;
    const pick = el("select", { title: t("route.side.surface.title") }, el("option", { value: "", textContent: t("route.side.surface") }));
    for (const s of (state.info && state.info.surfaces) || []) pick.append(el("option", { value: s.name, textContent: surfaceLabel(s.name), selected: r.surface === s.name }));
    // after a change the popup opens again in the same place, on what is there now
    const again = () => {
      const q = state.preview && state.preview.side_roads;
      if (!q || !q.roads.length) return map.closePopup();
      const at2 = map.latLngToLayerPoint(latlng);
      let best = 0,
        bd = Infinity;
      q.roads.forEach((r2, k) => {
        const pts = r2.coords.map((c) => map.latLngToLayerPoint(ll(c)));
        for (let j = 1; j < pts.length; j++) {
          const d = L.LineUtil.pointToSegmentDistance(at2, pts[j - 1], pts[j]);
          if (d < bd) [bd, best] = [d, k];
        }
      });
      sideRoadPopup(latlng, best);
    };
    pick.onchange = async () => {
      await setSideRoadSurface(i, pick.value);
      again();
    };
    const len = el("input", { type: "number", min: 1, max: 2000, step: 10, value: Math.round(m), title: t("route.side.length.title") });
    len.onchange = async () => {
      const v = parseFloat(len.value);
      if (v >= 1 && v <= 2000) {
        await sideCall("set_side_road_length", i, v);
        again();
      }
    };
    const del = el("button", { className: "danger", textContent: t("route.side.remove"), title: t("route.side.remove.title") });
    del.onclick = async () => {
      await removeSideRoad(i);
      again();
    };
    const name = el("a", { href: "#", className: i === hit ? "sel" : "", textContent: r.name || t("route.side.noName"), title: t("route.side.choose.title") });
    name.onclick = (e) => {
      e.preventDefault();
      selectSideRoad(i, false);
      for (const a of box.querySelectorAll("a")) a.classList.toggle("sel", a === name);
    };
    box.append(el("div", { className: "side-popup-row" }, name, pick, el("span", {}, len, " m"), del));
  }
  L.DomEvent.disableClickPropagation(box);
  L.popup({ closeButton: true, autoPan: true, maxWidth: 520 }).setLatLng(latlng).setContent(box).openOn(map);
}

// a side road's length in the tree: typed, it is traced again along OSM (a hand-drawn one is only cut)
function lengthBox(o, i, m) {
  const box = el("input", { type: "number", className: "side-length", min: 1, max: 2000, step: 10, value: Math.round(m), title: t("route.side.length.title") });
  box.onclick = (e) => e.stopPropagation();
  box.onchange = () => {
    const v = parseFloat(box.value);
    if (state.stage !== o) return setStatus(t("route.side.selectToChange", { stage: shown(o) }));
    if (v >= 1 && v <= 2000) sideCall("set_side_road_length", i, v);
  };
  return el("span", { className: "info" }, box, " m");
}

// +OSM: the side roads OSM has that the list lacks (a branch not followed before), added; the rest kept
function addOsmButton(o) {
  const lacks = o.side_missing || 0;
  const b = el("button", {
    className: "side-add",
    textContent: lacks ? `+OSM (${lacks})` : "+OSM",
    title: t("route.side.addOsm.title") + (lacks ? `\n${t("route.side.missing", { stage: shown(o), count: lacks })}` : ""),
  });
  b.onclick = async (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(t("route.side.selectFirst", { stage: shown(o) }));
    try {
      const before = state.preview && state.preview.side_roads;
      const r = await api("add_missing_side_roads", o.label);
      setStatus(r.added ? t("route.side.added", { stage: shown(o), count: r.added }) : t("route.side.noneMissing", { stage: shown(o) }));
      if (r.added) {
        if (before) pushUndo(o, { side: JSON.parse(JSON.stringify({ roads: before.roads, zones: before.zones || [] })) });
        await sideCall("set_side_zones", (before && before.zones) || [], { remember: false });
      }
    } catch (err) {
      reportError(err.message);
    }
  };
  return b;
}

// +Draw: a side road by hand (as the A key)
function drawButton(o) {
  const b = el("button", { className: "side-add", textContent: t("route.side.draw"), title: t("route.side.draw.title") });
  b.onclick = (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(t("route.side.selectFirst", { stage: shown(o) }));
    sideDraw.start();
  };
  return b;
}

// Refill: the folder filled again from OSM (zones kept), after the rules changed or edits went wrong
function refillButton(o) {
  const b = el("button", { className: "side-add", textContent: t("route.side.refill"), title: t("route.side.refill.title") });
  b.onclick = async (e) => {
    e.stopPropagation();
    if (state.stage !== o) return setStatus(t("route.side.selectFirst", { stage: shown(o) }));
    if (!confirm(t("route.side.refill.confirm", { stage: shown(o) }))) return;
    try {
      rememberSide();
      const r = await api("refill_side_roads", o.label);
      sideSel = null;
      await sideCall("set_side_zones", (state.preview.side_roads && state.preview.side_roads.zones) || [], { remember: false });
      setStatus(t("route.side.refilled", { stage: shown(o), count: r.count }));
    } catch (err) {
      reportError(err.message);
    }
  };
  return b;
}

// the stage's sideRoads folder in the tree: opens like a folder, one item per side road (click: show it on the map;
// right-click: remove it). Which stages have it open is kept while the tree is redrawn.
const sideOpen = new Set();
function sideRoadsNode(o) {
  const sr = o.side_roads;
  const li = el("li", { className: sideOpen.has(o.label) ? "side-roads" : "side-roads collapsed" });
  const twisty = el("span", { className: "twisty", textContent: sideOpen.has(o.label) ? "▼" : "▶" });
  const head = el(
    "div",
    { className: "node", title: `sideRoads: ${sideSource(sr.source)}` },
    twisty,
    el("span", { className: "icon", textContent: "📁" }),
    el("span", { className: "name", textContent: `sideRoads · ${sr.roads.length}` }),
    el("span", { className: "info", textContent: sr.source === "file" ? "" : sr.source === "osm" ? t("route.side.info.osm") : t("route.side.info.edited") }),
    addOsmButton(o),
    refillButton(o),
    drawButton(o)
  );
  const toggle = () => {
    li.classList.toggle("collapsed");
    const open = !li.classList.contains("collapsed");
    open ? sideOpen.add(o.label) : sideOpen.delete(o.label);
    twisty.textContent = open ? "▼" : "▶";
  };
  twisty.onclick = (e) => {
    e.stopPropagation();
    toggle();
  };
  head.onclick = () => {
    toggle();
    const pts = sr.roads.flatMap((r) => r.coords.map(ll));
    if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.1));
  };
  li.append(head);
  const items = el("ul");
  (sr.zones || []).forEach((z, i) => {
    const node = el(
      "div",
      { className: "node", title: t("route.side.zone.title") },
      el("span", { className: "twisty" }),
      el("span", { className: "icon", textContent: "▱" }),
      el("span", { className: "name", textContent: t("route.side.zone", { length: z.length_m }) })
    );
    node.onclick = () => {
      map.fitBounds(L.latLngBounds(z.coords.map(ll)).pad(0.2));
      if (state.stage === o) editZoneLength(i);
    };
    node.oncontextmenu = (e) => {
      e.preventDefault();
      if (state.stage === o) removeZone(i);
    };
    items.append(el("li", {}, node));
  });
  sr.roads.forEach((r, i) => {
    const m = cumulativeKm(r.coords).at(-1) * 1000;
    // its surface: a choice in the tree (the last word of its name in the route file)
    const pick = el("select", { className: "side-surface", title: t("route.side.itsSurface.title") }, el("option", { value: "", textContent: t("route.side.surface") }));
    for (const s of (state.info && state.info.surfaces) || []) pick.append(el("option", { value: s.name, textContent: surfaceLabel(s.name), selected: r.surface === s.name }));
    pick.onclick = (e) => e.stopPropagation();
    pick.onchange = () => {
      if (state.stage === o) setSideRoadSurface(i, pick.value);
      else setStatus(t("route.side.selectToChange", { stage: shown(o) }));
    };
    const node = el(
      "div",
      { className: "node", title: t("route.side.node.title", { name: r.name || t("route.side.noName"), length: m.toFixed(0) }) },
      el("span", { className: "twisty" }),
      el("span", { className: "lineicon", style: `background:${r.surface ? surfaceColor(r.surface) : SIDE_COLOR}; outline: 2px solid ${SIDE_COLOR}` }),
      el("span", { className: "name", textContent: r.name || t("route.side.noName") }),
      pick,
      lengthBox(o, i, m)
    );
    node.dataset.side = i;
    if (sideSel && sideSel.label === o.label && sideSel.i === i) node.classList.add("sel");
    node.onclick = () => {
      if (state.stage !== o) return map.fitBounds(L.latLngBounds(r.coords.map(ll)).pad(1.5), { maxZoom: 18 });
      selectSideRoad(i, true);
    };
    node.oncontextmenu = (e) => {
      e.preventDefault();
      if (state.stage === o) removeSideRoad(i);
      else setStatus(t("route.side.selectToRemove", { stage: shown(o) }));
    };
    items.append(el("li", {}, node));
  });
  li.append(items);
  return li;
}
// another language (Settings): each stage's sideRoads folder made again, the rest of the tree kept (which stages are
// open; the folder's own state comes from sideOpen, the chosen road from sideSel)
onLanguage(() => {
  if (!state.file) return;
  for (const o of state.outlines) {
    const old = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"] li.side-roads`);
    if (old && o.side_roads) old.replaceWith(sideRoadsNode(o));
  }
});
// --- side-road zones: a polygon in which the side roads reach a given length (sideRoads folder, "150 m") ---
const zone = {
  on: false,
  pts: [],
  layer: L.layerGroup(),
  toggle() {
    this.on ? this.cancel() : this.start();
  },
  start() {
    if (!state.stage || !state.preview || !state.preview.side_roads) return start.stageFirst("route.zone.selectFirst");
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.toggle();
    this.on = true;
    this.pts = [];
    this.layer.addTo(map);
    $("map").style.cursor = "crosshair";
    setStatus(t("route.zone.hint"));
    updateTools();
  },
  add(latlng) {
    if (this.pts.length >= 3 && map.latLngToContainerPoint(this.pts[0]).distanceTo(map.latLngToContainerPoint(latlng)) < 12) return this.finish();
    this.pts.push(latlng);
    this.draw();
  },
  undo() {
    this.pts.pop();
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    if (this.pts.length > 1) L.polyline(this.pts, { color: SIDE_COLOR, weight: 2, dashArray: "6 4", interactive: false }).addTo(this.layer);
    this.pts.forEach((p, i) => L.circleMarker(p, { radius: i ? 3 : 5, color: SIDE_COLOR, weight: 2, fillOpacity: 1, interactive: false }).addTo(this.layer));
  },
  async finish() {
    if (this.pts.length < 3) return setStatus(t("route.zone.threeCorners"));
    const coords = this.pts.map((p) => [p.lng, p.lat]);
    this.cancel();
    const v = prompt(t("route.zone.length"), "150");
    const length = parseFloat(v);
    if (!v || !(length >= 1 && length <= 2000)) return;
    const zones = [...(state.preview.side_roads.zones || []), { length_m: length, coords }];
    await sideCall("set_side_zones", zones);
  },
  cancel() {
    this.on = false;
    this.pts = [];
    this.layer.clearLayers();
    map.removeLayer(this.layer);
    $("map").style.cursor = "";
    setStatus("");
    updateTools();
  },
};
map.on("click", (e) => zone.on && zone.add(e.latlng));

// --- a side road drawn by hand: it starts on the route or on a side road (snapped there), then its points ---
const sideDraw = {
  on: false,
  pts: [],
  layer: L.layerGroup(),
  rubber: null,
  toggle() {
    this.on ? this.cancel() : this.start();
  },
  start() {
    const p = state.preview;
    if (!state.stage || !p || !p.side_roads) return start.stageFirst("route.sideDraw.selectFirst");
    if (zone.on) zone.cancel();
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.toggle();
    if (state.stepNo === STEP.build && typeof build !== "undefined" && build.pinEdit) togglePins(false);
    this.on = true;
    this.pts = [];
    this.layer.addTo(map);
    $("map").style.cursor = "crosshair";
    setStatus(t("route.sideDraw.hint"));
    updateTools();
  },
  // the route and the side roads, as polylines of layer points, to snap the first point onto
  snap(latlng) {
    const p = state.preview;
    const at = map.latLngToLayerPoint(latlng);
    const lines = [p.route || [], ...p.side_roads.roads.map((r) => r.coords)];
    let best = null,
      bd = 25; // px
    for (const line of lines) {
      const pts = line.map((c) => map.latLngToLayerPoint(ll(c)));
      for (let k = 1; k < pts.length; k++) {
        const q = L.LineUtil.closestPointOnSegment(at, pts[k - 1], pts[k]);
        const d = q.distanceTo(at);
        if (d < bd) [bd, best] = [d, q];
      }
    }
    return best && map.layerPointToLatLng(best);
  },
  add(latlng) {
    if (!this.pts.length) {
      const s = this.snap(latlng);
      if (!s) return setStatus(t("route.sideDraw.startOn"));
      this.pts.push(s);
      setStatus(t("route.sideDraw.points"));
    } else {
      const last = this.pts[this.pts.length - 1];
      if (this.pts.length >= 2 && map.latLngToContainerPoint(last).distanceTo(map.latLngToContainerPoint(latlng)) < 10) return this.finish();
      this.pts.push(latlng);
    }
    this.draw();
  },
  undo() {
    this.pts.pop();
    this.draw();
  },
  draw() {
    this.layer.clearLayers();
    if (this.pts.length > 1) L.polyline(this.pts, { color: SIDE_COLOR, weight: 4, dashArray: "6 4", interactive: false }).addTo(this.layer);
    this.pts.forEach((p, i) => L.circleMarker(p, { radius: i ? 3 : 5, color: SIDE_COLOR, weight: 2, fillOpacity: 1, interactive: false }).addTo(this.layer));
    this.rubber = null;
  },
  move(latlng) {
    if (!this.on || !this.pts.length) return;
    if (!this.rubber) this.rubber = L.polyline([], { color: SIDE_COLOR, weight: 2, dashArray: "2 6", interactive: false }).addTo(this.layer);
    this.rubber.setLatLngs([this.pts[this.pts.length - 1], latlng]);
  },
  async finish() {
    if (this.pts.length < 2) return setStatus(t("route.sideDraw.twoPoints"));
    const coords = this.pts.map((p) => [p.lng, p.lat]);
    const end = this.pts[this.pts.length - 1];
    this.cancel();
    const name = (prompt(t("route.sideDraw.name"), "") || "").trim();
    const p = state.preview;
    if (!p || !p.side_roads) return;
    await setSideRoads([...p.side_roads.roads, { name, surface: "", coords }]);
    const i = state.preview.side_roads.roads.length - 1;
    sideRoadPopup(end, i); // its surface and length, at once
    setStatus(t("route.sideDraw.added", { stage: shown(state.stage) }));
  },
  cancel() {
    this.on = false;
    this.pts = [];
    this.rubber = null;
    this.layer.clearLayers();
    map.removeLayer(this.layer);
    $("map").style.cursor = "";
    setStatus("");
    updateTools();
  },
};
map.on("click", (e) => sideDraw.on && sideDraw.add(e.latlng));
map.on("mousemove", (e) => sideDraw.move(e.latlng));
async function editZoneLength(i) {
  const z = state.preview.side_roads.zones[i];
  const v = prompt(t("route.zone.length"), String(z.length_m));
  const length = parseFloat(v);
  if (!v || !(length >= 1 && length <= 2000)) return;
  await sideCall("set_side_zones", state.preview.side_roads.zones.map((x, j) => (j === i ? { ...x, length_m: length } : x)));
}
async function removeZone(i) {
  if (!confirm(t("route.zone.remove"))) return;
  await sideCall("set_side_zones", state.preview.side_roads.zones.filter((_, j) => j !== i));
}
// the side roads and zones as they are, kept for Ctrl+Z before a change
function rememberSide() {
  const o = state.stage,
    sr = state.preview && state.preview.side_roads;
  if (!o || !sr) return;
  const copy = JSON.parse(JSON.stringify({ roads: sr.roads, zones: sr.zones || [] }));
  pushUndo(o, { side: copy });
}
async function restoreSide(o, side) {
  if (state.stage !== o) return;
  sideSel = null;
  await sideCall("restore_side_roads", side.roads, side.zones, { remember: false });
  setStatus(t("route.side.restored", { stage: shown(o) }));
}
// a side-road change in the session, then the stage drawn again from it (an options object last: {remember})
async function sideCall(fn, ...args) {
  const o = state.stage;
  if (!o) return;
  const opts = args.length && args[args.length - 1] && typeof args[args.length - 1] === "object" && "remember" in args[args.length - 1] ? args.pop() : {};
  if (opts.remember !== false) rememberSide();
  try {
    await api(fn, o.label, ...args);
    const p = await api("preview", o.label, state.opts);
    if (state.stage !== o) return;
    state.preview = p;
    redrawSideRoads(p);
    await refreshOutline(o);
  } catch (e) {
    reportError(e.message);
  }
}
async function removeSideRoad(i) {
  const p = state.preview;
  if (!p || !p.side_roads) return;
  if (sideSel && state.stage && sideSel.label === state.stage.label) {
    if (sideSel.i === i) sideSel = null;
    else if (sideSel.i > i) sideSel = { ...sideSel, i: sideSel.i - 1 };
  }
  await setSideRoads(p.side_roads.roads.filter((_, j) => j !== i));
}
async function setSideRoadSurface(i, surface) {
  const p = state.preview;
  if (!p || !p.side_roads) return;
  await setSideRoads(p.side_roads.roads.map((r, j) => (j === i ? { ...r, surface } : r)));
}
async function setSideRoads(roads) {
  const o = state.stage,
    p = state.preview;
  if (!o || !p) return;
  rememberSide();
  try {
    await api("set_side_roads", o.label, roads);
  } catch (e) {
    reportError(e.message);
    return;
  }
  p.side_roads = { ...p.side_roads, source: "edited", roads }; // its zones stay
  redrawSideRoads(p);
  await refreshOutline(o);
}

// relabel: only the text redrawn (another language), so the stage's road edges are not fetched again
function drawLegend(p, relabel = false) {
  const names = [...new Set(p.segments.map((s) => s.style))];
  const cover = landCover.rows(); // the land cover view's, while it shows (map_tools.js)
  $("legend").replaceChildren(
    ...cover,
    ...(cover.length ? [el("div", { className: "legend-sep" })] : []),
    ...names.map((n) => {
      const run = n === "runup" || n === "runout";
      return el(
        "div",
        {},
        el("span", { className: "swatch", style: `background:${run ? RUN_COLOR : surfaceColor(n)}` }),
        el("span", { textContent: n === "runup" ? t("route.legend.runup") : n === "runout" ? t("route.legend.runout") : n })
      );
    })
  );
  const sr = p.side_roads;
  if (sr) {
    // a toggle: the side roads shown or hidden on the map (kept)
    const box = el("input", { type: "checkbox", checked: view.sideRoads !== false });
    box.onchange = () => {
      view.sideRoads = box.checked;
      saveView();
      box.checked && routeOn.value ? layers.side.addTo(map) : map.removeLayer(layers.side);
    };
    $("legend").append(
      el("div", { className: "legend-sep" }),
      el(
        "label",
        { className: "legend-toggle", title: t("route.legend.side.title", { source: sideSource(sr.source) }) },
        box,
        el("span", { className: "swatch", style: `background:${SIDE_COLOR}` }),
        el("span", { textContent: t(sr.source === "file" ? "route.legend.side" : sr.source === "osm" ? "route.legend.side.osm" : "route.legend.side.edited", { n: sr.roads.length }) })
      )
    );
    if (view.sideRoads === false) map.removeLayer(layers.side);
  }
  $("legend").append(el("div", { className: "legend-sep" }), edgesToggle(t("route.legend.edges"), EDGE_COLOURS[2]));
  if (state.stage && !relabel) edgeEdit.showFor(state.stage); // however the stage was selected (a project opened, a step)
  $("legend").hidden = false;
}

async function showToml() {
  if (!state.preview) return;
  $("toml-panel").hidden = false;
  $("toml-name").textContent = state.preview.file;
  $("toml").textContent = "…";
  try {
    $("toml").textContent = (await api("stage_text", state.stage.label, state.opts)).text;
  } catch (e) {
    $("toml").textContent = e.message;
  }
}
