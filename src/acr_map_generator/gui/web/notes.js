// Pacenotes: the co-driver's calls on the map. Computed from the line the build uses (as the Stage IR export does), with
// the edits beside the stage file: a click on a call changes its grade, direction, "don't cut" or words, or removes it;
// a click on the road where a call is missing adds one. Each change goes into a draft (<stage>.pacenotes.~draft.json)
// until the project's Save puts it in use (<stage>.pacenotes.json beside the stage file, the edits the build uses); Keep
// as version keeps them under a name (<stage>.pacenotes.<name>.json), Back to version goes back
// to that version, and Build puts the edits in use in the Stage IR. Drive runs the stage in
// 3D with the calls ahead (viewer3d.js), and C there changes the call where the car is (Recce).

const notes = {
  layer: L.layerGroup(),
  view: null, // pacenote_view() of the selected stage
  saved: [], // the Route step's overlays, hidden while this step shows
  undo: [], // edit lists before each change (Ctrl+Z)
};

const SEV_COLORS = {
  1: "#d32f2f", 2: "#f4511e", 3: "#fb8c00", 4: "#fdd835", 5: "#9ccc65", 6: "#43a047",
  flat: "#2e7d32", kink: "#26a69a", square: "#5e35b1", hairpin: "#8e24aa", acute_hairpin: "#6a1b9a", open_hairpin: "#ba68c8",
  sudden: "#c62828", kinks: "#00897b", kinks_starting: "#00897b", left_right: "#0277bd", right_left: "#0277bd", chicane: "#0277bd", chicane_entry: "#0277bd",
};
// the grades, cuts and plus / minus come with the calls (pacenote_view: value -> [label, spoken, token, has a side])
const grades = () => (notes.view && notes.view.grades) || {};
const SEV_NAMES = { hairpin: "hairpin", square: "square", acute_hairpin: "acute hairpin", open_hairpin: "open hairpin", kinks_starting: "kinks starting", left_right: "left-right", right_left: "right-left", chicane_entry: "chicane entry" };
const sevName = (s) => SEV_NAMES[s] || s;
const hasSide = (s) => (grades()[s] ? grades()[s][3] : true);
const modsOf = (c) => c.modifiers || [];
const pmOf = (c) => modsOf(c).find((m) => m === "plus" || m === "minus") || "";
const viewOf = (k) => (notes.view && notes.view[k]) || {};
const cutOf = (c) => modsOf(c).find((m) => viewOf("cuts")[m]) || "";
const lengthOf = (c) => modsOf(c).find((m) => viewOf("lengths")[m]) || "";
// the change: "tighten2" + "late" on the token is the one choice "tighten2_late"
const changeOf = (c) => {
  const m = modsOf(c).find((x) => viewOf("changes")[x]) || "";
  return m && /^tighten\d$/.test(m) && modsOf(c).includes("late") ? `${m}_late` : m;
};
// the modifiers after the grade and its plus / minus, as the game shows them: length, change, cut ("Long TightensLate DC")
const modLabels = (c) => modsOf(c).filter((m) => m !== "plus" && m !== "minus").map((m) => (viewOf("mods")[m] || [m])[0]);
// a corner as the game shows it: the grade first, then the side ("2R", "HPL", "Kinks"), plus / minus, the cut (DC)
const gradeSide = (c) => {
  const g = grades()[c.severity];
  const side = !g || g[3] ? (c.direction === "left" ? "L" : "R") : "";
  return `${g ? g[0] : c.severity}${side}${{ plus: "+", minus: "-" }[pmOf(c)] || ""}`;
};
const cutLabel = (c) => {
  const k = cutOf(c);
  return k ? ((notes.view && notes.view.cuts && notes.view.cuts[k]) || [k])[0] : "";
};
// as the game says it: the warnings before the corner (pre), its shape after it, then the cut, then the other words
// all the words of a corner, as chosen: the edit's own list, else the call's (said before it, and after it)
const wordsOf = (c, mine) => [...preOf(c, mine), ...postOf(c, mine)];
// a corner's words on each side: before it (caution, brake) and after it, as the edit has them, else as the call says
const preOf = (c, mine) => [...((mine ? mine.pre : c.pre) || [])];
const postOf = (c, mine) => [...((mine ? mine.extras : c.extras) || [])];
// the side a word goes to when clicked: the warnings before the corner, as the game says them mostly
const isPreWord = (w) => ((notes.view && notes.view.pre_words) || []).includes(w);
// a place on the road with a call: a corner, or words alone with no corner (kind "note": "caution, jump")
const isSpot = (c) => c.kind === "corner" || c.kind === "note";
const isTurnWord = (w) => !!(notes.view && notes.view.words && (notes.view.words.TurnDetails || []).includes(w));
// --- the written note style (the list, the map's labels): as crews write pacenotes, e.g. a club rally's book
// (6 fastest) and the game's own visual notes (Steam guide): "ᴸᵍ4R → !SqL + 2L<" with landmarks above (@Gate) and the
// ground below (/bmps). Rules: wiki Pacenotes. into →, and + (on the line), caution ! before, the length (Lg) above
// before, plus / minus above after the side (4L⁺, so the line's + stays "and"), the corner's change after it
// (> tightens, < opens), the cut, then the words: At... as @..., Over / Into / Through ... as /... below, others above.
// view.noteStyle false: the game's own words (callText) ---
const esc = (s) => String(s).replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch]);
const sup = (t) => `<sup>${esc(t)}</sup>`;
const sub = (t) => `<sub>${esc(t)}</sub>`;
const NOTE_GRADE = { flat: "F", kink: "K", square: "Sq", hairpin: "HP", acute_hairpin: "aHP", open_hairpin: "oHP", sudden: "Sud", kinks: "Kinks", kinks_starting: "Kinks", left_right: "L-R", right_left: "R-L", chicane: "Chic", chicane_entry: "ChicIn" };
const NOTE_CHANGE = { tightens: ">", tightens_late: ">" + sup("late"), opens: "<", opens_late: "<" + sup("late") };
const NOTE_LENGTH = { short: "Sh", long: "Lg", very_long: "VLg" };
const NOTE_PRE = { Caution: "!", Brake: sup("Brake"), HeavyBrake: sup("HvyBrake"), Handbrake: sup("Hbrake") };
// short forms where the word is long or its initial would clash (KL is a kink left, so keep left is KpL)
const NOTE_WORD = { KeepLeft: "KpL", KeepRight: "KpR", KeepMiddle: "KpM", KeepIn: "KpIn", KeepOut: "KpOut", Caution: "!", DontCut: "DC", Slippery: "Slpy", Narrows: "Nrw", Widens: "Wdn", Hidden: "Hid", Blind: "Blnd", Late: "late" };
// the place or thing a word names, short (Junction: Jct), after @ (at), / (over, into, through) or alone
const NOTE_THING = { Junction: "Jct", Crossroad: "Xrd", Roundabout: "Rbt", Bridge: "Br", Tunnel: "Tnl", Water: "Wtr", Crest: "Cr", BigCrest: "BigCr", SmallCrest: "SmCr", FlatCrest: "FlCr", Jump: "Jmp", BigJump: "BigJmp", JumpSmall: "SmJmp", JumpBig: "BigJmp", JumpMaybe: "Jmp?", Bump: "Bmp", Bumps: "Bmps", Dip: "Dip", Gate: "Gate", Sign: "Sign", Signs: "Signs", House: "House", Tyres: "Tyres", Rail: "Rail", Barrel: "Barrel", Bale: "Bale", Poles: "Poles" };
const thing = (t) => NOTE_THING[t] || NOTE_THING[t.replace(/^The/, "")] || wordLabel(t);
const noteWord = (w) => {
  if (NOTE_WORD[w]) return sup(NOTE_WORD[w]);
  if (/^At(The)?[A-Z]/.test(w)) return sup("@" + thing(w.replace(/^At(The)?/, "")));
  if (/^After(The)?[A-Z]/.test(w)) return sup("after " + thing(w.replace(/^After(The)?/, "")));
  if (/^(Over|Into|Through)[A-Z]/.test(w)) return sub("/" + thing(w.replace(/^(Over|Into|Through)/, "")));
  if (NOTE_THING[w]) return sup(NOTE_THING[w]);
  return sup(wordLabel(w));
};
const flat = (html) => html.replace(/<\/?(sup|sub)>/g, "");
// words alone (no corner) in the notation, on the line: "! Jmp", "KpM"
const noteOnly = (c) =>
  flat([...(c.pre || []).map((w) => (w === "Caution" ? "!" : wordLabel(w))).map(esc), ...(c.extras || []).map(noteWord)].join(" "));
// one corner in the note style, as HTML
const noteHTML = (c) => {
  if (c.kind === "note") return noteOnly(c);
  if (c.kind === "distance") return esc(String(c.distance_call_m));
  if (c.kind !== "corner") return "Finish";
  const g = grades()[c.severity];
  const side = !g || g[3] ? (c.direction === "left" ? "L" : "R") : "";
  const grade = NOTE_GRADE[c.severity] || c.severity;
  const pm = { plus: sup("+"), minus: sup("−") }[pmOf(c)] || ""; // above: 4L⁺ (a + on the line is "and")
  const len = lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || lengthOf(c)) : "";
  const ch = changeOf(c);
  const change = ch ? NOTE_CHANGE[ch] || (/^tighten(\d)(_late)?$/.test(ch) ? ">" + ch.match(/\d/)[0] + (ch.endsWith("_late") ? sup("late") : "") : "") : "";
  const pre = (c.pre || []).map((w) => NOTE_PRE[w] || sup(wordLabel(w))).join("");
  const cut = cutLabel(c) ? " " + esc(cutLabel(c)) : "";
  const words = (c.extras || []).map(noteWord).join(" ");
  return `${pre}${len}${esc(grade + side)}${pm}${change}${cut}${words ? " " + words : ""}`;
};
// a whole call: its corners joined by → (into) and & (and), a distance after a gap
const noteLine = (cs) =>
  cs.map((c, i) => (i ? (c.link === "into" ? " → " : c.link === "and" ? " + " : "&nbsp;&nbsp;") : "") + noteHTML(c)).join("");
const noteStyle = () => view.noteStyle !== false;
// the cards (map and drive) in the notation: text only, the corner with its side (ᴸᵍ4R⁻)
const noteChange = (c) => {
  const ch = changeOf(c);
  if (!ch) return "";
  return NOTE_CHANGE[ch] || (/^tighten(\d)(_late)?$/.test(ch) ? ">" + ch.match(/\d/)[0] + (ch.endsWith("_late") ? sup("late") : "") : "");
};
// the cards: the corner's change right beside it (HPL<, 6L>5), as the game puts its badge by the tile
const NOTE_CARD = {
  link: (c) => (c.link === "into" ? "→" : "+"),
  // the words before and after sit on lines of their own on a card: plain, not raised or lowered as on the line
  pre: (c) => flat((c.pre || []).map((w) => NOTE_PRE[w] || esc(wordLabel(w))).join(" ")),
  grade: (c) => {
    const len = lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || "") : "";
    const pm = { plus: sup("+"), minus: sup("−") }[pmOf(c)] || "";
    const side = hasSide(c.severity) ? (c.direction === "left" ? "L" : "R") : "";
    return `${len}${esc((NOTE_GRADE[c.severity] || c.severity) + side)}${pm}${noteChange(c)}`;
  },
  words: (c) => noteOnly(c),
  post: (c) => flat([cutLabel(c) ? esc(cutLabel(c)) : "", ...(c.extras || []).map(noteWord)].filter(Boolean).join(" ")),
};
notes.cardFormat = () => window.viewer3d && window.viewer3d.setCardFormat(noteStyle() ? NOTE_CARD : null);
// spelled out (for newcomers): the call as the co-driver says it, "caution, four right minus, long, into square left,
// don't cut, over crest, and five right, 100 m"
const spokenCorner = (c) => {
  if (c.kind === "note") return [...(c.pre || []), ...(c.extras || [])].map((w) => wordLabel(w).toLowerCase()).join(", ");
  if (c.kind === "distance") return `${c.distance_call_m} m`;
  if (c.kind !== "corner") return "finish";
  const g = grades()[c.severity];
  const mods = viewOf("mods");
  const parts = [
    ...(c.pre || []).map((w) => wordLabel(w).toLowerCase()),
    (g ? g[1] : `${c.severity} {dir}`).replace("{dir}", c.direction || ""),
    ...modsOf(c).map((m) => (mods[m] || [m, m])[1]),
    ...(c.extras || []).map((w) => wordLabel(w).toLowerCase()),
  ];
  return parts.filter(Boolean).join(", ");
};
const spokenLine = (cs) => cs.map((c, i) => (i ? (c.link ? `, ${c.link} ` : ", ") : "") + spokenCorner(c)).join("");

const callText = (c) =>
  c.kind === "corner"
    ? [...(c.pre || []), gradeSide(c), ...modLabels(c), ...(c.extras || []).filter(isTurnWord), ...(c.extras || []).filter((w) => !isTurnWord(w))].filter(Boolean).join(" ")
    : c.kind === "note"
      ? [...(c.pre || []), ...(c.extras || [])].map(wordLabel).join(" ")
      : c.kind === "distance"
        ? `→ ${c.distance_call_m} m`
        : "finish";

// the props along the road (Props, step 3: guardrails, parapets, fences, crowd barriers), to see while calling the
// road: read-only, under the calls; the legend's box shows or hides them (kept)
map.createPane("notes-props").style.zIndex = 450; // above the lines (overlay 400), under the calls' labels (markers 600)
notes.propsLayer = L.layerGroup();
notes.propsOn = view.notesProps === true;
notes.propsView = null;
notes.loadProps = async function (o) {
  notes.propsView = null;
  notes.propsLayer.clearLayers();
  let v = null;
  try {
    v = await api("roadside_view", o.label);
  } catch (_) {} // no roadside for this stage: none drawn
  if (state.stage !== o || state.stepNo !== STEP.notes) return;
  notes.propsView = v && v.built ? v : null;
  notes.drawProps();
  if (notes.view) notes.draw(); // the legend's box, with how many
};
const propRuns = () => ((notes.propsView && notes.propsView.runs) || []).filter((r) => r.from_m !== null && !r.off_road && PART_KINDS.props.includes(r.kind));
notes.drawProps = function () {
  notes.propsLayer.clearLayers();
  if (!notes.propsOn || !notes.propsView) return;
  for (const r of propRuns()) {
    const kind = ROADSIDE[r.kind];
    const pts = terrain.offsetLineOf(notes.propsView, r.kind, r.side, r.from_m, r.to_m);
    // what it is on hover; a click goes on to the map (bubbles), so the road under it still takes a new call
    L.polyline(pts, { pane: "notes-props", color: kind.casing, weight: 6, opacity: 0.9, bubblingMouseEvents: true })
      .bindTooltip(`${kind.name}, ${r.side} · ${km(r.from_m / 1000)} – ${km(r.to_m / 1000)} (${Math.round(r.to_m - r.from_m)} m)<br><span class="muted">changed in Props (3)</span>`, { sticky: true })
      .addTo(notes.propsLayer);
    L.polyline(pts, { pane: "notes-props", color: kind.color, weight: 3, opacity: 1, interactive: false }).addTo(notes.propsLayer);
  }
};
notes.propsLegend = function () {
  const runs = propRuns();
  if (!runs.length) return null;
  const box = el("input", { type: "checkbox", checked: notes.propsOn });
  box.onchange = () => {
    notes.propsOn = view.notesProps = box.checked;
    saveView();
    notes.drawProps();
  };
  const metres = Math.round(runs.reduce((a, r) => a + (r.to_m - r.from_m), 0));
  return el(
    "label",
    { className: "legend-toggle", title: "The props placed in Props (3): guardrails, parapets, fences, crowd barriers. Show or hide them here; they are changed in Props" },
    box,
    el("span", { className: "swatch", style: `background:${ROADSIDE.guardrail.color};border:1px solid ${ROADSIDE.guardrail.casing}` }),
    el("span", { textContent: `props: ${runs.length} (${metres} m)` })
  );
};

notes.enter = function () {
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("route-views").hidden = true;
  state.routeStale = true;
  // the Route step's drawing, hidden here: the overview too (the route file's lines, in the location's colour)
  const step1 = [layers.route, layers.overview, layers.marks, layers.osm, layers.drawn, layers.side, ...Object.values(lidarLayers), highlight, lineLayer];
  notes.saved = step1.filter((g) => map.hasLayer(g));
  notes.saved.forEach((g) => map.removeLayer(g));
  notes.layer.addTo(map);
  notes.propsLayer.addTo(map);
  for (const id of ["stage-box", "location-edit", "toml-panel"]) $(id).hidden = true;
  $("legend").hidden = true;
  $("notes-box").hidden = false;
  $("notes-switch").hidden = false;
  $("notes-mapplay").hidden = false;
  map.invalidateSize();
  if (state.stage) notes.select(state.stage, true);
  else notes.none();
};

notes.leave = function () {
  notes.setDrive(false);
  if (measure.on) measure.finish();
  measure.clear(); // the distance measured here stays here
  $("notes-timeline").hidden = true;
  $("notes-mapplay").hidden = true;
  notes.playStop();
  notes.timelineMark(null);
  $("notes-switch").hidden = true;
  for (const id of ["tools-view", "tools-edit"]) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  map.closePopup();
  map.removeLayer(notes.layer);
  map.removeLayer(notes.propsLayer);
  notes.saved.forEach((g) => g.addTo(map));
  notes.saved = [];
  $("notes-box").hidden = true;
  $("legend").hidden = true;
  $("route-views").hidden = false;
};

// no stage chosen (the location): every stage's line, each one a click away, and no calls
notes.none = function (keepView = true) {
  if (notes.drive) notes.setDrive(false); // the 3D drive is of one stage
  notes.view = null;
  notes.playStop();
  notes.timelineMark(null);
  notes.layer.clearLayers();
  $("notes-timeline").hidden = true;
  $("notes-title").textContent = "Pacenotes";
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "Pick a stage in the list or on the map." }));
  $("notes-list").replaceChildren();
  const shownStages = state.outlines.filter((o) => state.visible.has(o.label) && o.trace && o.trace.length > 1);
  for (const o of shownStages) {
    L.polyline(o.trace.map(ll), { color: stageColor(o), weight: 4, opacity: 0.9 })
      .bindTooltip(`${shown(o)} · ${km(o.length_km)}`, { sticky: true })
      .on("click", () => notes.select(o))
      .addTo(notes.layer);
    L.tooltip({ permanent: true, direction: "center", className: "mark-label" })
      .setLatLng(ll(o.trace[Math.floor(o.trace.length / 2)]))
      .setContent(shown(o))
      .addTo(notes.layer);
  }
  const all = shownStages.flatMap((o) => o.trace.map(ll));
  if (!keepView && all.length > 1) map.fitBounds(L.latLngBounds(all).pad(0.08));
};

notes.select = async function (o, keepView = false) {
  state.stage = o;
  markSelected();
  $("notes-title").textContent = shown(o);
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "computing the calls…" }));
  let v;
  try {
    v = await api("pacenote_view", o.label);
  } catch (e) {
    reportError(e.message);
    // said where the calls would be: the panel would otherwise stay at "computing the calls…"
    if (state.stage !== o) return;
    $("notes-meta").replaceChildren(el("div", { className: "warning small", textContent: `No calls: ${e.message}` }));
    // the stage shown before must not stay as if it were this one's: its calls, their line, the timeline
    notes.view = null;
    notes.layer.clearLayers();
    $("notes-list").replaceChildren();
    $("notes-timeline").hidden = true;
    if (!keepView && o.trace && o.trace.length) map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
    return;
  }
  if (state.stage !== o || state.stepNo !== STEP.notes) return;
  notes.view = v;
  notes.draw();
  notes.loadProps(o); // its own call: the calls do not wait for it
  notes.versions();
  if (notes.drive && !ir3dNeed(o.label)) notes.show3d();
  else if (notes.drive) {
    // a stage without a Stage IR for its line while in 3D: back to the map, and its own built first (asked)
    const m = notes.mode;
    notes.setMode("map");
    notes.setMode(m);
  }
  if (!keepView && v.line && v.line.length) map.fitBounds(L.latLngBounds(v.line.map(ll)).pad(0.08));
};

// named versions of the edits (<stage>.pacenotes.<name>.json beside the stage file): kept aside, one put in use with Load
notes.versions = async function () {
  const o = state.stage;
  if (!o) return;
  let r;
  try {
    r = await api("pacenote_versions", o.label);
  } catch (e) {
    return reportError(e.message);
  }
  if (state.stage !== o) return;
  const based = notes.view && notes.view.based_on;
  const changed = notes.view && (notes.view.changed || notes.view.unsaved);
  const mark = (x) => (x.name !== based ? "" : changed ? " · in use, changed since" : " · in use");
  $("notes-version").replaceChildren(
    el("option", { value: "", textContent: r.versions.length ? "copies…" : "no copies kept" }),
    ...r.versions.map((x) => el("option", { value: x.name, textContent: `${x.name} (${x.edits ?? "?"} edits)${mark(x)}`, selected: x.name === based }))
  );
  notes.showSaved();
};
// the named version the edits come from, whether they changed since, and whether there are changes not saved (a
// draft: the project's Save puts it in use)
notes.showSaved = function () {
  const v = notes.view || {};
  const b = v.based_on;
  const n = (v.edits || []).length;
  const from = b ? ` · from the copy "${b}"${v.changed || v.unsaved ? ", changed since" : ""}` : " · no copy kept";
  $("notes-based").textContent = `${n} edit${n === 1 ? "" : "s"}${from}${v.unsaved ? " · not saved: Save (Ctrl+S)" : ""}`;
  $("notes-based").classList.toggle("warn", !!v.unsaved);
  $("notes-revert").disabled = !(b && (v.changed || v.unsaved));
  $("notes-delete").disabled = !$("notes-version").value;
  $("notes-revert").title = b ? `Back to the copy "${b}" (Ctrl+Z brings the changes back)` : "No copy to go back to: Save as… keeps one";
  const o = state.stage; // the one Save (Ctrl+S) saves them: it knows which stages have changes
  if (o && state.file) {
    const ids = new Set(state.file.pacenotes_unsaved || []);
    v.unsaved ? ids.add(o.stage_id) : ids.delete(o.stage_id);
    state.file.pacenotes_unsaved = [...ids];
    updateSave();
  }
};
// Keep as version: the edits shown kept as a named version, and put in use (saved)
notes.saveAs = async function (name) {
  const o = state.stage;
  if (!o || !notes.view || !name) return;
  try {
    const v = await api("save_pacenote_version", o.label, name);
    if (state.stage !== o) return;
    notes.view = v;
    notes.draw();
    setStatus(`${shown(o)}: pacenotes kept as the copy "${name}" (${(o.file || o.stage_id).replace(/\.toml$/, "")}.pacenotes.${name}.json), and saved · Update puts them in the Stage IR`);
    notes.versions();
    refreshStates();
  } catch (e) {
    reportError(e.message);
  }
};
const askVersionName = (dflt, text = "Save the pacenotes as a copy under a name (letters, digits, _ and -; an existing one is overwritten):") =>
  (prompt(text, dflt || "") || "").trim();
window.addEventListener("pywebviewready", () => {
  $("notes-save-as").onclick = () => {
    if (!notes.view) return;
    notes.saveAs(askVersionName(notes.view.based_on));
  };
  $("notes-revert").onclick = async () => {
    const o = state.stage;
    const b = notes.view && notes.view.based_on;
    if (!o || !b) return;
    if (!confirm(`Go back to the copy "${b}"? (Ctrl+Z brings the changes back)`)) return;
    notes.undo.push(notes.plain(notes.view.edits));
    try {
      notes.view = await api("revert_pacenotes", o.label);
      notes.draw();
      notes.showSaved();
      setStatus(`${shown(o)}: pacenotes as in "${b}"`);
    } catch (e) {
      notes.undo.pop();
      reportError(e.message);
    }
  };
  $("notes-version").onchange = () => ($("notes-delete").disabled = !$("notes-version").value);
  $("notes-delete").onclick = async () => {
    const o = state.stage,
      name = $("notes-version").value;
    if (!o || !name) return;
    if (!confirm(`Delete the copy "${name}"? Its file goes; the pacenotes in use stay as they are.`)) return;
    try {
      notes.view = await api("delete_pacenote_version", o.label, name);
      notes.draw();
      notes.versions();
      setStatus(`${shown(o)}: the pacenote copy "${name}" deleted`);
    } catch (e) {
      reportError(e.message);
    }
  };
  $("notes-load").onclick = async () => {
    const o = state.stage,
      name = $("notes-version").value;
    if (!o || !name || !notes.view) return;
    if ((notes.view.changed || notes.view.unsaved) && !confirm(`Load "${name}"? The changes since are replaced (Ctrl+Z brings them back).`)) return;
    notes.undo.push(notes.plain(notes.view.edits));
    try {
      notes.view = await api("load_pacenote_version", o.label, name);
      notes.draw();
      notes.versions();
      setStatus(`${shown(o)}: pacenotes "${name}" in use · Build puts them in the Stage IR`);
      refreshStates();
    } catch (e) {
      notes.undo.pop();
      reportError(e.message);
    }
  };
});

notes.draw = function () {
  if (state.stage && terrain.sceneryFor !== state.stage) terrain.loadScenery(state.stage); // the legend's box: draws again once in
  notes.listCall = null; // the list is made again: its current call is marked again on the next move
  const v = notes.view;
  notes.layer.clearLayers();
  if (!v || !v.built) {
    $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: "No line yet: fetch the stage in Route first (the calls come from its line)." }));
    $("notes-list").replaceChildren();
    $("legend").hidden = true;
    return;
  }
  if (v.error) {
    $("notes-meta").replaceChildren(el("div", { className: "error", textContent: v.error }));
    return;
  }
  // the line the build uses: a click on it adds a call there
  L.polyline(v.line.map(ll), { color: "#1d2228", weight: 9, opacity: 0.55, interactive: false }).addTo(notes.layer);
  const road = L.polyline(v.line.map(ll), { color: "#cfd8dc", weight: 5, opacity: 0.9 }).bindTooltip("click to add a call here", { sticky: true }).addTo(notes.layer);
  // the road between the corners in its surface's colour (as Route), with the surfaces shown (S); clicks go through
  if (view.noteSurfaces !== false)
    for (const [a, b, surface] of notes.surfaceSpans(v))
      L.polyline(v.line.slice(a, b + 1).map(ll), { color: surfaceColor(surface), weight: 5, opacity: 0.95, interactive: false }).addTo(notes.layer);
  road.on("click", (e) => {
    L.DomEvent.stop(e);
    if (measure.on) return measure.add(e.latlng); // measuring (D): a point, not a call
    notes.addPopup(notes.snap(e.latlng));
  });
  // start, finish and stop as Route shows them (its placemarks' badges)
  for (const [p, timing] of [[v.start, "start"], [v.finish, "finish"], [v.stop, "stop"]]) {
    if (p) mapBadge({ timing, lon: p[0], lat: p[1] }, null, { title: timing[0].toUpperCase() + timing.slice(1) }).addTo(notes.layer);
  }
  const corners = v.calls.filter((c) => c.kind === "corner");
  for (const c of v.calls.filter(isSpot)) {
    const color = SEV_COLORS[c.severity] || "#90a4ae";
    L.polyline(c.coords.map(ll), { color: "#1d2228", weight: 11, opacity: 0.8, interactive: false }).addTo(notes.layer);
    const seg = L.polyline(c.coords.map(ll), { color, weight: 7, opacity: 1 }).addTo(notes.layer);
    const more = (c.extras && c.extras.length) || (c.pre && c.pre.length) ? " …" : "";
    const short = c.kind === "note"
      ? noteStyle()
        ? noteOnly(c)
        : esc(callText(c))
      : noteStyle()
      ? `${(c.pre || []).includes("Caution") ? "!" : ""}${lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || "") : ""}${esc((NOTE_GRADE[c.severity] || c.severity) + (hasSide(c.severity) ? (c.direction === "left" ? "L" : "R") : ""))}${{ plus: sup("+"), minus: sup("−") }[pmOf(c)] || ""}${changeOf(c) ? NOTE_CHANGE[changeOf(c)] || ">" + (changeOf(c).match(/\d/) || [""])[0] : ""}${c.suggest ? "?" : ""}${cutLabel(c) ? " " + esc(cutLabel(c)) : ""}${more}`
      : `${gradeSide(c)}${c.suggest ? "?" : ""}${cutLabel(c) ? " " + cutLabel(c) : ""}${more}`;
    const mark = L.marker(ll(c.mid), {
      draggable: true,
      icon: L.divIcon({ className: `note-label${c.edited ? " edited" : ""}`, html: short, iconSize: null }),
    }).addTo(notes.layer);
    mark.on("dragend", () => notes.move(c, notes.snap(mark.getLatLng())));
    for (const x of [seg, mark]) {
      x.bindTooltip(`call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""}: ${callText(c)}${c.kind === "note" ? " (words, no corner)" : ` · ${c.angle}°`}${c.edited ? " · changed by hand" : ""} · drag the label to move it`, { sticky: true });
      x.on("click", (e) => {
        L.DomEvent.stop(e);
        if (measure.on) return measure.add(e.latlng);
        notes.editPopup(c);
      });
    }
  }
  // the surface tags where each surface starts (a legend checkbox shows or hides them, and the list's surface rows)
  const showSurf = view.noteSurfaces !== false;
  notes.surfLayer = L.layerGroup();
  for (const r of v.surfaces || []) {
    mapBadge({ lat: r.at[1], lon: r.at[0], surface: r.surface }, null, { title: `${r.surface} from here (${km(r.from_m / 1000)})` }).addTo(notes.surfLayer);
  }
  if (showSurf) notes.surfLayer.addTo(notes.layer);
  // the list, call by call in driving order
  const byCall = new Map();
  for (const c of v.calls) byCall.set(c.call, [...(byCall.get(c.call) || []), c]);
  $("notes-meta").replaceChildren(
    el("div", { className: "muted", textContent: `${corners.length} corners in ${byCall.size} calls · ${v.edits.length} changed by hand` }),
    el("div", {
      className: "muted hint",
      textContent: "Click a call to change it, the road to add one.",
      title: "Click a call to change it, the road to add one; Drive runs it in 3D. Changes wait for Save (Ctrl+S); Save as… keeps a copy under a name; Update puts the saved ones in the Stage IR.",
    })
  );
  const surfRows = [...(v.surfaces || [])];
  const rows = [];
  for (const [n, cs] of byCall.entries()) {
    const at = cs[0].at_m ?? 0;
    while (showSurf && surfRows.length && surfRows[0].from_m <= at) {
      const r = surfRows.shift();
      const li = el("li", { className: "surface-row" }, el("span", { className: "n" }), treeBadge({ surface: r.surface }), el("span", { textContent: ` ${r.surface} from here` }));
      li.onclick = () => map.setView(ll(r.at), Math.max(map.getZoom(), 16));
      rows.push(li);
    }
    rows.push([n, cs]);
  }
  $("notes-list").replaceChildren(
    ...rows.map((row) => {
      if (!Array.isArray(row)) return row;
      const [n, cs] = row;
      const first = cs.find(isSpot);
      const li = el(
        "li",
        { className: cs.some((c) => c.edited) ? "edited" : "" },
        el("span", { className: "n", textContent: n }),
        noteStyle()
          ? el("span", { className: "note-line", innerHTML: noteLine(cs) })
          : el("span", { className: "spoken-line", textContent: spokenLine(cs) })
      );
      li.dataset.call = n; // the player marks the call it is at
      li.onclick = () => {
        if (!first) return map.setView(ll(cs[0].read), Math.max(map.getZoom(), 16));
        map.setView(ll(first.mid), Math.max(map.getZoom(), 17));
        notes.editPopup(first);
      };
      return li;
    })
  );
  const surfBox = el("input", { type: "checkbox", id: "legend-note-surfaces", checked: showSurf });
  const styleBox = el("input", { type: "checkbox", checked: !noteStyle() });
  styleBox.onchange = () => {
    view.noteStyle = !styleBox.checked; // spelled out when ticked
    saveView();
    notes.cardFormat();
    notes.play.cardKey = null; // the map's cards drawn again
    notes.draw();
  };
  surfBox.onchange = () => {
    view.noteSurfaces = surfBox.checked;
    saveView();
    notes.draw(); // the map's tags and the list's surface rows
  };
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Pacenotes", title: "dashed label: changed by hand · +/-: plus / minus · DC: don't cut · …: words after it · ?: may be an open hairpin · a removed call comes back with a click on the road there" }),
    ...["6", "5", "4", "3", "2", "1", "square", "hairpin", ...Object.keys(grades()).filter((s) => !/^[1-6]$|^square$|^hairpin$/.test(s) && corners.some((c) => c.severity === s))].map((s) => legendRow(SEV_COLORS[s], sevName(s))),
    el("div", { className: "legend-sep" }),
    el("label", { className: "legend-toggle", title: "Show or hide the surfaces: where each starts, on the map and in the list, the road between the corners and the timeline's band in their colour (S)" }, surfBox, el("span", { className: "tbadge surface", textContent: "GH" }), el("span", { textContent: "surfaces (S)" })),
    edgesToggle("road edges drawn", EDGE_COLOURS[2]),
    ...[terrain.sceneryLegend()].filter(Boolean), // the trees and buildings the last build placed (Terrain's)
    ...[notes.propsLegend()].filter(Boolean), // the guardrails and other props (Props')
    el("label", { className: "legend-toggle", title: "The calls in words, as the co-driver says them. Off: the pacenote notation (→ into, + and, ⁺ ⁻ plus / minus, ! caution, ᴸᵍ long, > tightens, < opens, @ places, / over); the wiki's Pacenotes page explains it" }, styleBox, el("span", { textContent: "spell out (for newcomers)" }))
  );
  $("legend").hidden = notes.drive;
  if (state.stage) edgeEdit.showFor(state.stage);
  notes.timeline();
  if (notes.drive && window.viewer3d) window.viewer3d.setNotes(v);
};

// the nearest point of the line the build uses
notes.snap = function (latlng) {
  const at = map.latLngToLayerPoint(latlng);
  const pts = notes.view.line.map((c) => map.latLngToLayerPoint(ll(c)));
  let best = null,
    bd = Infinity;
  for (let k = 1; k < pts.length; k++) {
    const q = L.LineUtil.closestPointOnSegment(at, pts[k - 1], pts[k]);
    const d = q.distanceTo(at);
    if (d < bd) [bd, best] = [d, q];
  }
  return best ? map.layerPointToLatLng(best) : latlng;
};

// the stage file's edits as the stage file takes them (no index)
notes.plain = (eds) => eds.map(({ index, ...e }) => e);

notes.setEdits = async function (edits) {
  const o = state.stage;
  if (!o || !notes.view) return;
  notes.undo.push(notes.plain(notes.view.edits));
  try {
    const v = await api("set_pacenote_edits", o.label, notes.plain(edits));
    if (state.stage !== o) return;
    notes.view = v;
    notes.draw();
    notes.showSaved();
    if (state.stepNo === STEP.notes) setStatus(`${shown(o)}: pacenotes changed · Save (Ctrl+S) keeps them; Update puts the saved ones in the Stage IR`);
    refreshStates();
  } catch (e) {
    notes.undo.pop();
    reportError(e.message);
  }
};

notes.undoLast = async function () {
  const prev = notes.undo.pop();
  if (!prev || !state.stage) return;
  try {
    notes.view = await api("set_pacenote_edits", state.stage.label, prev);
    notes.draw();
    notes.showSaved();
    setStatus(`${shown(state.stage)}: pacenotes as they were`);
  } catch (e) {
    reportError(e.message);
  }
};

// the grade: the corners, then the special ones (more than one bend in one call)
function sevSelect(value, wordsOnly = false) {
  const s = el("select", { title: "Grade (the game's corners)" });
  // an added call may be words alone, no corner ("caution, jump", "keep middle")
  if (wordsOnly) s.append(el("option", { value: "", textContent: "words only (no corner)", selected: !value }));
  const special = (notes.view && notes.view.special_grades) || [];
  const corners = el("optgroup", { label: "corner" }),
    more = el("optgroup", { label: "special" });
  const order = (notes.view && notes.view.grade_order) || Object.keys(grades());
  for (const v of order.filter((g) => grades()[g])) (special.includes(v) ? more : corners).append(el("option", { value: v, textContent: sevName(v), selected: v === value }));
  s.append(corners, more);
  return s;
}
// left / right; a grade with no side (kinks, left-right, right-left) shows "no side" and keeps the last side chosen
function dirSelect(value, severity) {
  const s = el("select", { title: "Direction" });
  for (const v of ["left", "right"]) s.append(el("option", { value: v, textContent: v, selected: v === value }));
  s.side = value === "right" ? "right" : "left";
  s.onchange = () => (s.side = s.value);
  s.sideless = (none) => {
    const keep = [...s.options].find((o) => o.value === "");
    if (none && !keep) s.prepend(el("option", { value: "", textContent: "no side" }));
    if (!none && keep) keep.remove();
    s.value = none ? "" : s.side;
    s.disabled = none;
  };
  s.sideless(!hasSide(severity));
  return s;
}
function pmSelect(value) {
  const s = el("select", { title: "Plus / minus on the grade (\"three minus\")" });
  for (const [v, t] of [["", "±"], ["plus", "+ plus"], ["minus", "- minus"]]) s.append(el("option", { value: v, textContent: t, selected: v === (value || "") }));
  return s;
}
// the corner's shape: its length, and how it changes
function lengthSelect(value) {
  const s = el("select", { title: "The corner's length" });
  s.append(el("option", { value: "", textContent: "length", selected: !value }));
  for (const [v, [, spoken]] of Object.entries(viewOf("lengths"))) s.append(el("option", { value: v, textContent: spoken, selected: v === value }));
  return s;
}
function changeSelect(value) {
  const s = el("select", { title: "How the corner changes" });
  s.append(el("option", { value: "", textContent: "opens / tightens", selected: !value }));
  for (const [v, [, spoken]] of Object.entries(viewOf("changes"))) s.append(el("option", { value: v, textContent: spoken, selected: v === value }));
  return s;
}
function cutSelect(value) {
  const s = el("select", { title: "Cut" });
  s.append(el("option", { value: "", textContent: "no cut call", selected: !value }));
  for (const [v, [label, spoken]] of Object.entries((notes.view && notes.view.cuts) || {})) s.append(el("option", { value: v, textContent: `${label} (${spoken})`, selected: v === value }));
  return s;
}

// the box to change a call: in a map popup, or in the 3D drive's Recce panel. close() closes it; reopen() opens
// it again on the same call after a word is added (the picker stays at hand)
notes.editBox = function (c, close, reopen) {
  const v = notes.view;
  const mine = c.edit_index != null ? v.edits.find((e) => e.index === c.edit_index) : null;
  if (c.kind === "note") return notes.wordsBox(c, mine, close, reopen);
  const sev = sevSelect(c.severity, !!c.added),
    dir = dirSelect(c.direction, c.severity),
    pm = pmSelect(pmOf(c)),
    len = lengthSelect(mine ? mine.length : lengthOf(c)),
    chg = changeSelect(mine ? mine.change : changeOf(c)),
    cut = cutSelect(cutOf(c));
  const change = async (patch, keep = false) => {
    const ed = mine ? { ...mine, ...patch } : { at: c.mid, ...patch };
    const rest = v.edits.filter((e) => !mine || e.index !== mine.index);
    close();
    await notes.setEdits([...rest, ed]);
    if (keep && reopen) reopen();
  };
  sev.onchange = () =>
    change(
      !sev.value // words only: the corner's own choices go
        ? { severity: null, direction: null, plus_minus: null, length: null, change: null, cut: null }
        : hasSide(sev.value)
          ? { severity: sev.value, direction: dir.side }
          : { severity: sev.value, direction: null }
    );
  if (c.added && !wordsOf(c, mine).length) {
    const o = [...sev.options].find((x) => x.value === "");
    if (o) [o.disabled, o.title] = [true, "Add a word first: a call of words alone needs one"];
  }
  dir.onchange = () => change({ direction: dir.value });
  pm.onchange = () => change({ plus_minus: pm.value || null });
  len.onchange = () => change({ length: len.value || null });
  chg.onchange = () => change({ change: chg.value || null });
  const next = el("select", { title: "How the next corner follows this one: in the same call (into / and), or a call of its own" });
  for (const [val, text] of [["", "next: auto"], ["into", "→ into next"], ["and", "→ and next"], ["none", "next: own call"]]) next.append(el("option", { value: val, textContent: text, selected: val === ((mine && mine.link_next) || "") }));
  next.onchange = () => change({ link_next: next.value || null });
  cut.onchange = () => change({ cut: cut.value || null });
  const sides = wordSides(preOf(c, mine), postOf(c, mine), (pre, extras) => change({ pre, extras }, true));
  // the road's radius says this hairpin may be an open (or acute) one: one click makes it so
  let suggest = "";
  if (c.suggest) {
    suggest = el("button", { textContent: `${sevName(c.suggest)}?`, title: `Radius ${c.min_radius_m} m: ${c.suggest === "open_hairpin" ? "wider" : "tighter"} than most hairpins, like the ${sevName(c.suggest)}s of the game's own stages. Click to call it that.` });
    suggest.onclick = () => change({ severity: c.suggest, direction: c.direction });
  }
  const remove = el("button", { className: "danger", textContent: c.added ? "Remove this call" : "Remove the call" });
  remove.onclick = () => {
    close();
    if (c.added) notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
    else change({ delete: true });
  };
  const back = el("button", { textContent: "Back to automatic", title: "Forget the changes to this call" });
  back.onclick = () => {
    close();
    notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
  };
  // the words before the corner | the corner | the words after it, as the call is said
  return el(
    "div",
    { className: "note-popup wide" },
    el("div", { className: "muted", textContent: `call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""} · turns ${c.angle}°${c.min_radius_m ? `, radius ${c.min_radius_m} m` : ""}${c.added ? " · added by hand" : c.edited ? " · changed by hand" : ""}` }),
    el(
      "div",
      { className: "note-sides" },
      sides.before,
      // the corner in a grid, one width a column: grade, side, ± / length, change, cut / how the next follows
      el("div", { className: "note-corner" }, sev, dir, pm, len, chg, cut, next, suggest || ""),
      sides.after
    ),
    sides.picker,
    el("div", { className: "row" }, remove, mine && !c.added ? back : "")
  );
};

// the box of a call of words alone (no corner): its words, made a corner instead, how the next follows, remove
notes.wordsBox = function (c, mine, close, reopen) {
  const v = notes.view;
  const change = async (patch, keep = false) => {
    close();
    await notes.setEdits([...v.edits.filter((e) => e.index !== mine.index), { ...mine, ...patch }]);
    if (keep && reopen) reopen();
  };
  const sev = sevSelect("", true);
  sev.onchange = () => sev.value && change({ severity: sev.value, ...(hasSide(sev.value) ? { direction: "left" } : {}) });
  const next = el("select", { title: "How the next corner follows these words: in the same call (into / and), or a call of its own" });
  for (const [val, text] of [["", "next: auto"], ["into", "→ into next"], ["and", "→ and next"], ["none", "next: own call"]]) next.append(el("option", { value: val, textContent: text, selected: val === (mine.link_next || "") }));
  next.onchange = () => change({ link_next: next.value || null });
  // the last word cannot go (a call of words alone needs one): Remove takes the call away
  // no corner to be before or after: the words in one row, said in that order
  const words = wordsPicker(wordsOf(c, mine), (extras) => (extras.length ? change({ pre: [], extras }, true) : null), "no words");
  const remove = el("button", { className: "danger", textContent: "Remove this call" });
  remove.onclick = () => {
    close();
    notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
  };
  return el(
    "div",
    { className: "note-popup" },
    el("div", { className: "muted", textContent: `call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""} · words alone, no corner · added by hand` }),
    el("div", { className: "row" }, sev, next),
    words,
    el("div", { className: "row" }, remove)
  );
};

// the corner nearest a point [lon, lat] (after a change the calls are new objects)
notes.cornerAt = function (at) {
  let best = null,
    bd = Infinity;
  for (const c of (notes.view && notes.view.calls) || []) {
    if (!isSpot(c)) continue;
    const d = (c.mid[0] - at[0]) ** 2 + (c.mid[1] - at[1]) ** 2;
    if (d < bd) [bd, best] = [d, c];
  }
  return best;
};

// clicks inside a popup stay there. Leaflet tells a click inside from one on the map by walking up from what was
// clicked; a button the click redraws (a word tab) is gone by then, and the map took it for a click outside and closed
// the popup. Stopping the click at the box keeps it from the map at all
function keepClicks(box) {
  L.DomEvent.disableClickPropagation(box);
  box.addEventListener("click", (e) => e.stopPropagation());
}

notes.editPopup = function (c) {
  const box = notes.editBox(
    c,
    () => map.closePopup(),
    () => {
      const again = notes.cornerAt(c.mid);
      if (again) notes.editPopup(again);
    }
  );
  keepClicks(box);
  L.popup({ closeButton: true, maxWidth: 640, className: "app-popup" }).setLatLng(ll(c.mid)).setContent(box).openOn(map);
};

// a call moved along the road: an added one just moves; a found one is removed where it was and added where it is
// dropped, with its grade, direction and words
notes.move = function (c, latlng) {
  const v = notes.view;
  const mine = c.edit_index != null ? v.edits.find((e) => e.index === c.edit_index) : null;
  const at = [latlng.lng, latlng.lat];
  if (c.added && mine) return notes.setEdits(v.edits.map((e) => (e.index === mine.index ? { ...e, at } : e)));
  const rest = v.edits.filter((e) => !mine || e.index !== mine.index);
  const moved = { at, add: true, severity: c.severity, direction: c.direction };
  if (cutOf(c)) moved.cut = cutOf(c);
  if (lengthOf(c)) moved.length = lengthOf(c);
  if (changeOf(c)) moved.change = changeOf(c);
  if (pmOf(c)) moved.plus_minus = pmOf(c);
  if (mine && mine.link_next) moved.link_next = mine.link_next;
  moved.pre = preOf(c, mine);
  const post = postOf(c, mine);
  if (post.length) moved.extras = post;
  notes.setEdits([...rest, { at: c.mid, delete: true }, moved]); // the removal first: it goes to the found corner
};

// the game's words to add after a corner, one tab per category (and a filter over all of them); a click adds one,
// the chosen ones show above in order (a click removes one). The game reads them after the corner, in that order.
const WORD_TABS = { Warnings: "Warnings", TurnDetails: "Turn", RoadDetails: "Road", Landmarks: "Landmarks", Directions: "Go" };
let wordTab = "Warnings"; // the tab last used
const wordLabel = (w) => w.replace(/([a-z])([A-Z0-9])/g, "$1 $2");
function wordsPicker(chosen, onChange, none = "no words after the corner") {
  const words = (notes.view && notes.view.words) || {};
  const picked = el(
    "div",
    { className: "note-words" },
    ...(chosen.length
      ? chosen.map((w, i) => {
          const x = el("button", { className: "chip on", textContent: `${wordLabel(w)} ×`, title: "Remove this word" });
          x.onclick = () => onChange(chosen.filter((_, j) => j !== i));
          return x;
        })
      : [el("span", { className: "muted", textContent: none })])
  );
  const filter = el("input", { type: "search", placeholder: "find a word…", className: "word-filter" });
  const tabs = el("div", { className: "word-tabs" });
  const grid = el("div", { className: "word-grid" });
  const draw = () => {
    const q = filter.value.trim().toLowerCase().replace(/\s+/g, "");
    tabs.replaceChildren(
      ...Object.keys(words).map((cat) => {
        const b = el("button", { textContent: WORD_TABS[cat] || cat, className: !q && cat === wordTab ? "on" : "" });
        b.onclick = () => {
          wordTab = cat;
          filter.value = "";
          draw();
        };
        return b;
      })
    );
    const list = q ? Object.values(words).flat().filter((w) => w.toLowerCase().includes(q)) : words[wordTab] || [];
    grid.replaceChildren(
      ...list.map((w) => {
        const b = el("button", { className: "chip", textContent: wordLabel(w), title: `Add "${wordLabel(w)}" after the corner` });
        b.onclick = () => onChange([...chosen, w]);
        return b;
      })
    );
    if (!list.length) grid.append(el("span", { className: "muted", textContent: "no such word" }));
  };
  filter.oninput = draw;
  draw();
  return el("div", { className: "note-words-box" }, picked, el("div", { className: "row tight" }, tabs, filter), grid);
}

// a corner's words on its two sides: a zone before it and one after it (each in the order said; drag a word to move
// it, also within its zone; a click sends it to the other side; × removes it), and the game's words below (a click
// adds one to the side the game mostly says it on: the warnings before, the others after; or drag it to a side).
// A zone clicked (on its empty part) takes the words clicked in the list until clicked again (kept for the next
// calls); none: each word to the side the game mostly says it on.
// onChange(pre, post). -> {before, after, picker}
let wordTarget = null; // "pre" | "post": the zone taking the words clicked; null: the side the game says each on
function wordSides(pre, post, onChange) {
  const lists = { pre, post };
  const put = (w, side, at) => {
    const next = { pre: [...pre], post: [...post] };
    next[side].splice(at == null ? next[side].length : at, 0, w);
    onChange(next.pre, next.post);
  };
  const take = (side, i) => {
    const next = { pre: [...pre], post: [...post] };
    next[side].splice(i, 1);
    return next;
  };
  // a drag carries the word and where it comes from: {w, side, i} (side "grid": the list below)
  const dropOn = (e, side, at) => {
    e.preventDefault();
    e.stopPropagation();
    let d;
    try {
      d = JSON.parse(e.dataTransfer.getData("text/plain"));
    } catch (_) {
      return;
    }
    if (!d || !d.w) return;
    if (d.side === "grid") return put(d.w, side, at);
    const next = take(d.side, d.i);
    let k = at == null ? next[side].length : at;
    if (d.side === side && at != null && d.i < at) k -= 1; // the word left a place before it
    next[side].splice(k, 0, d.w);
    onChange(next.pre, next.post);
  };
  const zone = (side) => {
    const z = el(
      "div",
      { className: `word-zone ${side}${wordTarget === side ? " target" : ""}`, title: "Click here: the words clicked below go to this side (click again: each to its usual side)" },
      el("div", { className: "muted zone-name", textContent: side === "pre" ? "before" : "after" })
    );
    z.addEventListener("click", (e) => {
      if (e.target.closest(".chip")) return; // a word's own click: it moves across
      wordTarget = wordTarget === side ? null : side;
      befores.classList.toggle("target", wordTarget === "pre");
      afters.classList.toggle("target", wordTarget === "post");
      draw();
    });
    lists[side].forEach((w, i) => {
      const chip = el("span", { className: "chip on", draggable: true, title: side === "pre" ? "Said before the corner. Drag to move it; click to say it after the corner" : `Said after the corner${isPreWord(w) ? ": an early call for the next corner" : ""}. Drag to move it; click to say it before the corner` });
      const label = el("span", { className: "chip-word", textContent: wordLabel(w) });
      label.onclick = () => {
        const next = take(side, i);
        next[side === "pre" ? "post" : "pre"].push(w);
        onChange(next.pre, next.post);
      };
      const x = el("button", { className: "chip-x", textContent: "×", title: "Remove this word" });
      x.onclick = (e) => {
        e.stopPropagation();
        const next = take(side, i);
        onChange(next.pre, next.post);
      };
      chip.append(label, x);
      chip.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", JSON.stringify({ w, side, i })));
      chip.addEventListener("dragover", (e) => e.preventDefault());
      chip.addEventListener("drop", (e) => dropOn(e, side, i));
      z.append(chip);
    });
    if (!lists[side].length) z.append(el("span", { className: "muted zone-empty", textContent: "drop a word here" }));
    z.addEventListener("dragover", (e) => {
      e.preventDefault();
      z.classList.add("over");
    });
    z.addEventListener("dragleave", () => z.classList.remove("over"));
    z.addEventListener("drop", (e) => dropOn(e, side, null));
    return z;
  };
  const words = (notes.view && notes.view.words) || {};
  const filter = el("input", { type: "search", placeholder: "find a word…", className: "word-filter" });
  const tabs = el("div", { className: "word-tabs" });
  const grid = el("div", { className: "word-grid" });
  const draw = () => {
    const q = filter.value.trim().toLowerCase().replace(/\s+/g, "");
    tabs.replaceChildren(
      ...Object.keys(words).map((cat) => {
        const b = el("button", { textContent: WORD_TABS[cat] || cat, className: !q && cat === wordTab ? "on" : "" });
        b.onclick = () => {
          wordTab = cat;
          filter.value = "";
          draw();
        };
        return b;
      })
    );
    const list = q ? Object.values(words).flat().filter((w) => w.toLowerCase().includes(q)) : words[wordTab] || [];
    grid.replaceChildren(
      ...list.map((w) => {
        const side = wordTarget || (isPreWord(w) ? "pre" : "post");
        const b = el("button", { className: "chip", draggable: true, textContent: wordLabel(w), title: `Add "${wordLabel(w)}" ${side === "pre" ? "before" : "after"} the corner, or drag it to a side` });
        b.onclick = () => put(w, side);
        b.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", JSON.stringify({ w, side: "grid" })));
        return b;
      })
    );
    if (!list.length) grid.append(el("span", { className: "muted", textContent: "no such word" }));
  };
  filter.oninput = draw;
  const befores = zone("pre"),
    afters = zone("post");
  draw();
  return {
    before: befores,
    after: afters,
    picker: el("div", { className: "note-words-box" }, el("div", { className: "row tight" }, tabs, filter), grid),
  };
}

// the box to add a call at [lon, lat]: the road's bend there sets the direction and the grade (they can be changed)
notes.addBox = async function (lonlat, close) {
  let g = {};
  try {
    g = await api("pacenote_guess", state.stage.label, lonlat);
  } catch (_) {}
  const sev = sevSelect(g.severity || "4", true),
    dir = dirSelect(g.direction || "left", g.severity || "4");
  const add = el("button", { className: "primary", textContent: "Add the call" });
  // words only: the words chosen here (at least one)
  let chosen = [];
  const pick = el("div");
  const drawPick = () => {
    pick.replaceChildren(sev.value ? "" : wordsPicker(chosen, (ws) => ((chosen = ws), drawPick()), "pick the words: caution, jump, keep middle…"));
    add.disabled = !sev.value && !chosen.length;
  };
  sev.onchange = () => {
    dir.hidden = !sev.value;
    if (sev.value) dir.sideless(!hasSide(sev.value));
    drawPick();
  };
  add.onclick = () => {
    close();
    if (!sev.value) return notes.setEdits([...notes.view.edits, { at: lonlat, add: true, extras: chosen }]);
    const side = hasSide(sev.value) ? { direction: dir.side } : {};
    notes.setEdits([...notes.view.edits, { at: lonlat, add: true, severity: sev.value, ...side }]);
  };
  // a call removed by hand near here (within 40 m): it can come back instead
  const metres = (a, b) => Math.hypot((a[0] - b[0]) * 111320 * Math.cos((a[1] * Math.PI) / 180), (a[1] - b[1]) * 110540);
  const removed = notes.view.edits.filter((e) => e.delete).sort((a, b) => metres(a.at, lonlat) - metres(b.at, lonlat))[0];
  let back = "";
  if (removed && metres(removed.at, lonlat) < 40) {
    back = el("button", { textContent: "Bring back the call removed here", title: "Undo the removal: the call found here shows again" });
    back.onclick = () => {
      close();
      notes.setEdits(notes.view.edits.filter((e) => e.index !== removed.index));
    };
  }
  return el(
    "div",
    { className: "note-popup" },
    back ? el("div", { className: "row" }, back) : "",
    el("div", { className: "muted", textContent: `A call here, where none was found (its corner: 10 m either side)${g.direction ? ` · the road turns ${g.angle}° ${g.direction} here, radius ${g.min_radius_m} m` : ""}` }),
    el("div", { className: "row" }, sev, dir, add),
    pick
  );
};

notes.addPopup = async function (latlng) {
  const box = await notes.addBox([latlng.lng, latlng.lat], () => map.closePopup());
  keepClicks(box);
  L.popup({ closeButton: true, className: "app-popup" }).setLatLng(latlng).setContent(box).openOn(map);
};

// --- Drive: the stage in 3D with the calls (viewer3d.js), and Recce: the call there changed while driving ---
notes.drive = false;
// each surface's stretch of the line (4 m points): [first index, last index, surface]
notes.surfaceSpans = function (v) {
  const rs = v.surfaces || [],
    last = v.line.length - 1;
  return rs.map((r, k) => [Math.max(0, Math.round(r.from_m / 4)), k + 1 < rs.length ? Math.min(last, Math.round(rs[k + 1].from_m / 4)) : last, r.surface]);
};
// --- the timeline under the map and the drive: the stage's height from start to finish, its calls (in their grade's
// colour), the surfaces, start and finish; the car's place while driving. Move over it: the place on the map; click:
// go there (the drive jumps, the map pans) ---
notes.timeline = function () {
  const box = $("notes-timeline");
  const v = notes.view;
  if (!v || !v.built || !v.line_z || !v.line_z.length || state.stepNo !== STEP.notes) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  map.invalidateSize();
  const W = Math.max(200, box.clientWidth),
    H = box.clientHeight || 118;
  const pad = { l: 44, r: 12, t: 22, b: 18 };
  const m0 = Math.max(0, v.start_m - 30),
    m1 = Math.min(4 * (v.line_z.length - 1), Math.max(v.finish_m, v.stop_m || 0) + 30); // the stage (to the stop), and a little either side
  const i0 = Math.floor(m0 / 4),
    i1 = Math.ceil(m1 / 4);
  const zs = v.line_z.slice(i0, i1 + 1);
  const zmin = Math.min(...zs),
    zmax = Math.max(...zs);
  const zr = Math.max(10, zmax - zmin);
  const x = (m) => pad.l + ((W - pad.l - pad.r) * (m - m0)) / (m1 - m0);
  const y = (z) => H - pad.b - ((H - pad.t - pad.b) * (z - zmin)) / zr;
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
  let d = "";
  const step = Math.max(1, Math.floor((i1 - i0) / (W - pad.l - pad.r)));
  for (let i = i0; i <= i1; i += step) d += `${d ? "L" : "M"}${x(i * 4).toFixed(1)},${y(v.line_z[i]).toFixed(1)}`;
  add("path", { d: `${d}L${x(i1 * 4).toFixed(1)},${H - pad.b}L${x(i0 * 4).toFixed(1)},${H - pad.b}Z`, class: "t-area" });
  add("path", { d, class: "t-line" });
  for (const z of [zmin, zmax]) add("text", { x: pad.l - 6, y: y(z) + 4, class: "t-axis", "text-anchor": "end" }, `${z.toFixed(0)} m`);
  for (let k = 0; k <= (v.finish_m - v.start_m) / 1000; k++) add("text", { x: x(v.start_m + k * 1000), y: H - 4, class: "t-axis", "text-anchor": "middle" }, `${k} km`);
  for (const [m, cls, label, color] of [[v.start_m, "start", "S", "#2e9d47"], [v.finish_m, "finish", "F", "#d93025"], [v.stop_m, "stop", "STOP", "#b71c1c"]]) {
    if (m == null) continue;
    add("line", { x1: x(m), x2: x(m), y1: pad.t - 14, y2: H - pad.b, class: "t-sf", stroke: color });
    add("text", { x: x(m) + 3, y: H - pad.b - 3, class: "t-label", fill: color }, label);
  }
  // the calls: a bar in its grade's colour over each corner, at the top; distances as a thin tick
  for (const c of v.calls) {
    if (isSpot(c) && c.s0_m != null) {
      const r = add("rect", { x: x(c.s0_m), y: 4, width: Math.max(2, x(c.s1_m) - x(c.s0_m)), height: 12, rx: 2, fill: SEV_COLORS[c.severity] || "#90a4ae" });
      const t = document.createElementNS(ns, "title");
      t.textContent = `call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""}: ${callText(c)}`;
      r.append(t);
    }
  }
  // the surfaces along the bottom: a thin band in each one's colour (with the surfaces shown: S)
  if (view.noteSurfaces !== false)
    for (const [a, b, surface] of notes.surfaceSpans(v)) {
      const xa = x(Math.max(m0, a * 4)),
        xb = x(Math.min(m1, b * 4));
      if (xb > xa) add("rect", { x: xa, y: H - pad.b - 4, width: xb - xa, height: 4, fill: surfaceColor(surface), class: "t-surfband" });
    }
  // the surfaces where each starts: a second row when the one before is too close to read
  let lastX = -Infinity,
    row = 0;
  for (const r of v.surfaces || []) {
    const px = x(r.from_m);
    row = px - lastX < 26 ? 1 - row : 0;
    lastX = px;
    // short (TS, GF, GH: as the map's badges), the whole name on the mouse over
    const s = add("text", { x: px + 2, y: pad.t + 8 + row * 11, class: "t-surf" }, abbrev(r.surface));
    const tt = document.createElementNS(ns, "title");
    tt.textContent = r.surface;
    s.append(tt);
  }
  const cur = add("line", { y1: pad.t - 4, y2: H - pad.b, class: "t-cursor", visibility: "hidden" });
  const tip = add("text", { y: pad.t + 20, class: "t-tip", visibility: "hidden" }, "");
  const car = add("line", { y1: 2, y2: H - pad.b, class: "t-car", visibility: "hidden" });
  // the car on the height line too: a dot, and its height and grade beside it
  const carDot = add("circle", { r: 5, class: "t-car-dot", visibility: "hidden" });
  const carTip = add("text", { class: "t-car-tip", visibility: "hidden" }, "");
  const mAt = (e) => {
    const r = svg.getBoundingClientRect();
    return Math.max(m0, Math.min(m1, m0 + ((e.clientX - r.left - pad.l) / (W - pad.l - pad.r)) * (m1 - m0)));
  };
  notes.timelineCar = (m) => {
    notes.tlCarM = m; // kept: a redraw puts it back
    if (m == null || m < m0 || m > m1) {
      for (const n of [car, carDot, carTip]) n.setAttribute("visibility", "hidden");
      return;
    }
    const i = Math.min(v.line_z.length - 1, Math.max(0, Math.round(m / 4)));
    const z = v.line_z[i];
    const g = i > 0 && i < v.line_z.length - 1 ? ((v.line_z[i + 1] - v.line_z[i - 1]) / 8) * 100 : 0;
    car.setAttribute("x1", x(m));
    car.setAttribute("x2", x(m));
    carDot.setAttribute("cx", x(m));
    carDot.setAttribute("cy", y(z));
    carTip.textContent = `${z.toFixed(0)} m ${g >= 0 ? "↗" : "↘"} ${Math.abs(g).toFixed(1)} %`;
    const right = x(m) > W - 130;
    carTip.setAttribute("x", right ? x(m) - 8 : x(m) + 8);
    carTip.setAttribute("text-anchor", right ? "end" : "start");
    carTip.setAttribute("y", Math.max(pad.t + 10, y(z) - 8));
    for (const n of [car, carDot, carTip]) n.setAttribute("visibility", "visible");
  };
  // the place m on the timeline: its line, distance, height and grade (the mouse over it, or over the road on the map)
  notes.timelineHover = (m) => {
    if (m == null) {
      cur.setAttribute("visibility", "hidden");
      tip.setAttribute("visibility", "hidden");
      return;
    }
    m = Math.max(m0, Math.min(m1, m));
    const i = Math.round(m / 4);
    const g = i > 0 && i < v.line_z.length - 1 ? ((v.line_z[i + 1] - v.line_z[i - 1]) / 8) * 100 : 0;
    cur.setAttribute("x1", x(m));
    cur.setAttribute("x2", x(m));
    cur.setAttribute("visibility", "visible");
    tip.textContent = `${((m - v.start_m) / 1000).toFixed(2)} km · ${v.line_z[i].toFixed(0)} m · ${g >= 0 ? "+" : ""}${g.toFixed(1)} %`;
    tip.setAttribute("x", Math.min(x(m) + 6, W - 200));
    tip.setAttribute("visibility", "visible");
  };
  svg.onmousemove = (e) => {
    const m = mAt(e);
    notes.timelineHover(m);
    notes.timelineMark(Math.round(m / 4));
  };
  svg.onmouseleave = () => {
    notes.timelineHover(null);
    notes.timelineMark(null);
  };
  svg.onclick = (e) => {
    const m = mAt(e);
    if (notes.drive && window.viewer3d) window.viewer3d.goToM(m);
    else if (notes.play.on || notes.play.m != null) notes.playAt(m);
    else {
      const p = v.line[Math.round(m / 4)];
      if (p) map.setView(ll(p), Math.max(map.getZoom(), 16));
    }
  };
  box.replaceChildren(svg);
  if (notes.drive || notes.play.on) notes.timelineCar(notes.tlCarM);
};
// --- Map: the calls played along the road, without the 3D view. A car marker goes at the speed the bends allow
// (as Drive's auto), the map follows it, and each call is read where the game reads it ---
notes.play = { on: false, m: null, v: 0, last: 0, marker: null, profile: null, groups: null, spoken: null };
const NP_ICONS = {
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l12.5-7.5z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M6 4.5h4.5v15H6zM13.5 4.5H18v15h-4.5z" fill="currentColor"/></svg>',
  voice: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3.5 9.5h3.5l5-4v13l-5-4H3.5z" fill="currentColor" stroke="none"/><path d="M15.5 9a4.5 4.5 0 0 1 0 6M18.5 6a8.5 8.5 0 0 1 0 12"/></svg>',
};
// the speed the road allows at each point of the line (m/s), from its bends (as viewer3d.js's speedProfile)
function npProfile(line) {
  const lat0 = line[0][1],
    kx = 111320 * Math.cos((lat0 * Math.PI) / 180),
    ky = 110540;
  const p = line.map(([lon, lat]) => [lon * kx, lat * ky]);
  const n = p.length,
    k = 5; // ± 20 m
  const top = 150 / 3.6;
  const v = new Array(n).fill(top);
  for (let i = k; i < n - k; i++) {
    const [a, b, c] = [p[i - k], p[i], p[i + k]];
    const ab = Math.hypot(b[0] - a[0], b[1] - a[1]),
      bc = Math.hypot(c[0] - b[0], c[1] - b[1]),
      ca = Math.hypot(a[0] - c[0], a[1] - c[1]);
    const cross = Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
    v[i] = Math.min(top, Math.sqrt(6.5 * (cross > 1e-6 ? (ab * bc * ca) / (2 * cross) : 1e9)));
  }
  for (let i = n - 2; i >= 0; i--) v[i] = Math.min(v[i], Math.sqrt(v[i + 1] ** 2 + 2 * 7 * 4));
  v[0] = Math.min(v[0], 8);
  for (let i = 1; i < n; i++) v[i] = Math.min(v[i], Math.sqrt(v[i - 1] ** 2 + 2 * 3.2 * 4));
  return v;
}
// the calls by call number: read together where the first is read
function npGroups(view) {
  const by = new Map();
  for (const c of view.calls) by.set(c.call, [...(by.get(c.call) || []), c]);
  return [...by.values()].map((cs) => ({ cs, read: Math.min(...cs.map((c) => c.gate_distance)) })).sort((a, b) => a.read - b.read);
}
notes.playAt = function (m) {
  const v = notes.view;
  if (!v || !v.line) return;
  const P = notes.play;
  P.m = Math.max(0, Math.min(4 * (v.line.length - 1), m));
  P.v = 0;
  P.spoken = null;
  notes.playDraw();
};
notes.playDraw = function () {
  const v = notes.view,
    P = notes.play;
  // between the line's points (4 m apart): the car moves a little every frame, not 4 m at a time
  const i = Math.max(0, Math.min(v.line.length - 2, Math.floor(P.m / 4)));
  const t = Math.max(0, Math.min(1, P.m / 4 - i));
  const [a, b] = [v.line[i], v.line[i + 1]];
  const at = L.latLng(a[1] + (b[1] - a[1]) * t, a[0] + (b[0] - a[0]) * t);
  if (!P.marker) P.marker = L.circleMarker(at, { pane: "car", radius: 8, color: "#fff", weight: 3, fillColor: "#ff3b3b", fillOpacity: 1, interactive: false });
  P.marker.setLatLng(at);
  if (!notes.layer.hasLayer(P.marker)) P.marker.addTo(notes.layer); // a call changed: the calls were drawn again without it
  if (P.on) notes.playFollow(at);
  if (notes.timelineCar) notes.timelineCar(P.m);
  $("np-km").textContent = `${((P.m - v.start_m) / 1000).toFixed(2)} km${P.on ? ` · ${Math.round(P.v * 3.6)} km/h` : ""}`;
  notes.playCards();
  notes.listAt(P.m);
};
// the car stays in the middle and the map slides under it, a little every frame. The end of a move (tiles, the lines'
// drawing area) is done only every 0.3 s: each one every frame is what made it stutter
notes.playFollow = function (at) {
  const P = notes.play;
  const off = map.latLngToContainerPoint(at).subtract(map.getSize().divideBy(2));
  if (Math.abs(off.x) > 0.2 || Math.abs(off.y) > 0.2) {
    map._rawPanBy(off);
    map.fire("move");
  }
  const now = performance.now();
  if (now - (P.moveEnd || 0) > 300) {
    P.moveEnd = now;
    map.fire("moveend");
  }
};
notes.playToggle = function (on = !notes.play.on) {
  const v = notes.view,
    P = notes.play;
  if (!v || !v.built || !v.line || notes.drive) return;
  P.on = on;
  $("np-play").innerHTML = NP_ICONS[on ? "pause" : "play"];
  if (!on) {
    if (window.viewer3d) window.viewer3d.hush();
    map.fire("moveend"); // the last move ends
    return notes.playDraw();
  }
  if (!P.profile || P.view !== v) [P.profile, P.groups, P.view] = [npProfile(v.line), npGroups(v), v];
  if (P.m == null || P.m >= v.finish_m) P.m = v.start_m;
  if (window.viewer3d) window.viewer3d.setNotes(v); // the voice says the calls as the 3D view would
  map.setZoom(Math.max(map.getZoom(), 16));
  P.v = 0;
  P.last = performance.now();
  requestAnimationFrame(notes.playTick);
};
notes.playTick = function (t) {
  const P = notes.play,
    v = notes.view;
  if (!P.on || !v || state.stepNo !== STEP.notes || notes.drive) return;
  const dt = Math.max(0, Math.min(0.1, (t - P.last) / 1000));
  if (P.view !== v) [P.profile, P.groups, P.view, P.cardKey] = [npProfile(v.line), npGroups(v), v, null]; // a call changed
  P.last = t;
  const i = Math.min(P.profile.length - 1, Math.floor(P.m / 4));
  const want = P.m > v.finish_m ? Math.sqrt(2 * 3 * Math.max(0, 4 * (v.line.length - 1) - P.m)) : P.profile[i];
  P.v += Math.max(-7 * dt, Math.min(4.8 * dt, want - P.v));
  const before = P.m;
  P.m += Math.max(0.5, P.v) * dt;
  for (const g of P.groups)
    if (g.read > before && g.read <= P.m && window.viewer3d && window.viewer3d.voiceOn()) window.viewer3d.speakCall(g.cs);
  if (P.m >= 4 * (v.line.length - 1) - 1) return notes.playToggle(false);
  notes.playDraw();
  requestAnimationFrame(notes.playTick);
};
// the map player's voice button and list, as the shared voice is
notes.voiceShow = function () {
  const on = !!(window.viewer3d && window.viewer3d.voiceOn());
  $("np-voice").classList.toggle("on", on);
  $("np-voice-pick").hidden = !on;
  if (on && window.viewer3d && !$("np-voice-pick").options.length) window.viewer3d.fillVoices();
};
// the cards of the calls, bottom right, as in Drive: the one just passed (faded), the next ones, the one being read lit
notes.playCards = function () {
  const P = notes.play,
    box = $("np-cards");
  if (!P.groups || P.m == null || !window.viewer3d) return (box.hidden = true);
  // a row per call, a card per corner in it (side by side: "4R → SqL + 5R"); a distance or the finish on the card
  // before it, or its own card when the call has no corner. The rows stack upwards: the call just passed on top
  const rows = P.groups.map((g) => {
    const items = [];
    let last = null;
    for (const c of g.cs) {
      if (isSpot(c)) items.push((last = { calls: [c], at: c.s0_m ?? c.gate_distance }));
      else if (last) last.calls.push(c);
      else items.push((last = { calls: [c], at: c.gate_distance }));
    }
    return { g, items, at: items[0].at, end: Math.max(...g.cs.map((c) => c.s1_m ?? c.gate_distance)) };
  });
  const upcoming = rows.filter((r) => r.end > P.m - 2).slice(0, 3);
  const past = rows.filter((r) => r.end <= P.m - 2).pop();
  const shown = past ? [past, ...upcoming] : upcoming;
  const key = shown.map((r) => r.at).join(",");
  if (key !== P.cardKey) {
    // one call passed: the stack slides up by the row that comes in at the bottom
    const passed = P.cardKey != null && past && P.cardShown && P.cardShown.includes(past.at) && P.cardShown[0] !== past.at;
    P.cardKey = key;
    P.cardShown = shown.map((r) => r.at);
    box.replaceChildren(
      ...shown.map((r) => {
        const row = el("div", { className: "np-row" });
        row.append(...r.items.map((x) => window.viewer3d.makeCard(x.calls)));
        return row;
      })
    );
    box.hidden = !shown.length;
    window.viewer3d.alignLinks(box);
    // the call ahead's row in the middle of the map's height (above the timeline): the passed one above it, the next
    // ones below
    const at = box.children[past ? 1 : 0];
    if (at) {
      const tl = $("notes-timeline");
      const bottom = tl && !tl.hidden ? tl.offsetHeight : 0;
      box.style.top = `calc((100% - ${bottom}px) / 2 - ${at.offsetTop + at.offsetHeight / 2}px)`;
    }
    const last = box.lastElementChild;
    if (passed && last) box.animate([{ transform: `translateY(${(at ? at.offsetHeight : last.getBoundingClientRect().height) + 8}px)` }, { transform: "none" }], { duration: 380, easing: "ease-out" });
  }
  box.hidden = !shown.length;
  const reading = upcoming.length && P.m >= upcoming[0].g.read ? upcoming[0] : null; // its cards lit
  [...box.children].forEach((row, i) => {
    const r = shown[i];
    [...row.children].forEach((card, k) => {
      const d = r.items[k].at - P.m;
      card.classList.toggle("past", r === past);
      card.classList.toggle("next", r === upcoming[0]);
      card.classList.toggle("now", r === reading);
      card.lastChild.textContent = r === upcoming[0] && k === 0 && d > 0 ? `${Math.round(d)} m` : ""; // only the next call: how far
    });
  });
};
// the list follows the car: the call ahead (or being read) marked, scrolled into view when it is out of it
notes.listAt = function (m) {
  const v = notes.view;
  if (!v || !v.calls || m == null) return;
  if (notes.listGroups !== v) {
    notes.listGroups = v;
    notes.listEnds = npGroups(v).map((g) => ({ call: g.cs[0].call, end: Math.max(...g.cs.map((c) => c.s1_m ?? c.gate_distance)) }));
  }
  const g = notes.listEnds.find((x) => x.end > m - 2);
  const call = g ? String(g.call) : null;
  if (call === notes.listCall) return;
  notes.listCall = call;
  for (const li of $("notes-list").querySelectorAll("li.current")) li.classList.remove("current");
  const li = call && $("notes-list").querySelector(`li[data-call="${call}"]`);
  if (!li) return;
  li.classList.add("current");
  const box = li.closest("aside") || $("notes-list"), // the panel scrolls, the list in it
    r = li.getBoundingClientRect(),
    b = box.getBoundingClientRect();
  if (r.top < b.top || r.bottom > b.bottom) li.scrollIntoView({ block: "center", behavior: "smooth" });
};
notes.playStop = function () {
  $("np-cards").hidden = true;
  notes.play.cardKey = null;
  notes.play.cardShown = null;
  if (notes.play.on) notes.playToggle(false);
  if (notes.play.marker) notes.layer.removeLayer(notes.play.marker);
  notes.play.marker = null;
};

// the place under the timeline's cursor, on the map (not while driving)
notes.timelineMark = function (i) {
  if (notes.tlMark) notes.layer.removeLayer(notes.tlMark);
  notes.tlMark = null;
  if (i == null || notes.drive || !notes.view || !notes.view.line[i]) return;
  notes.tlMark = L.circleMarker(ll(notes.view.line[i]), { pane: "car", radius: 7, color: "#fff", weight: 3, fillColor: "#111", fillOpacity: 1, interactive: false }).addTo(notes.layer);
};
new ResizeObserver(() => {
  if (state.stepNo === STEP.notes && notes.view && notes.view.built) notes.timeline();
}).observe($("map-wrap"));

// the view of Pacenotes: "map", "3d" (the stage from above, orbiting) or "drive"; notes.drive: a 3D one shows
notes.mode = "map";
notes.setDrive = (on) => notes.setMode(on ? "drive" : "map");
notes.markMode = () => {
  for (const b of document.querySelectorAll("#notes-switch button")) b.classList.toggle("on", b.dataset.nshow === notes.mode);
};
notes.setMode = async function (mode) {
  if (mode !== "map" && !notes.drive && state.stage && window.viewer3d && !(await notes.ensureIr(state.stage, mode))) {
    notes.markMode();
    return;
  }
  const wasDriving = notes.drive;
  // where it is and whether it runs, from the view it leaves: the other one goes on from there
  const P = notes.play;
  notes.carry =
    !wasDriving && P.m != null
      ? { m: P.m, playing: P.on }
      : wasDriving && window.viewer3d
        ? { m: window.viewer3d.lineM(), playing: window.viewer3d.isPlaying() }
        : null;
  const in3d = mode !== "map" && !!(state.stage && window.viewer3d);
  notes.mode = in3d ? mode : "map";
  notes.markMode();
  if (in3d && wasDriving) return window.viewer3d.drive(mode === "drive"); // from 3D to the drive, or back
  notes.drive = in3d;
  if (in3d) notes.playStop(); // the map's player gives way to the 3D view (its place goes along: notes.carry)
  $("notes-mapplay").hidden = in3d || state.stepNo !== STEP.notes;
  if (!in3d) notes.voiceShow();
  document.body.classList.toggle("notes-drive", notes.drive);
  $("map").style.visibility = notes.drive ? "hidden" : "";
  $("v3-recce").hidden = !notes.drive;
  if (notes.drive) {
    map.closePopup();
    $("legend").hidden = true;
    notes.show3d();
  } else {
    notes.closeRecce();
    if (notes.timelineCar) notes.timelineCar(null);
    if (window.viewer3d) window.viewer3d.hide();
    $("legend").hidden = !(notes.view && notes.view.built && state.stepNo === STEP.notes);
    map.invalidateSize();
    // back from the drive: the map where the car is, close in; driving, the map's player goes on from there
    const h = wasDriving && window.viewer3d && window.viewer3d.here();
    if (h && notes.view && notes.view.line_xz && notes.view.line_xz.length) {
      const [lon, lat] = notes.lonlatOf(h.xz);
      map.setView([lat, lon], Math.max(map.getZoom(), 17));
    }
    const c = wasDriving && notes.carry;
    if (c && notes.view && notes.view.line) {
      if (window.viewer3d) window.viewer3d.play(false);
      notes.playAt(c.m);
      if (c.playing) notes.playToggle(true);
    }
  }
};
// the 3D view (orbit or drive) needs the stage's Stage IR (its terrain) for the line as it is now: when it has none,
// or the line changed, it is built on demand (asked first; in the background, then the view opens). False: not now.
notes.ensureIr = async function (o, mode) {
  await refreshStates();
  if (!ir3dNeed(o.label)) return true;
  if (build.job && build.job.running) {
    setStatus("A fetch or a build is running: 3D opens once it is done");
    return false;
  }
  const s = build.states[o.label] || {};
  const fetches = (s.todo || []).filter((k) => FETCH_STEPS.includes(k));
  const what = fetches.length ? `it fetches first (${fetches.join(", ")}), then builds it: a few minutes` : "about 30 s";
  if (!confirm(`3D needs the Stage IR of ${shown(o)}: the terrain the car drives on, for the line as it is now.

Build it now (${what})? The view opens when it is done.`)) return false;
  await startBuild([o.label], ["stage_ir"], false);
  if (!(build.job && build.job.running)) return false; // not started (edits not saved, or an error)
  build.whenDone = async (j) => {
    if (j.state !== "done" || state.stepNo !== STEP.notes || state.stage !== o) return;
    await notes.select(o, true); // the calls again, now with their places in 3D (line_xz)
    notes.setMode(mode);
  };
  setStatus(`Building the Stage IR of ${shown(o)} for 3D…`);
  return false;
};
notes.show3d = async function () {
  const o = state.stage;
  if (!o || !window.viewer3d) return;
  const from = notes.mapSpot(); // the map zoomed in on a place: the drive starts there
  const want = notes.mode; // loading the scene resets the 3D view to orbiting: what was asked comes after
  window.viewer3d.onCall = notes.openCall; // a click on a corner's label (or a card) opens it
  window.viewer3d.onMove = (m) => {
    if (notes.timelineCar) notes.timelineCar(m); // the car on the timeline
    notes.listAt(m); // and its call in the list
  };
  window.viewer3d.setNotes(notes.view);
  window.viewer3d.onMode = (m) => {
    if (!notes.drive) return;
    notes.mode = m; // the 3D view's own Orbit / Drive
    notes.markMode();
  };
  await window.viewer3d.show(o.label);
  if (!notes.drive || state.stage !== o) return;
  const c = notes.carry;
  if (c) window.viewer3d.goToM(c.m);
  else if (from) window.viewer3d.goTo(from);
  if (notes.mode !== "map") window.viewer3d.drive(want === "drive");
  if (c && c.playing && want === "drive") window.viewer3d.play(true);
};
// the point of the line (Stage IR x, z) nearest the map's centre, when the map is zoomed in (15+) on the road
// (within 300 m of it); else null
notes.mapSpot = function () {
  const v = notes.view;
  if (!v || !v.line_xz || !v.line_xz.length || map.getZoom() < 15) return null;
  const c = map.getCenter();
  let best = -1,
    bd = Infinity;
  v.line.forEach(([lon, lat], i) => {
    const d = Math.hypot((lon - c.lng) * 111320 * Math.cos((c.lat * Math.PI) / 180), (lat - c.lat) * 110540);
    if (d < bd) [bd, best] = [d, i];
  });
  return bd < 300 ? v.line_xz[best] : null;
};
// a point of the drive (Stage IR x, z) as [lon, lat]: along the line the calls come from
notes.lonlatOf = function ([x, z]) {
  const v = notes.view,
    p = v.line_xz;
  let best = v.line[0],
    bd = Infinity;
  for (let i = 1; i < p.length; i++) {
    const [ax, az] = p[i - 1],
      [bx, bz] = p[i];
    const dx = bx - ax,
      dz = bz - az;
    const t = Math.max(0, Math.min(1, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz || 1)));
    const d = (ax + t * dx - x) ** 2 + (az + t * dz - z) ** 2;
    if (d < bd) {
      bd = d;
      const [a, b] = [v.line[i - 1], v.line[i]];
      best = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    }
  }
  return best;
};
// Recce (C): stop, and change the call the car is in (or the next within 60 m), or add one where it is
notes.recce = async function () {
  if (!notes.drive || !notes.view || !notes.view.line_xz || !notes.view.line_xz.length) return;
  const h = window.viewer3d.here();
  if (!h) return;
  if (h.call) return notes.recceCall(h.call);
  window.viewer3d.play(false);
  const close = () => notes.closeRecce();
  notes.recceShow("No call here", await notes.addBox(notes.lonlatOf(h.xz), close));
};
// a call to change from a card or a label: in 3D the Recce box, on the map its popup (the player stops)
notes.openCall = function (c) {
  if (notes.drive) return notes.recceCall(c);
  if (notes.play.on) notes.playToggle(false);
  map.setView(ll(c.mid), Math.max(map.getZoom(), 17));
  notes.editPopup(c);
};
// a call to change while driving (C there, or a click on its label): stop, and its box on the right
notes.recceCall = function (c) {
  if (!notes.drive || !c) return;
  window.viewer3d.play(false);
  const close = () => notes.closeRecce();
  const reopen = () => {
    const again = notes.cornerAt(c.mid);
    if (notes.drive && again) notes.recceCall(again);
  };
  notes.recceShow(`Call ${c.call}${c.subcall > 1 ? "." + c.subcall : ""}`, notes.editBox(c, close, reopen));
};
notes.recceShow = function (title, box) {
  const x = el("button", { className: "close", textContent: "×", title: "Close (Esc)" });
  x.onclick = () => notes.closeRecce();
  $("v3-recce-box").replaceChildren(x, el("b", { textContent: title }), box);
  $("v3-recce-box").hidden = false;
};
notes.closeRecce = function () {
  $("v3-recce-box").hidden = true;
  $("v3-recce-box").replaceChildren();
};
window.addEventListener("pywebviewready", () => {
  for (const b of document.querySelectorAll("#notes-switch button")) b.onclick = () => notes.setMode(b.dataset.nshow);
  $("v3-recce").onclick = () => notes.recce();
  if (window.viewer3d) window.viewer3d.onCall = notes.openCall;
  notes.cardFormat();
  $("np-play").innerHTML = NP_ICONS.play;
  $("np-voice").innerHTML = NP_ICONS.voice;
  $("np-play").onclick = () => notes.playToggle();
  $("np-voice").onclick = () => {
    if (!window.viewer3d) return;
    window.viewer3d.setVoice(!window.viewer3d.voiceOn()); // the same voice as Drive's
    notes.voiceShow();
  };
  $("np-voice-pick").onchange = () => window.viewer3d && window.viewer3d.pickVoice($("np-voice-pick").value);
  notes.voiceShow();
  $("export-kml").onclick = async () => {
    try {
      const r = await api("export_kml");
      if (r && r.error) return reportError(r.error);
      if (r) setStatus(`${r.stages} stage${r.stages > 1 ? "s" : ""} written to ${r.path} (Import makes a project of it again)`);
    } catch (e) {
      reportError(e.message);
    }
  };
});
