// The words of an install job and of what the builder needs, in 8 · Install (install.js) and in ACRMG Hub (hub.js).
"use strict";

// a job's words, by its kind and how far it is: install.job.<kind>.running / .done / .failed / .cancelled
const INST_KINDS = ["install", "uninstall", "check", "mappings", "extract", "play"];
function jobWords(kind) {
  const of = INST_KINDS.includes(kind) ? `install.job.${kind}` : null;
  return ["running", "done", "failed", "cancelled"].map((w) => (of ? t(`${of}.${w}`) : w === "running" ? kind : t(`install.job.${w}`)));
}
// the requirements' titles the app translates, by key (install/needs.py); the others are names (the game, PowerShell 7,
// .NET SDK 10, Rust, retoc, acr-mappings...), shown as the app gives them
const REQ_TITLES = ["work", "usmap", "legacy", "state", "closed", "preparing", "remote", "version", "remote_error", "remote_files"];
// a requirement's detail: a path, or a few fixed words (install/needs.py), these in the language chosen
function reqDetail(d) {
  const fixed = {
    "not found": "install.req.notFound",
    "not found: choose its folder in Settings": "install.req.game.notFound",
    "Assetto Corsa Rally is running": "install.req.closed.running",
    "the builder's work folder is not chosen: choose one on the game's drive in Settings": "install.req.work.notChosen", // install/folders.py
  };
  if (fixed[d]) return t(fixed[d]);
  // the work folder's other problems (install/folders.py work_problem): a path in fixed words
  const inApp = " is in the app's own folder, which is read only: choose another one on the game's drive";
  if (d.endsWith(inApp)) return t("install.req.work.inApp", { path: d.slice(0, -inApp.length) });
  const characters = " has a character in its path that the builder cannot use (one of , ; [ ]): choose another one on the game's drive";
  if (d.endsWith(characters)) return t("install.req.work.characters", { path: d.slice(0, -characters.length) });
  const otherDrive = [" is not on the game's drive (", "): the builder hard-links the game's files"];
  const at = d.indexOf(otherDrive[0]);
  if (at > 0 && d.endsWith(otherDrive[1])) return t("install.req.work.otherDrive", { path: d.slice(0, at), game: d.slice(at + otherDrive[0].length, -otherDrive[1].length) });
  const noRun = " does not run"; // a tool that is there (install/needs.py _tool)
  if (d.endsWith(noRun)) return t("install.req.doesNotRun", { path: d.slice(0, -noRun.length) });
  const note = "; reading them starts the game and closes it";
  if (!d.endsWith(note)) return d;
  let head = d.slice(0, -note.length);
  if (head === "none for this game build") head = t("install.req.usmap.none");
  else if (head.endsWith(" (not validated)")) head = t("install.req.usmap.notValidated", { path: head.slice(0, -" (not validated)".length) });
  return head + t("install.req.usmap.note");
}
function reqTitle(q) {
  return REQ_TITLES.includes(q.key) ? t(`install.req.${q.key}`) : q.title;
}
