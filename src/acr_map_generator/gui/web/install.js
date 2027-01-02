// 8 · Install: each stage's ACR mod built from its Stage IR with the bundled builder and installed in the game, next
// to the other stage mods (install/). The page shows what the builder needs and, per stage, whether it is
// installed; the builder runs in the background (install_status), its output in the log.
"use strict";

const inst = {
  states: null, // install_states(): requirements, stages, job
  job: null, // install_status() while a job runs
  labels: [], // the stages that job puts in or takes out
  timer: null,
};

// a stage's install state: its class (the words: install.state.<state>, and .title, t() when drawn)
const INST_STATES = { installed: "inst-ok", outdated: "inst-old", none: "", no_ir: "muted", unknown: "muted" };
// a date and time as the language writes them
const instLocale = () => (document.documentElement.lang === "en" ? "en-GB" : document.documentElement.lang);

inst.enter = () => inst.refresh();
// the language changed: what install.js drew, drawn again from what it holds (nothing asked of the app)
onLanguage(() => {
  if (!inst.states) return;
  renderInstallReqs(inst.states.requirements);
  renderLostStages(inst.states.lost || []);
  renderInstallLocation(inst.states.location);
  renderInstallStages(inst.states);
  if (inst.spec && !$("inst-spec").hidden && state.stage === inst.spec.o) drawInstallSpec();
  updateInstallButtons();
});
inst.select = () => {
  markInstallRows();
  updateInstallButtons();
  showInstallSpec();
};

inst.refresh = async function () {
  let r;
  try {
    r = await api("install_states");
  } catch (e) {
    reportError(e.message);
    return;
  }
  inst.states = r;
  renderInstallReqs(r.requirements);
  renderLostStages(r.lost || []);
  renderInstallLocation(r.location);
  renderInstallStages(r);
  showInstallSpec();
  if (r.job && r.job.running && !inst.timer) {
    inst.job = r.job;
    setBusy(+1);
    inst.timer = setInterval(pollInstall, 1000);
  }
  updateInstallButtons();
};

// The game opened or closed while the page is shown: its line and the buttons follow. Only that is asked (the rest of
// install_states takes longer), and not while a job runs: some of them start the game themselves
const GAME_POLL_MS = 2000;
async function pollGame() {
  const shownNow = () => inst.states && state.stepNo === STEP.install && !document.hidden && !anyJob();
  if (inst.asking || !shownNow()) return;
  inst.asking = true;
  try {
    const running = await window.pywebview.api.game_running();
    const q = inst.states.requirements.find((x) => x.key === "closed");
    if (running == null || !q || !shownNow() || q.ok === !running) return;
    q.ok = !running;
    q.detail = running ? "Assetto Corsa Rally is running" : ""; // install/needs.py
    renderInstallReqs(inst.states.requirements);
    updateInstallButtons();
  } catch (_) {
    // asked again in a moment
  } finally {
    inst.asking = false;
  }
}

function installReady() {
  return inst.states && inst.states.requirements.every((q) => q.ok);
}
// what Install all takes: not in the game as it is now, and nothing in the way
function installable(s) {
  return !!s && !s.renamed && !s.taken && (s.state === "none" || s.state === "outdated");
}
function installRow(o) {
  return inst.states && inst.states.stages ? inst.states.stages[o.label] : null;
}

// where step 8 installs, this PC or the one with the game (remote/), told apart at a glance: over the stages, on the
// step's own button and on Install all. Drawn with the status bar (remote.drawState), from what it knows
inst.drawTarget = ({ name, where, state: now }) => {
  document.body.classList.toggle("inst-there", !!name);
  $("inst-target-kind").textContent = t(name ? "install.target.there" : "install.target.here");
  $("inst-target-pc").className = name ? `rm-dot ${remote.dot(now)}` : "";
  $("inst-target-pc").textContent = name ? t(`settings.remote.state.${now}`, { name }) : t("install.target.here.pc");
  $("inst-target-where").textContent = name ? where : "";
  $("install-all-pc").textContent = name ? ` → ${name}` : "";
};

function renderInstallReqs(reqs) {
  // folded once everything is there; open while something is missing
  const missing = reqs.filter((q) => !q.ok).length;
  $("inst-reqs-sum").textContent = missing ? t("install.reqs.missing", { count: missing }) : t("install.reqs.allThere");
  $("inst-reqs-sum").classList.toggle("warn", !!missing);
  if (missing) $("inst-reqs-box").open = true;
  $("inst-reqs").replaceChildren(
    ...reqs.map((q) => {
      const detail = q.key === "closed" && q.ok ? t("install.req.closed.why") : q.say ? t(q.say.key, q.say) : q.detail && reqDetail(q.detail);
      const li = el(
        "li",
        { className: q.ok ? "ok" : "missing" },
        el("span", { className: "mark", textContent: q.ok ? "✓" : "✗" }),
        el("b", { textContent: reqTitle(q) }),
        detail ? el("span", { className: /^([A-Za-z]:[\\/]|\\\\|\/)/.test(detail) ? "muted mono" : "muted", textContent: ` ${detail}` }) : null // a path: monospace
      );
      if (!q.ok && q.fix) {
        const fix = q.fix === "mappings" ? "install.fix.mappings" : "install.fix.extract";
        // the rows its job needs first (install/needs.py FIX_AFTER): Extract before the mappings stopped on a path
        // nobody had heard of (#484)
        const first = reqs.filter((r) => !r.ok && (q.after || []).includes(r.key));
        const b = el("button", {
          textContent: t(fix),
          title: first.length ? t("install.fix.after", { what: first.map(reqTitle).join(", ") }) : t(`${fix}.title`),
        });
        b.onclick = () => startInstallJob("install_fix", q.fix);
        b.disabled = anyJob() || first.length > 0;
        li.append(" ", b);
      }
      if (!q.ok && q.settings) {
        const a = el("a", { href: "#", textContent: t("bar.settings") });
        a.onclick = (e) => {
          e.preventDefault();
          state.showSettings();
        };
        li.append(" ", a);
      }
      if (!q.ok && q.there) li.append(" ", el("span", { className: "muted", textContent: t("install.remote.there", { name: inst.states.remote.name }) }));
      if (!q.ok && q.again) {
        const b = el("button", { textContent: t("install.remote.again") });
        b.onclick = () => inst.refresh();
        li.append(" ", b);
      }
      if (!q.ok && q.command) li.append(el("div", {}, el("code", { textContent: q.command })));
      return li;
    })
  );
}

// Stages still in the game whose Stage IR is gone (deleted from their project, or the project deleted or moved:
// install.lost_stages). They have no row to remove them from; one the app kept
// nothing of (installed by an older version) stops every install and uninstall
function renderLostStages(lost) {
  const box = $("inst-lost");
  box.hidden = !lost.length;
  if (box.hidden) return;
  const ids = lost.map((s) => s.id).join(", ");
  const b = el("button", { textContent: t("install.lost.button"), title: t("install.lost.button.title", { ids }) });
  b.onclick = () => {
    if (confirm(t("install.lost.confirm", { ids }))) startInstallJob("uninstall_lost", lost.map((s) => s.id));
  };
  box.replaceChildren(
    el("div", { textContent: t("install.lost.text", { count: lost.length }) }),
    el("ul", {}, ...lost.map((s) => el("li", {}, el("b", { textContent: s.id }), el("span", { className: "muted mono", textContent: ` ${s.ir}` })))),
    b
  );
}

// The looks a stage's road is drawn with (install.looks_used): each surface stretch has its own, chosen in 2 · Terrain
// (or on its placemark in 1 · Route); shown here, most of the road first. A Stage IR from before the looks per stretch:
// the look of its surface kind, chosen here as before ([install] road_look)
function roadLookPick(o, s) {
  if (s.looks && s.looks.length) {
    const short = (text) => text.split(":")[0];
    const all = s.looks.map((x) => `${lookName(x.look, x.text)} (${x.km.toFixed(1)} km)`).join("\n");
    return el("span", {
      textContent: s.looks.map((x) => short(lookName(x.look, x.text))).join(", "),
      title: t("install.look.stretches.title", { all }),
    });
  }
  const looks = (inst.states && inst.states.road_looks) || {};
  const ofSurface = Object.entries(looks).filter(([, by]) => by[s.surface]);
  if (!ofSurface.length) return el("span", { className: "muted", textContent: s.surface ? "—" : "" });
  const short = (text) => text.split(":")[0];
  const styled = ofSurface.find(([, by]) => by[s.surface][0] === s.road_style); // what auto picks (gravel by its surface)
  const auto = s.road_look === "auto" && styled ? short(lookName(styled[0], styled[1][s.surface][1])) : ((inst.states.road_auto || {})[s.surface] || t("install.look.builders")).split(",")[0];
  const pick = el(
    "select",
    { title: t("install.look.pick.title", { surface: s.surface, auto: (inst.states.road_auto || {})[s.surface] || "" }) },
    el("option", { value: "auto", textContent: t("install.look.auto", { look: auto }) }),
    ...ofSurface.map(([value, by]) => el("option", { value, textContent: short(lookName(value, by[s.surface][1])), title: lookName(value, by[s.surface][1]) }))
  );
  pick.value = s.road_look || "auto";
  pick.onclick = (e) => e.stopPropagation(); // not a row click
  pick.onchange = async () => {
    try {
      const r = await api("set_road_look", o.label, s.surface, pick.value);
      inst.states = r;
      renderInstallStages(r);
      updateInstallButtons();
    } catch (e) {
      reportError(e.message);
    }
  };
  return pick;
}

// The location the stages are listed under in the game's menu (install.menu_location)
function renderInstallLocation(loc) {
  const box = $("inst-location");
  box.hidden = !(state.file && loc);
  if (box.hidden) return;
  box.replaceChildren(
    el("span", { className: "muted", textContent: t("install.location.menu") }),
    el("b", { textContent: loc.name || t("install.location.noName") }),
    loc.country ? el("span", {}, " · ", el("span", { className: "flag", textContent: flagOf(loc.country) }), ` ${countryName(loc.country)}`) : "",
    loc.surfaces.length ? el("span", { textContent: ` · ${loc.surfaces.join(" / ")}` }) : "",
    loc.row ? el("span", { className: "muted", title: t("install.location.row.title"), textContent: t("install.location.row", { row: loc.row }) }) : "",
    edgePostsBox()
  );
}

// The builder's white posts along both road edges: a check of the road's width, off by default (the project file's
// [install] edge_posts)
function edgePostsBox() {
  const box = el("input", { type: "checkbox", checked: !!(inst.states && inst.states.edge_posts) });
  box.onchange = async () => {
    try {
      const r = await api("set_edge_posts", box.checked);
      inst.states = r;
      renderInstallStages(r);
      updateInstallButtons();
    } catch (e) {
      box.checked = !box.checked;
      reportError(e.message);
    }
  };
  return el(
    "label",
    { className: "inst-posts", title: t("install.posts.title") },
    box,
    t("install.posts")
  );
}

// The selected stage's spec: the file the builder makes its mod from, written by Install
async function showInstallSpec() {
  const box = $("inst-spec");
  const o = state.stage;
  if (!state.file || !o || state.stepNo !== STEP.install) {
    box.hidden = true;
    return;
  }
  let r;
  try {
    r = await api("install_spec", o.label);
  } catch (e) {
    box.hidden = true;
    return;
  }
  if (state.stage !== o) return; // another stage chosen meanwhile
  inst.spec = { o, r };
  drawInstallSpec();
}
// the spec read last, drawn (again when the language changes)
function drawInstallSpec() {
  const { o, r } = inst.spec;
  $("inst-spec").hidden = false;
  $("inst-spec-name").textContent = `${shown(o)}: ${r.path}`;
  $("inst-spec-text").textContent = r.text ?? t("install.spec.notWritten");
  $("inst-spec-text").classList.toggle("muted", r.text == null);
}

function renderInstallStages(r) {
  const has = !!(state.file && r.stages);
  $("inst-no-file").hidden = has;
  $("inst-stages").hidden = !has;
  if (!has) return;
  // the stage whose install failed last (the job's failed_stage): a line under its row says why
  const failed = r.job && r.job.state === "failed" && r.job.kind === "install" ? r.job.failed_stage : null;
  const rows = state.outlines.flatMap((o) => {
    const s = r.stages[o.label] || { state: "none" };
    const known = s.state in INST_STATES;
    const [text, cls, title] = known ? [t(`install.state.${s.state}`), INST_STATES[s.state], t(`install.state.${s.state}.title`)] : [s.state, "", ""];
    const why = s.taken ? t("install.remote.taken", { whose: s.taken }) : s.why ? `${title}: ${s.why.join(", ")}` : title;
    const tr = el(
      "tr",
      {},
      el(
        "td",
        {},
        shown(o),
        s.name && s.name !== shown(o) ? el("span", { className: "muted", title: t("install.stage.gameName.title"), textContent: ` · ${s.name}` }) : ""
      ),
      el(
        "td",
        {},
        s.length_km != null ? `${s.length_km.toFixed(2)} km` : "",
        s.start_narrow_m != null ? el("span", { className: "warn", textContent: t("install.stage.narrowStart"), title: narrowText(s) }) : ""
      ),
      el("td", { textContent: s.surface || "" }),
      el("td", {}, roadLookPick(o, s)),
      el("td", {}, el("code", { textContent: s.acr_id || "" })),
      el("td", { className: cls, textContent: s.error ? t("install.stage.fileError") : text, title: s.error || why }),
      el("td", { className: "muted", textContent: skyText(s.sky), title: skyTitle(s.sky) }),
      el("td", {}, wxCell(s.weather)), // weather.js
      el("td", { className: "muted", textContent: s.installed_at ? new Date(s.installed_at * 1000).toLocaleString(instLocale(), { dateStyle: "medium", timeStyle: "short" }) : "" }),
      el("td", { className: "inst-acts" }, ...rowActions(o, s))
    );
    tr.dataset.label = o.label;
    tr.onclick = () => selectStage(o);
    if (!failed || o.stage_id !== failed) return [tr];
    const failText = t("install.row.failed", { reasons: failReasons(r.job) }) + " " + keptText(s);
    const failRow = el("tr", { className: "inst-fail" }, el("td", { colSpan: tr.cells.length, textContent: failText }));
    failRow.dataset.label = o.label;
    failRow.onclick = () => selectStage(o);
    return [tr, failRow];
  });
  $("inst-stages").tBodies[0].replaceChildren(...rows);
  markInstallRows();
}

// a stage's own buttons, on its row: Install (Update when out of date), Test play and Remove
function rowActions(o, s) {
  if (s.error) return [];
  if (s.state === "no_ir") return [el("span", { className: "muted small", textContent: t("install.row.buildFirst") })];
  const out = [];
  // renamed since Build: the game would list the old name, a stage the project no longer has; Build again first
  if (s.renamed) out.push(el("span", { className: "warn small", textContent: t("install.row.renamed", { name: s.renamed }) }));
  else if (s.taken) out.push(el("span", { className: "warn small", textContent: t("install.remote.taken", { whose: s.taken }) }));
  else if (s.state === "none" || s.state === "outdated") {
    const word = s.state === "outdated" ? "update" : "install";
    const b = el("button", {
      className: "primary",
      textContent: t(`install.row.${word}`),
      title: t("install.row.install.title", { stage: shown(o) }),
    });
    Object.assign(b.dataset, { act: "install", word });
    b.onclick = (e) => {
      e.stopPropagation();
      if (startsOk([o])) startInstallJob("install", [o.label]);
    };
    out.push(b);
  }
  if (s.state === "installed" || s.state === "outdated") {
    const play = el("button", { textContent: t("install.row.play") });
    Object.assign(play.dataset, { act: "play", word: "play", state: s.state });
    play.onclick = (e) => {
      e.stopPropagation();
      openTestPlay(o); // play.js
    };
    out.push(play);
    const b = el("button", { textContent: t("install.row.remove"), title: t("install.row.remove.title", { stage: shown(o) }) });
    Object.assign(b.dataset, { act: "remove", word: "remove" });
    b.onclick = (e) => {
      e.stopPropagation();
      if (confirm(t("install.row.remove.confirm", { stage: shown(o) }))) startInstallJob("uninstall", [o.label]);
    };
    out.push(b);
  }
  if (s.credits || s.ir_credits) out.push(...creditsButtons(o, s)); // the installed CREDITS.md, else the Stage IR's
  return out;
}

// Credits: copied as plain text for a video's description; the stage's CREDITS.md opened, the one installed beside its files in ~mods (s.credits), else its Stage
// IR's (installed before the credits were written, or not installed); its folder button: the folder shown, the file
// selected
function creditsButtons(o, s) {
  const open = (folder) => async (e) => {
    e.stopPropagation();
    const r = s.credits ? await api("open_credits", s.acr_id, folder) : await api("open_ir_credits", o.stage_id, "", folder);
    if (r && r.error) alert(r.error);
  };
  const where = t(s.credits ? "install.credits.inMods" : "install.credits.inIr");
  const file = el("button", { textContent: t("install.credits"), title: t("install.credits.title", { where }) });
  file.onclick = open(false);
  const folder = el("button", { textContent: "📁", title: t("install.credits.folder.title", { where }) });
  folder.onclick = open(true);
  return [file, folder, videoCreditsButton(o.stage_id, shown(o))];
}

// The sky the builder gives a stage (install.stage_sky): the sun of its start on a summer day at the game's 15:59
function utcText(h) {
  const m = Math.round(Math.abs(h) * 60);
  return `UTC${h < 0 ? "−" : "+"}${Math.floor(m / 60)}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""}`;
}

function skyText(k) {
  if (!k) return t("install.sky.host");
  const d = new Date(k.date + "T12:00:00Z");
  return `${utcText(k.utc_offset)} · ${d.toLocaleDateString(instLocale(), { day: "numeric", month: "short", timeZone: "UTC" })}`;
}

function skyTitle(k) {
  if (!k) return t("install.sky.none.title");
  const ns = k.lat < 0 ? "S" : "N", ew = k.lon < 0 ? "W" : "E";
  const where = `${Math.abs(k.lat).toFixed(2)}°${ns} ${Math.abs(k.lon).toFixed(2)}°${ew}`;
  return t("install.sky.title", { where, date: k.date, utc: utcText(k.utc_offset) });
}

function markInstallRows() {
  for (const tr of $("inst-stages").tBodies[0].rows) tr.classList.toggle("on", !!state.stage && tr.dataset.label === state.stage.label);
}

function updateInstallButtons() {
  const running = !!(inst.job && inst.job.running);
  const busy = anyJob();
  const ready = installReady();
  const gameOpen = !!inst.states && inst.states.requirements.some((q) => q.key === "closed" && !q.ok);
  const rows = state.file && inst.states && inst.states.stages ? state.outlines.map(installRow).filter(Boolean) : [];
  const isIn = (s) => s && (s.state === "installed" || s.state === "outdated");
  // the button of the stage a job is at says so; in the steps for them all (into the game, out of it) each one's
  const at = running && state.outlines.find((x) => x.stage_id === inst.job.stage);
  const now = !running ? [] : at ? [at.label] : inst.labels || [];
  for (const b of $("inst-stages").querySelectorAll("button[data-act]")) {
    const act = b.dataset.act;
    b.disabled = busy || (act === "install" && !ready) || (act === "play" && (gameOpen || b.dataset.state === "outdated"));
    // out of date: what is in the game is not the stage as it is now, so it is updated first
    if (act === "play") b.title = t(b.dataset.state === "outdated" ? "install.row.play.outdated" : gameOpen ? "install.row.play.open" : "install.row.play.title");
    const mine = now.includes(b.closest("tr").dataset.label) && inst.job.kind === { install: "install", remove: "uninstall", play: "play" }[act];
    b.textContent = t(`install.row.${b.dataset.word}${mine ? ".running" : ""}`);
  }
  $("install-all").disabled = busy || !ready || !rows.some(installable);
  $("uninstall-all").disabled = busy || !rows.some(isIn);
  $("install-check").disabled = busy || !inst.states || !inst.states.requirements.some((q) => q.key === "game" && q.ok);
  $("pack-open").disabled = busy || !(state.file && state.file.project);
  $("install-cancel").hidden = !running;
  $("install-wait").hidden = !busy || running;
  for (const b of document.querySelectorAll("#inst-reqs button, #inst-lost button")) b.disabled = busy;
}

async function startInstallJob(call, ...args) {
  try {
    inst.job = await api(call, ...args);
    inst.labels = ["install", "uninstall"].includes(call) ? args[0] : call === "test_play" ? [args[0]] : []; // the stages it is for
  } catch (e) {
    $("inst-error").textContent = e.message;
    $("inst-error").hidden = false;
    reportError(e.message);
    return;
  }
  $("inst-error").hidden = true;
  setBusy(+1);
  updateInstallButtons();
  updateBuildButtons();
  updateFetchButtons();
  pollInstall();
  inst.timer = setInterval(pollInstall, 1000);
}

// after a stage is installed, a short note on crediting it where it is shown (TERMS.md, #438), then it goes
const CREDITS_NOTE_S = 3;
function creditsNote() {
  const n = $("inst-credits-note");
  clearTimeout(n._timer);
  n.classList.remove("fading");
  n.hidden = false;
  n._timer = setTimeout(() => {
    n.classList.add("fading");
    n._timer = setTimeout(() => (n.hidden = true), 400);
  }, CREDITS_NOTE_S * 1000);
}

async function pollInstall() {
  let j;
  try {
    j = await window.pywebview.api.install_status();
  } catch (_) {
    return;
  }
  if (!j) return;
  inst.job = j;
  const words = jobWords(j.kind);
  const o = state.outlines.find((x) => x.stage_id === j.stage);
  const done = j.steps.filter((s) => s.status === "done").length;
  $("inst-progress").hidden = !j.running;
  if (j.running) {
    const step = j.kind === "play" && j.step ? t(`play.step.${j.step}`) : j.step; // the others as the builder calls them
    const what = `${o ? shown(o) + ": " : ""}${step || "…"}`;
    const line = t("install.status.running", { doing: words[0], what, step: Math.min(done + 1, j.steps.length), steps: j.steps.length });
    setStatus(j.cancelling ? t("install.status.stopping", { status: line }) : line);
    $("inst-bar").style.width = `${((done / Math.max(1, j.steps.length)) * 100).toFixed(0)}%`;
    $("inst-progress-text").textContent = what;
  }
  updateInstallButtons();
  updateBuildButtons();
  updateFetchButtons();
  if (j.running) return;
  clearInterval(inst.timer);
  inst.timer = null;
  setBusy(-1);
  let msg = { done: words[1], failed: words[2], cancelled: words[3] }[j.state] || j.state;
  if (j.kind === "check" && j.state === "done") msg = t(j.exit_code === 3 ? "install.check.outdated" : "install.check.current");
  const error = failureText(j, inst.states); // the states as they were before the job: refresh reads them again
  setStatus(error ? t("install.status.doneError", { what: msg, seconds: j.seconds, error }) : t("install.status.done", { what: msg, seconds: j.seconds }));
  if (j.kind === "play" && j.state === "done") setStatus((msg = t(playedWithMenus(j) ? "play.openedMenus" : "play.opened")));
  $("inst-error").textContent = error ? t("install.error.seeLog", { error }) : playedWithMenus(j) ? msg : "";
  $("inst-error").hidden = !$("inst-error").textContent;
  if (j.kind === "install" && j.state === "done") creditsNote();
  await inst.refresh();
}

// why a job failed: the builder's own lines (its checks' FAIL lines, else its error), as it wrote them
// (install/jobs.py failure_reasons), else the error the app gives
function failReasons(j) {
  return ((j.reasons || []).join("; ") || j.error || "").replace(/\.$/, ""); // the sentence ends after it
}
// whether the game still has the stage as installed before (a failed build leaves its container as it was)
function keptText(row) {
  return t(row && (row.state === "installed" || row.state === "outdated") ? "install.failed.kept" : "install.failed.notIn");
}
// a failed job's message: for a stage's build, which stage and why, and what the game has of it now
function failureText(j, states) {
  if (!j.error) return "";
  const o = j.state === "failed" && j.kind === "install" && j.failed_stage && state.outlines.find((x) => x.stage_id === j.failed_stage);
  if (!o) return failReasons(j);
  const row = states && states.stages ? states.stages[o.label] : null;
  return t("install.failed.stage", { stage: shown(o), reasons: failReasons(j) }) + " " + keptText(row);
}

// a stage whose start is narrower than the build's rule (install.start_min_width): the game may not start it (#90)
// (start_narrow_of: the variant whose start it is, Route's Variants)
function narrowText(s) {
  const width = s.start_narrow_m.toFixed(2);
  return s.start_narrow_of ? t("install.narrow.variant", { width, variant: s.start_narrow_of }) : t("install.narrow", { width });
}
function startsOk(list) {
  const narrow = list.filter((o) => (installRow(o) || {}).start_narrow_m != null);
  if (!narrow.length) return true;
  const line = (r) => (r.start_narrow_of ? `${r.start_narrow_m.toFixed(2)} m (${r.start_narrow_of})` : `${r.start_narrow_m.toFixed(2)} m`);
  const lines = narrow.map((o) => `${shown(o)}: ${line(installRow(o))}`).join("\n");
  return confirm(t("install.narrow.confirm", { lines }));
}

window.addEventListener("pywebviewready", () => {
  setInterval(pollGame, GAME_POLL_MS);
  $("install-all").onclick = () => {
    const todo = state.outlines.filter((o) => installable(installRow(o)));
    if (todo.length && startsOk(todo)) startInstallJob("install", todo.map((o) => o.label));
  };
  $("uninstall-all").onclick = () => {
    const todo = state.outlines.filter((o) => {
      const s = installRow(o);
      return s && (s.state === "installed" || s.state === "outdated");
    });
    if (todo.length && confirm(t("install.uninstallAll.confirm", { count: todo.length, place: state.file.location.name || state.file.location.id })))
      startInstallJob("uninstall", todo.map((o) => o.label));
  };
  $("install-check").onclick = () => startInstallJob("install_check");
  $("install-cancel").onclick = async () => {
    await window.pywebview.api.install_cancel();
    pollInstall();
  };
  $("inst-settings").onclick = (e) => {
    e.preventDefault();
    state.showSettings();
  };
});
