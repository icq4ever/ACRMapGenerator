"use strict";
// --- the drawn line: points to drag, faint middle points to drag in a new one, right-click to delete ---
// points: the route's points instead (P: points.js), the line followed along the roads from one to the next
function toggleLine(on, points = false) {
  const want = on === undefined ? !(state.lineEdit && state.linePoints === points) : on;
  if (want && !state.stage) {
    start.stageFirst("route.line.selectFirst");
    return;
  }
  if (want && state.edit) toggleEdit(false);
  if (want && measure.on) measure.finish();
  if (want && isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  state.lineEdit = want;
  state.linePoints = want && points;
  extendFrom = null;
  map.getContainer().classList.toggle("line-editing", want);
  // the stage's line as it was drawn (by surface) is hidden while it is edited, as in Build: only the line edited shows
  if (want) map.removeLayer(layers.route);
  else if (routeOn.value && state.stepNo === STEP.route) layers.route.addTo(map); // Terrain draws its own road
  drawOverview(); // and its overview line (drawn until it is matched to the roads)
  updateTools();
  drawLineHandles();
  setStatus(want ? lineHint() : "");
  if (state.linePoints && drawing.follow) routePoints.roads(state.stage);
}
const lineHint = () =>
  t(state.linePoints ? "route.points.editing" : "route.line.editing", { stage: shown(state.stage), how: t(drawing.follow ? "route.line.alongRoads" : "route.line.straight"), max: fmtM(EXTEND_MAX_M) });

// the line's vertices as Build shows them (build.js): few where it is straight, more in bends; moved ones are joined
// by a smooth curve, the line between untouched ones stays as it was. Each change is one edit (Ctrl+Z). The vertices
// stay while the line is what they made (as in Build); the line changed otherwise (undo, extended, rounded, another
// stage), they are taken from it again.
const lineVerts = { label: null, base: null, verts: null, line: null };
const sameLine = (a, b) => a && b && a.length === b.length && a.every((p, i) => Math.abs(p[0] - b[i][0]) < 2e-7 && Math.abs(p[1] - b[i][1]) < 2e-7);
// whether the line at its point i is a curve as a refined line is kept (#219): a double-click or a drag makes a curve,
// written as points ~2 m apart with those within KEEP_M of it dropped, so a point there turns about 8 KEEP_M / its
// spacing (radians) and no more; a line as drawn or imported turns at its points far more for their spacing. Saved
// lines are only points: this tells what was refined without keeping any record of it
function curveAt(line, i) {
  if (i === undefined || i <= 0 || i >= line.length - 1) return true;
  const m = metres(line[i][1]);
  const [a, b, c] = [line[i - 1], line[i], line[i + 1]].map(([lon, lat]) => m({ lat, lon }));
  const s = (Math.hypot(b[0] - a[0], b[1] - a[1]) + Math.hypot(c[0] - b[0], c[1] - b[1])) / 2;
  const turn = Math.abs(((Math.atan2(c[1] - b[1], c[0] - b[0]) - Math.atan2(b[1] - a[1], b[0] - a[0]) + 3 * Math.PI) % (2 * Math.PI)) - Math.PI);
  return turn <= (1.5 * 8 * KEEP_M) / Math.max(s, 0.5) + Math.PI / 180;
}
function drawLineHandles() {
  if (!drawing.on) pointPins.clear();
  lineLayer.clearLayers();
  const o = state.stage;
  if (!state.lineEdit || !o) return;
  if (state.linePoints) return routePoints.draw();
  if (lineVerts.label !== o.label || !sameLine(lineVerts.line, o.trace)) {
    const b = o.trace.map((c) => [...c]);
    Object.assign(lineVerts, { label: o.label, base: b, verts: editVertices(b), line: b });
  }
  const { base, verts } = lineVerts;
  const lineFrom = (vs) => lineOf(vs, base).map(([lon, lat]) => [lat, lon]);
  // the line now (the vertices kept may have made it from `base`, the line when editing started)
  const poly = L.polyline(o.trace.map(ll), { pane: "lineEdit", color: "#d93025", weight: 3, dashArray: "6 5", interactive: false }).addTo(lineLayer);
  const vIcon = L.divIcon({ className: "", html: '<div class="vtx"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
  // a point not refined yet (neither dragged nor double-clicked): filled light red, to see what is left to do (#219)
  const rawIcon = L.divIcon({ className: "", html: '<div class="vtx raw"></div>', iconSize: [12, 12], iconAnchor: [6, 6] });
  // the line's start and end: larger, and a click (not a drag) chooses one to extend from
  const endIcon = (sel) => L.divIcon({ className: "", html: `<div class="vtx end${sel ? " sel" : ""}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] });
  const mIcon = L.divIcon({ className: "", html: '<div class="mid"></div>', iconSize: [10, 10], iconAnchor: [5, 5] });
  // the vertices after a change: the line (a curve through the moved ones) on the map while dragging, then committed
  const changed = (change) => {
    const vs = verts.map((p) => ({ ...p }));
    change(vs);
    return vs;
  };
  const commit = (change) => {
    const vs = changed(change);
    const line = lineOf(vs, base);
    Object.assign(lineVerts, { verts: vs, line }); // kept: the next draw finds the line they made
    return commitLineEdit((c) => c.splice(0, c.length, ...line));
  };
  const moveTo = (i, q) => (vs) => Object.assign(vs[i], { lat: q.lat, lon: q.lng, touched: true });
  const insertAt = (i, q) => (vs) => vs.splice(i + 1, 0, { lat: q.lat, lon: q.lng, touched: true });
  verts.forEach((p, i) => {
    const end = i === 0 ? "start" : i === verts.length - 1 ? "end" : null;
    // refined: dragged or double-clicked, or beside one (the curve through it goes through its neighbours too: lineOf),
    // or where the line is a curve already (refined before, or straight): curveAt
    const refined = p.touched || !!(verts[i - 1] && verts[i - 1].touched) || !!(verts[i + 1] && verts[i + 1].touched) || curveAt(base, p.i);
    const v = end
      ? L.marker([p.lat, p.lon], { icon: endIcon(extendFrom === end), draggable: true, zIndexOffset: 2100, title: t(`route.line.${end}Tip`) })
      : L.marker([p.lat, p.lon], { icon: refined ? vIcon : rawIcon, draggable: true, zIndexOffset: 2000 });
    if (!end) // at once on mouse over, not the browser's slow title
      v.bindTooltip(
        refined
          ? t("route.line.smoothTip")
          : t("route.line.cornerTip"),
        { direction: "top", offset: [0, -8], className: "vtx-tip" }
      );
    if (end)
      v.on("click", () => {
        extendFrom = extendFrom === end ? null : end; // a second click lets go of it
        drawLineHandles();
        setStatus(extendFrom ? t(`route.line.extendFrom_${end}`, { stage: shown(o), max: fmtM(EXTEND_MAX_M) }) : "");
      });
    v.on("drag", (e) => poly.setLatLngs(lineFrom(changed(moveTo(i, e.latlng)))));
    if (!end)
      v.on("dblclick", (e) => {
        L.DomEvent.stop(e.originalEvent); // not the map's zoom
        if (!p.touched) commit((vs) => (vs[i].touched = true)); // where it is: the line rounded through it
      });
    v.on("dragend", () => commit(moveTo(i, v.getLatLng())));
    v.on("contextmenu", (e) => {
      L.DomEvent.preventDefault(e.originalEvent);
      if (verts.length > 2)
        commit((vs) => {
          vs.splice(i, 1);
          if (vs[i - 1]) vs[i - 1].touched = true;
          if (vs[i]) vs[i].touched = true;
        });
    });
    v.addTo(lineLayer);
  });
  for (let i = 0; i + 1 < verts.length; i++) {
    const a = verts[i],
      b = verts[i + 1];
    const m = L.marker([(a.lat + b.lat) / 2, (a.lon + b.lon) / 2], {
      icon: mIcon,
      draggable: true,
      zIndexOffset: 1500,
      title: t("route.line.midTip"),
    });
    m.on("drag", (e) => poly.setLatLngs(lineFrom(changed(insertAt(i, e.latlng)))));
    m.on("dragend", () => commit(insertAt(i, m.getLatLng())));
    m.addTo(lineLayer);
  }
}

async function commitLineEdit(change) {
  const o = state.stage;
  const before = o.trace.map((c) => [...c]);
  const coords = before.map((c) => [...c]);
  change(coords);
  pushUndo(o, { line: before });
  await commitLine(o, coords);
}

async function commitLine(o, coords) {
  keepMissing(o);
  try {
    await api("set_line", o.label, coords);
    forgetRefining(); // Build's points were of the line before, and its Ctrl+Z would bring that one back
    await refreshOutline(o);
    drawLineHandles();
    delete state.matched[o.label];
    drawOverview();
    if (onTerrainStep()) state.preview = null; // Terrain reads it again when the editing is done
    else {
      await loadPreview(); // matched to the roads again
      sayMissing(o);
    }
  } catch (e) {
    reportError(e.message);
  }
}

// adding: a click on the map while editing opens a small menu at that point (snapped to the route)
const TIMING_WORDS = [["start", ""], ["split", "1·2"], ["finish", ""], ["stop", ""]]; // and the text in its badge
// the surfaces with their own button in the placemark menu (the others are in its list)
const QUICK_SURFACES = ["TarmacSmooth", "GravelHard", "GravelFine", "Concrete"];

// the placemark menu: timing badges, the main surfaces, the others in a list; for an existing placemark also
// "delete". Used to add a placemark (a click on the map) and to change one (a click on it).
function markMenu(at, title, pick, { current = null, look = null, onDelete = null } = {}) {
  const box = el("div", { className: "add-menu" });
  const choose = (word) => {
    map.closePopup();
    pick(word);
  };
  const row1 = el("div", { className: "add-row" });
  for (const [word, text] of TIMING_WORDS) {
    const b = el("button", { className: `badge timing ${word}`, textContent: text, title: word });
    if (current === word) b.classList.add("current");
    b.onclick = () => choose(word);
    row1.append(b);
  }
  const row2 = el("div", { className: "add-row" });
  // the surface is the physics; the look (below) only how the stretch is drawn
  row2.append(el("span", { className: "muted", textContent: t("route.menu.drives"), title: t("route.menu.drives.title") }));
  for (const s of QUICK_SURFACES) {
    const b = el("button", { className: "badge surface", textContent: abbrev(s), title: surfaceLabel(s) });
    if (current === s) b.classList.add("current");
    b.onclick = () => choose(s);
    row2.append(b);
  }
  const more = el("select", { title: t("route.menu.more.title") }, el("option", { value: "", textContent: t("route.menu.more") }));
  // as Terrain's menu: the road's surfaces first, the others (short stretches, not a road's) apart
  const rest = state.info.surfaces.filter((s) => !QUICK_SURFACES.includes(s.name));
  const isRoad = (s) => s.looks && s.looks.length;
  for (const [label, list] of [[t("route.menu.road"), rest.filter(isRoad)], [t("route.menu.other"), rest.filter((s) => !isRoad(s))]]) {
    if (list.length) more.append(el("optgroup", { label }, ...list.map((s) => el("option", { value: s.name, textContent: surfaceLabel(s.name), selected: current === s.name }))));
  }
  more.onchange = () => more.value && choose(more.value);
  row2.append(more);
  box.append(el("div", { className: "muted", textContent: title }), row1, row2);
  // a surface change's look: the road its stretch is drawn as (how it drives is its surface's)
  if (look && looksOf(look.surface).length) {
    const sel = roadLookSelect(look.surface, look.value, t("route.menu.look")); // as the Terrain step's (view.js)
    sel.onchange = () => {
      map.closePopup();
      look.pick([look.surface, sel.value].filter(Boolean).join(" "));
    };
    box.append(el("div", { className: "add-row" }, sel));
  }
  if (onDelete) {
    const del = el("button", { className: "danger", textContent: t("route.menu.delete") });
    del.onclick = () => {
      map.closePopup();
      onDelete();
    };
    box.append(del);
  }
  L.popup({ closeButton: true, autoPan: true }).setLatLng(at).setContent(box).openOn(map);
}

map.on("click", (e) => {
  if (!state.edit || measure.on || drawing.on) return;
  const at = snapToRoute(e.latlng, 30);
  // with a variant open, its start, finish, stop or a split (#529); a surface is the stage's, every variant's
  markMenu(at, at === e.latlng ? t("route.menu.addHere") : t("route.menu.addOnRoute"), (word) =>
    variants.shown() && TIMING_WORDS.some(([w]) => w === word) ? variants.setPoint(word, at) : editMarks((ms) => ms.push({ name: markName(word), lat: at.lat, lon: at.lng }))
  );
});

document.addEventListener("contextmenu", (e) => {
  if (state.info && state.info.debug) return;
  if (e.target instanceof Element && e.target.closest("pre, input, select, textarea")) return;
  e.preventDefault();
});

// --- drawing a new stage: click points; legs between them follow the roads (F: straight), Enter / double-click
// to finish, Backspace to take back the last leg, Esc to cancel. The points and the line can be dragged meanwhile
// (points.js), Ctrl+Z takes back the last change ---
const drawLayer = L.layerGroup().addTo(map);
const drawing = {
  on: false,
  name: "",
  pts: [], // the points so far, each with its leg (points.js), for the clicks that have come back
  past: [], // `pts` before each change, for Ctrl+Z
  queue: [], // clicks still waiting for their leg (drawn straight meanwhile)
  follow: true,
  busy: false,
  naming: false, // the project of a first stage is being named: the line stays, not to be changed meanwhile
  rubber: null,
  start(name) {
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.finish();
    Object.assign(this, { on: true, name, pts: [], past: [], queue: [], busy: false, finishing: false });
    map.getContainer().classList.add("drawing");
    // the stage shows in the tree right away
    const tree = $("tree").querySelector("ul");
    if (tree) {
      tree.append(
        el(
          "li",
          { id: "drawing-node" },
          el("div", { className: "node stage sel" }, el("span", { className: "twisty" }), el("span", { className: "lineicon", style: `background:${view.colour}` }), el("span", { className: "name", textContent: name }), el("span", { className: "info", textContent: t("route.draw.drawing") }))
        )
      );
    }
    start.update();
    this.draw();
    // the roads around the map's centre now, so the first legs come back fast
    this.hint(t("route.draw.gettingRoads"));
    const c = map.getCenter();
    api("draw_snap", [c.lng, c.lat])
      .then(() => this.on && !this.busy && this.hint())
      .catch((e) => reportError(e.message))
      .finally(() => pollLog(false));
  },
  hint(extra) {
    if (!this.on) return;
    setStatus(
      t("route.draw.hint", { stage: this.name, length: this.lengthText(), how: t(this.follow ? "route.draw.following" : "route.draw.straight") }) + (extra ? ` · ${extra}` : "")
    );
  },
  toggleFollow() {
    this.follow = !this.follow;
    this.hint();
  },
  stop() {
    this.on = false;
    this.queue = [];
    pointPins.clear();
    drawLayer.clearLayers();
    if (this.rubber) map.removeLayer(this.rubber), (this.rubber = null);
    const node = $("drawing-node");
    if (node) node.remove();
    map.getContainer().classList.remove("drawing");
    this.tell();
    setStatus("");
  },
  cancel() {
    if (this.naming) return; // its project is being named: that dialog's Cancel comes back to the line
    if (this.pts.length + this.queue.length > 1 && !confirm(t("route.draw.cancel", { stage: this.name }))) return;
    this.stop();
    start.update();
  },
  told: "", // the stage whose line the app was told is being drawn: closing it asks about the line
  tell() {
    const name = this.on && this.pts.length + this.queue.length > 1 ? this.name : "";
    if (name === this.told) return;
    this.told = name;
    api("drawing_line", name).catch((e) => reportError(e.message));
  },
  // the last point away
  undo() {
    if (pointPins.dragging) return;
    if (this.queue.length) this.queue.pop();
    else if (this.pts.length && !this.busy) this.set(this.pts.slice(0, -1));
    this.draw();
  },
  // the last change taken back: a point added, dragged or deleted
  undoChange() {
    if (pointPins.dragging) return;
    if (this.queue.length) this.queue.pop();
    else if (this.past.length && !this.busy) this.pts = this.past.pop();
    this.draw();
    this.hint();
  },
  set(pts) {
    this.past.push(this.pts);
    this.pts = pts;
  },
  // a point dragged (or a new one, out of the line) or deleted: the legs beside it again
  async change(i, to, insert) {
    if (!this.on || this.busy) return;
    const { pts, follow } = this;
    this.busy = true;
    pointPins.wait();
    this.hint(follow ? t("route.draw.followingWait") : "");
    let r = null;
    try {
      r = await changePoint(pts, i, to, { insert, follow });
    } catch (e) {
      reportError(e.message);
    }
    pollLog(false);
    if (!this.on || this.pts !== pts) return; // cancelled meanwhile (another stage may be being drawn)
    this.busy = false;
    if (r) this.set(r.pts);
    this.draw();
    if (r) this.hint(follow && !r.onRoads ? t("route.draw.noRoad") : "");
    if (this.queue.length) this.next(); // clicks made meanwhile
    else if (this.finishing) this.finish();
  },
  add(latlng) {
    this.queue.push({ p: [latlng.lng, latlng.lat], follow: this.follow });
    this.draw();
    this.next();
  },
  // the waiting clicks, one after the other
  async next() {
    if (this.busy || !this.queue.length || !this.on) return;
    this.busy = true;
    const { p, follow } = this.queue[0];
    try {
      if (!this.pts.length) {
        this.hint(t("route.draw.findingRoad"));
        const r = await api("draw_snap", p);
        if (this.on) this.set([{ p: r.coords[0], leg: [] }]);
      } else {
        this.hint(follow ? t("route.draw.followingWait") : "");
        const last = this.pts.at(-1).p;
        const r = await api("draw_leg", last, p, follow);
        const add = r.coords.filter((c, i) => {
          const q = i ? r.coords[i - 1] : last;
          return c[0] !== q[0] || c[1] !== q[1];
        });
        // none: the same place again (the second click of a double-click), no point of its own
        if (add.length && this.on) this.set([...this.pts, { p: add.at(-1), leg: [last, ...add] }]);
        if (follow && !r.on_roads) setTimeout(() => this.hint(t("route.draw.noRoad")), 0);
      }
    } catch (e) {
      reportError(e.message);
    } finally {
      this.queue.shift();
      this.busy = false;
      pollLog(false);
    }
    if (!this.on) return;
    this.draw();
    if (this.queue.length) this.next();
    else this.hint();
    if (this.finishing) this.finish();
  },
  measured: { pts: null, m: 0 }, // the length of `pts`: asked for at every move of the mouse
  lengthKm() {
    if (this.measured.pts !== this.pts) {
      const line = lineThrough(this.pts).map(ll);
      this.measured = { pts: this.pts, m: line.slice(1).reduce((s, q, i) => s + map.distance(line[i], q), 0) };
    }
    const { m } = this.measured;
    let pend = 0;
    let prev = this.pts.length ? ll(this.pts.at(-1).p) : null;
    for (const q of this.queue) {
      const p = ll(q.p);
      if (prev) pend += map.distance(prev, p);
      prev = p;
    }
    return { done: m / 1000, pending: pend / 1000 };
  },
  lengthText() {
    const { done, pending } = this.lengthKm();
    return pending > 0 ? `~${(done + pending).toFixed(2)} km` : `${done.toFixed(2)} km`;
  },
  draw() {
    drawLayer.clearLayers();
    const info = document.querySelector("#drawing-node .info");
    if (info) info.textContent = `${t("route.draw.drawing")} ${this.lengthText()}`;
    start.length();
    this.tell();
    const pending = this.queue.map((q) => ll(q.p));
    pointPins.draw({
      layer: drawLayer,
      pts: this.pts,
      colour: view.colour,
      on: !this.busy && !pending.length,
      change: (i, to, insert) => this.change(i, to, insert),
      remove: (i) => (i === this.pts.length - 1 ? this.undo() : this.change(i, null, null)),
      click: (at) => this.add(at), // as on the map: a stage can pass the same place again
      dblclick: () => setTimeout(() => this.finish(), 0),
      context: () => this.undo(),
    });
    if (pending.length) {
      const from = this.pts.length ? [ll(this.pts.at(-1).p)] : [];
      L.polyline([...from, ...pending], { pane: "lineEdit", color: view.colour, weight: 3, dashArray: "4 6", interactive: false }).addTo(drawLayer);
    }
    for (const q of pending) {
      L.circleMarker(q, { pane: "lineEdit", radius: 5, color: "#111", weight: 2, fillColor: "#ffd400", fillOpacity: 1, interactive: false }).addTo(drawLayer);
    }
  },
  async finish() {
    if (!this.on || this.naming || pointPins.dragging) return;
    if (this.busy || this.queue.length) {
      this.finishing = true; // once the waiting legs are in
      this.hint(t("route.draw.finishing"));
      return;
    }
    this.finishing = false;
    if (this.pts.length < 2) {
      this.hint(t("route.draw.twoPoints"));
      return;
    }
    if (!state.file) return nameProject(); // the first stage: its project first (steps.js), then here again
    const name = this.name,
      pts = this.pts,
      coords = lineThrough(pts);
    this.stop();
    try {
      const r = await api("add_stage", name, coords, this.place || "");
      state.file = r.file;
      routePoints.keep(r.label, pts); // P shows the points it was drawn with
      await reloadStages(r.label);
      setStatus(t("route.draw.added", { stage: name }));
    } catch (e) {
      start.update();
      reportError(e.message);
    }
  },
};
// a dashed line from the last point to the mouse while drawing
map.on("mousemove", (e) => {
  if (!drawing.on) return;
  const last = drawing.queue.length ? ll(drawing.queue.at(-1).p) : drawing.pts.length ? ll(drawing.pts.at(-1).p) : null;
  if (!last || pointPins.dragging) {
    if (drawing.rubber) map.removeLayer(drawing.rubber), (drawing.rubber = null);
    return;
  }
  if (!drawing.rubber) {
    drawing.rubber = L.polyline([last, e.latlng], { pane: "lineEdit", color: view.colour, weight: 2, dashArray: "2 6", interactive: false }).addTo(map);
    drawing.rubber.bindTooltip("", { sticky: true, className: "measure-label" });
  }
  drawing.rubber.setLatLngs([last, e.latlng]);
  const { done, pending } = drawing.lengthKm();
  const total = done + pending + map.distance(last, e.latlng) / 1000;
  drawing.rubber.setTooltipContent(`~${total.toFixed(2)} km`).openTooltip(e.latlng);
});
map.on("click", (e) => drawing.on && drawing.add(e.latlng));
// another language (Settings) while a stage is drawn: its row in the tree and its hint, in it
onLanguage(() => {
  if (!drawing.on) return;
  drawing.draw();
  drawing.hint();
});

// extending a stage's line: while its line is edited, its start or end chosen (a click on it), a Shift+click on the map
// adds a leg from that end to there. Both asked for: a plain click (to pan, or to let go of something) added
// kilometres of road unnoticed, to whichever end was nearer. A leg is
// EXTEND_MAX_M at most (along the roads; a click farther than that in a straight line is refused before any download):
// a longer stretch is extended in steps
const EXTEND_MAX_M = 1000;
let extending = false;
let extendFrom = null; // "start" or "end": the end of the line chosen to extend from (a click on it)
map.on("click", async (e) => {
  if (!state.lineEdit || state.linePoints || drawing.on || measure.on || extending || !state.stage) return;
  const o = state.stage;
  // a click right by the line was meant for it (a handle), not for extending
  const at = map.latLngToContainerPoint(e.latlng);
  if (o.trace.some((c) => map.latLngToContainerPoint(ll(c)).distanceTo(at) < 30)) return;
  if (!extendFrom || !e.originalEvent.shiftKey) {
    setStatus(
      extendFrom
        ? t(`route.line.shiftClick_${extendFrom}`, { stage: shown(o) })
        : t("route.line.howToExtend", { stage: shown(o) })
    );
    return;
  }
  const first = o.trace[0],
    last = o.trace[o.trace.length - 1];
  const atEnd = extendFrom === "end";
  const p = [e.latlng.lng, e.latlng.lat];
  const tooFar = (m) => setStatus(t(atEnd ? "route.line.tooFar_end" : "route.line.tooFar_start", { far: fmtM(m), max: fmtM(EXTEND_MAX_M) }));
  const straight = map.distance(e.latlng, ll(atEnd ? last : first));
  if (straight > EXTEND_MAX_M) return tooFar(straight);
  extending = true;
  setStatus(t(atEnd ? "route.line.extending_end" : "route.line.extending_start", { stage: shown(o) }));
  try {
    const r = atEnd ? await api("draw_leg", last, p, drawing.follow) : await api("draw_leg", p, first, drawing.follow);
    const leg = r.coords;
    const along = leg.slice(1).reduce((s, q, i) => s + map.distance(ll(leg[i]), ll(q)), 0);
    if (along > EXTEND_MAX_M) return tooFar(along); // the roads go round: longer than the click looks
    await commitLineEdit((c) => {
      if (atEnd) c.push(...leg.filter((q, i) => !(i === 0 && q[0] === last[0] && q[1] === last[1])));
      else c.unshift(...leg.filter((q, i) => !(i === leg.length - 1 && q[0] === first[0] && q[1] === first[1])));
    });
    toggleLine(true); // the hint again
    if (drawing.follow && !r.on_roads) setStatus(t("route.line.noRoad"));
  } catch (err) {
    reportError(err.message);
  } finally {
    extending = false;
    pollLog(false);
  }
});
map.on("contextmenu", (e) => {
  if (!drawing.on) return;
  L.DomEvent.preventDefault(e.originalEvent);
  drawing.undo(); // right-click: take back the last point
});
map.on("dblclick", (e) => {
  if (!drawing.on) return;
  L.DomEvent.stop(e);
  setTimeout(() => drawing.finish(), 0); // after the click of the double-click is in
});

function nextStageName() {
  const nums = state.outlines.map((o) => parseInt((shown(o).match(/^SS(\d+)/i) || [])[1] || "0", 10));
  return `SS${Math.max(0, ...nums) + 1} `;
}

function newStage() {
  if (drawing.on) return;
  if (!state.outlines.length && !start.near()) return;
  if (!state.file) {
    // the first stage, before its project: nothing asked now, the project's name once it is drawn
    if (!routeOn.value) setRoute(true);
    drawing.place = "";
    return drawing.start("SS1");
  }
  const name = (prompt(t("route.new.code"), nextStageName().trim()) || "").trim();
  if (!name) return;
  const asked = prompt(t("route.new.place", { stage: name }), "");
  if (asked === null) return; // Esc / Cancel: no new stage (OK on an empty box leaves the place empty)
  const place = asked.trim();
  if (state.outlines.some((o) => shown(o).toLowerCase() === name.toLowerCase())) {
    reportText("route.new.taken", { stage: name });
    return;
  }
  setStep(STEP.route); // drawn there, whichever step asked
  showAll();
  if (!routeOn.value) setRoute(true); // the lines hidden (R): the new one would not show once drawn
  drawing.start(name);
  drawing.place = place;
}

// the stages again after one was added or removed; `select`: the label to select
async function reloadStages(select) {
  state.outlines = (await api("outlines")).stages;
  for (const o of state.outlines) state.visible.add(o.label);
  buildTree();
  updateSave();
  const o = select && state.outlines.find((x) => x.label === select);
  if (o) await selectStage(o);
  else showAll();
  matchAll();
}
