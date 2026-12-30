// --- Print: the stage's pacenotes as a co-driver's pacenote book, A4 or A5, through the system's print dialog (print
// it, or save it as a PDF there). The calls are the step's own (notes.view, with the edits), in the list's notation
// (noteLine), on the line at full size: no raised or lowered words on paper. #475 ---

// per paper: the page's side margins, the calls' size, the left column (wide enough for FINISH at that size)
const PRINT_PAPER = { A4: { side: "14mm", call: "21pt", left: "20%" }, A5: { side: "10mm", call: "18pt", left: "22%" } };

// a part of the file name: ASCII, lower case, _ for the rest ("Maaritsa küla" -> maaritsa_kula)
const printSlug = (s) =>
  String(s || "")
    .normalize("NFKD")
    .replace(/[^\x00-\x7f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");

// on paper: the raised and lowered words on the line at full size, upper case ("6R ^ + 5L", "LG 4R"); plus / minus as
// the characters ⁺ ⁻, since a + on the line is "and"
const printInline = (html) =>
  html
    .replace(/<sup>\+<\/sup>/g, "⁺")
    .replace(/<sup>−<\/sup>/g, "⁻")
    .replace(/<(sup|sub)>(.*?)<\/\1>/g, (_, tag, w) => ` ${w.toUpperCase()} `)
    .replace(/!(?=[^\s<])/g, "! ")
    .replace(/ {2,}/g, " ")
    .replace(/ (?=&nbsp;)/g, "")
    .trim();

// a CSS string (the page's margin boxes)
const cssText = (s) => `"${String(s).replace(/["\\]/g, "\\$&").replace(/\n/g, " ")}"`;

// the calls, one line each: [{call, left, km, line, dist, flow}]
notes.printRows = function (v) {
  const byCall = new Map();
  for (const c of v.calls) byCall.set(c.call, [...(byCall.get(c.call) || []), c]);
  const rows = [];
  for (const [n, cs] of byCall) {
    // the call as it is: a note of words alone linked to the corner after it stays so ("! / 3L"), as the list shows
    // it and the game says it
    const spots = cs.filter(isSpot);
    const dist = cs.find((c) => c.kind === "distance");
    const fin = cs.find((c) => c.kind === "finish");
    const first = spots[0] || fin || cs[0];
    // the km: where the corner (or the crest, the words) is, not where the call is read; the finish line itself
    // (finish_m), not the finish call 50 m before it
    const at = first.corner_start_m != null ? first.corner_start_m : fin ? v.finish_m - v.start_m : (first.at_m ?? 0) - v.start_m;
    rows.push({
      call: n,
      left: !rows.length ? "START" : fin ? "FINISH" : "",
      km: at / 1000,
      line: spots.length ? printInline(noteLine(spots)) : "",
      dist: dist ? Math.round(dist.distance_call_m) : null,
      // no distance after it: the next corner follows straight on, so the page does not turn between them
      flow: !dist && !fin,
    });
  }
  return rows;
};

// the variant whose calls are shown, by its title ("": the full stage)
const printVariant = (v) => (v && v.variant && v.variant.title) || "";

// the whole page, as HTML: the header, then the calls
notes.printHTML = function (v, { location, stage, author, paper }) {
  const p = PRINT_PAPER[paper] || PRINT_PAPER.A4;
  const title = [location, stage, printVariant(v)].filter(Boolean).join(" · ");
  const length = ((v.finish_m - v.start_m) / 1000).toFixed(2);
  const rows = notes.printRows(v);
  let lastKm = 0;
  const body = rows
    .map((r) => {
      const km = Math.floor(r.km);
      const cls = ["row", km > lastKm ? "km" : "", r.flow ? "flow" : ""].filter(Boolean).join(" ");
      lastKm = Math.max(lastKm, km);
      const left = (r.left ? `<span class="d">${r.left}</span>` : "") + `<span class="k">${r.km.toFixed(2)} km</span>`;
      const right = r.line + (r.dist != null ? `<span class="dist">${r.dist}</span>` : "");
      return `<div class="${cls}"><div class="l">${left}</div><div class="r"><span class="n">${r.call}</span><span class="c">${right}</span></div></div>`;
    })
    .join("");
  const meta = [author ? t("pacenotes.print.by", { author }) : "", `${length} km`, t("pacenotes.print.calls", { count: rows.length })].filter(Boolean);
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${esc(notes.printName(paper))}</title><style>
@font-face { font-family: "Inter"; src: url("vendor/inter/InterVariable.woff2") format("woff2"); font-weight: 100 900; }
@font-face { font-family: "JetBrains Mono"; src: url("vendor/jetbrains-mono/JetBrainsMono-Regular.woff2") format("woff2"); font-weight: 400; }
@font-face { font-family: "JetBrains Mono"; src: url("vendor/jetbrains-mono/JetBrainsMono-Bold.woff2") format("woff2"); font-weight: 700; }
@font-face { font-family: "Barlow"; src: url("vendor/barlow/Barlow-Bold.ttf") format("truetype"); font-weight: 700; }
@page {
  size: ${paper}; margin: 22mm ${p.side} 16mm ${p.side};
  @top-right { content: "ACR Map Generator"; font: 600 8pt Inter, sans-serif; color: #555; }
  @bottom-left { content: ${cssText(title)}; font: 8pt Inter, sans-serif; color: #555; }
  @bottom-right { content: ${cssText(t("pacenotes.print.page"))} " " counter(page) " / " counter(pages); font: 8pt Inter, sans-serif; color: #555; }
}
* { box-sizing: border-box; }
html, body { margin: 0; background: #fff; color: #111; }
body { font: 700 ${p.call}/1.5 "JetBrains Mono", Consolas, monospace; }
.head { border-bottom: 2.5pt solid #111; padding-bottom: 2.5mm; margin-bottom: 7.5mm; break-after: avoid; }
.head h1 { font: 700 24pt/1.15 Barlow, Inter, sans-serif; margin: 0; }
.head .meta { font: 400 9pt/1.4 Inter, sans-serif; color: #444; }
.head .legend { font: 400 8pt/1.4 Inter, sans-serif; color: #555; margin-top: 1.5mm; }
.row { display: grid; grid-template-columns: ${p.left} 1fr; min-height: 15mm; border-top: 0.6pt dotted #888; break-inside: avoid; }
.row.km { border-top: 1.4pt solid #111; }
.row.flow { break-after: avoid; }
.row:last-child { border-bottom: 0.6pt dotted #888; }
.l { display: flex; align-items: center; justify-content: flex-end; position: relative; padding: 1.5mm 4mm 1.5mm 0; border-right: 1.2pt solid #111; }
.l .d { font-size: ${p.call}; line-height: 1.6; }
.l .k { font: 400 7.5pt/1.2 Inter, sans-serif; color: #777; position: absolute; right: 4mm; bottom: 1mm; }
.r { display: flex; align-items: center; position: relative; padding: 1.5mm 0 1.5mm 4mm; line-height: 1.6; word-spacing: -0.3em; }
.r .n { font: 400 11pt "JetBrains Mono", Consolas, monospace; color: #777; position: absolute; top: 1mm; right: 0; word-spacing: 0; }
.dist { margin-left: 0.9em; }
.memo { font: 400 10.5pt/1.45 Inter, sans-serif; white-space: pre-wrap; border-left: 2pt solid #111; padding: 0.5mm 0 0.5mm 3mm; margin-top: 2.5mm; }
</style></head><body>
<div class="head"><h1>${esc(title)}</h1>
<div class="meta">${esc(meta.join(" · "))}</div>
<div class="legend">${esc(t("pacenotes.print.legend"))}</div>${v.memo ? `<div class="memo">${esc(v.memo)}</div>` : ""}</div>
${body}
</body></html>`;
};

// the stage as the page names it: its code and its place ("SS1 Maaritsa küla"), else its label
const printStage = () => {
  const o = state.stage || {};
  return [o.code, o.place].filter(Boolean).join(" ") || o.label || "";
};

// the file name the dialog offers when saving a PDF: <location>-<stage>-a4, <location>-<stage>-<variant>-a4 for a variant
notes.printName = (paper) => {
  const f = state.file || {};
  const loc = (f.location && (f.location.name || f.location.id)) || "";
  const vt = notes.view && notes.view.variant;
  const variant = vt ? printSlug(vt.title) || printSlug(vt.name) : ""; // a title with no ASCII in it: the variant's id
  const parts = [printSlug(loc), printSlug(printStage()), variant, String(paper).toLowerCase()];
  return parts.filter(Boolean).join("-");
};

// the page in a hidden frame, then the system's print dialog on it
notes.print = async function (paper) {
  const v = notes.view;
  if (!state.stage || !v || !(v.calls || []).length) return setStatus(t("pacenotes.print.none"));
  const f = state.file || {};
  const html = notes.printHTML(v, {
    location: (f.location && (f.location.name || f.location.id)) || "",
    stage: printStage(),
    author: (f.author && f.author.name) || "",
    paper,
  });
  const old = document.getElementById("notes-print-frame");
  if (old) old.remove();
  const frame = el("iframe", { id: "notes-print-frame", title: "print", srcdoc: html });
  frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
  frame.onload = async () => {
    const w = frame.contentWindow;
    await w.document.fonts.ready;
    // the dialog's file name comes from the page's title: the frame's, and the app's while the dialog is open
    const was = document.title;
    document.title = notes.printName(paper);
    w.addEventListener("afterprint", () => (document.title = was), { once: true });
    w.focus();
    w.print();
    setTimeout(() => (document.title = was), 1000);
  };
  document.body.append(frame);
};

// the note before the stage: shown as the stage's pacenotes have it, unless it is being written
notes.showMemo = function () {
  const box = $("notes-memo");
  box.disabled = !(notes.view && notes.view.built);
  if (document.activeElement !== box) box.value = (notes.view && notes.view.memo) || "";
};

// kept like the calls' edits: in the draft until Save, the same for every version and variant; not a step of Ctrl+Z.
// With a variant shown, its edits go back as its own (the full stage's stay)
notes.setMemo = async function (text) {
  const o = state.stage,
    v = notes.view;
  if (!o || !v || text.trim() === (v.memo || "")) return;
  try {
    const nv = await api("set_pacenote_edits", o.label, notes.plain(v.edits), v.versions || null, v.rules, text, notes.variant || null);
    if (state.stage !== o) return;
    notes.view = nv;
    notes.showSaved();
    refreshStates();
  } catch (e) {
    reportError(e.message);
  }
};

window.addEventListener("pywebviewready", () => {
  const memo = $("notes-memo");
  memo.onchange = () => notes.setMemo(memo.value);
  const pick = $("notes-print-paper");
  pick.value = PRINT_PAPER[view.printPaper] ? view.printPaper : "A4";
  pick.onchange = () => {
    view.printPaper = pick.value;
    saveView();
  };
  $("notes-print").onclick = () => notes.print(pick.value);
});
