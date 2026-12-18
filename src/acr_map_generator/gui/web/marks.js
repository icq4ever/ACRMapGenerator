"use strict";
// --- the selected stage's placemarks: shown, or edited ---
function drawStageMarks() {
  layers.marks.clearLayers();
  const o = state.stage;
  if (!o) return;
  const p = state.preview;
  if (state.edit) {
    const nums = splitNumbers(o.marks);
    o.marks.forEach((m, i) => {
      const mk = mapBadge(m, nums[i], {
        draggable: true,
        title: `${markTitle(m)}<br><span class="muted">${t("route.marks.editTip")}</span>`,
      });
      mk.on("dragend", () => {
        const at = snapToRoute(mk.getLatLng(), 25);
        editMarks((ms) => Object.assign(ms[i], { lat: at.lat, lon: at.lng }));
      });
      mk.on("contextmenu", (e) => {
        L.DomEvent.preventDefault(e.originalEvent);
        editMarks((ms) => ms.splice(i, 1));
      });
      mk.on("click", () => {
        const current = m.timing && !m.surface ? m.timing : !m.timing && m.surface ? m.surface : null;
        // a surface change keeps its look while the new surface takes it
        const withLook = (word) => (m.look && !m.timing && looksOf(word).includes(m.look) ? `${word} ${m.look}` : word);
        markMenu(mk.getLatLng(), t("route.marks.changeTo", { name: m.name }), (word) => editMarks((ms) => (ms[i].name = markName(withLook(word)))), {
          current,
          look: !m.timing && m.surface ? { surface: m.surface, value: m.look, pick: (name) => editMarks((ms) => (ms[i].name = markName(name))) } : null,
          onDelete: () => editMarks((ms) => ms.splice(i, 1)),
        });
      });
      mk.addTo(layers.marks);
    });
    drawOsmSuggestions(o);
    return;
  }
  if (p) {
    const nums = splitNumbers(p.marks);
    p.marks.forEach((m, i) => mapBadge(m, nums[i], { title: markTitle(m, m.km) }).addTo(layers.marks));
    for (const c of p.surfaces.source === "OSM" ? p.surfaces.changes : []) {
      const m = { surface: c.surface, lat: c.lat, lon: c.lon };
      mapBadge(m, null, { osm: true, title: `${c.surface} · ${km(c.km)}<br>${c.note}` }).addTo(layers.marks);
    }
  } else {
    const nums = splitNumbers(o.marks);
    o.marks.forEach((m, i) => mapBadge(m, nums[i]).addTo(layers.marks));
  }
}

// while editing: OSM's surface changes that have no placemark yet, faint; a click makes one a placemark
function drawOsmSuggestions(o) {
  const p = state.preview;
  if (!p) return;
  const osm = p.osm_surfaces;
  const start = p.route[0];
  const suggestions = [{ surface: osm.start, lon: start[0], lat: start[1], km: 0, note: osm.start_note }, ...osm.changes];
  for (const c of suggestions) {
    const near = o.marks.some((m) => m.surface === c.surface && map.distance([m.lat, m.lon], [c.lat, c.lon]) < 40);
    if (near) continue;
    const m = { surface: c.surface, lat: c.lat, lon: c.lon };
    const mk = mapBadge(m, null, {
      osm: true,
      title: `${t("route.marks.osmSuggests", { surface: c.surface, at: km(c.km) })}<br>${c.note}<br><b>${t("route.marks.osmAdd")}</b>`,
    });
    mk.on("click", () => editMarks((ms) => ms.push({ name: markName(c.surface), lat: c.lat, lon: c.lon })));
    mk.addTo(layers.marks);
  }
}

function snapToRoute(latlng, px) {
  const p = state.preview;
  if (!p) return latlng;
  const at = map.latLngToContainerPoint(latlng);
  let best = null,
    bd = Infinity;
  for (const c of p.route) {
    const d = map.latLngToContainerPoint(ll(c)).distanceTo(at);
    if (d < bd) (bd = d), (best = c);
  }
  return bd <= px ? L.latLng(ll(best)) : latlng;
}

function toggleEdit(on) {
  const want = on === undefined ? !state.edit : on;
  if (want && !state.stage) {
    setStatus(t("route.marks.selectFirst"));
    return;
  }
  if (want && state.lineEdit) toggleLine(false);
  if (want && isOn(() => edgeEdit.on)) edgeEdit.toggle(false);
  if (want && !map.hasLayer(layers.marks)) setMarks(true); // placemarks hidden (M) could not be edited
  state.edit = want;
  if (want && measure.on) measure.finish();
  map.getContainer().classList.toggle("editing", want);
  editLabel();
  $("edit").classList.toggle("primary", want);
  updateTools();
  drawStageMarks();
  setStatus(
    want
      ? t("route.marks.editing", { stage: state.stage.label })
      : ""
  );
}
// the placemark button's label: while editing, the way out
function editLabel() {
  $("edit").textContent = state.edit ? t("route.edit.done") : t("route.edit");
}
onLanguage(editLabel);

function markName(word) {
  const o = state.stage;
  return o.in_folder ? word : `${o.code} ${word}`;
}

const FAR_MARK_M = 200; // a placemark this far from its stage's line (a start before it: the run-up is ~100 m)
// metres from a placemark to the stage's line (as drawn), along the ground
function metresFromLine(o, m) {
  const R = 6371008.8,
    k = Math.PI / 180,
    cos = Math.cos(m.lat * k);
  const xy = (lat, lon) => L.point((lon - m.lon) * k * R * cos, (lat - m.lat) * k * R);
  const pts = o.trace.map(([lon, lat]) => xy(lat, lon));
  if (pts.length === 1) return pts[0].distanceTo(L.point(0, 0));
  let d = Infinity;
  for (let i = 1; i < pts.length; i++) d = Math.min(d, L.LineUtil.pointToSegmentDistance(L.point(0, 0), pts[i - 1], pts[i]));
  return d;
}

async function editMarks(change) {
  const o = state.stage;
  const before = o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon }));
  const ms = before.map((m) => ({ ...m }));
  change(ms);
  // a placemark put or moved far from the stage's line is likely meant for another stage: asked first
  const moved = ms.filter((m) => !before.some((b) => b.lat === m.lat && b.lon === m.lon));
  const far = moved.filter((m) => metresFromLine(o, m) > FAR_MARK_M);
  if (far.length && !confirm(t("route.marks.far", { names: far.map((m) => m.name).join(", "), metres: Math.round(metresFromLine(o, far[0])), stage: shown(o) })))
    return;
  pushUndo(o, { marks: before });
  await commitMarks(o, ms);
}

// an edit kept for Ctrl+Z (what was there before it); a new edit ends what Ctrl+Y could redo
function pushUndo(o, entry) {
  (state.undo[o.label] = state.undo[o.label] || []).push(entry);
  state.redo[o.label] = [];
}
// the stage as it is now, in the kind of an undo entry (to go back to it: Ctrl+Y after Ctrl+Z, or the other way)
function nowLike(o, entry) {
  if (entry.side) {
    const sr = state.preview && state.preview.side_roads;
    return sr ? { side: JSON.parse(JSON.stringify({ roads: sr.roads, zones: sr.zones || [] })) } : null;
  }
  if (entry.variants) return { variants: variants.list.map(variants.raw) };
  if (entry.line) return { line: o.trace.map((c) => [...c]) };
  return { marks: o.marks.map((m) => ({ name: m.name, lat: m.lat, lon: m.lon })) };
}
async function applyEntry(o, entry) {
  if (entry.side) await restoreSide(o, entry.side);
  else if (entry.variants) await variants.commit(o, entry.variants);
  else if (entry.line) await commitLine(o, entry.line);
  else await commitMarks(o, entry.marks);
}
async function undoEdit() {
  const o = state.stage;
  const stack = o && state.undo[o.label];
  if (!stack || !stack.length) return;
  const last = stack.pop();
  const now = nowLike(o, last);
  if (now) (state.redo[o.label] = state.redo[o.label] || []).push(now);
  await applyEntry(o, last);
}
async function redoEdit() {
  const o = state.stage;
  const stack = o && state.redo[o.label];
  if (!stack || !stack.length) return setStatus(t("route.redo.none"));
  const next = stack.pop();
  const now = nowLike(o, next);
  if (now) (state.undo[o.label] = state.undo[o.label] || []).push(now);
  await applyEntry(o, next);
}

async function commitMarks(o, ms) {
  try {
    await api("set_marks", o.label, ms);
    await refreshOutline(o);
    if (state.stepNo === STEP.build) {
      // an undo in the build view: judge the start again there
      state.preview = null;
      await refreshStates();
      await loadBuilt(o, false);
      return;
    }
    drawStageMarks();
    await loadPreview();
  } catch (e) {
    reportError(e.message);
  }
}

async function refreshOutline(o) {
  Object.assign(o, await api("outline", o.label));
  refreshFetchSoon(); // the line may have left its data
  const old = $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (old) {
    const open = !old.classList.contains("collapsed");
    const fresh = stageNode(o);
    if (open) {
      fresh.classList.remove("collapsed");
      fresh.querySelector(".twisty").textContent = "▼";
    }
    old.replaceWith(fresh);
    markSelected();
  }
  updateSave();
  $("revert").hidden = !o.edited;
  $("revert").textContent = o.new ? t("route.revert.remove") : t("route.revert");
}

// Delete stage (right-click in the tree): a new one at once; one in the project is struck through until Save, which
// puts its folder into the recycle bin
async function deleteStage(o) {
  const what = o.new ? t("route.stage.removeNew", { stage: shown(o) }) : t("route.stage.delete", { stage: shown(o) });
  if (!confirm(what)) return;
  try {
    const r = await api("delete_stage", o.label);
    state.file = r.file;
    if (o.new) return await reloadStages(null);
    await refreshOutline(o);
    setStatus(t("route.stage.deleted", { stage: shown(o) }));
  } catch (e) {
    reportError(e.message);
  }
}
async function keepStage(o) {
  try {
    const r = await api("keep_stage", o.label);
    state.file = r.file;
    await refreshOutline(o);
    setStatus("");
  } catch (e) {
    reportError(e.message);
  }
}

async function revertStage() {
  const o = state.stage;
  if (o && o.new) {
    if (!confirm(t("route.stage.removeNewShort", { stage: shown(o) }))) return;
    try {
      const r = await api("remove_stage", o.label);
      state.file = r.file;
      await reloadStages(null);
    } catch (e) {
      reportError(e.message);
    }
    return;
  }
  if (!o || !confirm(t("route.stage.revert", { stage: shown(o) }))) return;
  await api("revert", o.label);
  state.undo[o.label] = [];
  state.redo[o.label] = [];
  await refreshOutline(o);
  drawStageMarks();
  drawLineHandles();
  if (isOn(() => edgeEdit.on)) edgeEdit.load(o); // the road's edges as in the file
  drawOverview();
  await loadPreview();
}

async function afterSave(r, what) {
  const id = state.stage && state.stage.stage_id; // found again by its stage id (its folder may be saved as "SS1")
  const view = { center: map.getCenter(), zoom: map.getZoom() }; // the map stays where it was
  // Build's line refining goes on after the save, with its undo (the line saved is the line refined)
  const refining = state.stepNo === STEP.build && build.vertsKey ? { pinEdit: build.pinEdit, verts: build.verts, base: build.base, undo: build.undo, redo: build.redo, key: build.vertsKey } : null;
  await openFile(r.file, true);
  const o = id && state.outlines.find((x) => x.stage_id === id);
  if (o) await selectStage(o, true); // keep the view: a save changes nothing on the map
  if (refining && o && o.label === refining.key && state.stepNo === STEP.build) {
    if (refining.pinEdit) togglePins(true);
    Object.assign(build, { verts: refining.verts, base: refining.base, undo: refining.undo, redo: refining.redo, vertsKey: refining.key });
    drawPins(build.view);
  }
  map.setView(view.center, view.zoom, { animate: false });
  const notesSaved = (r.pacenotes || []).length ? ` · ${t("route.save.pacenotes", { stages: r.pacenotes.join(", ") })}` : "";
  setStatus(`${what} ${r.path || state.file.project || ""}` + (r.from ? ` ${t("route.save.fromFile")}` : "") + notesSaved);
}

async function saveFile() {
  if (!state.file || !(await applyLocation())) return;
  if (!anyEdits()) return;
  try {
    let r = await api("save");
    if (r.error) return reportError(r.error);
    if (r.confirm_move) {
      // the location or a stage was renamed: its folder or files, stage ids, data and Stage IR ids move
      const m = r.confirm_move;
      const ids = m.stages.map(([a, b]) => `  ${a} → ${b}`).join("\n");
      const where = m.from !== m.to ? t("route.save.moveLocation", { from: m.from, to: m.to }) : t("route.save.moveStage");
      const idsText = ids ? `\n\n${t("route.save.moveIds")}\n${ids}` : "";
      if (!confirm(`${where}${idsText}\n\n${t("route.save.moveConfirm")}`)) return;
      r = await api("save", false, true);
      if (r.error) return reportError(r.error);
    }
    if (r.confirm_overwrite) {
      if (!confirm(t("route.save.overwrite", { path: r.confirm_overwrite }))) return;
      r = await api("save", true, true);
    }
    await afterSave(r, t("route.save.saved"));
  } catch (e) {
    reportError(e.message);
  }
}

// OSM's surfaces as placemarks: the start surface at the line start, a placemark at each change; then edit them
async function osmToMarks() {
  const p = state.preview;
  if (!p || p.surfaces.source !== "OSM") return;
  const sp = p.surfaces;
  const start = p.route[0];
  const add = [
    { name: markName(sp.start), lon: start[0], lat: start[1] },
    ...sp.changes.map((c) => ({ name: markName(c.surface), lon: c.lon, lat: c.lat })),
  ];
  await editMarks((ms) => ms.push(...add));
  if (!state.edit) toggleEdit(true);
  setStatus(t("route.marks.fromOsm", { count: add.length }));
}
