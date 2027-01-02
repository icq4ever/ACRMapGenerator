"use strict";
// --- wiring ---
// projects where they went before 0.5.0 (the app's folder itself): moving them into Projects is asked once
async function askOldProjects() {
  const o = await api("old_projects");
  if (!o) return;
  const d = $("old-projects-dialog");
  const n = o.projects.length;
  const gb = o.bytes / 1e9;
  const size = gb >= 0.1 ? `${gb.toFixed(1)} GB` : `${Math.max(1, Math.round(o.bytes / 1e6))} MB`;
  const what = () => ($("op-what").textContent = t("map.op.what", { count: n, projects: o.projects.join(", "), size, folder: o.folder }));
  what();
  onLanguage(() => d.open && what());
  d.returnValue = "";
  const answer = await new Promise((done) => {
    d.addEventListener("close", () => done(d.returnValue), { once: true });
    d.showModal();
  });
  if (answer !== "move" && answer !== "leave") return; // closed (Esc): asked again next time
  try {
    const r = await api("move_old_projects", answer === "move");
    state.info.initial_file = r.initial_file;
    if (answer === "move") setStatus(t("map.projectsMoved", { folder: r.folder }) + (r.notes.length ? ` (${r.notes.join("; ")})` : ""));
  } catch (e) {
    reportError(e.message);
  }
}

// stages installed before every stage's name in the game's tables started with AcrMg (#433): their rows can clash with
// another stage tool's, and an install would put them back beside the new ones, so nothing is installed until they are
// out. Asked when the app starts and when 8 · Install opens; Later (or Esc) asks again then.
let askingOldNamed = false; // asked now, or about to be: not asked twice at once
async function askOldNamed() {
  if (askingOldNamed) return;
  askingOldNamed = true;
  try {
    await askOldNamedOnce();
  } finally {
    askingOldNamed = false;
  }
}

async function askOldNamedOnce() {
  const d = $("old-named-dialog");
  const o = await api("old_named_stages");
  if (!o) return;
  const go = $("on-go");
  const note = (key, opts) => ($("on-state").textContent = key ? t(key, opts) : "");
  const what = () => ($("on-what").textContent = t("install.on.what", { count: o.ids.length, stages: o.ids.join(", ") }));
  what();
  onLanguage(() => d.open && what());
  let busy = false;
  let wasRunning = null; // the note changes with the game only: a failure's stays
  const game = async () => {
    if (busy) return;
    const running = await api("game_running");
    if (busy) return;
    go.disabled = running;
    if (running !== wasRunning) note(running ? "install.on.closeGame" : "");
    wasRunning = running;
  };
  await game();
  const timer = setInterval(game, 2000);
  const later = d.querySelector('button[value="later"]');
  const stay = (e) => busy && e.preventDefault(); // not closed (Esc) while they are taken out: it says how it ended
  d.addEventListener("cancel", stay);
  go.onclick = async () => {
    busy = true;
    go.disabled = later.disabled = true;
    note("install.on.removing");
    try {
      let snap = await api("remove_old_named");
      while (snap && snap.running) {
        await new Promise((r) => setTimeout(r, 1000));
        snap = await api("install_status");
      }
      if (snap && snap.state === "done") {
        busy = false;
        later.disabled = false;
        d.close("done");
        setStatus(t("install.on.done"));
        if (state.stepNo === STEP.install) inst.refresh();
        return;
      }
      note("install.on.failed", { error: (snap && snap.error) || "?" });
    } catch (e) {
      note("install.on.failed", { error: e.message });
    }
    busy = false;
    go.disabled = later.disabled = false;
  };
  d.returnValue = "";
  await new Promise((done) => {
    d.addEventListener("close", done, { once: true });
    d.showModal();
  });
  clearInterval(timer);
  d.removeEventListener("cancel", stay);
}

// a project in place of the one open, whose changes not saved are asked about first
async function openInstead(path) {
  if (await leaveOk()) await openFile(await api("open_file", path));
}

window.addEventListener("pywebviewready", async () => {
  addBackgrounds();
  state.info = await api("info");
  setTheme(state.info.theme);
  try {
    await initI18n(state.info.language); // the page in the language chosen (Settings), before the rest fills it
  } catch (e) {
    reportError(`the app's text: ${e.message} (the page stays in English)`); // and the rest is wired all the same
  }
  // the prompt where the project's file goes, while none is open (muted): the file's path once one is
  const filePrompt = () => $("file").classList.contains("muted") && ($("file").textContent = t("bar.file"));
  filePrompt();
  onLanguage(filePrompt);
  $("gravel").replaceChildren(...state.info.gravels.map((g) => el("option", { value: g, textContent: g })));
  $("gravel").onchange = () => {
    state.opts.gravel = $("gravel").value;
    if (state.stage) loadPreview();
  };
  $("open").onclick = async () => {
    try {
      const path = await api("choose_file"); // the project open is asked about once another is chosen (#542)
      if (path) await openInstead(path);
    } catch (e) {
      reportError(e.message);
    }
  };
  $("fetch-stage").onclick = () => state.stage && startFetch([state.stage.label]);
  $("fetch-all").onclick = () => startFetch(state.outlines.filter((o) => canFetch(o.label)).map((o) => o.label));
  $("fetch-cancel").onclick = () => api("build_cancel");
  wireProjects();
  for (const b of document.querySelectorAll("#steps .step")) b.onclick = () => setStep(+b.dataset.step);
  // the app's name, version, links and the About box
  const app = state.info.app || {};
  const repo = app.repository || "https://github.com/icq4ever/ACRMapGenerator";
  const openUrl = (url) => (e) => {
    e.preventDefault();
    window.pywebview.api.open_url(url);
  };
  const version = app.version ? ` v${app.version}` : "";
  $("app-name").textContent = `ACRMapGenerator${version}`; // one word, as in the window's title
  $("app-github").onclick = openUrl(repo);
  // a newer release (core/update.py), asked once as the app starts; nothing when the check is off or offline
  api("check_update")
    .then((u) => {
      if (!u) return;
      const a = $("app-update");
      const label = () => {
        a.textContent = t("update.link", { version: u.latest });
        a.title = t("update.link.title", { name: u.name, current: u.current });
      };
      label();
      onLanguage(label);
      const rels = u.releases || [];
      a.onclick = (e) => {
        e.preventDefault();
        $("update-title").textContent = t("update.heading", { version: u.latest });
        $("update-summary").textContent = `${t("update.thisOne", { current: u.current })} ${
          rels.length > 1 ? t("update.whatsNewSince", { count: rels.length }) : t("update.whatsNew")
        }`;
        $("update-notes").replaceChildren(
          ...rels.flatMap((r) => [
            el("h3", {}, r.name || `v${r.version}`, el("span", { className: "date", textContent: r.date || "" })),
            ...markdownNodes(r.notes),
          ]),
        );
        $("update-dialog").showModal();
      };
      $("update-open").onclick = () => {
        window.pywebview.api.open_url(u.url);
        $("update-dialog").close();
      };
      a.hidden = false;
    })
    .catch(() => {});
  $("about-title").textContent = `${app.name || "ACR Map Generator"}${version}`;
  $("about-summary").textContent = app.summary || "";
  $("about-author").textContent = app.author || "";
  $("about-repo").textContent = repo.replace(/^https?:\/\//, "");
  $("about-repo").onclick = openUrl(repo);
  for (const [name, url] of [["kofi", "https://ko-fi.com/studio42"], ["sponsors", "https://github.com/sponsors/icq4ever"]]) {
    const open = openUrl(url);
    $(`about-${name}`).onclick = open;
    $(`support-${name}`).title = url;
    $(`support-${name}`).onclick = (e) => {
      $("support").hidePopover();
      open(e);
    };
  }
  // under its button, its right edge in line with it
  $("support").onbeforetoggle = () => {
    const r = $("support-open").getBoundingClientRect();
    Object.assign($("support").style, { top: `${r.bottom + 6}px`, right: `${document.documentElement.clientWidth - r.right}px` });
  };
  if (app.license) $("about-license").textContent = app.license;
  showWelcome(openUrl); // once after the app is installed or updated (welcome.js)
  $("about").onclick = openAbout; // about.js
  $("about-close").onclick = () => $("about-dialog").close();
  $("update-close").onclick = () => $("update-dialog").close();
  closeOnBackdrop($("update-dialog"));
  closeOnBackdrop($("about-dialog"));
  $("one-colour").checked = view.oneColour;
  $("uniform-colour").value = view.colour;
  $("uniform-colour").hidden = !view.oneColour;
  const colourHint = () => ($("colour-hint").textContent = view.oneColour ? "" : t("map.tree.colourHint"));
  onLanguage(colourHint);
  const recolour = () => {
    $("uniform-colour").hidden = !view.oneColour;
    colourHint();
    saveView();
    if (state.file) {
      buildTree();
      markSelected();
      drawOverview();
    }
  };
  $("one-colour").onchange = () => {
    view.oneColour = $("one-colour").checked;
    recolour();
  };
  $("uniform-colour").oninput = () => {
    view.colour = $("uniform-colour").value;
    recolour();
  };
  $("save").onclick = saveFile;
  $("loc-apply").onclick = () => state.file && applyLocation();
  for (const id of ["loc-name", "loc-desc", "author-name", "author-email", "author-url"]) {
    $(id).onchange = applyLocation; // when the field is left
    $(id).oninput = () => ($("save").disabled = false); // Save applies what is typed
    $(id).onkeydown = (e) => {
      if (e.key === "Enter" && e.target.tagName === "INPUT") e.target.blur();
    };
  }
  const applyPlace = async () => {
    const o = state.stage;
    if (!o || $("stage-place").value.trim() === placeOf(o)) return;
    try {
      await api("set_place", o.label, $("stage-place").value);
      await refreshOutline(o);
      setStatus(t("route.place.set", { stage: codeOf(o), place: placeOf(o) || t("route.place.none") }));
    } catch (e) {
      reportError(e.message);
    }
  };
  $("stage-place").onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Enter") e.target.blur();
    if (e.key === "Escape") $("stage-place-list").hidden = true;
  };
  // Suggest: names from the places at the stage's ends (Start – Finish, as rally stages are named), to pick from
  $("stage-place-suggest").onclick = async () => {
    const o = state.stage,
      list = $("stage-place-list");
    if (!o) return;
    setStatus(t("route.place.asking", { stage: codeOf(o) }));
    try {
      const r = await api("stage_names", o.label);
      if (r.error) return reportError(r.error);
      if (!r.names.length) return setStatus(t("route.place.noneFound", { stage: codeOf(o) }));
      setStatus("");
      list.replaceChildren(
        ...r.names.map((n) => {
          const li = el("li", { textContent: n });
          li.onmousedown = (e) => {
            e.preventDefault();
            list.hidden = true;
            $("stage-place").value = n;
            applyPlace();
          };
          return li;
        }),
      );
      list.hidden = false;
      placeUnder(list, $("stage-place"));
    } catch (e) {
      reportError(e.message);
    }
  };
  document.addEventListener("mousedown", (e) => {
    if (!e.target.closest("#stage-place-list, #stage-place-suggest")) $("stage-place-list").hidden = true;
  });
  // the list stays put on the screen: a scroll of the panel under it closes it
  document.addEventListener("scroll", (e) => e.target.closest && !e.target.closest("#stage-place-list") && ($("stage-place-list").hidden = true), true);
  $("stage-place").onchange = applyPlace;
  $("osm-to-marks").onclick = osmToMarks;
  $("edit").onclick = () => toggleEdit();
  $("revert").onclick = revertStage;
  // the preview button opens and closes it; pressed while it is open (however it was closed)
  $("show-toml").onclick = () => ($("toml-panel").hidden ? showToml() : ($("toml-panel").hidden = true));
  $("close-toml").onclick = () => ($("toml-panel").hidden = true);
  new MutationObserver(() => $("show-toml").classList.toggle("on", !$("toml-panel").hidden)).observe($("toml-panel"), {
    attributes: true,
    attributeFilter: ["hidden"],
  });
  // the location panel in another language: its weather list (its fields keep what is typed; hidden, it is drawn again
  // too, as it shows again without being drawn). Its licence and id lines are fetch.js's, translated with Route.
  onLanguage(() => {
    if (!state.file) return;
    renderWeather();
  });
  await askOldProjects(); // before a project is opened: it may be one of them
  await askOldNamed();
  if (state.info.initial_file) {
    try {
      setStatus(t("map.opening", { name: state.info.initial_file.split(/[\/]/).pop() }));
      await openFile(await api("open_file", state.info.initial_file));
    } catch (e) {
      reportError(e.message);
    }
  }
  start.ready = true;
  start.update();
  // a project's file double-clicked while the app is open (gui/handover.py), taken from here on (true). Not under a
  // dialog: that one is about the project open
  window.openHanded = (path) => {
    if (document.querySelector("dialog[open]")) setTimeout(() => alert(t("map.handed.dialog", { name: path.split(/[\\/]/).pop() })));
    else openInstead(path).catch((e) => reportError(e.message));
    return true;
  };
});
