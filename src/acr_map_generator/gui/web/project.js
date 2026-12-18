"use strict";
// --- file: tree and overview ---
async function openFile(result, keepView = false) {
  if (!result) return;
  const instead = result.opened_instead_of; // a route file whose saved copy is beside it opens as that copy
  setStatus(instead ? t("map.opening.copy", { name: result.name, file: instead }) : t("map.opening", { name: result.name }));
  state.file = result;
  state.stage = null;
  state.preview = null;
  showFileLine();
  $("file").classList.remove("muted");
  // the project is in OneDrive, or was saved by a newer app
  const warns = result.warnings || [];
  $("file-warnings").replaceChildren(...warns.map((w) => el("div", { textContent: `⚠ ${w}` })));
  $("file-warnings").hidden = !warns.length;
  if (result.notice) setTimeout(() => alert(result.notice)); // once, as it opens (an older project's caches moved)
  $("stage-box").hidden = true;
  $("toml-panel").hidden = true;
  state.outlines = (await api("outlines")).stages;
  state.visible = new Set(state.outlines.map((o) => o.label));
  state.matched = {};
  $("export-kml").disabled = false;
  updateSave();
  buildTree();
  showAll(keepView);
  matchAll();
  state.fetch = {};
  refreshFetch();
  checkServers(state.outlines.map((o) => o.label));
  api("warm_satellite").catch(() => {}); // the satellite tiles around the stages, made ahead in the background
  if (state.stepNo === STEP.install) inst.refresh();
}

// the project bar's file: its path (a route file opened as its saved copy says so)
function showFileLine() {
  const f = state.file;
  if (!f) return;
  $("file").textContent = f.opened_instead_of ? t("map.file.copy", { file: f.file, original: f.opened_instead_of }) : f.file;
}

// every stage matched to OSM roads in the background, one after the other, so the overview shows road shapes
let matchingStatus = null; // the status bar's line while matching: cleared at the end when it is still there
async function matchAll() {
  const run = ++state.matching;
  const todo = state.outlines.filter((o) => !state.matched[o.label]);
  for (let i = 0; i < todo.length; i++) {
    if (run !== state.matching) return;
    const o = todo[i];
    if (!state.stage) setStatus((matchingStatus = t("map.matching", { n: i + 1, total: todo.length, stage: shown(o) })));
    try {
      const p = await api("preview", o.label, state.opts);
      state.matched[o.label] = p.route;
      if (run === state.matching) drawOverview();
    } catch (e) {
      reportError(`${shown(o)}: ${e.message}`);
    }
  }
  if (run === state.matching && !state.stage && $("status").textContent === matchingStatus) setStatus("");
  if (run === state.matching && !Object.keys(state.fetch).length) refreshFetch(); // not read while matching
}

function buildTree() {
  const loc = state.file.location;
  const tree = $("tree");
  tree.replaceChildren();
  const root = el(
    "li",
    {},
    el(
      "div",
      { className: "node root", title: t("map.tree.location.title", { id: loc.id + (loc.country ? ` · ${loc.country}` : "") }) },
      el("span", { className: "icon", textContent: "📁" }),
      el("span", { className: "name", textContent: loc.name || loc.id }),
      el("span", { className: "info" }, countryTag(loc.country))
    )
  );
  root.firstChild.onclick = () => {
    showAll();
    showLocation();
  };
  root.firstChild.oncontextmenu = (e) => {
    e.preventDefault();
    contextMenu(e, [[t("map.tree.newStage"), newStage]]);
  };
  const stages = el("ul");
  for (const o of state.outlines) stages.append(stageNode(o));
  root.append(stages);
  tree.append(root);
  $("tree-box").hidden = false;
}

function stageNode(o) {
  const li = el("li", { className: "collapsed" });
  li.dataset.label = o.label;
  const twisty = el("span", { className: "twisty", textContent: "▶" });
  const box = el("input", { type: "checkbox", checked: state.visible.has(o.label), title: t("map.tree.show.title") });
  const head = el(
    "div",
    {
      className: `node stage${o.deleted ? " deleted" : ""}`,
      title: t(o.exists ? "map.tree.stage.exists" : "map.tree.stage.new", { file: o.file }) + (o.deleted ? t("map.tree.stage.deleted") : ""),
    },
    twisty,
    box,
    stageSwatch(o),
    stageName(o),
    el("span", { className: "bstate" }),
    el("span", {
      className: "info",
      textContent: `${o.deleted ? t("map.tree.deleted") : o.new ? t("map.tree.new") : o.edited ? t("map.tree.edited") : ""}${km(o.length_km)}${o.exists ? " · ✎" : ""}`,
    })
  );
  twisty.onclick = (e) => {
    e.stopPropagation();
    li.classList.toggle("collapsed");
    twisty.textContent = li.classList.contains("collapsed") ? "▶" : "▼";
  };
  box.onclick = (e) => e.stopPropagation();
  box.onchange = () => {
    if (box.checked) state.visible.add(o.label);
    else state.visible.delete(o.label);
    drawOverview();
  };
  head.onclick = () => selectStage(o);
  head.oncontextmenu = (e) => {
    e.preventDefault();
    contextMenu(e, [o.deleted ? [t("map.tree.keepStage"), () => keepStage(o)] : [t("map.tree.deleteStage"), () => deleteStage(o)]]);
  };
  li.append(head);

  const kids = el("ul");
  const line = el(
    "div",
    { className: "node", title: t("map.tree.line.title") },
    el("span", { className: "twisty" }),
    el("span", { className: "lineicon", style: `background:${stageColor(o)}` }),
    el("span", { className: "name", textContent: t("map.tree.line", { count: o.trace.length }) }),
    el("span", { className: "info", textContent: km(o.length_km) })
  );
  line.onclick = () => map.fitBounds(L.latLngBounds(o.trace.map(ll)).pad(0.08));
  kids.append(el("li", {}, line));
  if (o.side_roads) kids.append(sideRoadsNode(o));
  const nums = splitNumbers(o.marks);
  o.marks.forEach((m, i) => {
    const what = [m.timing, m.surface, m.look].filter(Boolean).join(" + ");
    const node = el(
      "div",
      { className: "node", title: what },
      el("span", { className: "twisty" }),
      treeBadge(m, nums[i]),
      el("span", { className: "name", textContent: m.name }),
      el("span", { className: "info", textContent: what !== m.name ? what : "" })
    );
    node.onclick = () => map.setView([m.lat, m.lon], Math.max(map.getZoom(), 16));
    kids.append(el("li", {}, node));
  });
  for (const n of o.unknown) {
    kids.append(
      el(
        "li",
        {},
        el(
          "div",
          { className: "node", title: t("map.tree.unknown.title") },
          el("span", { className: "twisty" }),
          el("span", { className: "icon", textContent: "?" }),
          el("span", { className: "name muted", textContent: n })
        )
      )
    );
  }
  li.append(kids);
  return li;
}

// the tree in another language: drawn again as it was (the stages opened, the marks the steps put by their names)
function redrawTree() {
  if (!state.file || $("tree-box").hidden) return;
  const was = {};
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    const b = li.querySelector(".bstate");
    was[li.dataset.label] = { open: !li.classList.contains("collapsed"), b: b && [b.textContent, b.className, b.title] };
  }
  buildTree();
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    const w = was[li.dataset.label];
    if (!w) continue;
    if (w.open) {
      li.classList.remove("collapsed");
      li.querySelector(".twisty").textContent = "▼";
    }
    const b = li.querySelector(".bstate");
    if (b && w.b) [b.textContent, b.className, b.title] = w.b;
  }
  markSelected();
}
onLanguage(() => {
  redrawTree();
  showFileLine();
  projectBar();
});

function markSelected() {
  for (const li of $("tree").querySelectorAll("li[data-label]")) {
    li.firstChild.classList.toggle("sel", !!state.stage && li.dataset.label === state.stage.label);
  }
  variants.place();
  updateFetchButtons();
  renderFetchSteps();
}

// a small menu at the mouse (right-click): items [text, action]
function contextMenu(e, items) {
  document.querySelectorAll(".ctx-menu").forEach((m) => m.remove());
  const menu = el("div", { className: "ctx-menu" });
  for (const [text, run] of items) {
    const b = el("button", { textContent: text });
    b.onclick = () => {
      menu.remove();
      run();
    };
    menu.append(b);
  }
  menu.style.left = `${e.clientX}px`;
  menu.style.top = `${e.clientY}px`;
  document.body.append(menu);
  setTimeout(() => document.addEventListener("mousedown", (ev) => !menu.contains(ev.target) && menu.remove(), { once: true }));
}
