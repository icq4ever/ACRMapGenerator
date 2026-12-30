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
  undo: [], // {label, edits, versions, rules, variant} before each change (Ctrl+Z)
};
// the stage's [[variants]] one whose calls are shown and changed ("": the full stage): the one picked in the list under
// the stage (variants.js), every step's
Object.defineProperty(notes, "variant", { get: () => variants.name() || "" });

const SEV_COLORS = {
  1: "#d32f2f", 2: "#f4511e", 3: "#fb8c00", 4: "#fdd835", 5: "#9ccc65", 6: "#43a047",
  flat: "#2e7d32", kink: "#26a69a", square: "#5e35b1", hairpin: "#8e24aa", acute_hairpin: "#6a1b9a", open_hairpin: "#ba68c8",
  sudden: "#c62828", kinks: "#00897b", kinks_starting: "#00897b", left_right: "#0277bd", right_left: "#0277bd", chicane: "#0277bd", chicane_entry: "#0277bd",
};
// the grades, cuts and plus / minus come with the calls (pacenote_view: value -> [label, spoken, token, has a side])
const grades = () => (notes.view && notes.view.grades) || {};
const SEV_NAMES = { hairpin: "hairpin", square: "square", acute_hairpin: "acute hairpin", open_hairpin: "open hairpin", kinks_starting: "kinks starting", left_right: "left-right", right_left: "right-left", chicane_entry: "chicane entry" };
const sevName = (s) => (NOTE_GRADE[s] ? NOTE_GRADE[s] + (NOTE_GRADE_AFTER[s] || "") : SEV_NAMES[s] || s); // the legend and the grade list: the notation's short forms (SQ, aHP, KNS)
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
// something is offered for the call (an open hairpin, tightens or opens, don't cut, a word for the road there): "?" on the map
const mayBe = (c) => !!(c.suggest || c.suggest_change || c.suggest_cut || c.suggest_words);
// the two buttons of what is offered: say it, or no (it is not offered again)
const offerButtons = (spoken, title, noTitle, yes, no) => [
  el("button", { className: "one", textContent: `${spoken}?`, title, onclick: yes }),
  el("button", { className: "one", textContent: t("pacenotes.suggest.no"), title: noTitle, onclick: no }),
];
// a word the road's own measures suggest (export/road_hints.py), with what was measured. change(extras): the words after it
const wordOffers = (c, words, change) =>
  (c.suggest_words || []).flatMap((h) =>
    offerButtons(wordLabel(h.word).toLowerCase(), hintText(h), t("pacenotes.suggest.no.title"), () => change([...words, h.word]), () => change(words))
  );
const hintText = (h) => t(`pacenotes.suggest.word.${h.word}`, { from: h.from_m, to: h.to_m, slope: h.slope_pct });
const cutLabel = (c) => {
  const k = cutOf(c);
  return k ? ((notes.view && notes.view.cuts && notes.view.cuts[k]) || [k])[0] : "";
};
// as the game says it: the warnings before the corner (pre), its shape after it, then the cut, then the other words
// all the words of a corner, as chosen: the edit's own list, else the call's (said before it, and after it)
const wordsOf = (c, mine) => [...preOf(c, mine), ...postOf(c, mine)];
// a corner's words on each side: before it (caution, brake) and after it, as the edit has them, else as the call says
// (an edit that says nothing about the words leaves the automatic ones, a crest found there)
const saysWords = (e) => !!e && !!(e.no_words || (e.pre || []).length || (e.extras || []).length);
const preOf = (c, mine) => [...((saysWords(mine) ? mine.pre : c.pre) || [])];
const postOf = (c, mine) => [...((saysWords(mine) ? mine.extras : c.extras) || [])];
// the side a word goes to when clicked: the warnings before the corner, as the game says them mostly
const isPreWord = (w) => ((notes.view && notes.view.pre_words) || []).includes(w);
// a place on the road with a call: a corner, or words alone with no corner (kind "note": "caution, jump")
const isSpot = (c) => c.kind === "corner" || c.kind === "note";
// a call's number as the list shows it (3, or 3.2 for its second corner)
const callNo = (c) => `${c.call}${c.subcall > 1 ? "." + c.subcall : ""}`;
// a side (left / right) in the language chosen, for the app's own sentences (the calls keep the co-driver's words)
const sideName = (s) => (s === "left" || s === "right" ? t(`pacenotes.side.${s}`) : s);
const isTurnWord = (w) => !!(notes.view && notes.view.words && (notes.view.words.TurnDetails || []).includes(w));
// --- the written note style (the list, the map's labels): as crews write pacenotes, e.g. a club rally's book
// (6 fastest) and the game's own visual notes (Steam guide): "ᴸᵍ4R / !SqL + 2L<" with landmarks above (@Gate) and the
// ground below (^ crest, ^^ jump, ~~ bumps). Rules: wiki Pacenotes. into /, and + (on the line), caution ! before, the length (Lg) above
// before, plus / minus above after the side (4L⁺, so the line's + stays "and"), the corner's change after it
// (> tightens, < opens), the cut, then the words: At... as @..., Over / Into / Through ... below, others above.
// view.noteStyle false: the game's own words (callText) ---
const esc = (s) => String(s).replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch]);
const sup = (t) => `<sup>${esc(t)}</sup>`;
const sub = (t) => `<sub>${esc(t)}</sub>`;
const NOTE_GRADE = { flat: "F", kink: "K", square: "SQ", hairpin: "HP", acute_hairpin: "aHP", open_hairpin: "oHP", sudden: "SUD", kinks: "KNS", kinks_starting: "KNS", left_right: "L-R", right_left: "R-L", chicane: "CHQ", chicane_entry: "CHQ" };
const NOTE_GRADE_AFTER = { chicane_entry: " IN" }; // after the side: CHQL IN
// a corner's grade and side in the notation: 4R, SQL, KNSL, CHQR IN
const noteGradeSide = (c) => (NOTE_GRADE[c.severity] || c.severity) + (hasSide(c.severity) ? (c.direction === "left" ? "L" : "R") : "") + (NOTE_GRADE_AFTER[c.severity] || "");
const NOTE_CHANGE = { tightens: ">", tightens_late: ">LT", opens: "<", opens_late: "<LT" };
const NOTE_LENGTH = { short: "Sh", long: "Lg", very_long: "VLg" };
// before the corner: these as the line shows them; any other word as after it (noteWord: SlowDown SD)
const NOTE_PRE = { Caution: "!", Brake: sup("BR"), HeavyBrake: sup("HvBR"), Handbrake: sup("HBR") };
// short forms where the word is long or its initial would clash (KL is a kink left, so keep left is KpL)
const NOTE_WORD = {
  KeepLeft: "KpL", KeepRight: "KpR", KeepMiddle: "KpM", KeepIn: "KpIn", KeepOut: "KpOut", Caution: "!", DontCut: "DC",
  Brake: "BR", HeavyBrake: "HvBR", Handbrake: "HBR", SlowDown: "SD", Slippery: "Slpy", Hidden: "HID", Blind: "BLD", Late: "LT",
  Early: "ERL", Immediate: "IMM", FlatOut: "FLO", BadCamber: "-CMB",
  Hole: "HL", Holes: "HL", Pothole1: "HL", Pothole2: "HL", Potholes1: "HL", Potholes2: "HL", Rough: "RGH", Loose: "LSE",
  Wet: "WET", Mud: "MUD", Ford: "FORD", Inside: "IN", Outside: "OUT", Plus: "+", Minus: "−", Ruts: "RUTS", WaterSplash: "SPL",
  Gravel: "GRV", Asphalt: "TAR", Snow: "SNW", Ice: "ICE", SnowAndIce: "SNW ICE", Concrete: "CON", Pavement: "PAV", Cobbles: "COB",
  LoseGravel: "LSE GRV", // the game's spelling
  OnGravel: "ON GRV", OnAsphalt: "ON TAR", OnSnow: "ON SNW", OnIce: "ON ICE", OnSnowAndIce: "ON SNW ICE", OnConcrete: "ON CON",
  OnPavement: "ON PAV", OnLooseGravel: "ON LSE GRV", OnCobbles: "ON COB",
  UpHill: "UP", Up: "UP", Downhill: "DN", Down: "DN",  GoLeft: "GO L", GoRight: "GO R", GoStraight: "GO ST",
};
// a thing with its side: CautionInside ! IN, DitchOutside DT OUT, NarrowsLeft NAR L (Threes: the game's spelling of trees)
const NOTE_SIDED = { Caution: "!", Narrows: "NAR", Widens: "WID", Ditch: "DT", Rock: "RK", Rocks: "RK", Logs: "LOG", Tree: "TREE", Threes: "TREE" };
const NOTE_SIDE = { Inside: "IN", Outside: "OUT", Left: "L", Right: "R" };
const sided = (w) => {
  const m = w.match(/^([A-Z][a-z]+)(Inside|Outside|Left|Right)?$/);
  return m && NOTE_SIDED[m[1]] ? NOTE_SIDED[m[1]] + (m[2] ? " " + NOTE_SIDE[m[2]] : "") : null;
};
// the place or thing a word names, short (Junction JCT; a crest ^, a jump ^^, bumps ~~): after @ (at), AFT (after) or
// ARND (around) above the corner, alone above, or below it (over, into, through, under)
const NOTE_THING = {
  Junction: "JCT", Crossroad: "XRD", Roundabout: "RBT", Bridge: "BRG", Tunnel: "TNL", Gate: "GATE", House: "HOUSE", Rail: "RAIL",
  Bale: "BALE", Barrel: "BARREL", Tyres: "TYRES", Poles: "POLES", Sign: "SIGN", Signs: "SIGNS", Water: "WTR",
  Crest: "^", BigCrest: "BIG ^", SmallCrest: "SM ^", FlatCrest: "FL ^", Jump: "^^", BigJump: "BIG ^^", JumpBig: "BIG ^^", JumpSmall: "SM ^^", JumpMaybe: "^^?",
  Bump: "~", Bumps: "~~", Dip: "DIP", BigDip: "BIG DIP",
};
const thing = (t) => NOTE_THING[t] || NOTE_THING[t.replace(/^The/, "")] || wordLabel(t);
const noteWord = (w) => {
  if (NOTE_WORD[w]) return sup(NOTE_WORD[w]);
  if (sided(w)) return sup(sided(w));
  if (/^Around[A-Z]/.test(w)) return sup("ARND " + thing(w.replace(/^Around/, "")));
  if (/^At(The)?[A-Z]/.test(w)) return sup("@" + thing(w.replace(/^At(The)?/, "")));
  if (/^After(The)?[A-Z]/.test(w)) return sup("AFT " + thing(w.replace(/^After(The)?/, "")));
  if (w === "UnderBridge") return sub("UND " + NOTE_THING.Bridge);
  if (/^(Over|Into|Through)[A-Z]/.test(w)) return sub(thing(w.replace(/^(Over|Into|Through)/, "")));
  if (NOTE_THING[w]) return sup(NOTE_THING[w]);
  return sup(wordLabel(w));
};
const flat = (html) => html.replace(/<\/?(sup|sub)>/g, "");
// words alone (no corner) in the notation, on the line: "! Jmp", "KpM"
const noteOnly = (c) =>
  flat([...(c.pre || []).map((w) => NOTE_PRE[w] || noteWord(w)), ...(c.extras || []).map(noteWord)].join(" "));
// one corner in the note style, as HTML
const noteHTML = (c) => {
  if (c.kind === "note") return noteOnly(c);
  if (c.kind === "distance") return esc(String(c.distance_call_m));
  if (c.kind !== "corner") return "Finish";
  const pm = { plus: sup("+"), minus: sup("−") }[pmOf(c)] || ""; // above: 4L⁺ (a + on the line is "and")
  const len = lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || lengthOf(c)) : "";
  const ch = changeOf(c);
  const change = ch ? NOTE_CHANGE[ch] || (/^tighten(\d)(_late)?$/.test(ch) ? ">" + ch.match(/\d/)[0] + (ch.endsWith("_late") ? "LT" : "") : "") : "";
  const pre = (c.pre || []).map((w) => NOTE_PRE[w] || noteWord(w)).join("");
  const cut = cutLabel(c) ? " " + esc(cutLabel(c)) : "";
  const words = (c.extras || []).map(noteWord).join(" ");
  return `${pre}${len}${esc(noteGradeSide(c))}${pm}${change}${cut}${words ? " " + words : ""}`;
};
// a whole call: its corners joined by / (into) and + (and), a distance after a gap; the first has one too when it follows
// the call before without a straight between them
const noteLine = (cs) =>
  cs.map((c, i) => (c.link ? (i ? " " : "") + NOTE_CARD.link(c) + " " : i ? "&nbsp;&nbsp;" : "") + noteHTML(c)).join("");
const noteStyle = () => view.noteStyle !== false;
// the cards (map and drive) in the notation: text only, the corner with its side (ᴸᵍ4R⁻)
const noteChange = (c) => {
  const ch = changeOf(c);
  if (!ch) return "";
  return NOTE_CHANGE[ch] || (/^tighten(\d)(_late)?$/.test(ch) ? ">" + ch.match(/\d/)[0] + (ch.endsWith("_late") ? "LT" : "") : "");
};
// the cards: the corner's change right beside it (HPL<, 6L>5), as the game puts its badge by the tile
const NOTE_CARD = {
  link: (c) => (c.link === "into" ? "/" : "+"),
  // the words before and after sit on lines of their own on a card: plain, not raised or lowered as on the line
  pre: (c) => flat((c.pre || []).map((w) => NOTE_PRE[w] || noteWord(w)).join(" ")),
  grade: (c) => {
    const len = lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || "") : "";
    const pm = { plus: sup("+"), minus: sup("−") }[pmOf(c)] || "";
    return `${len}${esc(noteGradeSide(c))}${pm}${noteChange(c)}`;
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
const spokenLine = (cs) => cs.map((c, i) => (i ? ", " : "") + (c.link ? `${c.link} ` : "") + spokenCorner(c)).join("");

const callText = (c) =>
  c.kind === "corner"
    ? [...(c.pre || []), gradeSide(c), ...modLabels(c), ...(c.extras || []).filter(isTurnWord), ...(c.extras || []).filter((w) => !isTurnWord(w))].filter(Boolean).join(" ")
    : c.kind === "note"
      ? [...(c.pre || []), ...(c.extras || [])].map(wordLabel).join(" ")
      : c.kind === "distance"
        ? `→ ${c.distance_call_m} m`
        : "finish";

notes.enter = function () {
  hideRoute();
  notes.layer.addTo(map);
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
  map.closePopup();
  map.removeLayer(notes.layer);
  $("notes-box").hidden = true;
  showRoute();
};

// no stage chosen (the location): every stage's line, each one a click away, and no calls
notes.none = function (keepView = true) {
  if (notes.drive) notes.setDrive(false); // the 3D drive is of one stage
  notes.view = null;
  notes.lastError = null;
  notes.playStop();
  notes.timelineMark(null);
  notes.layer.clearLayers();
  $("notes-timeline").hidden = true;
  notes.showVersions();
  $("notes-title").textContent = "Pacenotes";
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: t("pacenotes.pickStage") }));
  $("notes-list").replaceChildren();
  notes.showMemo();
  stageLines(notes.layer, notes.select, keepView);
};

notes.select = async function (o, keepView = false) {
  state.stage = o;
  notes.lastError = null; // the stage before's, not this one's
  markSelected(); // another stage: its variants' list, its full stage picked (variants.follow)
  $("notes-title").textContent = shown(o);
  $("notes-meta").replaceChildren(el("div", { className: "muted", textContent: t("pacenotes.computing") }));
  const asked = notes.variant;
  let v;
  try {
    v = await api("pacenote_view", o.label, asked || null);
  } catch (e) {
    reportError(e.message);
    // said where the calls would be: the panel would otherwise stay at "computing the calls…"
    if (state.stage !== o) return;
    notes.lastError = e.message; // kept to say it again in another language (onLanguage)
    $("notes-meta").replaceChildren(el("div", { className: "warning small", textContent: t("pacenotes.noCalls", { error: e.message }) }));
    // the stage shown before must not stay as if it were this one's: its calls, their line, the timeline
    notes.view = null;
    notes.showVersions();
    notes.layer.clearLayers();
    $("notes-list").replaceChildren();
    notes.showMemo();
    $("notes-timeline").hidden = true;
    if (!keepView && o.trace && o.trace.length) map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
    return;
  }
  if (state.stage !== o || state.stepNo !== STEP.notes || notes.variant !== asked) return; // another picked meanwhile: its own
  if (v.built && asked && !(v.variants || []).some((x) => x.name === asked)) return variants.pick(null); // removed in Route since: the full stage (onChange)
  if (notes.view && (notes.view.variant || {}).name !== (v.variant || {}).name) notes.playStop(); // another road
  notes.lastError = null;
  notes.view = v;
  notes.showDrive();
  notes.draw();
  boxes.load(o); // the props, rally items and side roads the legend shows: the calls do not wait for them
  notes.showSaved();
  if (notes.drive && !ir3dNeed(o.label)) notes.show3d();
  else if (notes.drive) {
    // a stage without a Stage IR for its line while in 3D: back to the map, and its own built first (asked)
    const m = notes.mode;
    notes.setMode("map");
    notes.setMode(m);
  }
  if (!keepView && v.line && v.line.length) map.fitBounds(L.latLngBounds(v.line.map(ll)).pad(0.08));
};

// whether there are changes not saved (a draft: the project's Save puts them in use, the ones Build uses)
notes.showSaved = function () {
  const v = notes.view || {};
  $("notes-based").textContent = t(v.unsaved ? "pacenotes.unsaved" : "pacenotes.saved");
  $("notes-based").classList.toggle("warn", !!v.unsaved);
  notes.showVersions();
  const o = state.stage; // the one Save (Ctrl+S) saves them: it knows which stages have changes
  if (o && state.file) {
    const ids = new Set(state.file.pacenotes_unsaved || []);
    v.unsaved ? ids.add(o.stage_id) : ids.delete(o.stage_id);
    state.file.pacenotes_unsaved = [...ids];
    updateSave();
  }
};

// the stage's versions of its calls, listed: one is in use (shown, driven and, once saved, built), a click on another
// changes to it. New ones: every call found again (automatic), or a copy of the one in use. Each step is a change like
// any other (Ctrl+Z, and kept by Save)
notes.version = () => {
  const v = notes.view;
  const { name, at, others } = v.versions;
  const mine = { name: name || t("pacenotes.versions.first"), edits: notes.plain(v.edits), rules: v.rules };
  return { at, list: [...others.slice(0, at), mine, ...others.slice(at)] };
};
// the list as it is to be, the one in use at `at`
notes.setVersions = (list, at) => {
  const { name, edits, rules } = list[at];
  return notes.setEdits(edits, { name, at, others: list.filter((_, i) => i !== at) }, rules);
};
notes.freeName = (base, list) => {
  const has = (n) => list.some((x) => x.name === n);
  let n = 2;
  if (!has(base)) return base;
  while (has(`${base} ${n}`)) n++;
  return `${base} ${n}`;
};
// one more version, in use: `make` gives it from the one in use. True once it is there
notes.putVersion = async function (make) {
  const o = state.stage;
  const { at, list } = notes.version();
  const made = make(list[at]);
  made.name = notes.freeName(made.name, list);
  await notes.setVersions([...list, made], list.length);
  if (state.stage !== o || notes.view.versions.name !== made.name) return false;
  setStatus(t("pacenotes.versions.made", { stage: shown(o), name: made.name }));
  return true;
};
notes.addVersion = async function (automatic) {
  if (!state.stage || !notes.view) return;
  await notes.putVersion((v) => (automatic ? { name: t("pacenotes.versions.auto"), edits: [], rules: null } : { ...v }));
};
// the calls as the app finds them now, with the changes by hand made on an earlier app's: a version of its own
notes.addNewer = async function () {
  const o = state.stage;
  const seen = notes.view;
  if (!o || !seen || !seen.older) return;
  let r;
  try {
    r = await api("pacenote_carried", o.label);
  } catch (e) {
    return reportError(e.message);
  }
  if (state.stage !== o || notes.view !== seen) return; // another stage or a change meanwhile
  const made = await notes.putVersion((v) => ({ name: t("pacenotes.older.name", { name: v.name }), edits: r.edits, rules: null }));
  if (made && r.look.length) alert(t("pacenotes.older.look", { places: r.look.map((m) => along.text(seen, m)).join(", ") }));
};
notes.useVersion = async function (i) {
  const o = state.stage;
  const { at, list } = notes.version();
  if (i === at) return;
  await notes.setVersions(list, i);
  if (state.stage === o && notes.view.versions.at === i) setStatus(t("pacenotes.versions.used", { stage: shown(o), name: list[i].name }));
};
notes.removeVersion = function (i) {
  const { at, list } = notes.version();
  if (list.length < 2 || !confirm(t("pacenotes.versions.remove.confirm", { name: list[i].name, count: list[i].edits.length }))) return;
  const rest = list.filter((_, k) => k !== i);
  return notes.setVersions(rest, i === at ? Math.min(at, rest.length - 1) : at - (i < at ? 1 : 0));
};
// the name in a field, in its row: Enter or a click elsewhere keeps it, Esc leaves it as it was
notes.renameVersion = function (i, row) {
  const { at, list } = notes.version();
  const field = el("input", { type: "text", value: list[i].name, maxLength: 40 });
  let done = false;
  const end = (keep) => {
    if (done) return;
    done = true;
    const name = field.value.trim();
    if (!keep || !name || name === list[i].name || list.some((x) => x.name === name)) return notes.showVersions();
    notes.setVersions(list.map((x, k) => (k === i ? { ...x, name } : x)), at);
  };
  field.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") end(true);
    if (e.key === "Escape") end(false);
  };
  field.onblur = () => end(true);
  row.replaceChildren(field);
  field.focus();
  field.select();
};
// the stage's variants (the list under the stage): each has calls of its own; the one picked there is shown and changed.
// A variant driven the other way is not driven in 3D (the drive goes the full stage's way): every way of showing one
// (the list, Ctrl+Z) comes here, and the Drive buttons (here and the 3D view's) are off while it shows
notes.showDrive = function () {
  const v = notes.view || {};
  const back = !!notes.noDrive();
  const drive = document.querySelector('#notes-switch [data-nshow="drive"]');
  if (drive) {
    drive.disabled = back;
    drive.title = t(back ? "pacenotes.variant.noDrive" : "pacenotes.mode.drive.title");
  }
  // driving, the 3D view goes back to orbiting (its onMode puts notes.mode to "3d")
  if (notes.drive && window.viewer3d) window.viewer3d.blockDrive(notes.noDrive());
};
// why a 3D drive is not offered now (the button's tip), "": it is. A variant built is driven on its own road (either
// way); one not built yet goes on the full stage's line, which a reversed one cannot be driven on
notes.noDrive = () => {
  const v = notes.view && notes.view.variant;
  return v && v.reverse && !notes.view.drive_built ? t("pacenotes.variant.noDrive") : "";
};
// the variant whose own road the 3D view loads (built), or null: the full stage's line
notes.drive3d = () => (notes.view && notes.view.variant && notes.view.drive_built ? notes.view.variant.name : null);
// another picked in the list under the stage: its calls (a reversed one not built is not driven: orbiting then, as
// draw's blockDrive has it)
notes.pickVariant = async function () {
  if (state.stage) await notes.select(state.stage, true);
};
variants.onChange(({ picked }) => {
  if (state.stepNo !== STEP.notes || !state.stage) return;
  if (picked) notes.pickVariant();
  else boxes.draw(); // the list read again: what is outside its road, faded
});

// the full stage's versions (a variant's calls have none: the list hides while one shows)
notes.showVersions = function () {
  const v = notes.view && notes.view.built && !notes.view.error && !notes.view.variant ? notes.view : null;
  $("notes-versions").hidden = !v;
  $("notes-older").hidden = !(v && v.older);
  if (!v) return $("notes-versions-list").replaceChildren();
  const { at, list } = notes.version();
  $("notes-versions-list").replaceChildren(
    ...list.map((x, i) => {
      const row = el("li", { className: i === at ? "on" : "" });
      const use = el("button", { type: "button", className: "use", title: t(i === at ? "pacenotes.versions.inUse" : "pacenotes.versions.use") }, el("b", { textContent: x.name }), el("span", { textContent: t("pacenotes.versions.count", { count: x.edits.length }) }));
      use.setAttribute("aria-pressed", i === at);
      use.onclick = () => notes.useVersion(i);
      const name = el("button", { type: "button", className: "icon", textContent: "✎", title: t("pacenotes.versions.rename") });
      name.onclick = () => notes.renameVersion(i, row);
      const del = el("button", { type: "button", className: "icon", textContent: "×", title: t("pacenotes.versions.remove"), disabled: list.length < 2 });
      del.onclick = () => notes.removeVersion(i);
      row.append(use, name, del);
      return row;
    })
  );
};
$("notes-version-auto").onclick = () => notes.addVersion(true);
$("notes-version-newer").onclick = () => notes.addNewer();
$("notes-version-copy").onclick = () => notes.addVersion(false);
// the map's legend: the corners' colours, then the map's boxes (boxes.js)
notes.legend = function () {
  const v = notes.view;
  if (state.stepNo !== STEP.notes || !v || !v.built || v.error) return;
  const corners = v.calls.filter((c) => c.kind === "corner");
  const more = boxes.rows();
  $("legend").replaceChildren(
    el("div", { className: "legend-head", textContent: "Pacenotes", title: t("pacenotes.legend.title") }),
    ...["6", "5", "4", "3", "2", "1", "square", "hairpin", ...Object.keys(grades()).filter((s) => !/^[1-6]$|^square$|^hairpin$/.test(s) && corners.some((c) => c.severity === s))].map((s) => legendRow(SEV_COLORS[s], sevName(s))),
    ...(more.length ? [el("div", { className: "legend-sep" }), ...more] : [])
  );
};
notes.draw = function () {
  if (state.stage && terrain.sceneryFor !== state.stage) terrain.loadScenery(state.stage); // the legend's box: draws again once in
  notes.listCall = null; // the list is made again: its current call is marked again on the next move
  const v = notes.view;
  notes.layer.clearLayers();
  if (!v || !v.built || v.error) {
    // a variant picked (the list under the stage): Build first, or why its calls cannot be worked out
    const picked = variants.chosen();
    const said = v && v.error ? v.error : picked && picked.error ? picked.error : picked ? t("pacenotes.noLine.variant", { name: picked.title }) : t("pacenotes.noLine");
    $("notes-meta").replaceChildren(el("div", { className: v && v.error ? "error" : "muted", textContent: said }));
    $("notes-list").replaceChildren();
    $("notes-timeline").hidden = true;
    notes.playStop();
    notes.showMemo();
    $("legend").hidden = true;
    return;
  }
  // the line the build uses: a click on it adds a call there. A variant's: its start to its stop or finish, the rest of
  // the road faded (#530)
  const [i0, i1] = notes.part(v);
  const lit = v.line.slice(i0, i1 + 1).map(ll);
  if (i0 > 0 || i1 < v.line.length - 1) {
    L.polyline(v.line.map(ll), { color: "#90a4ae", weight: 4, opacity: 0.35, interactive: false }).addTo(notes.layer);
    variants.wash(notes.layer, v.line.map(ll), i0, i1);
  }
  L.polyline(lit, { color: "#1d2228", weight: 9, opacity: 0.55, interactive: false }).addTo(notes.layer);
  const road = L.polyline(lit, { color: "#cfd8dc", weight: 5, opacity: 0.9 }).bindTooltip(t("pacenotes.road.title"), { sticky: true }).addTo(notes.layer);
  // the road between the corners in its surface's colour (as Route), with the surfaces shown (S); clicks go through
  if (boxOn("surfaces"))
    for (const [a, b, surface] of notes.surfaceSpans(v))
      if (b >= i0 && a <= i1)
        L.polyline(v.line.slice(Math.max(a, i0), Math.min(b, i1) + 1).map(ll), { color: surfaceColor(surface), weight: 5, opacity: 0.95, interactive: false }).addTo(notes.layer);
  road.on("click", (e) => {
    L.DomEvent.stop(e);
    if (measure.on) return measure.add(e.latlng); // measuring (D): a point, not a call
    notes.addPopup(notes.snap(e.latlng));
  });
  // start, finish and stop as Route shows them (its placemarks' badges)
  for (const [p, timing] of [[v.start, "start"], [v.finish, "finish"], [v.stop, "stop"]]) {
    if (p) mapBadge({ timing, lon: p[0], lat: p[1] }, null, { title: t(`pacenotes.timing.${timing}`) }).addTo(notes.layer);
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
      ? `${(c.pre || []).includes("Caution") ? "!" : ""}${lengthOf(c) ? sup(NOTE_LENGTH[lengthOf(c)] || "") : ""}${esc(noteGradeSide(c))}${{ plus: sup("+"), minus: sup("−") }[pmOf(c)] || ""}${changeOf(c) ? NOTE_CHANGE[changeOf(c)] || ">" + (changeOf(c).match(/\d/) || [""])[0] : ""}${mayBe(c) ? "?" : ""}${cutLabel(c) ? " " + esc(cutLabel(c)) : ""}${more}`
      : `${gradeSide(c)}${mayBe(c) ? "?" : ""}${cutLabel(c) ? " " + cutLabel(c) : ""}${more}`;
    const mark = L.marker(ll(c.mid), {
      draggable: true,
      icon: L.divIcon({ className: `note-label${c.edited ? " edited" : ""}`, html: short, iconSize: null }),
    }).addTo(notes.layer);
    mark.on("dragend", () => notes.move(c, notes.snap(mark.getLatLng())));
    for (const x of [seg, mark]) {
      x.bindTooltip(`${t("pacenotes.call.n", { n: callNo(c) })}: ${callText(c)}${c.kind === "note" ? ` (${t("pacenotes.call.wordsNoCorner")})` : ` · ${c.angle}°`}${c.edited ? ` · ${t("pacenotes.call.changedByHand")}` : ""} · ${t("pacenotes.call.drag")}`, { sticky: true });
      x.on("click", (e) => {
        L.DomEvent.stop(e);
        if (measure.on) return measure.add(e.latlng);
        notes.editPopup(c);
      });
    }
  }
  // the words offered where there is no call
  for (const h of v.hints || []) {
    L.marker(ll(h.at), { icon: L.divIcon({ className: "note-label maybe", html: `${esc(wordLabel(h.word).toLowerCase())}?`, iconSize: null }) })
      .bindTooltip(`${along.text(v, h.at_m)} · ${hintText(h)}`, { sticky: true })
      .on("click", (e) => {
        L.DomEvent.stop(e);
        if (measure.on) return measure.add(e.latlng);
        notes.hintPopup(h);
      })
      .addTo(notes.layer);
  }
  // the surface tags where each surface starts (a legend checkbox shows or hides them, and the list's surface rows)
  const showSurf = boxOn("surfaces");
  notes.surfLayer = L.layerGroup();
  for (const r of v.surfaces || []) {
    mapBadge({ lat: r.at[1], lon: r.at[0], surface: r.surface }, null, { title: `${t("pacenotes.surface.fromHere", { surface: r.surface })} (${along.text(v, r.from_m)})` }).addTo(notes.surfLayer);
  }
  if (showSurf) notes.surfLayer.addTo(notes.layer);
  // the list, call by call in driving order
  const byCall = new Map();
  for (const c of v.calls) byCall.set(c.call, [...(byCall.get(c.call) || []), c]);
  $("notes-meta").replaceChildren(
    el("div", { className: "muted", textContent: t("pacenotes.meta.counts", { corners: corners.length, calls: byCall.size, edits: v.edits.length }) }),
    el("div", {
      className: "muted hint",
      textContent: t("pacenotes.meta.hint"),
      title: t("pacenotes.meta.hint.title"),
    })
  );
  const surfRows = [...(v.surfaces || [])];
  const rows = [];
  for (const [n, cs] of byCall.entries()) {
    const at = cs[0].at_m ?? 0;
    while (showSurf && surfRows.length && surfRows[0].from_m <= at) {
      const r = surfRows.shift();
      const li = el("li", { className: "surface-row" }, el("span", { className: "n" }), treeBadge({ surface: r.surface }), el("span", { textContent: ` ${t("pacenotes.surface.fromHere", { surface: r.surface })}` }));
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
      // a click goes to the call on the map and marks it here; a double click (or the call on the map) changes it
      li.onclick = () => {
        for (const x of $("notes-list").querySelectorAll("li.current")) x.classList.remove("current");
        li.classList.add("current");
        notes.listCall = String(n);
        map.setView(ll(first ? first.mid : cs[0].read), Math.max(map.getZoom(), first ? 17 : 16));
      };
      li.ondblclick = () => first && notes.editPopup(first);
      li.title = t("pacenotes.list.title");
      return li;
    })
  );
  $("notes-spell").checked = !noteStyle();
  notes.showMemo();
  notes.legend();
  $("legend").hidden = notes.drive;
  if (state.stage) edgeEdit.showFor(state.stage);
  notes.timeline();
  if (notes.drive && window.viewer3d) window.viewer3d.setNotes(v);
};

// the points of the line (one every 4 m) a variant's calls are on: its start to its stop or finish; all for the full stage
notes.part = function (v) {
  const n = v.line.length - 1;
  if (!v.variant || v.start_m == null) return [0, n];
  const end = v.stop_m ?? v.finish_m;
  return [Math.max(0, Math.floor(v.start_m / 4)), end == null ? n : Math.min(n, Math.ceil(end / 4))];
};
// the nearest point of the line the build uses (a variant's part of it)
notes.snap = function (latlng) {
  const at = map.latLngToLayerPoint(latlng);
  const [i0, i1] = notes.part(notes.view);
  const pts = notes.view.line.slice(i0, i1 + 1).map((c) => map.latLngToLayerPoint(ll(c)));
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

// versions: the list of them (showVersions), rules: of the automatic ones (null: the latest); as they are when not given
notes.setEdits = async function (edits, versions = notes.view && notes.view.versions, rules = notes.view && notes.view.rules) {
  const o = state.stage;
  if (!o || !notes.view) return;
  const variant = notes.variant || null; // a variant's own edits (its versions and rules are the full stage's)
  notes.undo.push({ label: o.label, edits: notes.plain(notes.view.edits), versions: notes.view.versions, rules: notes.view.rules, variant });
  try {
    const v = await api("set_pacenote_edits", o.label, notes.plain(edits), versions || null, rules, null, variant);
    if (state.stage !== o || (notes.variant || null) !== variant) return; // another picked meanwhile: its calls show
    notes.view = v;
    notes.draw();
    notes.showSaved();
    if (state.stepNo === STEP.notes) setStatus(t("pacenotes.status.changed", { stage: shown(o) }));
    refreshStates();
  } catch (e) {
    notes.undo.pop();
    reportError(e.message);
  }
};

// the stage's last change (another stage's stay for when it is selected again)
notes.undoLast = async function () {
  const o = state.stage;
  const k = o ? notes.undo.findLastIndex((e) => e.label === o.label) : -1;
  if (k < 0) return;
  const [prev] = notes.undo.splice(k, 1);
  const was = notes.variant;
  try {
    const v = await api("set_pacenote_edits", o.label, prev.edits, prev.versions || null, prev.rules, null, prev.variant || null);
    if (state.stage !== o) return;
    notes.view = v;
    variants.pick(prev.variant || null, true); // the change undone may be another variant's: its calls show (here, not asked again)
    if (notes.variant !== was) {
      notes.playStop(); // another road
      boxes.load(o); // its rally items
    }
    notes.showDrive();
    notes.draw();
    notes.showSaved();
    setStatus(t("pacenotes.status.undone", { stage: shown(state.stage) }));
  } catch (e) {
    reportError(e.message);
  }
};

// the grade: the corners, then the special ones (more than one bend in one call)
function sevSelect(value, wordsOnly = false) {
  const s = el("select", { title: t("pacenotes.grade.title") });
  // an added call may be words alone, no corner ("caution, jump", "keep middle")
  if (wordsOnly) s.append(el("option", { value: "", textContent: t("pacenotes.grade.wordsOnly"), selected: !value }));
  const special = (notes.view && notes.view.special_grades) || [];
  const corners = el("optgroup", { label: t("pacenotes.grade.corner") }),
    more = el("optgroup", { label: t("pacenotes.grade.special") });
  const order = (notes.view && notes.view.grade_order) || Object.keys(grades());
  for (const v of order.filter((g) => grades()[g])) (special.includes(v) ? more : corners).append(el("option", { value: v, textContent: sevName(v), selected: v === value }));
  s.append(corners, more);
  return s;
}
// left / right; a grade with no side (kinks, left-right, right-left) shows "no side" and keeps the last side chosen
function dirSelect(value, severity) {
  const s = el("select", { title: t("pacenotes.dir.title") });
  for (const v of ["left", "right"]) s.append(el("option", { value: v, textContent: v, selected: v === value }));
  s.side = value === "right" ? "right" : "left";
  s.onchange = () => (s.side = s.value);
  s.sideless = (none) => {
    const keep = [...s.options].find((o) => o.value === "");
    if (none && !keep) s.prepend(el("option", { value: "", textContent: t("pacenotes.dir.none") }));
    if (!none && keep) keep.remove();
    s.value = none ? "" : s.side;
    s.disabled = none;
  };
  s.sideless(!hasSide(severity));
  return s;
}
function pmSelect(value) {
  const s = el("select", { title: t("pacenotes.pm.title") });
  for (const [v, t] of [["", "±"], ["plus", "+ plus"], ["minus", "- minus"]]) s.append(el("option", { value: v, textContent: t, selected: v === (value || "") }));
  return s;
}
// the corner's shape: its length, and how it changes
function lengthSelect(value) {
  const s = el("select", { title: t("pacenotes.length.title") });
  s.append(el("option", { value: "", textContent: t("pacenotes.length.none"), selected: !value }));
  for (const [v, [, spoken]] of Object.entries(viewOf("lengths"))) s.append(el("option", { value: v, textContent: spoken, selected: v === value }));
  return s;
}
function changeSelect(value) {
  const s = el("select", { title: t("pacenotes.change.title") });
  s.append(el("option", { value: "", textContent: t("pacenotes.change.none"), selected: !value }));
  for (const [v, [, spoken]] of Object.entries(viewOf("changes"))) s.append(el("option", { value: v, textContent: spoken, selected: v === value }));
  return s;
}
function cutSelect(value) {
  const s = el("select", { title: t("pacenotes.cut.title") });
  s.append(el("option", { value: "", textContent: t("pacenotes.cut.none"), selected: !value }));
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
    len = lengthSelect(lengthOf(c)),
    chg = changeSelect(changeOf(c)),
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
    if (o) [o.disabled, o.title] = [true, t("pacenotes.wordsFirst")];
  }
  dir.onchange = () => change({ direction: dir.value });
  pm.onchange = () => change({ plus_minus: pm.value || null });
  len.onchange = () => change({ length: len.value || (c.added ? null : "none") }); // none: not the automatic "long" either
  chg.onchange = () => change({ change: chg.value || (c.added ? null : "none") }); // none: not the automatic one, nor suggested again
  const next = el("select", { title: t("pacenotes.next.title") });
  for (const [val, text] of nextChoices()) next.append(el("option", { value: val, textContent: text, selected: val === ((mine && mine.link_next) || "") }));
  next.onchange = () => change({ link_next: next.value || null });
  cut.onchange = () => change({ cut: cut.value || (c.added ? null : "none") });
  const sides = wordSides(preOf(c, mine), postOf(c, mine), (pre, extras) => change({ pre, extras, no_words: !pre.length && !extras.length }, true));
  // the road's radius says this hairpin may be an open (or acute) one: one click makes it so
  const offers = [];
  if (c.suggest) {
    const suggest = el("button", { textContent: `${sevName(c.suggest)}?`, title: t(c.suggest === "open_hairpin" ? "pacenotes.suggest.wider" : "pacenotes.suggest.tighter", { radius: c.min_radius_m, name: sevName(c.suggest) }) });
    suggest.onclick = () => change({ severity: c.suggest, direction: c.direction });
    offers.push(suggest);
  }
  // one click says it, the other that it is not so (and it is not offered again)
  const offer = (key, value, spoken, title, noTitle) =>
    offers.push(...offerButtons(spoken, title, noTitle, () => change({ [key]: value }), () => change({ [key]: "none" })));
  // its shape says it may tighten or open; something stands right at its inside edge
  if (c.suggest_change) offer("change", c.suggest_change, (viewOf("changes")[c.suggest_change] || ["", c.suggest_change])[1], t(`pacenotes.suggest.${c.suggest_change === "opens" ? "opens" : "tightens"}`), t("pacenotes.suggest.no.title"));
  if (c.suggest_cut) offer("cut", c.suggest_cut, (viewOf("cuts")[c.suggest_cut] || ["", c.suggest_cut])[1], t("pacenotes.suggest.close", { cm: Math.round(c.close_m * 100) }), t("pacenotes.suggest.close.no"));
  const pre = preOf(c, mine);
  offers.push(...wordOffers(c, postOf(c, mine), (extras) => change({ pre, extras, no_words: !pre.length && !extras.length })));
  const remove = el("button", { className: "danger", textContent: t(c.added ? "pacenotes.remove.this" : "pacenotes.remove.the") });
  remove.onclick = () => {
    close();
    if (c.added) notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
    else change({ delete: true });
  };
  const back = el("button", { textContent: t("pacenotes.backAuto"), title: t("pacenotes.backAuto.title") });
  back.onclick = () => {
    close();
    notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
  };
  // the words before the corner | the corner | the words after it, as the call is said
  return el(
    "div",
    { className: "note-popup wide" },
    el("div", { className: "muted", textContent: `${t("pacenotes.call.n", { n: callNo(c) })} · ${t("pacenotes.call.turns", { angle: c.angle })}${c.min_radius_m ? `, ${t("pacenotes.call.radius", { radius: c.min_radius_m })}` : ""}${c.added ? ` · ${t("pacenotes.call.addedByHand")}` : c.edited ? ` · ${t("pacenotes.call.changedByHand")}` : ""}` }),
    el(
      "div",
      { className: "note-sides" },
      sides.before,
      // the corner in a grid, one width a column: grade, side, ± / length, change, cut / how the next follows
      el("div", { className: "note-corner" }, sev, dir, pm, len, chg, cut, next, ...offers),
      sides.after
    ),
    sides.picker,
    el("div", { className: "row" }, remove, mine && !c.added ? back : "")
  );
};

// the box of a call of words alone (no corner; added by hand, or a crest the app found): its words, made a corner
// instead, how the next follows, remove
notes.wordsBox = function (c, mine, close, reopen) {
  const v = notes.view;
  const change = async (patch, keep = false) => {
    close();
    await notes.setEdits([...v.edits.filter((e) => !mine || e.index !== mine.index), mine ? { ...mine, ...patch } : { at: c.mid, ...patch }]);
    if (keep && reopen) reopen();
  };
  const sev = sevSelect("", true);
  sev.onchange = () => sev.value && change({ severity: sev.value, ...(hasSide(sev.value) ? { direction: "left" } : {}) });
  const next = el("select", { title: t("pacenotes.next.wordsTitle") });
  for (const [val, text] of nextChoices()) next.append(el("option", { value: val, textContent: text, selected: val === ((mine && mine.link_next) || "") }));
  next.onchange = () => change({ link_next: next.value || null });
  // the last word cannot go (a call of words alone needs one): Remove takes the call away
  // no corner to be before or after: the words in one row, said in that order
  const words = wordsPicker(wordsOf(c, mine), (extras) => (extras.length ? change({ pre: [], extras }, true) : null), t("pacenotes.word.noWords"));
  const without = () => {
    close();
    notes.setEdits(v.edits.filter((e) => e.index !== mine.index));
  };
  const remove = el("button", { className: "danger", textContent: t(c.added ? "pacenotes.remove.this" : "pacenotes.remove.the") });
  remove.onclick = () => (c.added ? without() : change({ delete: true }));
  const back = el("button", { textContent: t("pacenotes.backAuto"), title: t("pacenotes.backAuto.title") });
  back.onclick = without;
  const by = c.added ? "pacenotes.call.addedByHand" : mine ? "pacenotes.call.changedByHand" : "pacenotes.call.found";
  return el(
    "div",
    { className: "note-popup" },
    el("div", { className: "muted", textContent: `${t("pacenotes.call.n", { n: callNo(c) })} · ${t("pacenotes.call.wordsAlone")} · ${t(by)}` }),
    el("div", { className: "row" }, sev, next, ...wordOffers(c, wordsOf(c, mine), (extras) => change({ pre: [], extras }))),
    words,
    el("div", { className: "row" }, remove, mine && !c.added ? back : "")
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

// a word offered where there is no call: said there, or no (a removal, brought back as any other with a click on the road)
notes.hintPopup = function (h) {
  const add = (edit) => () => {
    map.closePopup();
    notes.setEdits([...notes.view.edits, { at: h.at, ...edit }]);
  };
  const buttons = offerButtons(wordLabel(h.word).toLowerCase(), t("pacenotes.suggest.say"), t("pacenotes.suggest.no.title"), add({ add: true, extras: [h.word] }), add({ delete: true }));
  const box = el("div", { className: "note-popup" }, el("div", { className: "muted", textContent: hintText(h) }), el("div", { className: "row" }, ...buttons));
  keepClicks(box);
  L.popup({ closeButton: true, className: "app-popup" }).setLatLng(ll(h.at)).setContent(box).openOn(map);
};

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
  const moved = { at, add: true, severity: c.severity || null, direction: c.direction || null }; // a crest alone: words only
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
// how the next corner follows (the editor's select): [value, label]
const nextChoices = () => [["", t("pacenotes.next.auto")], ["into", t("pacenotes.next.into")], ["and", t("pacenotes.next.and")], ["none", t("pacenotes.next.own")]];
const WORD_TABS = ["Warnings", "TurnDetails", "RoadDetails", "Landmarks", "Directions"];
const wordTabName = (cat) => (WORD_TABS.includes(cat) ? t(`pacenotes.wordTab.${cat}`) : cat);
let wordTab = "Warnings"; // the tab last used
const wordLabel = (w) => w.replace(/([a-z])([A-Z0-9])/g, "$1 $2");
function wordsPicker(chosen, onChange, none = t("pacenotes.word.noneAfter")) {
  const words = (notes.view && notes.view.words) || {};
  const picked = el(
    "div",
    { className: "note-words" },
    ...(chosen.length
      ? chosen.map((w, i) => {
          const x = el("button", { className: "chip on", textContent: `${wordLabel(w)} ×`, title: t("pacenotes.word.remove") });
          x.onclick = () => onChange(chosen.filter((_, j) => j !== i));
          return x;
        })
      : [el("span", { className: "muted", textContent: none })])
  );
  const filter = el("input", { type: "search", placeholder: t("pacenotes.word.find"), className: "word-filter" });
  const tabs = el("div", { className: "word-tabs" });
  const grid = el("div", { className: "word-grid" });
  const draw = () => {
    const q = filter.value.trim().toLowerCase().replace(/\s+/g, "");
    tabs.replaceChildren(
      ...Object.keys(words).map((cat) => {
        const b = el("button", { textContent: wordTabName(cat), className: !q && cat === wordTab ? "on" : "" });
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
        const b = el("button", { className: "chip", textContent: wordLabel(w), title: t("pacenotes.word.addAfter", { word: wordLabel(w) }) });
        b.onclick = () => onChange([...chosen, w]);
        return b;
      })
    );
    if (!list.length) grid.append(el("span", { className: "muted", textContent: t("pacenotes.word.none") }));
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
      { className: `word-zone ${side}${wordTarget === side ? " target" : ""}`, title: t("pacenotes.word.zone.title") },
      el("div", { className: "muted zone-name", textContent: t(side === "pre" ? "pacenotes.word.before" : "pacenotes.word.after") })
    );
    z.addEventListener("click", (e) => {
      if (e.target.closest(".chip")) return; // a word's own click: it moves across
      wordTarget = wordTarget === side ? null : side;
      befores.classList.toggle("target", wordTarget === "pre");
      afters.classList.toggle("target", wordTarget === "post");
      draw();
    });
    lists[side].forEach((w, i) => {
      const chip = el("span", { className: "chip on", draggable: true, title: t(side === "pre" ? "pacenotes.word.saidBefore" : isPreWord(w) ? "pacenotes.word.saidAfterEarly" : "pacenotes.word.saidAfter") });
      const label = el("span", { className: "chip-word", textContent: wordLabel(w) });
      label.onclick = () => {
        const next = take(side, i);
        next[side === "pre" ? "post" : "pre"].push(w);
        onChange(next.pre, next.post);
      };
      const x = el("button", { className: "chip-x", textContent: "×", title: t("pacenotes.word.remove") });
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
    if (!lists[side].length) z.append(el("span", { className: "muted zone-empty", textContent: t("pacenotes.word.drop") }));
    z.addEventListener("dragover", (e) => {
      e.preventDefault();
      z.classList.add("over");
    });
    z.addEventListener("dragleave", () => z.classList.remove("over"));
    z.addEventListener("drop", (e) => dropOn(e, side, null));
    return z;
  };
  const words = (notes.view && notes.view.words) || {};
  const filter = el("input", { type: "search", placeholder: t("pacenotes.word.find"), className: "word-filter" });
  const tabs = el("div", { className: "word-tabs" });
  const grid = el("div", { className: "word-grid" });
  const draw = () => {
    const q = filter.value.trim().toLowerCase().replace(/\s+/g, "");
    tabs.replaceChildren(
      ...Object.keys(words).map((cat) => {
        const b = el("button", { textContent: wordTabName(cat), className: !q && cat === wordTab ? "on" : "" });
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
        const b = el("button", { className: "chip", draggable: true, textContent: wordLabel(w), title: t(side === "pre" ? "pacenotes.word.addBefore.drag" : "pacenotes.word.addAfter.drag", { word: wordLabel(w) }) });
        b.onclick = () => put(w, side);
        b.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", JSON.stringify({ w, side: "grid" })));
        return b;
      })
    );
    if (!list.length) grid.append(el("span", { className: "muted", textContent: t("pacenotes.word.none") }));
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
    g = await api("pacenote_guess", state.stage.label, lonlat, notes.variant || null);
  } catch (_) {}
  const sev = sevSelect(g.severity || "4", true),
    dir = dirSelect(g.direction || "left", g.severity || "4");
  const add = el("button", { className: "primary", textContent: t("pacenotes.add") });
  // words only: the words chosen here (at least one)
  let chosen = [];
  const pick = el("div");
  const drawPick = () => {
    pick.replaceChildren(sev.value ? "" : wordsPicker(chosen, (ws) => ((chosen = ws), drawPick()), t("pacenotes.add.pick")));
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
    back = el("button", { textContent: t("pacenotes.add.bringBack"), title: t("pacenotes.add.bringBack.title") });
    back.onclick = () => {
      close();
      notes.setEdits(notes.view.edits.filter((e) => e.index !== removed.index));
    };
  }
  return el(
    "div",
    { className: "note-popup" },
    back ? el("div", { className: "row" }, back) : "",
    el("div", { className: "muted", textContent: `${t("pacenotes.add.here")}${g.direction ? ` · ${t("pacenotes.add.turns", { angle: g.angle, side: sideName(g.direction), radius: g.min_radius_m })}` : ""}` }),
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
    H = box.clientHeight || 150;
  const pad = { l: 44, r: 14, t: 56, b: 18 }; // above: the timing points' signs, then the calls' bars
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
  // the timing points as on the map, as the elevation graph has them
  const signs = [[v.start_m, "start", "#2e9d47"], ...v.splits_m.map((m, i) => [m, "split", "#e08a00", i + 1]), [v.stop_m, "stop", "#b71c1c"], [v.finish_m, "finish", "#d93025"]].filter(([m]) => m != null);
  for (const [m, , color] of signs) add("line", { x1: x(m), x2: x(m), y1: pad.t - 24, y2: H - pad.b, class: "t-sf", stroke: color });
  // the calls: a bar in its grade's colour over each corner, at the top; distances as a thin tick
  for (const c of v.calls) {
    if (isSpot(c) && c.s0_m != null) {
      const r = add("rect", { x: x(c.s0_m), y: pad.t - 18, width: Math.max(2, x(c.s1_m) - x(c.s0_m)), height: 12, rx: 2, fill: SEV_COLORS[c.severity] || "#90a4ae" });
      const tt = document.createElementNS(ns, "title");
      tt.textContent = `${t("pacenotes.call.n", { n: callNo(c) })}: ${callText(c)}`;
      r.append(tt);
    }
  }
  // the surfaces along the bottom: a thin band in each one's colour (with the surfaces shown: S)
  if (boxOn("surfaces"))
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
    tip.textContent = `${along.text(v, m)} · ${v.line_z[i].toFixed(0)} m · ${g >= 0 ? "+" : ""}${g.toFixed(1)} %`;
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
  box.replaceChildren(svg, ...signs.map(([m, timing, , n]) => graphSign(x(m), timing, n)));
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
  $("np-km").textContent = `${along.text(v, P.m)}${P.on ? ` · ${Math.round(P.v * 3.6)} km/h` : ""}`;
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
  const end = v.end_m ?? 4 * (v.line.length - 1); // a variant: where its build ends its road
  const want = P.m > v.finish_m ? Math.sqrt(2 * 3 * Math.max(0, end - P.m)) : P.profile[i];
  P.v += Math.max(-7 * dt, Math.min(4.8 * dt, want - P.v));
  const before = P.m;
  P.m += Math.max(0.5, P.v) * dt;
  for (const g of P.groups)
    if (g.read > before && g.read <= P.m && window.viewer3d && window.viewer3d.voiceOn()) window.viewer3d.speakCall(g.cs);
  if (P.m >= end - 1) return notes.playToggle(false);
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
  // a row per call, a card per corner in it (side by side: "4R / SqL + 5R"); a distance or the finish on the card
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
  // the finish (read 50 m before the line) passed only once the corners before it are: its row stays after theirs
  const fin = rows.find((r) => r.g.cs[0].kind === "finish");
  if (fin) fin.end = Math.max(fin.end, ...rows.map((r) => (r === fin ? -Infinity : r.end)));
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
  if (notes.play.on) notes.playToggle(false); // draws the cards once more: hidden after it
  $("np-cards").hidden = true;
  notes.play.cardKey = null;
  notes.play.cardShown = null;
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
// drawn again as wide as the map, and as high as its edge is dragged
const timelineSize = new ResizeObserver(() => {
  if (state.stepNo === STEP.notes && notes.view && notes.view.built) notes.timeline();
});
for (const id of ["map-wrap", "notes-timeline"]) timelineSize.observe($(id));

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
// the 3D view (orbit or drive) needs the stage's Stage IR (build.js ensureStageIr). False: not now.
notes.ensureIr = (o, mode) =>
  ensureStageIr(o, "pacenotes", async () => {
    if (state.stepNo !== STEP.notes) return;
    await notes.select(o, true); // the calls again, now with their places in 3D (line_xz)
    notes.setMode(mode);
  });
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
  window.viewer3d.blockDrive(notes.noDrive()); // before the drive below is asked: a reversed one not built stays orbiting
  await window.viewer3d.show(o.label, notes.drive3d()); // a variant built: its own road on the full stage's level
  if (!notes.drive || state.stage !== o) return;
  const c = notes.carry;
  if (c) window.viewer3d.goToM(c.m);
  else if (from) window.viewer3d.goTo(from);
  if (notes.mode !== "map") window.viewer3d.drive(want === "drive");
  if (c && c.playing && notes.mode !== "map") window.viewer3d.play(true);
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
  notes.recceShow(t("pacenotes.recce.none"), await notes.addBox(notes.lonlatOf(h.xz), close));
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
  notes.recceShow(t("pacenotes.call.title", { n: callNo(c) }), notes.editBox(c, close, reopen));
};
notes.recceShow = function (title, box) {
  const x = el("button", { className: "close", textContent: "×", title: t("pacenotes.recce.close") });
  x.onclick = () => notes.closeRecce();
  $("v3-recce-box").replaceChildren(x, el("b", { textContent: title }), box);
  $("v3-recce-box").hidden = false;
};
notes.closeRecce = function () {
  $("v3-recce-box").hidden = true;
  $("v3-recce-box").replaceChildren();
};
// the language changed (Settings): the panel, the list, the legend and the timeline drawn again from the calls kept (no
// call to the app); a popup or the Recce box open stays as it is until opened again
onLanguage(() => {
  if (state.stepNo !== STEP.notes) return;
  boxes.draw(); // the props' and rally items' tooltips (no API call)
  if (notes.view) {
    notes.draw();
    notes.showSaved();
    notes.showDrive(); // why a reverse one is not driven (both Drive buttons' tips)
  } else if (state.stage && notes.lastError) {
    $("notes-meta").replaceChildren(el("div", { className: "warning small", textContent: t("pacenotes.noCalls", { error: notes.lastError }) }));
  } else if (!state.stage) notes.none();
});
window.addEventListener("pywebviewready", () => {
  // the calls in words (the panel's switch), or in the pacenote notation
  $("notes-spell").onchange = () => {
    view.noteStyle = !$("notes-spell").checked; // spelled out when ticked
    saveView();
    notes.cardFormat();
    notes.play.cardKey = null; // the map's cards drawn again
    notes.draw();
  };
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
});
