"use strict";
// --- steps: 1 Route, 2 Terrain, 3 Props, 4 Pacenotes, 5 Cameras, 6 Build, 7 Menu, 8 Install (STEP); the stage tree stays, the
// toolbar and the main view change ---
function setStep(n) {
  if (n !== STEP.route && !(state.file && state.outlines.length)) return start.stageFirst(); // Ctrl+2 to 8 too
  if (n !== STEP.route) {
    if (drawing.on) drawing.cancel();
    if (drawing.on) return; // kept: the user did not want to throw the line away
    if (state.edit) toggleEdit(false);
    if (state.lineEdit) toggleLine(false);
    if (measure.on) measure.finish();
  }
  const before = state.stepNo;
  if (before === n) return;
  const across = onTerrainStep(before) && onTerrainStep(n); // Terrain <-> Props: the same editor, the other part
  if (before === STEP.route && state.route3d) set3d(false); // Route's 3D view stays chosen for when it comes back
  if ((before === STEP.route || onTerrainStep(before)) && !across) hideProfile(); // Build draws its own
  if (before === STEP.build) build.leave();
  if (before === STEP.notes) notes.leave();
  if (before === STEP.replay) replay.leave();
  if (onTerrainStep(before) && !across) terrain.leave();
  state.stepNo = n;
  document.body.classList.toggle("step-install", n === STEP.install);
  for (const b of document.querySelectorAll("#steps .step")) b.classList.toggle("on", +b.dataset.step === n);
  for (const el of document.querySelectorAll("#topbar .step-tools")) el.hidden = !el.dataset.step.split(" ").map(Number).includes(n);
  drawFetch(); // Route only
  variants.follow(); // Route, Props and Pacenotes (Route's buttons in Route only)
  placeSearch.show(n === STEP.route); // finding where a route goes: Route only (#279)
  markFetch();
  for (const el of document.querySelectorAll("#step-pane .step-card")) el.hidden = +el.dataset.step !== n;
  const onMap = n === STEP.route || n === STEP.build || n === STEP.notes || n === STEP.replay || onTerrainStep(n);
  $("step-pane").hidden = onMap;
  start.update();
  for (const id of ["map", "legend"]) $(id).style.visibility = onMap ? "" : "hidden";
  if (n === STEP.build) build.enter();
  if (n === STEP.notes) notes.enter();
  if (n === STEP.replay) replay.enter();
  if (n === STEP.menu) {
    logo.enter();
    menuView.enter(); // menu.js
  }
  if (n === STEP.install) {
    inst.enter();
    askOldNamed();
  }
  if (across) terrain.switchPart();
  else if (onTerrainStep(n)) terrain.enter();
  terrain.applyScenery(); // the trees and buildings stay on the map from Terrain to Cameras and in Build
  boxes.draw(); // what the legend's boxes show that the step does not draw itself
  updateTools(); // L edits the line in Route, refines it in Build
  if (n === STEP.route) {
    if (state.route3d) set3d(true);
    map.invalidateSize();
    if (state.routeStale) {
      // back to the route after the build view: the selected stage's preview again, or the overview
      state.routeStale = false;
      build.view = null;
      if (state.stage) selectStage(state.stage, true); // the map stays where it was in Build
      else showAll();
    }
  }
}

// the Route step's drawing away while a step draws its own (Pacenotes, Cameras): the overview too (the route file's lines, in
// the location's colour); showRoute() puts back what was there
let routeHidden = [];
const ROUTE_TOOLS = ["tools-view", "tools-edit"];
function hideRoute() {
  for (const id of ROUTE_TOOLS) {
    const b = document.getElementById(id);
    if (b) b.style.display = "none";
  }
  $("route-views").hidden = true;
  state.routeStale = true;
  const drawn = [layers.route, layers.overview, layers.marks, layers.osm, layers.drawn, layers.side, layers.variant, ...Object.values(lidarLayers), highlight, lineLayer];
  routeHidden = drawn.filter((g) => map.hasLayer(g));
  routeHidden.forEach((g) => map.removeLayer(g));
  for (const id of ["stage-box", "location-edit", "toml-panel", "legend"]) $(id).hidden = true;
}
function showRoute() {
  for (const id of ROUTE_TOOLS) {
    const b = document.getElementById(id);
    if (b) b.style.display = "";
  }
  routeHidden.forEach((g) => g.addTo(map));
  routeHidden = [];
  $("legend").hidden = true;
  $("route-views").hidden = false;
}
// no stage chosen: every stage's line in `layer`, each one a click away (pick)
function stageLines(layer, pick, keepView) {
  const there = state.outlines.filter((o) => state.visible.has(o.label) && o.trace && o.trace.length > 1);
  for (const o of there) {
    L.polyline(o.trace.map(ll), { color: stageColor(o), weight: 4, opacity: 0.9 })
      .bindTooltip(`${shown(o)} · ${km(o.length_km)}`, { sticky: true })
      .on("click", () => pick(o))
      .addTo(layer);
    L.tooltip({ permanent: true, direction: "center", className: "mark-label" })
      .setLatLng(ll(o.trace[Math.floor(o.trace.length / 2)]))
      .setContent(shown(o))
      .addTo(layer);
  }
  const all = there.flatMap((o) => o.trace.map(ll));
  if (!keepView && all.length > 1) map.fitBounds(L.latLngBounds(all).pad(0.08));
}

// a click on a dialog's dimmed backdrop closes it: pressed and let go there both (a drag that selects text in a box
// and ends outside it is not a click on the backdrop)
function closeOnBackdrop(d) {
  let down = false;
  d.addEventListener("mousedown", (e) => (down = e.target === d));
  d.addEventListener("click", (e) => {
    if (down && e.target === d) d.close();
    down = false;
  });
}

// --- projects: New project, Import, Settings (the projects folder) ---
// what is not saved yet, as list items (the leave and restore dialogs): drafts {pacenotes, terrain: stage ids, menu}
function unsavedItems(drafts, route = []) {
  const ids = (list) => list.join(", ");
  return [
    ...route,
    ...((drafts.pacenotes || []).length ? [t("map.leave.pacenotes", { stages: ids(drafts.pacenotes) })] : []),
    ...((drafts.terrain || []).length ? [t("map.leave.terrain", { stages: ids(drafts.terrain) })] : []),
    ...(drafts.menu ? [t("map.leave.menu")] : []),
  ].map((s) => el("li", { textContent: s }));
}

// 1 · Route's changes not saved, as list items' text: stages' edits, the location, a route file not in the project
function routeUnsaved() {
  const f = state.file;
  const edited = state.outlines.filter((x) => x.edited).map(shown);
  return [
    ...(edited.length ? [t("map.leave.route", { stages: edited.join(", ") })] : []),
    ...(f && f.location_edited ? [t("map.leave.location")] : []),
    ...(f && !f.saved ? [t("map.leave.routeFile")] : []),
  ];
}

// Save, Don't save or Cancel (#542): "save" once saved (Save asked what it asks: a rename, a file there), "discard"
// once dropped (Pacenotes', Terrain's and 7 · Menu's temporary files too, Route's edits read again from the file),
// else "cancel" (nothing changed). refresh: the page shows the project as dropped (another project may not open
// after all: a name taken, a file that does not open)
async function askSave(heading, drafts, note = "", refresh = false) {
  const d = $("leave-dialog");
  if (d.open) return "cancel"; // asked already
  $("lv-heading").textContent = heading;
  $("lv-note").textContent = note;
  $("lv-note").hidden = !note;
  $("lv-what").replaceChildren(...unsavedItems(drafts, routeUnsaved()));
  d.returnValue = "cancel";
  const choice = await new Promise((done) => {
    d.addEventListener("close", () => done(d.returnValue), { once: true });
    d.showModal();
  });
  if (choice === "save") {
    await saveFile();
    return anyEdits() ? "cancel" : "save"; // not saved (cancelled or failed): stays
  }
  if (choice !== "discard") return "cancel";
  try {
    const r = await api("discard_unsaved");
    if (refresh && r.file) await openFile(r.file, true);
    return "discard";
  } catch (e) {
    reportError(e.message);
    return "cancel";
  }
}

// another project replaces the one open (Open, New project, Import): its changes not saved are saved or dropped
// first, asked
async function leaveOk() {
  if (drawing.on) drawing.cancel(); // a line half drawn is this project's (or none's yet): not the next one's
  if (drawing.on) return false;
  const f = state.file;
  if (!f || !anyEdits()) return true;
  const drafts = { pacenotes: f.pacenotes_unsaved, terrain: f.terrain_unsaved, menu: f.menu_unsaved };
  return (await askSave(t("map.leave.heading", { name: f.location.name || f.location.id }), drafts, "", true)) !== "cancel";
}

// the window's close button, asked by app.confirm_close (the window closes once answered, Api.close_app): need is
// {running, installing, packing, drawing, edited, drafts}. True: asked (the page shows its dialog)
function askClose(need) {
  (async () => {
    const note = [need.installing ? t("map.close.install") : "", need.running ? t("map.close.build") : "", need.packing ? t("map.close.pack") : "", need.drawing ? t("map.close.drawing", { stage: need.drawing }) : ""].filter(Boolean).join(" ");
    const d = need.drafts;
    const unsaved = anyEdits() || need.edited.length || d.pacenotes.length || d.terrain.length || d.menu;
    if (unsaved) {
      if ((await askSave(t("map.close.heading"), d, note)) === "cancel") return;
    } else {
      const c = $("close-dialog");
      if (c.open) return; // asked already
      $("cl-note").textContent = note;
      c.returnValue = "cancel";
      const choice = await new Promise((done) => {
        c.addEventListener("close", () => done(c.returnValue), { once: true });
        c.showModal();
      });
      if (choice !== "close") return;
    }
    await api("close_app");
  })().catch((e) => reportError(e.message));
  return true;
}
let nameProject = () => {}; // names the project of a first stage just drawn, and makes it (wireProjects)
function wireProjects() {
  const np = $("new-project-dialog");
  let npFolder = ""; // the projects folder the dialog names
  const folderLine = () => $("np-folder").replaceChildren(t("map.np.in"), el("span", { className: "mono", textContent: npFolder }));
  const showFolder = async () => {
    npFolder = (await api("settings")).projects_dir;
    folderLine();
  };
  // the country: typed by name (or code), picked from a list with the flags; #np-country keeps its code
  const cq = $("np-country-q"),
    clist = $("np-country-list");
  let cfound = [],
    cat = 0;
  const showTag = (code) => $("np-country-tag").replaceChildren(...(code ? [el("span", { className: "flag", textContent: flagOf(code) }), ` ${code}`] : []));
  const pickCountry = (code) => {
    code = (code || "").toUpperCase();
    $("np-country").value = code;
    showTag(code);
    if (code) cq.value = countryName(code);
    clist.hidden = true;
  };
  const showCountries = () => {
    clist.replaceChildren(
      ...cfound.map((c, i) => {
        const li = el("li", { className: i === cat ? "on" : "" }, el("span", { className: "flag", textContent: flagOf(c.code) }), el("span", { className: "cname", textContent: c.name }), el("span", { className: "ccode", textContent: c.code }));
        li.onmousedown = (e) => {
          e.preventDefault(); // the input keeps the focus
          pickCountry(c.code);
        };
        return li;
      }),
    );
    clist.hidden = !cfound.length;
    if (!clist.hidden) placeUnder(clist, cq);
  };
  cq.oninput = () => {
    const q = cq.value.trim().toLowerCase();
    cfound = findCountries(q);
    cat = 0;
    const exact = cfound.find((c) => c.code.toLowerCase() === q || c.name.toLowerCase() === q);
    $("np-country").value = exact ? exact.code : "";
    showTag(exact && exact.code);
    showCountries();
  };
  cq.onkeydown = (e) => {
    if (clist.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      cat = (cat + (e.key === "ArrowDown" ? 1 : cfound.length - 1)) % cfound.length;
      showCountries();
    } else if (e.key === "Enter" || e.key === "Tab") {
      if (e.key === "Enter") e.preventDefault(); // not the dialog's first button
      pickCountry(cfound[cat].code);
    } else if (e.key === "Escape") {
      e.preventDefault(); // the dialog stays open
      e.stopPropagation();
      clist.hidden = true;
    }
  };
  cq.onblur = () => {
    clist.hidden = true;
  };
  pickCountry($("np-country").value);
  let importing = null; // the route file being imported (the dialog then names its project)
  // the dialog's text for the route file being imported (or none), drawn again in another language
  const npTexts = () => {
    const imp = importing;
    const drawn = !!imp && imp.drawn;
    $("np-title").textContent = t(drawn ? "map.np.drawnTitle" : imp ? "map.np.importTitle" : "map.np.title");
    $("np-from").textContent = drawn ? t("map.np.drawn", { stage: drawing.name, length: drawing.lengthText() }) : imp ? t("map.np.from", { file: imp.file, count: imp.stages }) : "";
    $("np-from").hidden = !imp;
    $("np-source").hidden = drawn;
  };
  onLanguage(() => {
    if (!np.open) return;
    npTexts();
    folderLine();
    if (cq.value && $("np-country").value) cq.value = countryName($("np-country").value);
  });
  const showDialog = async (imp) => {
    importing = imp;
    npTexts();
    $("np-name").value = imp ? imp.name : "";
    if (imp && imp.country) pickCountry(imp.country);
    if (imp && imp.drawn) pickCountry((cq.value = "")); // looked up from the line (nameProject)
    $("np-error").textContent = imp && imp.exists ? t("map.np.exists") : "";
    $("np-error").hidden = !(imp && imp.exists);
    await showFolder();
    if (!np.open) np.showModal();
    $("np-name").focus();
  };
  // a first stage drawn with no project open: the project named and made, then the stage added to it. Cancel: back to
  // the line, still being drawn
  nameProject = async () => {
    const drawn = { drawn: true, name: "" };
    drawing.naming = true;
    np.addEventListener("close", () => (drawing.naming = false), { once: true });
    try {
      await showDialog(drawn);
    } catch (err) {
      drawing.naming = false;
      return reportError(err.message);
    }
    const { country } = await api("draw_country", drawing.pts[0].p).catch(() => ({}));
    if (country && np.open && importing === drawn && !cq.value) pickCountry(country);
  };
  // the project open is asked about as the new one is made; a first stage half drawn is what the new one is for
  $("new-project").onclick = () => (drawing.on && !state.file && drawing.pts.length > 1 ? drawing.finish() : showDialog(null));
  $("np-file").onclick = $("start-file").onclick = async () => {
    try {
      const imp = await api("choose_import");
      if (imp) await showDialog(imp);
    } catch (err) {
      if (!np.open) return reportError(err.message);
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  // Enter in the name makes the project: the form's own Enter is its first button, Cancel
  $("np-name").onkeydown = (e) => {
    if (e.key !== "Enter" || e.isComposing) return;
    e.preventDefault();
    $("np-make").click();
  };
  $("np-make").onclick = async (e) => {
    e.preventDefault(); // the dialog stays open on an error
    if (!$("np-name").reportValidity()) return;
    if (!/^[A-Z]{2}$/.test($("np-country").value)) {
      cq.setCustomValidity(t("map.np.pickCountry"));
      cq.reportValidity();
      cq.setCustomValidity("");
      return;
    }
    const drawn = !!importing && importing.drawn;
    if (!drawn && !(await leaveOk())) return; // the project open: its changes not saved, saved or dropped first (#542)
    try {
      const name = $("np-name").value;
      if (drawn) {
        $("np-make").disabled = true; // a second click would find the project there already
        try {
          await openFile(await api("new_project", name, $("np-country").value, true), true);
        } finally {
          $("np-make").disabled = false;
        }
        np.close();
        drawing.naming = false; // before the dialog's close event
        await drawing.finish(); // the project is there now: the stage goes into it
        return;
      }
      const r = importing ? await api("import_route", importing.path, name, $("np-country").value) : await api("new_project", name, $("np-country").value);
      np.close();
      await openFile(r);
      if (!importing) setStatus(t("map.np.made", { name: r.location.name || r.location.id }));
    } catch (err) {
      $("np-error").textContent = err.message;
      $("np-error").hidden = false;
    }
  };
  const sd = $("settings-dialog");
  const view3dInputs = document.querySelectorAll("#st-view3d input");
  const unitOf = (e) => (e.dataset.option === "triangles" ? 1e6 : 1);
  let view3dSaving = 0;
  // the field being typed in is left alone, but the one named
  const drawView3d = (option) => {
    for (const e of view3dInputs) {
      if (e.type === "number") e.disabled = !shown.view3d.game;
      if (e === document.activeElement && e.dataset.option !== option) continue;
      const value = shown.view3d[e.dataset.option];
      if (e.type === "checkbox") e.checked = value;
      else e.value = value / unitOf(e);
    }
  };
  let shown = null; // the settings last shown: drawn again in another language
  const showSettings = (s) => {
    shown = s;
    $("st-check-updates").checked = s.check_updates !== false;
    $("st-theme").value = s.theme;
    if (!view3dSaving) drawView3d();
    $("st-language").replaceChildren(
      ...Object.entries(LANGUAGES).map(([code, name]) => el("option", { value: code, textContent: name, selected: code === s.language })),
    );
    $("st-work-dir").textContent = s.work_dir;
    $("st-default").disabled = s.work_dir === s.default_work_dir;
    $("st-warning").textContent = s.warning ? `⚠ ${s.warning}` : "";
    $("st-warning").hidden = !s.warning;
    // 8 · Install: the game's folder and the builder's work folder
    $("st-acr-dir").textContent = s.acr_dir || t("settings.notFound");
    $("st-acr-default").disabled = !s.acr_dir_chosen;
    $("st-builder-work").textContent = s.builder_work || t("settings.notChosen");
    $("st-builder-warning").textContent = s.builder_work_problem ? `⚠ ${s.builder_work_problem}` : "";
    $("st-builder-warning").hidden = !s.builder_work_problem;
    remote.draw(s.remote);
  };
  // the open project's LiDAR download (shared by its stages: read through the first one with a stage file)
  let lidarOf = null; // {label, bytes}
  let lidarText = () => ""; // its line, again in the language chosen
  const sayLidar = (text) => ($("st-lidar").textContent = (lidarText = text)());
  const showLidar = async () => {
    lidarOf = null;
    $("st-lidar-delete").disabled = true;
    if (!state.file) return sayLidar(() => t("settings.lidar.noProject"));
    sayLidar(() => "…");
    for (const o of state.outlines) {
      const s = await api("scenery", o.label).catch(() => null);
      if (s && s.data) {
        lidarOf = { label: o.label, bytes: s.data.lidar };
        break;
      }
    }
    const size = lidarOf && lidarOf.bytes ? fmtBytes(lidarOf.bytes) : null;
    sayLidar(() => (size ? t("settings.lidar.size", { size }) : t("settings.lidar.none")));
    $("st-lidar-delete").disabled = !lidarOf || !lidarOf.bytes;
  };
  $("st-lidar-delete").onclick = async () => {
    if (!lidarOf || !lidarOf.bytes) return;
    const freed = fmtBytes(lidarOf.bytes);
    if (!confirm(t("settings.lidar.delete.confirm", { size: freed }))) return;
    try {
      await api("delete_scenery_data", lidarOf.label);
      setStatus(t("settings.lidar.deleted", { size: freed }));
      if (onTerrainStep() && state.stage) terrain.select(state.stage, true);
    } catch (e) {
      reportError(e.message);
    }
    showLidar();
  };
  state.showSettings = async () => {
    showSettings(await api("settings"));
    if (!sd.open) sd.showModal();
    remote.open();
    showLidar();
    authorKey.show(); // pack.js
    hubAccount.show(); // account.js
  };
  $("settings").onclick = () => state.showSettings();
  // the log, whole, to the clipboard (to paste in an issue); the old way when the page may not use the clipboard API
  $("log-copy").onclick = async () => {
    const text = $("log").textContent;
    await copyText(text);
    setStatus(t("map.log.copied", { count: text.split("\n").filter(Boolean).length }));
  };
  // the projects in the old folder go with it: move or copy, asked
  const askMove = (a) =>
    new Promise((done) => {
      const md = $("move-dialog");
      const n = a.projects.length;
      const gb = a.bytes / 1e9;
      const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(a.bytes / 1e6))} MB`;
      $("mv-what").textContent =
        t("map.mv.what", { count: n, projects: a.projects.join(", "), size, folder: a.folder }) + (a.same_drive ? "" : ` ${t("map.mv.slow")}`);
      md.returnValue = "cancel";
      md.addEventListener("close", () => done(md.returnValue), { once: true });
      md.showModal();
    });
  const change = (call, ...args) => async () => {
    try {
      let s = await api(call, ...args);
      if (s && s.ask) {
        const mode = await askMove(s.ask);
        if (mode !== "move" && mode !== "copy") return;
        if (!(await leaveOk())) return; // the project open is opened again where it goes: its edits saved or dropped first
        setStatus(t(mode === "move" ? "map.mv.moving" : "map.mv.copying", { folder: s.ask.folder }));
        s = await api("set_work_dir", s.ask.folder, mode);
        setStatus(t(mode === "move" ? "map.projectsMoved" : "map.projectsCopied", { folder: s.projects_dir }) + (s.notes.length ? ` (${s.notes.join("; ")})` : ""));
      }
      if (s) showSettings(s);
      if (s && s.file) await openFile(s.file); // the project open went too
    } catch (err) {
      setStatus("");
      $("st-warning").textContent = err.message;
      $("st-warning").hidden = false;
    }
  };
  $("st-change").onclick = change("choose_work_dir");
  $("st-default").onclick = change("set_work_dir", null);
  const install = (call, ...args) => async () => {
    try {
      const s = await api(call, ...args);
      if (s) showSettings(s);
      $("st-install-error").hidden = true;
      if (state.stepNo === STEP.install) inst.refresh();
    } catch (err) {
      $("st-install-error").textContent = err.message;
      $("st-install-error").hidden = false;
    }
  };
  $("st-acr-change").onclick = install("choose_acr_dir");
  $("st-acr-default").onclick = install("set_acr_dir", null);
  $("st-builder-change").onclick = install("choose_builder_work");
  $("st-check-updates").onchange = async (e) => showSettings(await api("set_check_updates", e.target.checked));
  // the app's language: kept in the settings, and the page in it at once
  onLanguage(() => {
    if (shown) showSettings(shown);
    $("st-lidar").textContent = lidarText();
  });
  $("st-language").onchange = async (e) => {
    const s = await api("set_language", e.target.value);
    if (s.error) return reportError(s.error);
    shown = s; // drawn again in the new language with its own choice in the list
    const code = await setLanguage(s.language);
    setStatus(t("settings.language.changed", { name: LANGUAGES[code] }));
  };
  $("st-theme").onchange = async (e) => {
    const s = await api("set_theme", e.target.value);
    if (s.error) return reportError(s.error);
    showSettings(s);
    setTheme(s.theme);
  };
  let view3dSaved = Promise.resolve(); // one change after the other: each is written with the others
  const setView3d = (change, option) => {
    view3dSaving++;
    view3dSaved = view3dSaved.then(async () => {
      let refused = false;
      try {
        shown = await api("set_view3d", change);
        state.info.view3d = shown.view3d;
        window.viewer3d?.optionsChanged();
      } catch (err) {
        refused = true;
        reportError(err.message);
      }
      if (!--view3dSaving) drawView3d(refused && option);
    });
  };
  for (const e of view3dInputs)
    e.onchange = () => {
      const option = e.dataset.option;
      if (e.type === "checkbox") return setView3d({ [option]: e.checked }, option);
      if (Number.isNaN(e.valueAsNumber)) return drawView3d(option); // left empty
      e.value = Math.min(+e.max, Math.max(0, e.valueAsNumber));
      setView3d({ [option]: e.valueAsNumber * unitOf(e) }, option);
    };
  $("st-view3d-default").onclick = () => setView3d(null);
  for (const d of [np, sd, $("move-dialog")]) closeOnBackdrop(d);
}
