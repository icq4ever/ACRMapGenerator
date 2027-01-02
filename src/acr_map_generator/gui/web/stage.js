"use strict";
// --- one stage ---
// keepView: the map stays where it is (a step change), else it shows the stage
async function selectStage(o, keepView = false) {
  checkServers([o.label]);
  edgeEdit.showFor(o); // its road's edges drawn (those of the stage before go)
  if (state.stepNo === STEP.notes) return notes.select(o, keepView);
  if (state.stepNo === STEP.replay) return replay.select(o, keepView);
  if (state.stepNo === STEP.menu) {
    // no map here: the table shows every stage and its variants (menu.js); Route's preview is asked for when Route
    // is open again (routeStale)
    if (state.stage !== o) {
      state.preview = null;
      state.routeStale = true;
    }
    state.stage = o;
    return markSelected();
  }
  if (state.stepNo === STEP.install) {
    // no map here: the stage is picked for Install stage / Uninstall stage
    state.stage = o;
    markSelected();
    return inst.select(o);
  }
  if (onTerrainStep()) return terrain.select(o, keepView);
  if (state.stepNo === STEP.build) {
    state.preview = null;
    build.view = null;
    return build.select(o, keepView);
  }
  $("location-edit").hidden = true;
  if (state.edit && state.stage !== o) toggleEdit(false);
  if (state.lineEdit && state.stage !== o) toggleLine(false);
  if (isOn(() => edgeEdit.on) && state.stage !== o) edgeEdit.toggle(false);
  highlight.clearLayers();
  state.stage = o;
  state.preview = null;
  state.visible.add(o.label);
  const li = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (li) li.querySelector("input").checked = true;
  markSelected();
  layers.route.clearLayers();
  layers.drawn.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  layers.side.clearLayers();
  layers.variant.clearLayers();
  $("legend").hidden = true;
  drawOverview();
  drawStageMarks();
  if (!keepView) map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
  fillAllLidar();
  loadFetchChecks();
  await loadPreview();
}

// the stage being matched to OSM roads (its preview asked for), null when none is
let matching = null;
async function loadPreview() {
  const o = state.stage;
  matching = o;
  variants.load(o); // on the line as drawn: shown before its roads are in
  setStatus(t("route.status.matching", { stage: shown(o) }));
  $("stage-box").hidden = false;
  $("stage-title").textContent = shown(o);
  $("stage-place").value = placeOf(o);
  matchingMeta(o);
  $("errors").replaceChildren();
  pollLog(true);
  try {
    const p = await api("preview", o.label, state.opts);
    state.matched[o.label] = p.route;
    if (state.stage !== o) return; // another stage was chosen meanwhile
    state.preview = p;
    render(p);
    setStatus("");
    // side roads filled in from OSM (an edit to save), or the count of those the list lacks
    await outlineOf(o, p);
  } catch (e) {
    if (state.stage !== o) return;
    setStatus("");
    reportError(e.message);
    $("errors").replaceChildren(el("div", { textContent: e.message }));
  } finally {
    if (matching === o) matching = null;
    pollLog(false);
  }
}

// a warning or error; with a place along the route (from_km, to_km) it is a link that shows it on the map
function noteItem(tag, n) {
  const item = el(tag, { textContent: n.text });
  if (n.from_km != null) {
    const [from, to] = along.routeEnds(state.preview, n.from_km, n.to_km);
    // the place in the text itself counts from the line's first point
    item.textContent = n.text.replace(/[\d.]+-[\d.]+ km/, `${from} – ${to}`);
    item.classList.add("where");
    item.title =
      n.from_km === n.to_km ? t("route.note.showAt", { at: from }) : t("route.note.showFromTo", { from, to });
    item.onclick = () => {
      for (const x of document.querySelectorAll(".where.on")) x.classList.remove("on");
      item.classList.add("on");
      showStretch(n.from_km, n.to_km);
    };
  }
  return item;
}

function showStretch(a, b) {
  const p = state.preview;
  if (!p) return;
  highlight.clearLayers();
  const cum = cumulativeKm(p.route);
  const at = (k) => {
    let j = cum.findIndex((c) => c >= k);
    if (j < 0) j = cum.length - 1;
    return ll(p.route[j]);
  };
  if (b - a < 0.02) {
    // a point: a ring around it
    const c = at(a);
    L.circleMarker(c, { radius: 22, color: "#ff2fb4", weight: 4, fill: false, className: "pulse" }).addTo(highlight);
    map.setView(c, Math.max(map.getZoom(), 17));
    return;
  }
  const pts = p.route.filter((_, j) => cum[j] >= a && cum[j] <= b).map(ll);
  const line = [at(a), ...pts, at(b)];
  L.polyline(line, { color: "#ff2fb4", weight: 16, opacity: 0.45, lineCap: "round" }).addTo(highlight);
  L.polyline(line, { color: "#ff2fb4", weight: 3, opacity: 1, dashArray: "2 6" }).addTo(highlight);
  for (const c of [line[0], line[line.length - 1]]) {
    L.circleMarker(c, { radius: 6, color: "#fff", weight: 2, fillColor: "#ff2fb4", fillOpacity: 1 }).addTo(highlight);
  }
  map.fitBounds(L.latLngBounds(line).pad(0.35), { maxZoom: 18 });
}

// the stage's facts under its name: rows of [what (file, route, roads), its value]
function stageMeta(rows) {
  $("stage-meta").replaceChildren(
    ...rows.map(([k, v]) =>
      el("div", { className: "meta-row" }, el("span", { className: "k", textContent: t(`route.meta.${k}`) }), el("span", { className: k === "file" ? "mono" : "", textContent: v }))
    )
  );
}
// while the stage is matched to the roads (loadPreview)
const matchingMeta = (o) => stageMeta([["file", o.file], ["route", t("route.meta.matching")]]);

// Revert's label: a new stage is removed, one in the file goes back to it
function revertLabel() {
  $("revert").textContent = state.stage && state.stage.new ? t("route.revert.remove") : t("route.revert");
}

function render(p) {
  renderPanel(p);
  drawDetail(p);
  if (!$("toml-panel").hidden) showToml();
}

// the stage panel's text (Route): its facts, errors, surfaces, timing and warnings
function renderPanel(p) {
  $("stage-box").hidden = false;
  $("revert").hidden = !(state.stage && state.stage.edited);
  revertLabel();
  $("stage-title").textContent = shown(state.stage);
  $("stage-place").value = placeOf(state.stage);
  const timedKm = (() => {
    const s = p.marks.find((m) => m.timing === "start"), f = p.marks.find((m) => m.timing === "finish");
    return s && f ? km(f.km - s.km) : null;
  })();
  stageMeta([
    ["file", `${p.file} ${state.stage.exists ? t("route.meta.exists") : t("route.meta.new")}`],
    ["route", timedKm ? t("route.meta.routeTimed", { length: km(p.route_km), timed: timedKm }) : km(p.route_km)],
    ["roads", p.roads.join(", ") || t("route.meta.noRoads")],
  ]);
  $("errors").replaceChildren(...p.errors.map((n) => noteItem("div", n)));

  const sp = p.surfaces;
  const from = {
    placemarks: "route.surfaces.fromPlacemarks",
    "--surface": "route.surfaces.one",
    OSM: "route.surfaces.fromOsm",
  };
  $("surface-source").textContent = from[sp.source] ? t(from[sp.source]) : sp.source;
  $("gravel").disabled = sp.source !== "OSM";
  $("osm-to-marks").hidden = sp.source !== "OSM";
  const items = [{ km: 0, surface: sp.start, note: sp.start_note }, ...sp.changes];
  $("surface-list").replaceChildren(
    ...items.map((c) =>
      el(
        "li",
        { title: osmNote(c) },
        el("span", { className: "km", textContent: along.routeNum(p, c.km) }),
        treeBadge({ surface: c.surface }),
        el("span", { textContent: c.surface })
      )
    )
  );

  const timed = p.marks.filter((m) => m.timing);
  const tnums = splitNumbers(timed);
  $("marks").replaceChildren(
    ...(timed.length
      ? timed.map((m, i) =>
          el(
            "li",
            {},
            el("span", { className: "km", textContent: along.routeNum(p, m.km) }),
            treeBadge(m, tnums[i]),
            el("span", { textContent: m.timing + (m.name !== m.timing ? ` (${m.name})` : "") })
          )
        )
      : [el("li", { className: "muted", textContent: t("route.timing.none") })])
  );
  $("warnings-box").hidden = !p.warnings.length;
  $("warnings").replaceChildren(...p.warnings.map((n) => noteItem("li", n)));
}

onLanguage(revertLabel);
// another language (Settings): the stage panel and what the stage drew on the map, in it (no new matching)
onLanguage(() => {
  if (state.stepNo !== STEP.route || !state.stage || $("stage-box").hidden) return;
  if (state.preview) {
    renderPanel(state.preview);
    drawDetail(state.preview, true);
  } else if (matching === state.stage) matchingMeta(state.stage);
  if (state.lineEdit) drawLineHandles();
});

// relabel: only the text redrawn (another language), nothing fetched again
function drawDetail(p, relabel = false) {
  layers.route.clearLayers();
  layers.drawn.clearLayers();
  layers.marks.clearLayers();
  layers.osm.clearLayers();
  layers.side.clearLayers();
  drawOverview(); // the other stages, dimmed

  const cum = cumulativeKm(p.route);
  const osmCuts = [{ km: 0, surface: p.osm_surfaces.start }, ...p.osm_surfaces.changes];
  osmCuts.forEach((c, i) => {
    const end = i + 1 < osmCuts.length ? osmCuts[i + 1].km : Infinity;
    const pts = p.route.filter((_, j) => cum[j] >= c.km - 0.002 && cum[j] <= end + 0.002).map(ll);
    if (pts.length > 1) L.polyline(pts, { color: surfaceColor(c.surface), weight: 14, opacity: 0.35 }).addTo(layers.osm);
  });

  // a white casing under every stretch, so the colours read on any background
  for (const seg of p.segments) {
    const run = seg.style === "runup" || seg.style === "runout";
    const casing = run ? "#ffffff" : casingFor(surfaceColor(seg.style));
    L.polyline(seg.coords.map(ll), { color: casing, weight: run ? 6 : 9, opacity: 0.9, interactive: false }).addTo(layers.route);
  }
  for (const seg of p.segments) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), {
      color: run ? RUN_COLOR : surfaceColor(seg.style),
      weight: run ? 4 : 6,
      dashArray: run ? "6 6" : null,
      opacity: 1,
    }).addTo(layers.route);
  }
  // the line as drawn (or as edited), for comparing with the route on the roads
  L.polyline(state.stage.trace.map(ll), { color: "#d93025", weight: 2, dashArray: "3 6", interactive: false }).addTo(layers.drawn);

  const hover = L.polyline(p.route.map(ll), { weight: 18, opacity: 0 }).addTo(layers.route);
  hover.bindTooltip("", { sticky: true });
  hover.on("mousemove", (e) => {
    let best = 0,
      bd = Infinity;
    for (let j = 0; j < p.route.length; j++) {
      const d = map.distance(e.latlng, ll(p.route[j]));
      if (d < bd) {
        bd = d;
        best = j;
      }
    }
    hover.setTooltipContent(`${along.routeText(p, cum[best])} · ${roadAt(p.road_runs, cum[best])}`);
  });

  drawStageMarks();
  drawSideRoads(p);
  drawLegend(p, relabel);
}
