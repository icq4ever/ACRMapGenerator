// Build: run the build of a stage (or all) in the background, and show what it measured: the road (the
// stage's line coloured by surface, and its edges at the LiDAR width), the timing points on it, where the start really goes (the game
// needs a straight, level, wide enough stretch there), and the elevation profile. Uses the globals of app.js and the files loaded after it (map, state,
// api, el, ...).
"use strict";

const STEP_ICONS = { ok: "✓", stale: "●", missing: "○", "n/a": "–", running: "", built: "✓", skipped: "✓", failed: "✗" };
// a stage's build state in the tree (built, stale, changed, none, error), in the language chosen
const stateTitle = (st) => t(`build.state.${st}`);
// a step's state while it runs or after (running, built, skipped, failed, ok, stale, missing): the state's own word
// when there is no text for it
const stepWord = (st) => t(`build.step.${st}`, { defaultValue: st });
// a timing point's name (start, finish, stop; split with its number)
const timingName = (type, n) => t(`build.timing.${type}`, { n, defaultValue: type });

const build = {
  layer: L.layerGroup(),
  view: null, // built_view() of the selected stage
  states: {}, // stage label -> build_states() row
  job: null, // build_status() while a build runs
  verbs: {}, // stage label -> build, update or rebuild: what the job started here does to it
  timer: null,
  saved: [], // the Route step's overlays, hidden while this step shows
  cursor: null, // the map marker that follows the profile
  peek: null,
  show: "centreline", // or "ir": the Stage IR the build made
  ir: null, // ir_view() of the selected stage
};

const pct = (g) => `${g >= 0 ? "+" : ""}${(g * 100).toFixed(1)} %`;

// --- entering and leaving the step ---
build.enter = function () {
  // the Route step's map tools (route, marks, edit, line) do not apply here: B and D stay
  for (const id of ["tools-view", "tool-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("view-switch").hidden = false;
  $("route-views").hidden = true;
  layersControl.getContainer().classList.add("step2");
  state.routeStale = true;
  const step1 = [layers.route, layers.marks, layers.osm, layers.drawn, layers.side, layers.variant, ...Object.values(lidarLayers), highlight, lineLayer, measure.layer];
  build.saved = step1.filter((g) => map.hasLayer(g));
  build.saved.forEach((g) => map.removeLayer(g));
  build.layer.addTo(map);
  for (const id of ["stage-box", "location-edit", "toml-panel"]) $(id).hidden = true;
  $("legend").hidden = true;
  $("build-box").hidden = false;
  map.invalidateSize();
  refreshStates();
  if (state.stage) build.select(state.stage, true); // the map stays where it was in Route
  else showBuildNone();
};
build.leave = function () {
  for (const id of ["tools-view", "tool-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  togglePins(false);
  map.removeLayer(build.pinLayer);
  map.removeLayer(build.hl);
  $("view-note").hidden = true;
  $("view-switch").hidden = true;
  $("route-views").hidden = false;
  if (build.show === "3d") set3d(false);
  layersControl.getContainer().classList.remove("step2");
  map.removeLayer(build.layer);
  build.saved.forEach((g) => g.addTo(map));
  build.saved = [];
  fillAllLidar(); // the stage may have changed in Build
  $("build-box").hidden = true;
  $("profile").hidden = true;
  $("legend").hidden = true;
  for (const li of $("tree").querySelectorAll(".bstate")) li.textContent = "";
};

function showBuildNone() {
  togglePins(false);
  build.pinLayer.clearLayers();
  build.hl.clearLayers();
  $("view-note").hidden = true;
  $("build-checks").replaceChildren();
  if (build.show === "3d") set3d(true); // every stage
  build.view = null;
  build.layer.clearLayers();
  $("profile").hidden = true;
  $("legend").hidden = true;
  $("build-title").textContent = t("build.title");
  $("build-meta").replaceChildren(el("div", { className: "muted", textContent: t("build.none") }));
  build.ir = null;
  for (const id of ["build-steps", "build-result", "build-start", "build-errors", "build-ir", "build-roadside", "build-trees"]) $(id).replaceChildren();
  $("build-progress").hidden = !build.job || !build.job.running;
  updateBuildButtons();
}

// --- one stage ---
build.select = async function (o, keepView = false) {
  state.stage = o;
  markSelected();
  $("build-title").textContent = shown(o);
  $("build-meta").replaceChildren(el("div", { className: "muted", textContent: o.file }));
  updateBuildButtons();
  loadSidePreview(o);
  boxes.load(o); // the props and rally items the legend's boxes show
  renderRoadside(o);
  renderTreesOff(o);
  if (build.view && build.view.stage_id !== o.stage_id) build.view = build.ir = null; // another stage's: never drawn as this one's
  await loadBuilt(o, !keepView);
};

// the variant picked in the list under the stage (#530): its Stage IR, its road on the map, in the profile and in 3D;
// one build still makes the full stage and every variant
variants.onChange(({ picked }) => {
  if (state.stepNo !== STEP.build || !state.stage) return;
  if (picked) {
    build.ir = null; // the other drive's: never shown as this one's
    boxes.load(state.stage); // its own rally items, the rest faded
    loadBuilt(state.stage, false);
    if (build.show === "3d") set3d(true);
  } else if (build.view && build.view.stage_id === state.stage.stage_id) {
    // the list read again (another stage selected reads it before its own view is asked: that one's is drawn then)
    boxes.draw();
    renderResult(build.view);
    renderStart(build.view);
    if (build.show !== "3d") drawBuilt(build.view);
  }
});
// the variant picked in Build, or null: the full stage
function buildDrive() {
  return variants.chosen();
}
// i of the line's point nearest m along it (the line's m rise)
function lineIndex(L_, m) {
  let lo = 0,
    hi = L_.m.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (L_.m[mid] < m) lo = mid;
    else hi = mid;
  }
  return Math.abs(L_.m[hi] - m) < Math.abs(L_.m[lo] - m) ? hi : lo;
}

// what the build puts beside the road (Terrain, step 2, and Props, step 3): the kinds turned on, placed there or by the rules, the road's
// material; a link to change them
async function renderRoadside(o) {
  const box = $("build-roadside");
  box.replaceChildren();
  build.looks = null;
  let res;
  try {
    res = await api("looks");
  } catch (e) {
    return;
  }
  if (state.stage !== o || state.stepNo !== STEP.build || !res.stages[o.label]) return;
  build.looks = { o, res }; // kept: drawn again in another language without asking again
  drawRoadside();
}
function drawRoadside() {
  const { o, res } = build.looks || {};
  if (!o || state.stage !== o) return;
  const r = res.stages[o.label];
  const on = Object.values(ROADSIDE).filter((d) => r[d.key]);
  const kind = (d) => Object.keys(ROADSIDE).find((k) => ROADSIDE[k] === d);
  const names = on.map((d, i) => (i ? d.plural.toLowerCase() : d.plural));
  const list = names.length > 1 ? t("build.roadside.list", { items: names.slice(0, -1).join(", "), last: names[names.length - 1] }) : names[0];
  // what is on the map is built; an older stage file with kinds turned on and none placed: the rules at build
  const placed = r.placed ? Object.values(ROADSIDE).filter((d) => r.placed[kind(d)]) : [];
  let text;
  if (r.placed) text = placed.length ? t("build.roadside.placed", { list: placed.map((d) => `${d.plural}: ${r.placed[kind(d)]}`).join(" · ") }) : t("build.roadside.noneOnMap");
  else if (!on.length) text = t("build.roadside.none");
  else text = t("build.roadside.byRules", { list });
  // the road's look per surface kind the stage has (each stretch drawn with its kind's)
  const kinds = r.surfaces.length ? r.surfaces : Object.keys(r.road_look || {});
  const lookOf = (k) => (r.road_look && r.road_look[k] ? (res.road_looks[r.road_look[k]] || {})[k] : null);
  const fallback = t("build.roadside.builderDefault");
  const look = kinds.length ? kinds.map((k) => `${kinds.length > 1 ? `${k}: ` : ""}${lookOf(k) ? lookName(r.road_look[k], lookOf(k)[1]).split(":")[0] : fallback}`).join(" · ") : fallback;
  const go = el("button", { textContent: t("steps.terrain"), title: t("build.roadside.terrain.title") });
  go.onclick = () => setStep(STEP.terrain);
  const props = el("button", { textContent: t("steps.props"), title: t("build.roadside.props.title") });
  props.onclick = () => setStep(STEP.props);
  $("build-roadside").replaceChildren(
    el("div", { textContent: text }),
    el("div", { className: "muted", textContent: t("build.roadside.road", { look }) }),
    el("div", { className: "row tight" }, el("span", { className: "muted", textContent: t("build.roadside.seeIn") }), go, props)
  );
}

// the stage's data can place trees, and they are off (the default): said, or the bare stage looks like a fault (#731)
async function treesOff(label) {
  const s = await api("scenery", label).catch(() => null);
  return !!s && s.file && s.support.ok && s.support.trees && !(s.config.enabled && s.config.trees);
}
async function renderTreesOff(o) {
  const box = $("build-trees");
  box.replaceChildren();
  const off = await treesOff(o.label);
  if (state.stage !== o || state.stepNo !== STEP.build) return;
  if (!off) return box.replaceChildren(); // asked twice in a row: the last answer stands
  const go = el("button", { textContent: t("build.trees.go") });
  go.onclick = () => {
    terrain.seekScenery = true;
    setStep(STEP.terrain);
  };
  box.replaceChildren(el("div", { className: "muted", textContent: t("build.trees.off") }), el("div", { className: "row tight" }, go));
}
// after a Fetch: the same in the status line, unless something else has been said since
async function sayTreesOff(stageIds) {
  const said = $("status").textContent;
  const off = [];
  for (const o of state.outlines.filter((x) => stageIds.includes(x.stage_id))) if (await treesOff(o.label)) off.push(shown(o));
  if (off.length && $("status").textContent === said) setStatus(`${said} · ${t("build.trees.fetched", { stages: off.join(", ") })}`);
}

async function loadBuilt(o, fit) {
  const run = (build.asked = (build.asked || 0) + 1);
  const drive = variants.name() || null; // a variant picked: its Stage IR (#530)
  try {
    const [v, ir] = await Promise.all([api("built_view", o.label, state.opts), api("ir_view", o.label, null, drive)]);
    if (run !== build.asked || state.stage !== o || state.stepNo !== STEP.build) return; // asked again since
    build.view = v;
    build.ir = ir;
    renderIr(ir);
    renderBuilt(v, fit);
  } catch (e) {
    reportError(e.message);
    $("build-errors").replaceChildren(el("div", { textContent: e.message }));
  }
}

function renderBuilt(v, fit) {
  const o = state.stage;
  const meta = [v.no_file ? t("build.meta.noFile", { file: v.file }) : v.file];
  $("build-meta").replaceChildren(...meta.map((text) => el("div", { className: "muted", textContent: text })));
  if (lineNow(v)) $("build-meta").append(el("div", { className: "notice", textContent: t("build.meta.lineChanged") }));
  renderSteps(buildRows(v.status || []));
  renderResult(v);
  renderStart(v);
  drawOverview(); // the selected stage: drawn here when built, else as drawn
  drawBuilt(v);
  renderChecks(v);
  drawPins(v);
  viewNote(v);
  if (fit) {
    const pts = v.built ? v.line.lat.map((la, i) => [la, v.line.lon[i]]) : o.trace.map(ll);
    if (pts.length > 1) map.fitBounds(L.latLngBounds(pts).pad(0.08));
  }
}

// Build lists the build's own steps; the data steps (fetched in Route: pipeline.FETCH_STEPS, the same list) are one row,
// "data". A step that waits for its server is no reason to fetch
const FETCH_STEPS = ["terrain", "roads", "route", "reach", "side_candidates", "canopy", "junctions", "corridor", "pointcloud", "vista", "imagery", "landuse", "ground_classes", "centreline", "scenery", "tree_heights"];
function buildRows(rows) {
  const data = rows.filter((r) => FETCH_STEPS.includes(r.step) && r.state !== "n/a");
  const ok = data.every((r) => r.state === "ok" || r.waiting);
  const head = {
    step: "data",
    state: ok ? "ok" : data.every((r) => r.state === "missing") ? "missing" : "stale",
    reason: ok ? "" : t("build.data.reason"),
    doc: t("build.data.doc"),
  };
  return [head, ...rows.filter((r) => !FETCH_STEPS.includes(r.step))];
}

function renderSteps(rows, box = $("build-steps"), stageId = build.view && build.view.stage_id) {
  const job = build.job;
  const live = job && job.stage === stageId ? job.steps[job.stage] || {} : {};
  box.replaceChildren(
    ...rows.map((r) => {
      const now = live[r.step];
      const st = now || r.state;
      const icon = el("span", { className: `sicon s-${st}`, textContent: STEP_ICONS[st] ?? "" });
      const when = !now && r.seconds != null ? `${r.seconds} s` : now === "running" ? "…" : "";
      return el(
        "li",
        { title: `${r.doc}${r.reason && !now ? ` · ${r.reason}` : ""}` },
        icon,
        el("span", { className: "sname", textContent: r.step }),
        el("span", { className: "muted sreason", textContent: now ? stepWord(now) : r.state === "ok" ? "" : r.reason || stepWord(r.state) }),
        el("span", { className: "muted stime", textContent: when })
      );
    })
  );
}

function row(k, v) {
  return el("div", { className: "meta-row wide" }, el("span", { className: "k", textContent: k }), el("span", { textContent: v }));
}
function renderResult(v) {
  if (!v.built) {
    $("build-result").replaceChildren(el("div", { className: "muted", textContent: t("build.result.notBuilt") }));
    return;
  }
  const s = v.stats;
  const w = s.width_m || {};
  const rows = [...variantRows(v), 
    row(t("build.result.length"), t("build.result.length.value", { km: (s.length_m / 1000).toFixed(2) })),
    row(t("build.result.width"), t("build.result.width.value", { median: w.median, p5: w.p5, p95: w.p95 })),
    row(
      t("build.result.height"),
      t("build.result.height.value", {
        low: s.elevation_m[0].toFixed(0),
        high: s.elevation_m[1].toFixed(0),
        start: s.start_elevation_m.toFixed(0),
        end: s.finish_elevation_m.toFixed(0),
      })
    ),
    row(t("build.result.roadBed"), t("build.result.roadBed.value", { pct: (100 - s.low_confidence_pct).toFixed(1) })),
    row(t("build.result.offOsm"), t("build.result.offOsm.value", { mean: s.offset_mean_abs_m, p95: s.offset_p95_abs_m })),
  ];
  if (v.structures.length) {
    rows.push(row(t("build.result.bridges"), v.structures.map((x) => `${along.ends(v.line, x.from_m, x.to_m, along.num).join("–")} km`).join(", ")));
  }
  if (v.timing && v.timing.error) rows.push(el("div", { className: "error", textContent: v.timing.error }));
  $("build-result").replaceChildren(...rows);
}

// a variant picked: its timed length (its Stage IR) and its heights (its part of the line), then the road it is
// built on, the full stage's; not built yet: Build first (#530)
function variantRows(v) {
  const d = buildDrive();
  if (!d) return [];
  const head = row(t("build.variant.title"), `${d.reverse ? "←" : "→"} ${d.title}`);
  const ir = build.ir;
  const mine = ir && ir.drive === d.name;
  if (mine && ir.drive_built === false) return [head, el("div", { className: "notice", textContent: t("build.variant.notBuilt", { name: d.title }) }), el("div", { className: "muted", textContent: t("build.variant.road") })];
  const out = [head];
  if (mine && ir.exists) out.push(row(t("build.result.length"), t("build.variant.length.value", { km: (ir.summary.length_m / 1000).toFixed(2) })));
  const part = variants.profilePart(v.line);
  if (part) {
    const L_ = v.line;
    const zs = [];
    for (let i = 0; i < L_.m.length; i++) if (L_.m[i] >= part.a && L_.m[i] <= part.b) zs.push(L_.z[i]);
    const z = (m) => L_.z[lineIndex(L_, m)];
    const [first, last] = part.back ? [part.b, part.a] : [part.a, part.b];
    if (zs.length) out.push(row(t("build.result.height"), t("build.result.height.value", { low: Math.min(...zs).toFixed(0), high: Math.max(...zs).toFixed(0), start: z(first).toFixed(0), end: z(last).toFixed(0) })));
  }
  out.push(el("div", { className: "muted", textContent: t("build.variant.road") }));
  return out;
}

function checkText(c, rules) {
  return [
    [c.straight, t("build.check.straight", { sag: c.sag_m.toFixed(2), max: rules.max_sag_m })],
    [c.level, t("build.check.level", { grade: (c.grade * 100).toFixed(1), max: rules.max_grade * 100 })],
    [c.wide, t("build.check.wide", { width: c.width_m.toFixed(2), min: rules.min_width_m })],
  ].map(([ok, text]) => el("li", { className: ok ? "ok" : "bad" }, el("span", { className: "sicon", textContent: ok ? "✓" : "✗" }), el("span", { textContent: text })));
}
function goTo(p, zoom = 17) {
  map.setView([p.lat, p.lon], Math.max(map.getZoom(), zoom));
}
function renderStart(v) {
  const s = v.start;
  const box = $("build-start");
  if (!v.built || !s || !s.requested) {
    box.replaceChildren();
    return;
  }
  if (buildDrive()) return box.replaceChildren(...variantStart(s.rules));
  const r = s.rules;
  const at = (m) => along.text(v.line, m);
  const ok = s.check.straight && s.check.level && s.check.wide;
  const kids = [
    el("div", { className: "muted" }, t("build.start.rule", { km: r.search_m / 1000, plain: r.plain_m, width: r.min_width_m })),
  ];
  const req = s.requested;
  const where = (p, text) => {
    const d = el("div", { className: "where", textContent: text });
    d.onclick = () => goTo(p);
    return d;
  };
  if (s.off_road) kids.push(el("div", { className: "error", textContent: t("build.start.offRoad", { why: s.off_road }) }));
  if (s.pending) kids.push(el("div", { className: "notice", textContent: t("build.start.pending") }));
  kids.push(where(req, t(s.requested_given ? "build.start.placemarkAt" : "build.start.noPlacemark", { at: at(req.m) })));
  kids.push(el("ul", { className: "checks" }, ...checkText(s.check, r)));
  // the start the build uses narrower than the rule: the game may not start the stage (#90; Wales' stages average 4.5 m)
  const used = s.at_check || s.check;
  if (used && !used.wide) {
    kids.push(el("div", { className: "error", textContent: t("build.start.narrow", { width: used.width_m.toFixed(2), min: r.min_width_m }) }));
  }
  if (s.moved_m > 0) {
    kids.push(where(s.at, t("build.start.moved", { at: at(s.at.m), moved: fmtM(s.moved_m) })));
    kids.push(startHere(s.at, t("build.start.putHere")));
  } else if (ok) {
    kids.push(el("div", { className: "ok", textContent: t("build.start.ok") }));
  } else {
    kids.push(el("div", { className: "notice", textContent: t(s.requested_given ? "build.start.stays" : "build.start.noPlain") }));
  }
  const alt = s.plain_alternative;
  if (alt && !ok && alt.m !== s.at.m) {
    const fits = alt.check.straight && alt.check.level && alt.check.wide;
    kids.push(where(alt, t(fits ? "build.start.firstWide" : "build.start.firstPlain", { at: at(alt.m), width: alt.check.width_m.toFixed(1) })));
    kids.push(startHere(alt, t("build.start.putThere")));
  }
  box.replaceChildren(...kids);
}

// a variant's start: moved in 1 · Route (its own points); its start line as the last build measured it (#530)
function variantStart(r) {
  const kids = [el("div", { className: "muted", textContent: t("build.variant.start.where") })];
  const ir = build.ir;
  const c = ir && ir.drive_built && ir.summary && ir.summary.start_line;
  if (!c || !r) return kids;
  const level = c.grade <= r.max_grade,
    wide = c.width_m >= r.min_width_m;
  const li = (ok, text) => el("li", { className: ok ? "ok" : "bad" }, el("span", { className: "sicon", textContent: ok ? "✓" : "✗" }), el("span", { textContent: text }));
  kids.push(el("div", { className: "muted", textContent: t("build.variant.start.measured") }));
  kids.push(el("ul", { className: "checks" }, li(level, t("build.check.level", { grade: (c.grade * 100).toFixed(1), max: r.max_grade * 100 })), li(wide, t("build.check.wide", { width: c.width_m.toFixed(2), min: r.min_width_m }))));
  if (!wide) kids.push(el("div", { className: "error", textContent: t("build.start.narrow", { width: c.width_m.toFixed(2), min: r.min_width_m }) }));
  return kids;
}

// a button that moves the stage's start placemark to p (a start that is also a surface change leaves the surface
// where it was); the stage file follows on the next build
function startHere(p, text) {
  const b = el("button", { className: "start-here", textContent: text, title: t("build.start.putHere.title") });
  b.onclick = () => moveStart(state.stage, p);
  return el("div", {}, b);
}
async function moveStart(o, p) {
  const at = along.text(build.view.line, p.m); // as the graph has it now: read again below, S is there
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  const i = o.marks.findIndex((m) => m.timing === "start");
  const word = o.in_folder ? "start" : `${o.code} start`;
  if (i >= 0 && o.marks[i].surface) {
    ms[i].name = o.in_folder ? o.marks[i].surface : `${o.code} ${o.marks[i].surface}`;
    ms.push({ name: word, lat: p.lat, lon: p.lon });
  } else if (i >= 0) Object.assign(ms[i], { lat: p.lat, lon: p.lon });
  else ms.push({ name: word, lat: p.lat, lon: p.lon });
  try {
    await api("set_marks", o.label, ms);
    pushUndo(o, { marks: before });
    await refreshOutline(o);
    state.preview = null;
    await refreshStates();
    if (state.stage === o) await loadBuilt(o, false); // judged again from the new place at once
    setStatus(t("build.start.movedStatus", { stage: shown(o), at }));
  } catch (e) {
    reportError(e.message);
  }
}

// the stage's placemarks as drawn: all of them before a build; after, the surfaces (the timing shows on the centre
// line). After a build (line given: the built centre line) a surface tag can be moved along the road (dragged, it
// goes to the nearest point of the line) or removed (right-click), as in Route: into the route (Save writes it
// into the project) and the stage file on the next Update
function drawRouteMarks(o, surfacesOnly, line = null) {
  o.marks.forEach((m, i) => {
    if (surfacesOnly && !m.surface) return;
    const mk = surfacesOnly ? { name: m.surface, surface: m.surface, lat: m.lat, lon: m.lon } : m;
    const movable = surfacesOnly && line;
    const b = mapBadge(mk, null, {
      draggable: !!movable,
      title: `${t("build.mark.placemark", { title: markTitle(m) })}${movable ? `<br><span class="muted">${t("build.mark.dragRemove")}</span>` : ""}`,
    }).addTo(build.layer);
    if (!movable) return;
    b.on("dragend", () => {
      const k = nearest(line.pts, b.getLatLng());
      changeSurfaceMark(o, i, { lat: line.L.lat[k], lon: line.L.lon[k], m: line.L.m[k] });
    });
    b.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      if (confirm(t("build.mark.removeConfirm", { surface: m.surface }))) changeSurfaceMark(o, i, null);
    });
  });
}

// a surface tag moved to p (or removed: p null). A tag that is also start / finish... keeps that where it was: only
// the surface moves (or goes)
async function changeSurfaceMark(o, i, p) {
  const at = p && along.text(build.view.line, p.m);
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  const m = o.marks[i];
  const surfaceName = o.in_folder ? m.surface : `${o.code} ${m.surface}`;
  if (m.timing) {
    ms[i].name = o.in_folder ? m.timing : `${o.code} ${m.timing}`; // the timing stays here
    if (p) ms.push({ name: surfaceName, lat: p.lat, lon: p.lon });
  } else if (p) Object.assign(ms[i], { lat: p.lat, lon: p.lon });
  else ms.splice(i, 1);
  try {
    await api("set_marks", o.label, ms);
    pushUndo(o, { marks: before });
    await refreshOutline(o);
    state.preview = null;
    await refreshStates();
    if (state.stage === o) await loadBuilt(o, false);
    setStatus(p ? t("build.mark.moved", { stage: shown(o), surface: m.surface, at }) : t("build.mark.removed", { stage: shown(o), surface: m.surface }));
  } catch (e) {
    reportError(e.message);
  }
}

// --- the map ---
// Show changed: 3D at once (the selected stage, or every stage), else the map's view of the selected stage
function applyShow() {
  if (build.show === "3d") set3d(true);
  else if (build.view) drawBuilt(build.view);
  else set3d(false);
  viewNote(build.view);
}

function set3d(on) {
  $("map").style.visibility = on ? "hidden" : "";
  if (on) {
    $("legend").hidden = true;
    $("profile").hidden = true;
    // a variant picked: its road on the full stage's level (#530); no calls here, and the drive not blocked as
    // Pacenotes blocks it for a reversed variant (it drives the variant's own line here)
    if (window.viewer3d) {
      window.viewer3d.setNotes(null);
      window.viewer3d.blockDrive("");
    }
    // Terrain and Props: the rally items as they are now (rally.show3d)
    const now = onTerrainStep() && !!state.stage;
    if (window.viewer3d) window.viewer3d.show(state.stage ? state.stage.label : state.outlines.map((o) => o.label), state.stage ? variants.name() : null, now);
    // is it as the stage is now (note3d): after the rally items, which would wait for it (seconds, the first time)
    if (now) rally.show3d().finally(refreshStates);
    else refreshStates();
  } else if (window.viewer3d) window.viewer3d.hide();
  if (!on) map.invalidateSize();
  // back to Terrain's or Props' map: the elevation graph the 3D view hid, again (stageProfile drops it when the step
  // was being left; Build draws its own; Pacenotes has its timeline)
  if (!on && onTerrainStep()) stageProfile(state.stage);
}

// over the 3D view: it shows the last build, and the stage was changed since (edits not saved yet too). Pacenotes' calls
// come live, so there a build that only lacks them is as it should be
function note3d() {
  const unsaved = (state.file && state.file.terrain_unsaved) || [];
  const behind = (o) => {
    const s = build.states[o.label];
    if (!s || !s.file || s.state === "none") return false; // not known yet, or no build: the view says so itself
    if (state.stepNo === STEP.replay) return ir3dNeed(o.label); // its own changes are the cameras, shown as they are now
    if (unsaved.includes(o.stage_id)) return true;
    return state.stepNo === STEP.notes ? ir3dNeed(o.label) : buildNeed(o.label) !== "current";
  };
  const note = $("v3-note");
  note.dataset.i18n = onTerrainStep() && state.stage ? "map.v3.older.rally" : "map.v3.older";
  note.textContent = t(note.dataset.i18n);
  note.hidden = !(state.stage ? [state.stage] : state.outlines).some(behind);
}

function drawBuilt(v) {
  if (!state.stage) return; // between reopening the project (after a save) and selecting the stage again
  build.sideDrawn = false; // the view's side roads (drawJunctions): the legend's first box
  set3d(build.show === "3d");
  if (build.show === "3d") return;
  if (build.show === "terrain") {
    build.layer.clearLayers();
    build.cursor = null;
    drawTerrain(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "pointcloud") {
    build.layer.clearLayers();
    build.cursor = null;
    drawPointcloud(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "canopy") {
    build.layer.clearLayers();
    build.cursor = null;
    drawCanopy(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "surface") {
    build.layer.clearLayers();
    build.cursor = null;
    drawSurface(v);
    if (v.built) drawProfile(v);
    return;
  }
  if (build.show === "ir" && build.ir && build.ir.exists && build.ir.drive_built !== false) {
    build.layer.clearLayers();
    build.cursor = null;
    drawIr(build.ir);
    if (lineNow(v)) drawRoad(v, build.layer, false); // the line now, over the Stage IR made from an older one
    if (v.built) drawProfile(v);
    return;
  }
  drawCentre(v);
}

function drawCentre(v) {
  build.layer.clearLayers();
  build.cursor = null;
  if (!v.built) {
    $("profile").hidden = true;
    $("legend").hidden = true;
    if (state.stage) {
      const nums = splitNumbers(state.stage.marks);
      state.stage.marks.forEach((m, i) => mapBadge(m, nums[i], { title: t("build.mark.placemark", { title: markTitle(m) }) }).addTo(build.layer));
    }
    return;
  }
  const L_ = v.line;
  const pts = L_.lat.map((la, i) => [la, L_.lon[i]]);
  const o = state.stage;
  // the centre line and its bridged spans in their own group: holding Space hides them, the OSM road and the LiDAR
  // suggestion stay to compare with the background (while the line is refined the group is not shown)
  const clg = build.centre;
  clg.clearLayers();
  if (!build.pinEdit) clg.addTo(build.layer);
  // bridged spans
  for (const x of v.structures) {
    const seg = pts.filter((_, i) => L_.m[i] >= x.from_m && L_.m[i] <= x.to_m);
    if (seg.length > 1) {
      L.polyline(seg, { color: "#8e44ad", weight: 18, opacity: 0.35 })
        .bindTooltip(t("build.map.bridged", { depth: x.depth_m.toFixed(1) }), { sticky: true })
        .addTo(clg);
    }
  }
  drawRoad(v, clg); // hidden while the line is refined (the pink curve is the line then)
  // a variant picked (#530): its road, the rest faded, as Props and Pacenotes show it
  const span = buildDrive() ? variants.span(L_) : null;
  const part = span ? variants.profilePart(L_) : null;
  if (span) {
    const i0 = lineIndex(L_, span.a),
      i1 = lineIndex(L_, span.b);
    variants.wash(clg, pts, i0, i1);
    const seg = pts.slice(i0, i1 + 1);
    L.polyline(seg, { color: "#fff", weight: 7, opacity: 0.8, interactive: false }).addTo(clg);
    L.polyline(seg, { color: VARIANT_COLOR, weight: 4, opacity: 0.8, interactive: false }).addTo(clg);
  }
  drawSuggestion(v, build.layer);
  drawJunctions(v, build.layer);
  const hover = L.polyline(pts, { weight: 20, opacity: 0 }).addTo(build.layer);
  hover.bindTooltip("", { sticky: true });
  hover.on("mousemove", (e) => {
    const i = nearest(pts, e.latlng);
    hover.setTooltipContent(pointText(L_, i));
    profileCursor(i);
  });
  hover.on("mouseout", () => profileCursor(null));

  drawRouteMarks(o, true, { pts, L: L_ });
  if (part) {
    // its start, splits and finish as it has them (1 · Route moves them), on the line
    const on = (m) => {
      const i = lineIndex(L_, m);
      return { lat: L_.lat[i], lon: L_.lon[i] };
    };
    for (const [m, cls, label] of part.marks) {
      const kind = cls === "split" ? "split" : cls;
      const name = kind === "split" ? timingName("split", Number(label)) : timingName(kind);
      mapBadge({ timing: kind, ...on(m) }, kind === "split" ? Number(label) : null, { title: `${name} · ${along.text(L_, m)}<br><span class="muted">${t("build.variant.start.where")}</span>` }).addTo(build.layer);
    }
    if (part.stop != null) mapBadge({ timing: "stop", ...on(part.stop) }, null, { title: `${timingName("stop")} · ${along.text(L_, part.stop)}` }).addTo(build.layer);
    drawBuildLegend();
    drawProfile(v);
    return;
  }
  // timing on the centre line
  const tm = v.timing || {};
  const at = (m) => along.text(L_, m);
  const titled = (what, p) => `${what} · ${at(p.m)}`;
  (tm.splits || []).forEach((p, k) => mapBadge({ timing: "split", ...p }, k + 1, { title: titled(timingName("split", k + 1), p) }).addTo(build.layer));
  if (tm.finish) {
    const title = titled(timingName("finish"), tm.finish) + (tm.finish_given ? "" : ` ${t("build.map.finishNone")}`);
    mapBadge({ timing: "finish", ...tm.finish }, null, { title }).addTo(build.layer);
  }
  if (tm.stop) mapBadge({ timing: "stop", ...tm.stop }, null, { title: titled(timingName("stop"), tm.stop) }).addTo(build.layer);
  const s = v.start || {};
  if (s.requested) {
    const moved = s.moved_m > 0;
    const sb = mapBadge({ timing: "start", ...s.requested }, null, {
      opacity: moved ? 0.55 : 1,
      draggable: true,
      title:
        (moved ? t("build.map.startMoved", { at: at(s.requested.m) }) : titled(timingName("start"), s.requested)) +
        `<br><span class="muted">${t("build.map.drag")}</span>`,
    }).addTo(build.layer);
    sb.on("dragend", () => {
      const i = nearest(pts, sb.getLatLng());
      moveStart(o, { lat: L_.lat[i], lon: L_.lon[i], m: L_.m[i] });
    });
    if (moved) L.circleMarker([s.requested.lat, s.requested.lon], { radius: 17, color: "#d32f2f", weight: 3, fill: false, dashArray: "4 4", interactive: false }).addTo(build.layer);
    if (s.at && s.moved_m > 0) {
      mapBadge({ timing: "start", ...s.at }, null, { title: t("build.map.startsHere", { at: at(s.at.m) }) }).addTo(build.layer);
      const seg = pts.filter((_, i) => L_.m[i] >= s.requested.m && L_.m[i] <= s.at.m);
      if (seg.length > 1) L.polyline(seg, { color: "#2e9d47", weight: 3, dashArray: "2 6", interactive: false }).addTo(build.layer);
    }
    const plain = s.check.straight && s.check.level && s.check.wide;
    const alt = s.plain_alternative;
    if (!plain && !moved) {
      L.circleMarker([s.requested.lat, s.requested.lon], { radius: 17, color: "#f57c00", weight: 3, fill: false, dashArray: "4 4", interactive: false }).addTo(build.layer);
    }
    if (alt && !plain && alt.m !== s.at.m) {
      L.marker([alt.lat, alt.lon], {
        icon: L.divIcon({ className: "", html: `<div class="badge round" style="background:#f57c00">S?</div>`, iconSize: [24, 24], iconAnchor: [12, 12] }),
      })
        .bindTooltip(t("build.map.firstPlain", { at: at(alt.m), width: alt.check.width_m.toFixed(1) }), { direction: "top", className: "mark-label" })
        .addTo(build.layer);
    }
  }
  drawBuildLegend();
  drawProfile(v);
}

function nearest(pts, latlng) {
  let best = 0,
    bd = Infinity;
  for (let j = 0; j < pts.length; j++) {
    const dy = pts[j][0] - latlng.lat,
      dx = (pts[j][1] - latlng.lng) * Math.cos((latlng.lat * Math.PI) / 180);
    const d = dx * dx + dy * dy;
    if (d < bd) {
      bd = d;
      best = j;
    }
  }
  return best;
}
// at: m to show (a variant's, along the way it is driven), the line's own by default
function pointText(line, i) {
  return (
    t("build.map.point", { at: along.text(line, line.m[i]), width: line.width[i].toFixed(1), grade: pct(line.grade[i]), z: line.z[i].toFixed(0) }) +
    (lineNow(build.view) ? ` ${t("build.map.lastBuild")}` : "")
  );
}

function drawBuildLegend() {
  showLegend(
    el("div", { className: "legend-head", textContent: t("build.legend.road") }),
    ...roadRows(build.view),
    el("div", { className: "legend-sep" }),
    suggestionRow(t("build.legend.suggestion"))
  );
}

// --- the elevation profile, under the map ---
// the elevation along the stage's centre line (Build, and Route once fetched); `layer`: where the cursor on the map
// goes
function drawProfile(v, layer = build.layer) {
  build.profile = { v, layer };
  const box = $("profile");
  box.hidden = false;
  map.invalidateSize();
  const W = Math.max(200, box.clientWidth),
    H = box.clientHeight || 150;
  const pad = { l: 44, r: 14, t: 40, b: 20 }; // above: the timing points' badges
  const L_ = v.line;
  const len = L_.m[L_.m.length - 1];
  // the variant picked (Route, Props): only its road, the way it is driven, with its timing (#529, #530)
  const part = variants.profilePart(L_);
  const a = part ? part.a : 0,
    b = part ? part.b : len,
    span = Math.max(1, b - a);
  const from0 = (m) => (part && part.back ? b - m : m - a); // m along the line -> m from the graph's left end
  const at = (driven) => (part && part.back ? b - driven : a + driven);
  const idx = [];
  for (let i = 0; i < L_.m.length; i++) if (L_.m[i] >= a && L_.m[i] <= b) idx.push(i);
  if (part && part.back) idx.reverse();
  const zs = idx.map((i) => L_.z[i]);
  const zmin = Math.min(...zs),
    zmax = Math.max(...zs);
  const zr = Math.max(10, zmax - zmin);
  const x = (m) => pad.l + ((W - pad.l - pad.r) * from0(m)) / span;
  const y = (z) => H - pad.b - ((H - pad.t - pad.b) * (z - zmin)) / zr;
  const step = Math.max(1, Math.floor(idx.length / (W - pad.l - pad.r)));
  let d = "";
  for (let k = 0; k < idx.length; k += step) d += `${d ? "L" : "M"}${x(L_.m[idx[k]]).toFixed(1)},${y(L_.z[idx[k]]).toFixed(1)}`;
  const area = `${d}L${(W - pad.r).toFixed(1)},${H - pad.b}L${pad.l},${H - pad.b}Z`;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", W);
  svg.setAttribute("height", H);
  const add = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, val] of Object.entries(attrs)) n.setAttribute(k, val);
    if (text != null) n.textContent = text;
    svg.append(n);
    return n;
  };
  add("path", { d: area, class: "p-area" });
  add("path", { d, class: "p-line" });
  for (const z of [zmin, zmax]) add("text", { x: pad.l - 6, y: y(z) + 4, class: "p-axis", "text-anchor": "end" }, `${z.toFixed(0)} m`);
  // 0 km at the start line; the run-up is left of it
  const start = part ? 0 : L_.start_m || 0;
  for (let k = 0; k <= (span - start) / 1000; k++) add("text", { x: x(at(start + k * 1000)), y: H - 5, class: "p-axis", "text-anchor": "middle" }, `${k} km`);
  const tm = v.timing || {},
    s = v.start || {};
  const badges = []; // [m, start, split or finish, a split's number]
  const mark = (m, cls, label) => {
    add("line", { x1: x(m), x2: x(m), y1: pad.t, y2: H - pad.b, class: `p-mark ${cls}` });
    badges.push([m, cls.split(" ")[0], label]);
  };
  if (part) part.marks.forEach(([m, cls, label]) => mark(m, cls, label));
  else {
    if (s.at) {
      const c = s.moved_m > 0 ? s.at_check || s.check : s.check;
      mark(s.at.m, c && c.straight && c.level && c.wide ? "start" : "start bad", "S");
    }
    (tm.splits || []).forEach((p, k) => mark(p.m, "split", String(k + 1)));
    if (tm.finish) mark(tm.finish.m, "finish", "F");
  }
  const cur = add("line", { x1: 0, x2: 0, y1: pad.t, y2: H - pad.b, class: "p-cursor", visibility: "hidden" });
  const tip = add("text", { x: 0, y: pad.t + 22, class: "p-tip", visibility: "hidden" }, "");
  build.profileAt = (i) => {
    if (i != null && part && (L_.m[i] < a || L_.m[i] > b)) i = null; // off the variant's road: not on its profile
    if (i == null) {
      cur.setAttribute("visibility", "hidden");
      tip.setAttribute("visibility", "hidden");
      return;
    }
    const px = x(L_.m[i]);
    cur.setAttribute("x1", px);
    cur.setAttribute("x2", px);
    cur.setAttribute("visibility", "visible");
    tip.textContent = pointText(L_, i);
    tip.setAttribute("x", Math.min(px + 6, W - 330));
    tip.setAttribute("visibility", "visible");
  };
  const driven = (e) => {
    const r = svg.getBoundingClientRect();
    return Math.min(span, Math.max(0, ((e.clientX - r.left - pad.l) / (W - pad.l - pad.r)) * span));
  };
  svg.onmousemove = (e) => {
    const m = at(driven(e));
    let i = L_.m.findIndex((v2) => v2 >= m);
    if (i < 0) i = L_.m.length - 1;
    profileCursor(i);
  };
  svg.onmouseleave = () => profileCursor(null);
  svg.onclick = (e) => {
    const m = at(driven(e));
    let i = L_.m.findIndex((v2) => v2 >= m);
    if (i >= 0) map.panTo([L_.lat[i], L_.lon[i]]);
  };
  // the timing points as on the map
  box.replaceChildren(svg, ...badges.map(([m, timing, n]) => graphSign(x(m), timing, n)));
}
function profileCursor(i) {
  const { v, layer } = build.profile || {};
  if (!v || !v.built) return;
  if (build.profileAt) build.profileAt(i);
  if (i == null) {
    if (build.cursor) layer.removeLayer(build.cursor);
    build.cursor = null;
    return;
  }
  const p = [v.line.lat[i], v.line.lon[i]];
  if (build.cursor && !layer.hasLayer(build.cursor)) build.cursor = null; // the layer was cleared meanwhile
  if (!build.cursor) build.cursor = L.circleMarker(p, { radius: 7, color: "#fff", weight: 3, fillColor: "#111", fillOpacity: 1, interactive: false }).addTo(layer);
  else build.cursor.setLatLng(p);
}
function redrawProfile() {
  const pr = build.profile;
  if ($("profile").hidden || document.body.classList.contains("no-profile") || !pr || !pr.v.built) return;
  if (state.stepNo === STEP.build && build.view && build.view.built) drawProfile(build.view);
  else if (state.stepNo === STEP.route || onTerrainStep()) drawProfile(pr.v, pr.layer); // Terrain and Props
}
// the profile itself: the stage file beside it makes it narrower, the box around them stays as wide
new ResizeObserver(redrawProfile).observe($("profile"));

// --- running a build ---
// what the build button does for a stage: "build" (nothing built yet), "update" (built, something changed since),
// "current" (up to date: nothing to run unless "Rebuild all steps" is ticked)
function buildNeed(label) {
  const s = build.states[label];
  if (!s || !s.file || s.state === "none" || s.state === "error") return "build";
  const o = state.outlines.find((x) => x.label === label);
  return s.state === "built" && !s.route_changed && !(o && o.edited) ? "current" : "update"; // an edit not saved yet too
}
// the 3D view of Pacenotes needs the Stage IR's terrain for the line as it is now; its calls come live from
// pacenote_view, so a Stage IR out of date only by the calls (or the menu, or the package) is enough
function ir3dNeed(label) {
  const s = build.states[label];
  if (!s || !s.file || s.state === "error" || !s.stage_ir || s.stage_ir === "missing") return true;
  const o = state.outlines.find((x) => x.label === label);
  return !!(s.route_changed || (o && o.edited) || (s.todo || []).some((k) => !["stage_ir", "replay_cameras", "package"].includes(k)));
}
// still the stage selected: after a Save (a build saves first) the same one is a new object
const sameStage = (o) => !!state.stage && state.stage.stage_id === o.stage_id;
// a step that shows the Stage IR (`part`: pacenotes' 3D, cameras) needs it for the line as it is now: when there is none, or the
// line changed, it is built on demand (asked first; in the background, then `then`). True: it is there. False: not now.
async function ensureStageIr(o, part, then) {
  await refreshStates();
  if (!ir3dNeed(o.label)) return true;
  if (build.job && build.job.running) {
    setStatus(t(`${part}.ir.busy`));
    return false;
  }
  const s = build.states[o.label] || {};
  const fetches = (s.todo || []).filter((k) => FETCH_STEPS.includes(k));
  const what = fetches.length ? t("pacenotes.ir.fetchFirst", { steps: fetches.join(", ") }) : t("pacenotes.ir.quick");
  if (!confirm(t(`${part}.ir.confirm`, { stage: shown(o), what }))) return false;
  await startBuild([o.label], ["replay_cameras"], false); // the Stage IR, and the cameras that stand in it
  if (!(build.job && build.job.running)) return false; // not started (edits not saved, or an error)
  build.whenDone = (j) => j.state === "done" && sameStage(o) && then();
  setStatus(t(`${part}.ir.building`, { stage: shown(o) }));
  return false;
}
function needTitle(label) {
  const s = build.states[label] || {};
  const need = buildNeed(label);
  if (need === "build") return t("build.button.stage.build.title");
  if (need === "current") return t("build.button.stage.current.title");
  const what = s.route_changed ? t("build.button.stage.update.routeChanged") : t("build.button.stage.update.changed");
  return s.todo && s.todo.length ? t("build.button.stage.update.todo", { what, todo: s.todo.join(", ") }) : t("build.button.stage.update.title", { what });
}
// the stage a running job is at, as a button says it: "SS2", of several "SS2 (1/4)"
function jobStage() {
  const j = build.job;
  const id = j.stage || j.stages[0];
  const o = state.outlines.find((x) => x.stage_id === id);
  return `${(o && codeOf(o)) || id}${j.stages.length > 1 ? ` (${j.stages.indexOf(id) + 1}/${j.stages.length})` : ""}`;
}
// a build or a fetch, or an install, is running: one at a time, as they write and read the same files (Api._busy_with)
function anyJob() {
  return !!(build.job && build.job.running) || !!(inst.job && inst.job.running) || !!(pack.job && pack.job.running);
}
function updateBuildButtons() {
  const running = !!(build.job && build.job.running);
  const busy = anyJob();
  const force = $("build-force").checked;
  // the selected stage
  const o = state.stage;
  const code = o ? codeOf(o) || t("build.button.stage") : t("build.button.stage");
  const need = o ? buildNeed(o.label) : "build";
  const verb = force ? "rebuild" : need; // build, update, current (shown as up to date), rebuild
  $("build-stage").textContent = t(`build.button.stage.${verb}`, { code });
  $("build-stage").title = o ? (force ? t("build.button.stage.rebuild.title") : needTitle(o.label)) : t("build.button.stage.pick");
  $("build-stage").disabled = busy || !o || (need === "current" && !force);
  // every stage of the file
  const needs = state.outlines.map((x) => buildNeed(x.label));
  const all = needs.includes("build") ? "build" : needs.includes("update") ? "update" : "current";
  const allVerb = force ? "rebuild" : all;
  $("build-all").textContent = t(`build.button.all.${allVerb}`);
  $("build-all").title = t(`build.button.all.${allVerb}.title`);
  $("build-all").disabled = busy || !state.outlines.length || (all === "current" && !force);
  if (running && !build.job.fetch) {
    // the button of the job says what runs, whichever stage is selected meanwhile
    const at = state.outlines.find((x) => x.stage_id === (build.job.stage || build.job.stages[0]));
    const doing = (at && build.verbs[at.label]) || "build";
    $(build.job.stages.length > 1 ? "build-all" : "build-stage").textContent = t(`build.button.running.${doing}`, { code: jobStage() });
  }
  $("build-wait").hidden = !busy || running;
  $("build-cancel").hidden = !running;
  $("build-cancel").disabled = !!(build.job && build.job.cancelling);
}

// targets: what to build (default every step); force: run the steps up to date too (default: Rebuild all steps)
async function startBuild(labels, targets = null, force = $("build-force").checked) {
  if (!labels.length) return;
  // the build reads the project as saved (the stages' route files): edits not saved are saved first
  if (anyEdits()) {
    if (!confirm(t("build.confirmSave"))) return;
    await saveFile();
    if (anyEdits()) return; // not saved (cancelled or failed)
    labels = labels.filter((k) => state.outlines.some((o) => o.label === k));
    if (!labels.length) return;
  }
  const verbs = Object.fromEntries(labels.map((k) => [k, force ? "rebuild" : buildNeed(k) === "build" ? "build" : "update"]));
  try {
    build.job = await api("build", labels, state.opts, force, targets);
    build.verbs = verbs; // what each is, as the buttons say it while it runs
  } catch (e) {
    reportError(e.message);
    return;
  }
  setBusy(+1);
  $("build-errors").replaceChildren();
  updateBuildButtons();
  updateInstallButtons();
  pollBuild();
  build.timer = setInterval(pollBuild, 700);
}

async function pollBuild() {
  let j;
  try {
    j = await window.pywebview.api.build_status();
  } catch (_) {
    return;
  }
  if (!j) return;
  build.job = j;
  const o = state.outlines.find((x) => x.stage_id === j.stage);
  const n = j.stages.indexOf(j.stage) + 1;
  const prog = j.progress ? ` ${j.progress[0]}/${j.progress[1]}` : "";
  if (j.running) {
    const doing = j.cancelling ? "stopping" : j.fetch ? "fetching" : "building";
    const of = j.stages.length > 1 ? ` (${n}/${j.stages.length})` : "";
    setStatus(t(`build.status.${doing}`, { stage: `${o ? shown(o) : j.stage}${of}`, step: `${j.step || "…"}${prog}` }));
  }
  $("build-progress").hidden = !j.running;
  if (j.running) {
    const total = j.progress ? j.progress[0] / Math.max(1, j.progress[1]) : null;
    $("build-bar").style.width = total == null ? "100%" : `${(total * 100).toFixed(0)}%`;
    $("build-bar").classList.toggle("indeterminate", total == null);
    $("build-progress-text").textContent = `${j.step || ""}${prog}`;
  }
  if (build.view && build.view.status && state.stage && state.stage.stage_id === j.stage) renderSteps(buildRows(build.view.status));
  if (state.stepNo === STEP.route) renderFetchSteps();
  updateBuildButtons();
  updateFetchButtons();
  updateInstallButtons();
  if (!j.running) {
    clearInterval(build.timer);
    build.timer = null;
    setBusy(-1);
    const errs = Object.entries(j.errors);
    const ended = ["done", "failed", "cancelled"].includes(j.state) ? `build.status.${j.fetch ? "fetch" : "build"}.${j.state}` : "build.status.ended";
    setStatus(`${t(ended, { state: j.state, seconds: j.seconds })}${errs.length ? `: ${errs.map(([k, v]) => `${k}: ${v}`).join("; ")}` : ""}`);
    if (j.fetch && j.state === "done") sayTreesOff(j.stages);
    $("build-errors").replaceChildren(...errs.map(([k, v]) => el("div", { textContent: `${k}: ${v}` })));
    await refreshStates();
    refreshFetch().then(() => {
      // the notes on the servers that failed, read just now; then whether those answer now (a Fetch forgets what they said)
      if (state.stepNo === STEP.route && fetchChecks.v && fetchChecks.o === state.stage) showFetchChecks(fetchChecks.o, fetchChecks.v);
      if (j.fetch) checkServers(state.outlines.filter((x) => j.stages.includes(x.stage_id)).map((x) => x.label));
    });
    viewCache.clear(); // remade by the build
    if (!j.fetch && window.viewer3d) window.viewer3d.stale(); // and the 3D view's stage
    if (state.stepNo === STEP.route) {
      fillAllLidar();
      loadFetchChecks();
    }
    if (onTerrainStep() && state.stage) terrain.select(state.stage, true); // the line measured again, the trees found
    if (state.stepNo === STEP.install) inst.refresh(); // built: what to install changed
    if (state.stepNo === STEP.build && state.stage) await loadBuilt(state.stage, !build.view || !build.view.built);
    const then = build.whenDone; // e.g. Pacenotes' 3D, waiting for its Stage IR
    build.whenDone = null;
    if (then) then(j);
    else if (!j.fetch && state.stepNo === STEP.notes && notes.drive) notes.show3d();
    else if (!j.fetch && state.stepNo === STEP.replay && state.stage) replay.select(state.stage, true);
  }
}

async function refreshStates() {
  if (!state.file) return;
  try {
    const r = await api("build_states", state.opts);
    build.states = r.stages;
    if (r.job && r.job.running && !build.timer) {
      build.job = r.job;
      setBusy(+1);
      build.timer = setInterval(pollBuild, 700);
    }
  } catch (e) {
    reportError(e.message);
    return;
  }
  updateBuildButtons();
  drawStates();
  note3d();
}
// each stage's build state in the tree, from build.states (Build only)
function drawStates() {
  if (state.stepNo !== STEP.build) return;
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    const s = build.states[li.dataset.label];
    const span = li.querySelector(".bstate");
    if (!span || !s) continue;
    const st = s.route_changed && s.file && s.state !== "error" ? "changed" : s.state;
    span.textContent = { built: "✓", stale: "●", changed: "●", none: "○", error: "!" }[st] || "";
    span.className = `bstate b-${st}`;
    span.title = stateTitle(st) + (s.error ? `: ${s.error}` : "");
  }
}

window.addEventListener("pywebviewready", () => {
  // the view switch over the map (and over the 3D view): centre line, Stage IR, 3D
  for (const b of document.querySelectorAll("#view-switch button")) {
    b.onclick = () => {
      build.show = b.dataset.show;
      for (const x of document.querySelectorAll("#view-switch button")) x.classList.toggle("on", x === b);
      applyShow();
    };
  }
  $("build-stage").onclick = () => state.stage && startBuild([state.stage.label]);
  // Build all / Update all: the stages with something to do (all of them with Rebuild all steps)
  $("build-all").onclick = () =>
    startBuild(state.outlines.filter((o) => $("build-force").checked || buildNeed(o.label) !== "current").map((o) => o.label));
  $("build-force").addEventListener("change", updateBuildButtons);
  $("build-cancel").onclick = async () => {
    await window.pywebview.api.build_cancel();
    pollBuild();
  };
});

// --- the Stage IR: what goes to the game ---
const IR_TIMING = { start: ["S", "#2e9d47"], time: [null, "#e08a00"], finish: ["F", "#d93025"] };

function renderIr(ir) {
  const box = $("build-ir");
  if (!ir || !ir.exists) {
    box.replaceChildren(el("div", { className: "muted", textContent: t("build.ir.none") }));
    return;
  }
  const d = ir.drive ? variants.list.find((x) => x.name === ir.drive) : null;
  if (ir.drive_built === false) {
    box.replaceChildren(el("div", { className: "notice", textContent: t("build.variant.notBuilt", { name: d ? d.title : ir.drive }) }));
    return;
  }
  const s = ir.summary;
  const mix = Object.entries(s.surface_mix || {}).map(([k, v]) => `${k} ${v} %`).join(" / ");
  const tiles = s.ground_tiles ? (s.ground_tiles.high || 0) + (s.ground_tiles.low || 0) : 0;
  const others = ir.variants.filter((x) => x !== ir.variant);
  const terrain = t("build.ir.terrain.value", { triangles: ((s.collision_triangles || 0) / 1e6).toFixed(2), tiles });
  const rows = [
    row(t("build.ir.id"), ir.variant + (ir.variants.length > 1 ? ` ${t("build.ir.also", { list: others.join(", ") })}` : "")),
    ...(ir.drive ? [row(t("build.variant.title"), `${ir.drive_reverse ? "←" : "→"} ${d ? d.title : ir.drive} (variants/${ir.drive})`)] : []),
    row(t("build.ir.timed"), t("build.ir.timed.value", { timed: (s.length_m / 1000).toFixed(2), road: (s.total_distance_m / 1000).toFixed(2) })),
    row(t("build.ir.surfaces"), mix || "–"),
    row(t("build.ir.gates"), t("build.ir.gates.value", { gates: s.gates, every: s.gate_spacing_m })),
    row(t("build.ir.terrain"), ir.drive ? `${terrain} ${t("build.variant.shared")}` : terrain),
    row(t("build.ir.calls"), t("build.ir.calls.value", { count: s.calls })),
    row(t("build.ir.made"), new Date(ir.built_at * 1000).toLocaleString()),
    irCredits(ir),
  ];
  for (const x of ir.steep) {
    const bridged = ir.structures.some((b) => b.from_m < x.to && b.to_m > x.from);
    const d = el("div", {
      className: "where error",
      textContent: t(bridged ? "build.ir.steepBridged" : "build.ir.steep", { grade: (x.max_grade * 100).toFixed(0), from: along.text(ir, x.from), to: along.text(ir, x.to) }),
    });
    d.onclick = () => x.coords.length && map.fitBounds(L.latLngBounds(x.coords.map(ll)).pad(0.3));
    rows.push(d);
  }
  const list = el(
    "ol",
    { className: "list calls" },
    ...ir.calls.map((c) => {
      const li = el("li", { className: "where" }, el("span", { className: "km", textContent: c.km.toFixed(2) }), el("span", { textContent: c.text }));
      li.onclick = () => map.setView(ll(c.at), Math.max(map.getZoom(), 17));
      return li;
    })
  );
  rows.push(el("details", {}, el("summary", { textContent: t("build.ir.callList", { count: ir.calls.length }) }), list));
  box.replaceChildren(...rows);
}

// the Stage IR's CREDITS.md (who made it, the tool, the design's licence, the open data): opened, or its folder shown;
// or copied as plain text for a video's description
function irCredits(ir) {
  if (!ir.credits) return row(t("build.ir.credits"), t("build.ir.credits.none"));
  const open = (folder) => async () => {
    const r = await api("open_ir_credits", ir.stage_id, ir.variant, folder);
    if (r && r.error) alert(r.error);
  };
  const file = el("button", { textContent: t("build.ir.credits.open"), title: t("build.ir.credits.open.title") });
  file.onclick = open(false);
  const folder = el("button", { textContent: "📁", title: t("build.ir.credits.folder.title") });
  folder.onclick = open(true);
  const copy = videoCreditsButton(ir.stage_id, shown(state.outlines.find((o) => o.stage_id === ir.stage_id)) || ir.variant);
  return el("div", { className: "meta-row wide ir-credits" }, el("span", { className: "k", textContent: t("build.ir.credits") }), el("span", {}, file, folder, copy));
}

function drawIr(ir, g = build.layer) {
  // surfaces under the road
  for (const s of ir.surfaces) {
    if (s.coords.length > 1) {
      L.polyline(s.coords.map(ll), { color: surfaceColor(s.surface), weight: 10, opacity: 0.55 })
        .bindTooltip(`${s.surface} (${s.code}) · ${km(s.from_km)}–${km(s.to_km)}`, { sticky: true })
        .addTo(g);
    }
  }
  for (const b of ir.structures) {
    if (b.coords.length > 1) {
      L.polyline(b.coords.map(ll), { color: "#8e44ad", weight: 18, opacity: 0.3 })
        .bindTooltip(t("build.ir.map.bridged", { depth: b.depth_m.toFixed(1) }), { sticky: true })
        .addTo(g);
    }
  }
  for (const x of ir.steep) {
    if (x.coords.length > 1) {
      L.polyline(x.coords.map(ll), { color: "#ff2fb4", weight: 6, dashArray: "6 6" })
        .bindTooltip(t("build.ir.map.steep", { grade: (x.max_grade * 100).toFixed(0) }), { sticky: true })
        .addTo(g);
    }
  }
  // the road as the game gets it: both edges and every gate (hidden while the edges are edited (W): the lines edited
  // are the ones to see, the last build's would only be in the way)
  const road = L.layerGroup();
  for (const side of ["left", "right"]) {
    L.polyline(ir.edges[side].map(ll), { color: "#1d2228", weight: 4, opacity: 0.7, interactive: false }).addTo(road);
    L.polyline(ir.edges[side].map(ll), { color: "#ffffff", weight: 2, opacity: 1, interactive: false }).addTo(road);
  }
  L.polyline(ir.gates.map(([a, b]) => [ll(a), ll(b)]), { color: "#1d2228", weight: 1, opacity: 0.5, interactive: false }).addTo(road);
  build.irRoad = { layer: road, group: g };
  if (!isOn(() => edgeEdit.on) && view.roadEdges !== false) road.addTo(g);
  for (const tg of ir.timing) {
    const color = (IR_TIMING[tg.type] || [null, "#888"])[1];
    const what = tg.type === "time" ? timingName("split", tg.split_id) : timingName(tg.type);
    L.polyline(tg.line.map(ll), { color, weight: 6, opacity: 1 }).bindTooltip(t("build.ir.map.gate", { what, at: km(tg.km) })).addTo(g);
    const m = [(tg.line[0][0] + tg.line[1][0]) / 2, (tg.line[0][1] + tg.line[1][1]) / 2];
    mapBadge({ timing: tg.type === "time" ? "split" : tg.type, lon: m[0], lat: m[1] }, tg.type === "time" ? tg.split_id : null, {
      title: `${what} · ${km(tg.km)}`,
    }).addTo(g);
  }
  for (const tr of ir.triggers) {
    L.polygon(tr.polygon.map(ll), { color: "#8e44ad", weight: 2, fillOpacity: 0.3 })
      .bindTooltip(tr.distance_from_finish != null ? t("build.ir.map.stopAfter", { name: tr.name, after: fmtM(tr.distance_from_finish) }) : t("build.ir.map.stop", { name: tr.name }))
      .addTo(g);
  }
  for (const c of ir.calls) {
    L.marker(ll(c.at), {
      icon: L.divIcon({ className: "", html: `<div class="call-label">${c.text}</div>`, iconSize: null, iconAnchor: [0, 0] }),
      zIndexOffset: 500,
    })
      .bindTooltip(t("build.ir.map.call", { call: c.call, at: km(c.km) }), { direction: "top", className: "mark-label" })
      .addTo(g);
  }
  const used = ir.surfaces.map((s) => s.surface).filter((s, i, a) => a.indexOf(s) === i);
  showLegend(
    el("div", { className: "legend-head", textContent: "Stage IR" }),
    ...used.map((s) => legendRow(surfaceColor(s), s)),
    edgesToggle(t("build.ir.legend.edges")),
    legendRow("#8e44ad", t("build.ir.legend.bridged")),
    ...(ir.steep.length ? [legendRow("#ff2fb4", t("build.ir.legend.steep"))] : [])
  );
}

// the legend's road edges: shown or hidden, the Stage IR's and those drawn (W), kept as a view setting
function edgesToggle(text, colour = "#fff") {
  const box = el("input", { type: "checkbox", checked: view.roadEdges !== false });
  box.onchange = () => {
    view.roadEdges = box.checked;
    saveView();
    edgeEdit.applyShown();
    if (typeof applyEdges === "function") applyEdges(); // the 3D view's
  };
  return el("label", { className: "legend-toggle", title: t("build.legend.edges.title") }, box, el("span", { className: "swatch", style: `background:${colour}` }), el("span", { textContent: text }));
}

// --- the point cloud: ground intensity along the route, with the centre line over it ---
async function drawPointcloud(v) {
  const o = state.stage;
  if (!o) return;
  let pc;
  try {
    pc = await viewCache.get("pointcloud_view", o);
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || build.show !== "pointcloud") return;
  const g = build.layer;
  g.clearLayers();
  if (!pc.exists) {
    showLegend(el("div", { className: "legend-head", textContent: t("build.pc.head") }), el("div", { textContent: t("build.pc.none") }));
    return;
  }
  for (const tile of pc.tiles) L.imageOverlay(tile.url, [tile.south_west, tile.north_east], { opacity: 0.9, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  const s = pc.stats || {};
  const road = s.route_km != null ? t("build.pc.routeOpen", { route: s.route_km, open: s.open_km }) : t("build.pc.open", { open: s.open_km });
  showLegend(
    el("div", { className: "legend-head", textContent: t("build.pc.intensity") }),
    legendRow("#222", t("build.pc.dark")),
    legendRow("#ddd", t("build.pc.light")),
    el("div", { className: "muted", textContent: t("build.pc.faint") }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    el("div", { className: "muted", textContent: t("build.pc.stats", { road, points: (s.ground_points / 1e6).toFixed(1), mb: ((s.bytes || 0) / 1e6).toFixed(0) }) })
  );
}

// --- which line is the game's, and drawing it by hand in every map view ---
// The coloured (or yellow) line is the stage's line, the road the build uses; the Stage IR and the 3D view show what
// the last build made from it. It is refined here (L): the stage's line changes at once, Save keeps it.
build.pinEdit = false; // drawing the line by hand
build.pinLayer = L.layerGroup();

function viewNote(v) {
  const box = $("view-note");
  if (!v || !v.built || build.show === "3d") {
    box.hidden = true;
    return;
  }
  const what = ["centreline", "terrain", "pointcloud", "ir"].includes(build.show) ? t(`build.note.${build.show}`) : "";
  const parts = [what];
  if (!v.ir_current) parts.push(t(build.show === "ir" ? "build.note.irOlder" : "build.note.older"));
  box.textContent = parts.join(" ");
  box.classList.toggle("warn", !v.ir_current);
  box.hidden = false;
}

function renderChecks(v) {
  const box = $("build-checks");
  if (!v.built) {
    box.replaceChildren();
    return;
  }
  const head = el(
    "div",
    { className: "actions tight" },
    el("button", { id: "pin-edit", className: build.pinEdit ? "on" : "", textContent: t(build.pinEdit ? "build.line.done" : "build.line.draw"), title: t("build.line.draw.title") }),
    ...(state.stage && state.stage.edited ? [el("span", { className: "muted", textContent: t("build.line.edited") })] : [])
  );
  const kids = [head];
  if (build.pinEdit) kids.push(el("div", { className: "notice", textContent: t("build.line.help") }));
  kids.push(...checkItems(v, true));
  box.replaceChildren(...kids);
  $("pin-edit").onclick = () => togglePins();
}

// the LiDAR suggestion's stretches and the stretches to check (the centre line step's), each shown on the map on a
// click; `use`: with a Use button on each suggestion (Build, where the line is refined)
function checkItems(v, use) {
  const kids = [];
  if (v.suggested && v.suggested.length) {
    kids.push(el("div", { className: "muted", textContent: t("build.checks.suggested") }));
    kids.push(
      el(
        "ol",
        { className: "list checks-list" },
        ...v.suggested.map((g) => {
          const li = el(
            "li",
            { className: "where check-suggest", title: t("build.checks.show") },
            el("span", { className: "km", textContent: along.num(v.line, g.from_m) }),
            el("span", { className: "tag", textContent: "LiDAR" }),
            el("span", { textContent: t("build.checks.beside", { max: g.max_m, len: Math.round(g.to_m - g.from_m) }) })
          );
          if (use) {
            const b = el("button", { className: "use", textContent: t("build.checks.use"), title: t("build.checks.use.title") });
            b.onclick = (e) => {
              e.stopPropagation();
              useSuggestion(g.points);
            };
            li.append(b);
          }
          li.onclick = () => showCheck({ coords: g.points });
          return li;
        })
      )
    );
  }
  const label = { off: "LiDAR", low: t("build.checks.low"), trees: t("build.checks.trees") };
  if (v.checks.length) {
    kids.push(
      el(
        "ol",
        { className: "list checks-list" },
        ...v.checks.map((c) => {
          const li = el(
            "li",
            { className: `where check-${c.kind}`, title: t("build.checks.show") },
            el("span", { className: "km", textContent: along.num(v.line, c.from_m) }),
            el("span", { className: "tag", textContent: label[c.kind] }),
            el("span", { textContent: c.text })
          );
          li.onclick = () => showCheck(c);
          return li;
        })
      )
    );
  } else kids.push(el("div", { className: "muted", textContent: t("build.checks.nothing") }));
  return kids;
}

build.hl = L.layerGroup(); // the check shown: stays until another one is (or the stage changes)
function showCheck(c) {
  const pts = c.coords.map(ll);
  if (!pts.length) return;
  build.hl.clearLayers();
  if (!build.hl._map) build.hl.addTo(map);
  L.polyline(pts, { color: "#ff2fb4", weight: 14, opacity: 0.45, interactive: false }).addTo(build.hl);
  map.fitBounds(L.latLngBounds(pts).pad(0.6), { maxZoom: 18 });
}

// --- refining the line (L in Build) ---
// The stage's line (the route's, as in Route: the road) is shown as vertices: few where it is straight, more in bends
// (simplified from it). Drag a vertex, drag a faint middle point to add one, right-click to delete. Moved vertices are
// joined by a smooth curve (centripetal Catmull-Rom); between untouched vertices the line stays as it was. Each change
// goes into the line at once (an edit, as in Route): Save keeps it, Update builds from it.
const SIMPLIFY_M = 0.75; // m: how far the shown vertices may let the line stray
const MAX_GAP_M = 30; // m: longest gap between two shown vertices
const KEEP_M = 0.1; // m: the line is kept to this (as the project stores it)
build.verts = []; // [{lat, lon, touched, i}] (i: index in build.base of an untouched vertex), kept while editing
build.base = []; // the line ([lon, lat]) when editing started: the untouched stretches come from it
build.vertsKey = null; // the stage the list belongs to
build.undo = []; // earlier vertex lists
build.redo = []; // vertex lists Ctrl+Z went back from (Ctrl+Y), until the next edit

function metres(lat0) {
  const k = 111320;
  return (p) => [p.lon * k * Math.cos((lat0 * Math.PI) / 180), p.lat * k];
}

// Douglas-Peucker on points {lat, lon}, keeping a vertex at least every maxGap m
function simplify(pts, tol = SIMPLIFY_M, maxGap = MAX_GAP_M) {
  if (pts.length < 3) return pts.slice();
  const xy = pts.map(metres(pts[0].lat));
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    let worst = -1,
      wd = 0;
    const [ax, ay] = xy[a],
      [bx, by] = xy[b];
    const len = Math.hypot(bx - ax, by - ay) || 1e-9;
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs((bx - ax) * (ay - xy[i][1]) - (ax - xy[i][0]) * (by - ay)) / len;
      if (d > wd) {
        wd = d;
        worst = i;
      }
    }
    if (worst > 0 && (wd > tol || len > maxGap)) {
      keep[worst] = 1;
      stack.push([a, worst], [worst, b]);
    } else if (len > maxGap && b - a > 1) {
      const mid = (a + b) >> 1;
      keep[mid] = 1;
      stack.push([a, mid], [mid, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

// the editable vertices of the line: simplified, each with its index in the line
function editVertices(line) {
  const pts = line.map(([lon, lat], i) => ({ lat, lon, touched: false, i }));
  return simplify(pts);
}

// a smooth curve through the vertices (centripetal Catmull-Rom), as [lat, lon]; `before` and `after`, the vertices
// beyond its ends (when there are), set its direction there: it leaves and joins the line around it without a corner
function curveThrough(verts, before = null, after = null) {
  if (verts.length < 2 || (verts.length < 3 && !before && !after)) return verts.map((p) => [p.lat, p.lon]);
  const m = metres(verts[0].lat);
  const xy = verts.map(m);
  const k = 111320,
    c = Math.cos((verts[0].lat * Math.PI) / 180);
  const P = [before ? m(before) : [2 * xy[0][0] - xy[1][0], 2 * xy[0][1] - xy[1][1]], ...xy, after ? m(after) : [2 * xy.at(-1)[0] - xy.at(-2)[0], 2 * xy.at(-1)[1] - xy.at(-2)[1]]];
  const lerp = (a, b, ta, tb, t) => [((tb - t) * a[0] + (t - ta) * b[0]) / (tb - ta), ((tb - t) * a[1] + (t - ta) * b[1]) / (tb - ta)];
  const out = [[verts[0].lat, verts[0].lon]];
  for (let i = 1; i < P.length - 2; i++) {
    const [p0, p1, p2, p3] = [P[i - 1], P[i], P[i + 1], P[i + 2]];
    const d = (a, b) => Math.sqrt(Math.hypot(b[0] - a[0], b[1] - a[1])) + 1e-9;
    const t0 = 0,
      t1 = t0 + d(p0, p1),
      t2 = t1 + d(p1, p2),
      t3 = t2 + d(p2, p3);
    const n = Math.max(2, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 2)); // a point every ~2 m
    for (let s = 1; s <= n; s++) {
      const t = t1 + ((t2 - t1) * s) / n;
      const a1 = lerp(p0, p1, t0, t1, t),
        a2 = lerp(p1, p2, t1, t2, t),
        a3 = lerp(p2, p3, t2, t3, t);
      const b1 = lerp(a1, a2, t0, t2, t),
        b2 = lerp(a2, a3, t1, t3, t);
      const q = lerp(b1, b2, t1, t2, t);
      out.push([q[1] / k, q[0] / (k * c)]);
    }
  }
  return out;
}

// the whole line ([lon, lat]) from the vertices: the line as it was between untouched vertices, a smooth curve
// through each run of moved ones and the vertex either side of it (from the untouched vertex before those to the one
// after: the curve leaves the line and joins it again in its own direction, without a corner)
function lineOf(verts, base) {
  const bent = verts.map((p, i) => !!(p.touched || (verts[i - 1] && verts[i - 1].touched) || (verts[i + 1] && verts[i + 1].touched)));
  const out = [];
  const push = ([lon, lat]) => {
    const q = out.at(-1);
    if (!q || q[0] !== lon || q[1] !== lat) out.push([lon, lat]);
  };
  if (verts.length === 1) push([verts[0].lon, verts[0].lat]);
  let k = 0;
  while (k < verts.length - 1) {
    const a = verts[k],
      b = verts[k + 1];
    if (!bent[k] && !bent[k + 1] && a.i !== undefined && b.i !== undefined && b.i > a.i) {
      for (let i = a.i; i <= b.i; i++) push(base[i]); // untouched: the line as it was
      k++;
      continue;
    }
    let j = k + 1; // a curve from k through the moved vertices to the next untouched one (or the end)
    while (j < verts.length - 1 && bent[j]) j++;
    for (const [lat, lon] of curveThrough(verts.slice(k, j + 1), verts[k - 1], verts[j + 1])) push([lon, lat]);
    k = j;
  }
  return simplify(out.map(([lon, lat]) => ({ lat, lon })), KEEP_M, Infinity).map((p) => [p.lon, p.lat]);
}

let committing = false,
  queued = null;
async function commitRefined(coords, o = state.stage) {
  if (!o) return;
  if (committing) {
    queued = { coords, o }; // after the one running: only the latest edit, into its own stage
    return;
  }
  committing = true;
  keepMissing(o);
  try {
    await api("set_line", o.label, coords);
    await refreshOutline(o);
    delete state.matched[o.label]; // Route matches it to the roads again
    if (state.stage === o && build.view) {
      renderBuilt(build.view); // the line now, over the last build's edges
      loadSidePreview(o).then(() => sayMissing(o)); // its surface colours
    }
    refreshStates(); // Update for this stage, at once
    setStatus(t("build.line.refined", { stage: shown(o), count: coords.length }));
  } catch (e) {
    reportError(e.message);
  } finally {
    committing = false;
    if (queued) {
      const next = queued;
      queued = null;
      commitRefined(next.coords, next.o);
    }
  }
}

function editVerts(change) {
  build.undo.push(build.verts.map((p) => ({ ...p })));
  build.redo = [];
  const verts = build.verts.map((p) => ({ ...p }));
  change(verts);
  build.verts = verts;
  drawPins(build.view);
  commitRefined(lineOf(verts, build.base));
}

// the LiDAR suggestion's stretch put into the line: the vertices between its ends replaced by its points
function useSuggestion(points) {
  const o = state.stage;
  if (!o) return;
  if (build.vertsKey !== o.label || !build.verts.length) startEditing(o);
  const near = (lon, lat) => {
    let best = 0,
      bd = Infinity;
    build.verts.forEach((p, i) => {
      const d = (p.lat - lat) ** 2 + ((p.lon - lon) * Math.cos((lat * Math.PI) / 180)) ** 2;
      if (d < bd) {
        bd = d;
        best = i;
      }
    });
    return best;
  };
  let a = near(points[0][0], points[0][1]),
    b = near(points.at(-1)[0], points.at(-1)[1]);
  let pts = points;
  if (a > b) {
    [a, b] = [b, a];
    pts = points.slice().reverse();
  }
  editVerts((vs) => vs.splice(a + 1, Math.max(0, b - a - 1), ...pts.slice(1, -1).map(([lon, lat]) => ({ lat, lon, touched: true }))));
}

// the points and their undo, of a line that is no longer the stage's
function forgetRefining() {
  Object.assign(build, { verts: [], base: [], vertsKey: null, undo: [], redo: [] });
}

function startEditing(o) {
  build.base = o.trace.map((c) => [...c]);
  build.verts = editVertices(build.base);
  build.vertsKey = o.label;
  build.undo = [];
  build.redo = [];
}

function drawPins(v) {
  build.pinLayer.clearLayers();
  if (!build.pinLayer._map) build.pinLayer.addTo(map);
  const o = state.stage;
  if (!o || build.show === "3d") return;
  if (!build.pinEdit) return; // the line itself is drawn with the road (fillRoad)
  if (build.vertsKey !== o.label || !build.verts.length) startEditing(o);
  const verts = build.verts;
  // the line as edited
  const shownLine = lineOf(verts, build.base).map(([lon, lat]) => [lat, lon]);
  L.polyline(shownLine, { color: "#1d2228", weight: 6, opacity: 0.5, interactive: false }).addTo(build.pinLayer);
  L.polyline(shownLine, { color: "#ff2fb4", weight: 3, opacity: 0.95, interactive: false }).addTo(build.pinLayer);
  const view = map.getBounds().pad(0.3);
  verts.forEach((p, i) => {
    if (!view.contains([p.lat, p.lon])) return;
    const end = i === 0 || i === verts.length - 1;
    const m = L.marker([p.lat, p.lon], {
      draggable: true, // the ends too: the line then starts or ends where they are dropped
      zIndexOffset: 2000,
      icon: L.divIcon({ className: "", html: `<div class="cl-vtx${p.touched ? " touched" : ""}${end ? " end" : ""}"></div>`, iconSize: [12, 12], iconAnchor: [6, 6] }),
    }).addTo(build.pinLayer);
    m.on("dragend", () => {
      const q = m.getLatLng();
      editVerts((vs) => Object.assign(vs[i], { lat: q.lat, lon: q.lng, touched: true }));
    });
    if (end) return; // an end stays (it can be moved, not removed)
    m.on("dblclick", (e) => {
      L.DomEvent.stop(e.originalEvent); // not the map's zoom
      if (!p.touched) editVerts((vs) => (vs[i].touched = true)); // where it is: the line rounded through it
    });
    m.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      editVerts((vs) => {
        vs.splice(i, 1);
        if (vs[i - 1]) vs[i - 1].touched = true;
        if (vs[i]) vs[i].touched = true;
      });
    });
  });
  for (let i = 0; i + 1 < verts.length; i++) {
    const a = verts[i],
      b = verts[i + 1];
    const mid = [(a.lat + b.lat) / 2, (a.lon + b.lon) / 2];
    if (!view.contains(mid)) continue;
    const h = L.marker(mid, {
      draggable: true,
      icon: L.divIcon({ className: "", html: '<div class="cl-mid"></div>', iconSize: [10, 10], iconAnchor: [5, 5] }),
    }).addTo(build.pinLayer);
    h.on("dragend", () => {
      const q = h.getLatLng();
      editVerts((vs) => vs.splice(i + 1, 0, { lat: q.lat, lon: q.lng, touched: true }));
    });
  }
}

async function undoManual() {
  const prev = build.undo.pop();
  if (!prev) return;
  build.redo.push(build.verts.map((p) => ({ ...p })));
  build.verts = prev;
  drawPins(build.view);
  await commitRefined(lineOf(prev, build.base));
}

async function redoManual() {
  const next = build.redo.pop();
  if (!next) return setStatus(t("build.line.noRedo"));
  build.undo.push(build.verts.map((p) => ({ ...p })));
  build.verts = next;
  drawPins(build.view);
  await commitRefined(lineOf(next, build.base));
}

function togglePins(on) {
  build.pinEdit = on === undefined ? !build.pinEdit : on;
  if (build.pinEdit) build.verts = []; // a fresh vertex list each time editing starts; kept after it, for Ctrl+Z and Ctrl+Y
  $("map").classList.toggle("pinning", build.pinEdit);
  if (build.view) {
    if (build.show !== "3d") drawBuilt(build.view);
    renderChecks(build.view);
    drawPins(build.view);
  }
  updateTools();
}

// only the vertices in view are shown: redraw them when the map moves
map.on("moveend", () => {
  if (state.stepNo === STEP.build && build.pinEdit && build.view) drawPins(build.view);
});

// the lines over a picture view (terrain, point cloud) in their own group: holding Space hides them, not the picture
build.lines = L.layerGroup();
function linesOver(g) {
  build.lines.clearLayers();
  build.lines.addTo(g);
  return build.lines;
}
const pictureView = () => ["terrain", "pointcloud", "canopy", "surface"].includes(build.show);
build.centre = L.layerGroup(); // the centre line view's coloured line and bridges (drawCentre)
// what holding Space hides in this view: the lines over a picture; the centre line and the side roads; else
// (empty) the whole layer
function peekGroups() {
  if (pictureView()) return [build.lines];
  if (build.show === "centreline") return [build.centre, toggles.junctions.group].filter(Boolean);
  return [];
}

// --- the road surface: the area grown from the OSM lines over the point cloud, on the point cloud ---
async function drawSurface(v) {
  const o = state.stage;
  if (!o) return;
  let sf, pc;
  try {
    sf = await viewCache.get("surface_view", o, t("build.surface.drawing"));
    pc = await viewCache.get("pointcloud_view", o);
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || build.show !== "surface") return;
  const g = build.layer;
  g.clearLayers();
  if (!sf.exists) {
    showLegend(el("div", { className: "legend-head", textContent: t("build.surface.head") }), el("div", { textContent: t("build.surface.none") }));
    return;
  }
  if (pc.exists) for (const tile of pc.tiles) L.imageOverlay(tile.url, [tile.south_west, tile.north_east], { opacity: 0.9, interactive: false }).addTo(g);
  for (const tile of sf.tiles) L.imageOverlay(tile.url, [tile.south_west, tile.north_east], { opacity: 1, interactive: false }).addTo(g);
  // the lines over it (holding Space hides them, the surface stays): OSM, side roads, the centre line the build uses
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  showLegend(
    el("div", { className: "legend-head", textContent: t("build.surface.firstCut") }),
    el("div", { className: "muted", textContent: t("build.surface.grown", { ha: ((sf.road_m2 || 0) / 10000).toFixed(2) }) }),
    ...(sf.surfaces || [{ surface: t("build.surface.road"), color: "rgba(255,138,61,0.6)" }]).map((s) => legendRow(s.color, s.surface)),
    el("div", { className: "muted", textContent: t("build.surface.trees") }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v)
  );
}

// --- the canopy: vegetation height along the route, with the stretches the build treats as road under trees ---
async function drawCanopy(v) {
  const o = state.stage;
  if (!o) return;
  let cv;
  try {
    cv = await viewCache.get("canopy_view", o, t("build.canopy.drawing"));
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || build.show !== "canopy") return;
  const g = build.layer;
  g.clearLayers();
  if (!cv.exists) {
    showLegend(el("div", { className: "legend-head", textContent: t("build.canopy.head") }), el("div", { textContent: t("build.canopy.none") }));
    return;
  }
  for (const tile of cv.tiles) L.imageOverlay(tile.url, [tile.south_west, tile.north_east], { opacity: 1, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  let underKm = 0;
  if (v.built && !build.pinEdit) {
    const pts = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
    // the stretches under trees (the centre line keeps near OSM there; the point cloud sees little)
    let a = -1;
    for (let i = 0; i <= pts.length; i++) {
      const on = i < pts.length && v.line.trees[i];
      if (on && a < 0) a = i;
      if (!on && a >= 0) {
        if (i - a > 1) {
          const [from, to] = along.ends(v.line, v.line.m[a], v.line.m[i - 1]);
          L.polyline(pts.slice(a, i), { color: "#0b3d17", weight: 9, opacity: 0.85, interactive: false }).addTo(ln);
          L.polyline(pts.slice(a, i), { color: "#9be15d", weight: 3, dashArray: "2 6", opacity: 1 })
            .bindTooltip(t("build.canopy.under", { from, to }), { sticky: true })
            .addTo(ln);
          underKm += (v.line.m[i - 1] - v.line.m[a]) / 1000;
        }
        a = -1;
      }
    }
  }
  showLegend(
    el("div", { className: "legend-head", textContent: t("build.canopy.legend") }),
    el("div", { className: "muted", textContent: t("build.canopy.res", { res: cv.res, buffer: cv.buffer_m, show: cv.show_m }) }),
    legendRow("rgba(186,228,150,0.6)", t("build.canopy.shrubs", { tree: cv.tree_m })),
    legendRow("rgb(95,160,80)", t("build.canopy.trees", { tree: cv.tree_m })),
    legendRow("rgb(18,92,34)", t("build.canopy.tall", { full: cv.full_m })),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    legendRow("#9be15d", underKm ? t("build.canopy.roadUnderKm", { km: underKm.toFixed(2) }) : t("build.canopy.roadUnder"), true)
  );
}

// --- the terrain: the LiDAR ground along the route, shaded (road cuts and banks show, also under trees) ---
async function drawTerrain(v) {
  const o = state.stage;
  if (!o) return;
  let hs;
  try {
    hs = await viewCache.get("terrain_view", o, t("build.terrain.drawing"));
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (state.stage !== o || build.show !== "terrain") return;
  const g = build.layer;
  g.clearLayers();
  if (!hs.exists) {
    showLegend(el("div", { className: "legend-head", textContent: t("build.terrain.head") }), el("div", { textContent: t("build.terrain.none") }));
    return;
  }
  for (const tile of hs.tiles) L.imageOverlay(tile.url, [tile.south_west, tile.north_east], { opacity: 1, interactive: false }).addTo(g);
  const ln = linesOver(g);
  drawSuggestion(v, ln);
  drawJunctions(v, ln);
  drawRoad(v, ln);
  showLegend(
    el("div", { className: "legend-head", textContent: t("build.terrain.legend") }),
    el("div", { className: "muted", textContent: t("build.terrain.res", { res: hs.res, buffer: hs.buffer_m }) }),
    el("div", { className: "legend-sep" }),
    ...roadRows(v),
    suggestionRow(t("build.terrain.suggestion"))
  );
}

// the LiDAR suggestion over the map: where the terrain search finds the road bed (advice; "Use" takes a stretch)
const SUGGEST_COLOR = "#29b6f6";
function drawSuggestion(v, g) {
  const sg = toggleGroup("suggest", g);
  if (!v || !v.suggestion) return;
  const pts = v.suggestion.lat.map((la, i) => [la, v.suggestion.lon[i]]);
  L.polyline(pts, { color: "#1d2228", weight: 5, opacity: 0.5, interactive: false }).addTo(sg);
  L.polyline(pts, { color: SUGGEST_COLOR, weight: 2.5, dashArray: "6 5", opacity: 1 }).bindTooltip(t("build.suggestion.tip"), { sticky: true }).addTo(sg);
}
const suggestionRow = (text) => toggleRow("suggest", SUGGEST_COLOR, text, t("build.suggestion.title"));

// junctions: each side road that leaves the route, its first metres from OSM (the junctions step); kept ones solid,
// paths and the like (off by default) dashed; a dot where the side road stops (the tape)
const JUNCTION_COLOR = "#ff8a3d";
// Build draws the side roads as they are now (Route's, edited or not: what the next Update uses), editable like
// in Route (a click: their settings); without them yet, those of the last build
function drawJunctions(v, g) {
  const jg = toggleGroup("junctions", g);
  build.sideDrawn = true;
  const sr = state.preview && state.stage && state.preview.label === state.stage.label && state.preview.side_roads;
  if (sr) {
    sr.roads.forEach((r, i) => {
      const pts = r.coords.map(ll);
      const sel = sideSelected() === i;
      const len = cumulativeKm(r.coords).at(-1) * 1000;
      if (sel) L.polyline(pts, { color: "#ffffff", weight: 16, opacity: 0.85, interactive: false }).addTo(jg);
      L.polyline(pts, { color: SIDE_COLOR, weight: sel ? 9 : 7, opacity: 0.9, interactive: false }).addTo(jg);
      const line = L.polyline(pts, { color: r.surface ? surfaceColor(r.surface) : SIDE_COLOR, weight: sel ? 5 : 3.5, opacity: 1 })
        .bindTooltip(t("build.side.tip", { name: r.name || t("build.side.noName"), surface: r.surface || t("build.side.noSurface"), len: len.toFixed(0) }), { sticky: true })
        .addTo(jg);
      line.on("click", (e) => {
        if (sideDraw.on) return; // drawing: the click is a point (the map takes it)
        L.DomEvent.stop(e);
        sideRoadPopup(e.latlng, i);
      });
      L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: SIDE_COLOR, fillOpacity: 1, interactive: false }).addTo(jg);
    });
    return;
  }
  if (!v || !v.junctions) return;
  for (const r of v.junctions) {
    const pts = r.lat.map((la, i) => [la, r.lon[i]]);
    const name = r.name ? ` "${r.name}"` : "";
    const stop = t(`build.junction.stop.${r.stop}`, { len: r.length_m, defaultValue: `${r.length_m} m` });
    const tip =
      t("build.junction.tip", { at: v.line ? along.text(v.line, r.m) : km(r.m / 1000), side: t(`build.junction.side.${r.side}`, { defaultValue: r.side }), what: `${r.highway}${name}${r.acr_surface ? ` · ${r.acr_surface}` : ""}`, stop }) +
      (r.enabled ? "" : ` · ${t("build.junction.off")}`);
    L.polyline(pts, { color: "#1d2228", weight: r.enabled ? 6 : 4, opacity: 0.6, interactive: false }).addTo(jg);
    L.polyline(pts, { color: r.enabled ? JUNCTION_COLOR : "#c8c8c8", weight: r.enabled ? 3.5 : 2, dashArray: r.enabled ? null : "3 4", opacity: 1 })
      .bindTooltip(tip, { sticky: true })
      .addTo(jg);
    if (r.enabled && r.stop === "length") {
      L.circleMarker(pts[pts.length - 1], { radius: 3, color: "#1d2228", weight: 1.5, fillColor: JUNCTION_COLOR, fillOpacity: 1 }).bindTooltip(tip).addTo(jg);
    }
  }
}
// the junctions layer drawn again in place (a side road changed in Build)
function redrawJunctions() {
  const t = toggles.junctions;
  if (!t.host) return;
  if (t.group) t.host.removeLayer(t.group);
  drawJunctions(build.view, t.host);
}
// Build edits the session's side roads too: they come with Route's preview of the stage
async function loadSidePreview(o) {
  try {
    const p = await api("preview", o.label, state.opts);
    if (state.stage !== o || state.stepNo !== STEP.build) return;
    state.preview = p;
    redrawJunctions();
    fillRoad();
    boxes.legend(); // the side roads' and surfaces' boxes
    await outlineOf(o, p);
    drawStates(); // on the tree's row, if drawn again
  } catch (_) {} // the stage's roads not matched (no file yet): the last build's side roads stay
}
const junctionRow = (v) => {
  const sr = state.preview && state.stage && state.preview.label === state.stage.label && state.preview.side_roads;
  if (sr) return toggleRow("junctions", JUNCTION_COLOR, t("build.side.row", { count: sr.roads.length }), t("build.side.row.title"));
  const js = (v && v.junctions) || [];
  const n = new Set(js.map((r) => r.junction)).size;
  return toggleRow("junctions", JUNCTION_COLOR, t("build.junction.row", { junctions: n, kept: js.filter((r) => r.enabled).length }), t("build.junction.row.title"));
};

// lines the legend shows or hides with a checkbox, without a redraw: each in its own group; view[key] is kept
// between runs (suggest: the LiDAR suggestion, osm: the OpenStreetMap road; junctions: the side roads, the map's box
// the other steps share, boxes.js)
const toggles = { suggest: { group: null, host: null }, osm: { group: null, host: null }, junctions: { group: null, host: null } };
const toggleKey = (key) => (key === "junctions" ? BOX_KEYS.side : key);
function toggleGroup(key, host) {
  const t = toggles[key];
  t.group = L.layerGroup();
  t.host = host;
  if (view[toggleKey(key)] !== false) t.group.addTo(host);
  return t.group;
}
function toggleRow(key, color, text, title) {
  const box = el("input", { type: "checkbox", id: `legend-${key}`, checked: view[toggleKey(key)] !== false });
  box.addEventListener("change", () => {
    view[toggleKey(key)] = box.checked;
    saveView();
    const { group, host } = toggles[key];
    if (group && host) box.checked ? group.addTo(host) : host.removeLayer(group);
  });
  return el("label", { className: "legend-toggle", title }, box, el("span", { className: "dash", style: `border-color:${color}` }), el("span", { textContent: text }));
}
// the stage's line as it is now, when it differs from the last build (refined, or saved and not built yet): the map
// shows the last build, this blue dashed line is what Update builds from
function lineNow(v) {
  const o = state.stage;
  const behind = (v && v.status ? v.status : []).some((r) => (r.step === "route" || r.step === "centreline") && r.state !== "ok");
  return o && v && v.built && (v.route_changed || o.edited || behind) ? o.trace : null;
}
// --- the road: the stage's line as it is now, coloured by surface (its placemarks, as in Route), and its edges at the
// last build's LiDAR width (faded when the line changed since) ---
build.road = { group: null, v: null };
function drawRoad(v, host, edges = true) {
  build.road = { group: L.layerGroup().addTo(host), v, edges };
  fillRoad();
}
function fillRoad() {
  const { group: g, v, edges } = build.road;
  if (!g) return;
  g.clearLayers();
  const o = state.stage;
  if (!o || !v || !v.built || build.pinEdit) return;
  const stale = !!lineNow(v);
  if (stale) {
    // the line changed since the last build: its line white dashed (blue dashed is the LiDAR suggestion; the
    // edges come back with Update)
    const built = v.line.lat.map((la, i) => [la, v.line.lon[i]]);
    L.polyline(built, { color: "#1d2228", weight: 6, opacity: 0.75, interactive: false }).addTo(g);
    L.polyline(built, { color: "#ffffff", weight: 3, opacity: 1, dashArray: "8 6" }).bindTooltip(t("build.road.lastLine"), { sticky: true }).addTo(g);
  } else {
    for (const side of edges ? roadEdges(v.line) : []) {
      L.polyline(side, { color: "#1d2228", weight: 3, opacity: 0.5, interactive: false }).addTo(g);
      L.polyline(side, { color: "#ffffff", weight: 1.5, opacity: 1, interactive: false }).addTo(g);
    }
  }
  const p = state.preview;
  const segs = p && p.label === o.label && boxOn("surfaces") && p.segments; // hidden: the legend's box
  if (!segs) {
    L.polyline(o.trace.map(ll), { color: "#1d2228", weight: 6, opacity: 0.6, interactive: false }).addTo(g);
    L.polyline(o.trace.map(ll), { color: "#ffd400", weight: 3, opacity: 1, interactive: false }).addTo(g);
    return;
  }
  for (const seg of segs) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), { color: run ? "#ffffff" : casingFor(surfaceColor(seg.style)), weight: run ? 5 : 7, opacity: 0.9, interactive: false }).addTo(g);
  }
  for (const seg of segs) {
    const run = seg.style === "runup" || seg.style === "runout";
    L.polyline(seg.coords.map(ll), { color: run ? RUN_COLOR : surfaceColor(seg.style), weight: run ? 3 : 4, dashArray: run ? "6 6" : null, opacity: 1, interactive: false }).addTo(g);
  }
}
// the edges of the built road ([[lat, lon], ...] left and right): its width either side of its line
function roadEdges(line) {
  const k = 111320,
    c = Math.cos((line.lat[0] * Math.PI) / 180);
  const n = line.lat.length,
    left = [],
    right = [];
  for (let i = 0; i < n; i++) {
    const i0 = Math.max(0, i - 1),
      i1 = Math.min(n - 1, i + 1);
    const dx = (line.lon[i1] - line.lon[i0]) * k * c,
      dy = (line.lat[i1] - line.lat[i0]) * k;
    const d = Math.hypot(dx, dy) || 1,
      h = line.width[i] / 2;
    const ex = (-dy / d) * h,
      ey = (dx / d) * h;
    left.push([line.lat[i] + ey / k, line.lon[i] + ex / (k * c)]);
    right.push([line.lat[i] - ey / k, line.lon[i] - ex / (k * c)]);
  }
  return [left, right];
}
const roadRows = (v) => {
  const row = (style, text) => el("div", {}, el("span", { className: "swatch", style }), el("span", { textContent: text }));
  return [
    row("background:linear-gradient(90deg,#fbc02d 50%,#8d6e63 50%)", t("build.road.line")),
    lineNow(v)
      ? row("background:repeating-linear-gradient(90deg,#fff 0 6px,#1d2228 6px 10px);height:3px", t("build.road.lastDashed"))
      : row("background:#fff;height:2px", t("build.road.edges")),
  ];
};

// the language changed (Settings): what Build drew, drawn again in it from what it holds (the app is not asked again)
// text only: no network, no 3D scene, and only what belongs to the selected stage (build.view / build.ir stay the
// last stage loaded until the selected one's arrive)
onLanguage(() => {
  if (state.stepNo !== STEP.build) return;
  updateBuildButtons();
  drawStates();
  if (!state.stage) {
    $("build-title").textContent = t("build.title");
    $("build-meta").replaceChildren(el("div", { className: "muted", textContent: t("build.none") }));
    return;
  }
  const mine = build.view && build.view.stage_id === state.stage.stage_id;
  if (!mine) return drawRoadside();
  if (build.ir) renderIr(build.ir);
  if (build.show === "3d") {
    // the panels only: drawBuilt would show the 3D scene again
    renderSteps(buildRows(build.view.status || []));
    renderResult(build.view);
    renderStart(build.view);
    renderChecks(build.view);
    viewNote(build.view);
  } else renderBuilt(build.view, false);
  drawRoadside();
});
