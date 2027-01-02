"use strict";
// --- helpers ---
// every call to Python shows in the status bar: a spinner while any is running, and the latest log line
const QUIET_CALLS = new Set(["log", "page_error", "account_state", "account_refresh", "site_files"]); // the last: asked every 2 s while its window is open
let busyCount = 0,
  busyTimer = null;
function setBusy(delta) {
  busyCount = Math.max(0, busyCount + delta);
  $("spinner").hidden = busyCount === 0;
  if (busyCount > 0 && !busyTimer) busyTimer = setInterval(pullLog, 400);
  if (busyCount === 0 && busyTimer) {
    clearInterval(busyTimer);
    busyTimer = null;
    pullLog().then(() => ($("status-detail").textContent = ""));
  }
}
async function pullLog() {
  try {
    const r = await window.pywebview.api.log();
    if (r && r.lines && r.lines.length) {
      $("log").textContent += r.lines.join("\n") + "\n";
      $("log").scrollTop = $("log").scrollHeight;
      logNews(r.lines);
      if (busyCount > 0) $("status-detail").textContent = r.lines[r.lines.length - 1].trim();
      const net = r.lines.filter((l) => /overpass|roads:/i.test(l));
      if (net.length) downloadLine = net[net.length - 1].trim();
    }
    showDownloads((r && r.downloads) || []);
  } catch (_) {}
}
// the OSM roads being downloaded (selecting a stage matches its line to them): a band over the map says so, how long
// it has taken and the server's last word, as the edits go on meanwhile (#220)
let downloadLine = "";
let downloadsShown = []; // the last list: drawn again in another language
function showDownloads(list) {
  downloadsShown = list;
  const box = $("download-notice");
  box.hidden = !list.length;
  if (!list.length) return (downloadLine = "");
  const names = list.map((d) => {
    const o = state.outlines.find((x) => x.label === d.stage);
    return o ? shown(o) : d.stage;
  });
  const secs = Math.max(...list.map((d) => d.seconds));
  const took = secs >= 60 ? `${Math.floor(secs / 60)} min ${secs % 60} s` : `${secs} s`;
  box.replaceChildren(
    el("b", { textContent: t("map.download.heading", { names: names.join(", ") }) }),
    // the server's last word is the log's (English)
    el("span", { textContent: ` · ${took} · ${downloadLine.replace(/^roads: /, "") || t("map.download.asking")}` }),
    el("div", { className: "muted", textContent: t("map.download.help") })
  );
}
onLanguage(() => showDownloads(downloadsShown));
async function api(name, ...args) {
  const quiet = QUIET_CALLS.has(name);
  if (!quiet) setBusy(+1);
  try {
    const r = await window.pywebview.api[name](...args);
    if (r && r.error && r.read_only) {
      const msg = t("map.readOnly.refused", { version: r.read_only });
      showAsSaved(msg); // the page may show the change already
      throw new Error(msg);
    }
    if (r && r.error) throw new Error(r.error);
    return r;
  } finally {
    if (!quiet) setBusy(-1);
  }
}
// the project bar: the location, its stages, unsaved edits (Save is there in every step)
function projectBar() {
  const f = state.file;
  const dirty = !!f && anyEdits();
  $("project-name").textContent = f ? t("map.bar.project", { name: f.location.name || f.location.id, count: state.outlines.length }) : "";
  $("unsaved").hidden = !dirty;
  $("save").classList.toggle("unsaved", dirty);
}
function updateSave() {
  $("save").disabled = !anyEdits();
  projectBar();
  note3d(); // an edit the 3D view does not show
}
function setStatus(text) {
  $("status").textContent = text || "";
}
function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  for (const c of children) if (c != null) e.append(c);
  return e;
}
const km = (v) => `${v.toFixed(2)} km`;
// text to the clipboard; the old way when the page may not use the clipboard API
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const a = el("textarea", { value: text });
    document.body.append(a);
    a.select();
    document.execCommand("copy");
    a.remove();
  }
}
// a stage's credits as plain text for a video's description (#438), to the clipboard; the status bar says so
async function copyVideoCredits(stageId, stage) {
  const r = await api("video_credits", stageId);
  if (!r || r.error) return alert((r && r.error) || "no credits");
  await copyText(r.text);
  setStatus(t("credits.copied", { stage }));
}
// its button: 📋, its tooltip says where to paste it
function videoCreditsButton(stageId, stage) {
  const b = el("button", { textContent: t("credits.copy"), title: t("credits.copy.title") });
  b.onclick = (e) => {
    e.stopPropagation();
    copyVideoCredits(stageId, stage);
  };
  return b;
}
// Markdown as the release notes write it, built as nodes (never as HTML): headings, "- " lists, paragraphs, and
// **bold**, `code`, [links](https://...) and <https://...> inside them; a link opens in the system browser
function markdownNodes(text) {
  const inline = (s) => {
    const out = [];
    const re = /\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|<(https?:\/\/[^>\s]+)>/g;
    let at = 0,
      m;
    while ((m = re.exec(s))) {
      if (m.index > at) out.push(s.slice(at, m.index));
      if (m[1]) out.push(el("strong", {}, ...inline(m[1]))); // a link or code inside bold too
      else if (m[2]) out.push(el("code", { textContent: m[2] }));
      else {
        const url = m[4] || m[5];
        const a = el("a", { href: "#", textContent: m[3] || url, title: url });
        a.onclick = (e) => {
          e.preventDefault();
          window.pywebview.api.open_url(url);
        };
        out.push(a);
      }
      at = re.lastIndex;
    }
    if (at < s.length) out.push(s.slice(at));
    return out;
  };
  const nodes = [];
  let para = [],
    list = null,
    code = null; // the lines of a ``` block, as they are
  const flush = () => {
    if (para.length) nodes.push(el("p", {}, ...inline(para.join(" "))));
    para = [];
  };
  for (const raw of String(text || "").split(/\r?\n/)) {
    if (/^\s*```/.test(raw)) {
      if (code) {
        nodes.push(el("pre", {}, el("code", { textContent: code.join("\n") })));
        code = null;
      } else {
        flush();
        list = null;
        code = [];
      }
      continue;
    }
    if (code) {
      code.push(raw);
      continue;
    }
    const line = raw.trim();
    const h = /^#{1,6}\s+(.*)$/.exec(line);
    const li = /^[-*]\s+(.*)$/.exec(line);
    if (li) {
      flush();
      if (!list) nodes.push((list = el("ul")));
      list.append(el("li", {}, ...inline(li[1])));
      continue;
    }
    if (list && line && /^\s/.test(raw)) {
      list.lastChild.append(" ", ...inline(line)); // a list item's next line
      continue;
    }
    list = null;
    if (h) {
      flush();
      nodes.push(el("h4", {}, ...inline(h[1])));
    } else if (!line) flush();
    else para.push(line);
  }
  flush();
  return nodes;
}
// a country (ISO 3166-1 alpha-2): its flag (two regional indicator letters, drawn by the .flag font) and its English name
function flagOf(code) {
  if (!/^[A-Za-z]{2}$/.test(code || "")) return "";
  return String.fromCodePoint(...[...code.toUpperCase()].map((c) => 0x1f1e6 + c.charCodeAt(0) - 65));
}
// a legend row: a colour swatch (or a dashed line: dash) and what it stands for
function legendRow(color, text, dash = false) {
  return el("div", {}, el("span", { className: dash ? "dash" : "swatch", style: dash ? `border-color:${color}` : `background:${color}` }), el("span", { textContent: text }));
}
// the map's legend with these rows, shown (in Terrain, Props and Build: the map's boxes under them, boxes.js)
let legendRows = [];
function showLegend(...rows) {
  legendRows = rows;
  fillLegend();
  $("legend").hidden = false;
}
// the legend's rows again, with the boxes as they are now (shown or hidden as it was)
function fillLegend() {
  const more = typeof boxes !== "undefined" ? boxes.rows() : []; // none outside those steps
  $("legend").replaceChildren(...legendRows, ...(legendRows.length && more.length ? [el("div", { className: "legend-sep" })] : []), ...more);
}
// a country's name, in the app's language (lang: another one)
function countryName(code, lang = appLanguage()) {
  try {
    return new Intl.DisplayNames(lang, { type: "region" }).of(code.toUpperCase()) || code;
  } catch {
    return code; // not a code Intl knows
  }
}
function appLanguage() {
  return (window.i18next && i18next.isInitialized && i18next.language) || "en";
}
// every country Intl can name (its region codes; the groupings and private-use codes left out), by name in the app's
// language; found by its English name too (english)
let COUNTRIES = null;
function countries() {
  if (COUNTRIES && COUNTRIES.lang === appLanguage()) return COUNTRIES;
  const skip = new Set(["EU", "EZ", "UN", "QO", "XA", "XB", "ZZ"]);
  const out = [];
  for (let a = 65; a <= 90; a++)
    for (let b = 65; b <= 90; b++) {
      const code = String.fromCharCode(a, b);
      if (skip.has(code)) continue;
      const name = countryName(code);
      if (name && name !== code) out.push({ code, name, english: countryName(code, "en") });
    }
  COUNTRIES = out.sort((x, y) => x.name.localeCompare(y.name));
  COUNTRIES.lang = appLanguage();
  return COUNTRIES;
}
// the countries a typed text finds: its code first, then names starting with it, then names holding it
function findCountries(q, n = 8) {
  q = q.trim().toLowerCase();
  if (!q) return [];
  const fold = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const fq = fold(q);
  const names = (c) => [fold(c.name), fold(c.english)];
  const rank = (c) => (c.code.toLowerCase() === q ? 0 : names(c).some((n) => n.startsWith(fq)) ? 1 : names(c).some((n) => n.includes(fq)) ? 2 : 3);
  return countries()
    .map((c) => [rank(c), c])
    .filter(([r]) => r < 3)
    .sort((x, y) => x[0] - y[0])
    .slice(0, n)
    .map(([, c]) => c);
}
// a pick list just under its field, on the screen itself: a dialog or a panel around it does not cut it off
function placeUnder(list, field) {
  const r = field.getBoundingClientRect();
  const below = innerHeight - r.bottom - 8;
  Object.assign(list.style, { position: "fixed", left: `${r.left}px`, minWidth: `${Math.max(240, r.width)}px` });
  if (below >= 160 || below >= r.top) Object.assign(list.style, { top: `${r.bottom + 2}px`, bottom: "", maxHeight: `${Math.min(260, below)}px` });
  else Object.assign(list.style, { top: "", bottom: `${innerHeight - r.top + 2}px`, maxHeight: `${Math.min(260, r.top - 8)}px` }); // no room below: above it
}
function countryTag(code) {
  if (!code) return "";
  return el("span", { title: countryName(code) }, el("span", { className: "flag", textContent: flagOf(code) }), ` ${code}`);
}
function pollLog(on) {
  if (!on) pullLog(); // while a call runs, the status bar polls the log (setBusy)
}
function cumulativeKm(coords) {
  const out = [0];
  for (let i = 1; i < coords.length; i++) out.push(out[i - 1] + map.distance(ll(coords[i - 1]), ll(coords[i])) / 1000);
  return out;
}
// the same of a line kept as it is (a change replaces it): worked out once
const kmOfLine = new WeakMap();
function kmAlong(line) {
  if (!kmOfLine.has(line)) kmOfLine.set(line, cumulativeKm(line));
  return kmOfLine.get(line);
}
// [lon, lat] at k km along such a line
function pointAtKm(line, k) {
  const cum = kmAlong(line);
  if (k <= 0) return line[0];
  const i = cum.findIndex((c, n) => n && c >= k);
  if (i < 0) return line[line.length - 1];
  const t = (k - cum[i - 1]) / (cum[i] - cum[i - 1] || 1);
  return [line[i - 1][0] + t * (line[i][0] - line[i - 1][0]), line[i - 1][1] + t * (line[i][1] - line[i - 1][1])];
}
// the line from a to b km along it, as the map takes it
function lineBetween(line, a, b) {
  const cum = kmAlong(line);
  return [pointAtKm(line, a), ...line.filter((_, i) => cum[i] > a && cum[i] < b), pointAtKm(line, b)].map(ll);
}
function roadAt(runs, k) {
  const r = runs.find((x) => k >= x.from_km && k <= x.to_km);
  return r ? r.road : "";
}

// the top edge of a panel at the bottom, dragged: its height in a CSS variable, kept between runs; a double click puts
// the usual height back. bottom(): where the panel ends on the screen
function dragHeight(bar, name, key, least, bottom) {
  const root = document.documentElement.style;
  try {
    const h = localStorage.getItem(key);
    if (h) root.setProperty(name, h);
  } catch (_) {}
  bar.addEventListener("mousedown", (e) => {
    e.preventDefault();
    bar.classList.add("drag");
    document.body.classList.add("resizing-height");
    const end = bottom();
    const move = (ev) => root.setProperty(name, `${Math.round(Math.max(least, Math.min(end - ev.clientY, window.innerHeight * 0.7)))}px`);
    const up = () => {
      bar.classList.remove("drag");
      document.body.classList.remove("resizing-height");
      removeEventListener("mousemove", move);
      removeEventListener("mouseup", up);
      try {
        localStorage.setItem(key, root.getPropertyValue(name));
      } catch (_) {}
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });
  bar.addEventListener("dblclick", () => {
    root.removeProperty(name);
    try {
      localStorage.removeItem(key);
    } catch (_) {}
  });
}
// the graph under the map: the elevation's and Pacenotes' timeline, one height for both
dragHeight($("graph-resize"), "--graph-h", "acrmg.graph.h", 110, () => $("map-wrap").getBoundingClientRect().bottom);

// --- the log: a panel over the status bar, shown and hidden with its button (Ctrl+`); its height dragged ---
const LOG_KEY = "acrmg.log";
function showLog(on) {
  const want = on === undefined ? $("log-panel").hidden : on;
  $("log-panel").hidden = !want;
  $("log-toggle").classList.toggle("on", want);
  if (want) {
    $("log-toggle").classList.remove("new", "warn");
    $("log").scrollTop = $("log").scrollHeight;
  }
  try {
    localStorage.setItem(LOG_KEY + ".open", want ? "1" : "0");
  } catch (_) {}
}
// new lines while the log is hidden: a dot on its button, in the warning colour for a warning or an error
function logNews(lines) {
  if (!$("log-panel").hidden) return;
  $("log-toggle").classList.add("new");
  if (lines.some((x) => /warning|error|failed|⚠/i.test(x))) $("log-toggle").classList.add("warn");
}
(function logPanel() {
  try {
    if (localStorage.getItem(LOG_KEY + ".open") === "1") showLog(true);
  } catch (_) {}
  $("log-toggle").onclick = () => showLog();
  $("log-close").onclick = () => showLog(false);
  dragHeight($("log-resize"), "--log-h", LOG_KEY + ".h", 60, () => $("statusbar").getBoundingClientRect().top);
})();

// --- resizable side panel ---
(function splitter() {
  const KEY = "acrmg.aside";
  try {
    const w = localStorage.getItem(KEY);
    if (w) document.documentElement.style.setProperty("--aside-w", w);
  } catch (_) {}
  const bar = $("splitter");
  bar.addEventListener("mousedown", (e) => {
    e.preventDefault();
    bar.classList.add("drag");
    document.body.classList.add("resizing");
    const move = (ev) => {
      const w = Math.max(240, Math.min(ev.clientX, window.innerWidth * 0.7));
      document.documentElement.style.setProperty("--aside-w", `${w}px`);
    };
    const up = () => {
      bar.classList.remove("drag");
      document.body.classList.remove("resizing");
      removeEventListener("mousemove", move);
      removeEventListener("mouseup", up);
      try {
        localStorage.setItem(KEY, getComputedStyle(document.documentElement).getPropertyValue("--aside-w"));
      } catch (_) {}
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  });
})();
