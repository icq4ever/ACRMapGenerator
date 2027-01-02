"""The card of a bridge's barrier on the Props map (gui/web/terrain.js, terrain.gap), run on a stand-in for the page."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

TERRAIN = Path(__file__).parent.parent / "src" / "acr_map_generator" / "gui" / "web" / "terrain.js"

PAGE = """
const document = { activeElement: null };
const el = (tag, props = {}, ...children) => ({ tag, ...props, children, focus() { document.activeElement = this; } });
const inside = (e) => (e && e.children ? [e, ...e.children.flatMap(inside)] : []);
const box = {
  children: [],
  replaceChildren(...c) { if (inside(this).includes(document.activeElement)) document.activeElement = null; this.children = c; },
  querySelectorAll() { return inside(this).filter((e) => e.tag === "button" || e.tag === "input"); },
};
const t = (key) => key, along = { text: () => "" }, boxOn = () => true, rally = { closeCard() {} };
const ROADSIDE = { guardrail: { name: "g" }, railing: { name: "r" }, parapet: { name: "p" } }, TAPE_COLORS = {};
const state = { stage: "A" };
const run = (side, more) => ({ kind: "railing", side, from_m: 100, to_m: 130, ...more });
const saved = [];
const terrain = {
  view: { bridges: [[100, 130]], line: {}, runs: [run("left"), run("right")] },
  here: () => true, sideName: (s) => s, colour: () => "", renderList() {}, draw() { terrain.gap.check(); },
  render: () => terrain.draw(), markUnsaved() {}, undo: {}, runs: () => JSON.parse(JSON.stringify(terrain.view.runs)),
};
const setStatus = () => {}, shown = (s) => s, confirm = () => true, failed = [], reportError = (m) => failed.push(m);
async function api(name, label, runs) {
  await new Promise((done) => setTimeout(done, 5));
  if (api.down) throw new Error("down");
  saved.push(runs);
  return { ...terrain.view, runs };
}
%s
terrain.gap.box = box;
const all = () => inside(box);
const find = (test) => all().find(test);
const both = () => find((e) => e.tag === "label");
const height = () => find((e) => e.type === "range");
const slide = (v) => { const r = height(); r.value = v; r.oninput(); return r.onchange(); };
(async () => { %s })();
"""


def _run(script):
    node = shutil.which("node")
    if node is None:
        pytest.skip("no Node.js to run the page's code in")
    text = TERRAIN.read_text(encoding="utf-8")
    card = text[text.index("terrain.save = ") : text.index("terrain.undoLast = ")]
    card += text[text.index("const BARRIERS = ") : text.index("const GapCard = ")]
    out = subprocess.run(
        [node, "-"], input=PAGE % (card, script), capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_both_sides_are_offered_on_a_bridge_only():
    got = _run("""
      terrain.gap.open(0);
      const on = both().hidden;
      await slide(1.2);
      const two = saved.pop().map((r) => r.height_m);
      terrain.view = { ...terrain.view, bridges: [[300, 400]], runs: [run("left"), run("right")] };
      terrain.gap.open(0);
      const off = both().hidden;
      await slide(1.2);
      console.log(JSON.stringify([on, two, off, saved.pop().map((r) => r.height_m ?? null)]));
    """)
    assert got == [False, [1.2, 1.2], True, [1.2, None]]


def test_a_second_change_keeps_the_first_and_the_slider_its_focus():
    got = _run("""
      terrain.gap.open(0);
      height().focus();
      slide(1.2);
      await find((e) => e.textContent === "terrain.barrier.color.green" || e.title === "terrain.barrier.color.green").onclick();
      height().focus();
      await slide(1.3);
      const r = saved.pop()[0];
      console.log(JSON.stringify([r.height_m, r.color, document.activeElement === height(), height().value]));
    """)
    assert got == [1.3, "green", True, 1.3]


def test_the_card_is_not_redrawn_while_its_slider_is_held():
    got = _run("""
      terrain.gap.open(0);
      const r = height();
      r.value = 1.4;
      r.oninput();
      terrain.draw();
      console.log(JSON.stringify([height() === r, height().value]));
    """)
    assert got == [True, 1.4]


def test_a_run_removed_while_the_card_still_saves_stays_removed():
    got = _run("""
      terrain.gap.open(0);
      for (const v of [1.1, 1.15, 1.2]) slide(v);
      terrain.remove(1);
      terrain.remove(1); // clicked twice
      await terrain.changes;
      const left = terrain.view.runs.map((r) => [r.side, r.height_m]);
      api.down = true;
      terrain.gap.open(0);
      await slide(0.7);
      api.down = false;
      await slide(0.8);
      console.log(JSON.stringify([left, failed, terrain.changing, terrain.view.runs[0].height_m, height().value]));
    """)
    assert got == [[["left", 1.2]], ["down"], 0, 0.8, 0.8]
