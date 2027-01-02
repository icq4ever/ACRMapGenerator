"""The page's keys, its dialogs and the texts they show: what a key does belongs to what has the focus."""

from browser_page import use

# a key as the browser sends it, to what has the focus; true when the page leaves it to the browser. A key made by a
# script presses nothing by itself: the browser does it to a real one that is left to it.
SEND = """
  const send = (type, key, more = {}) =>
    (document.activeElement || document.body).dispatchEvent(new KeyboardEvent(type, { key, bubbles: true, cancelable: true, ...more }));
  const space = () => [send("keydown", " "), send("keyup", " ")];
  const mouse = (e) => e.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
"""


def test_space_presses_what_the_keyboard_reached(tmp_path):
    button, box, clicked, in_dialog, on_map = use(
        tmp_path,
        SEND
        + """
  await openProject("A"); await pickStage("SS1");
  const check = Object.assign(document.createElement("input"), { type: "checkbox" });
  $("settings").after(check);
  send("keydown", "Tab");
  $("settings").focus(); const button = space();
  check.focus(); const box = space();
  mouse($("settings")); $("settings").focus(); const clicked = space(); // as after the dialog it opened
  $("about-dialog").showModal(); document.querySelector("#about-dialog button").focus(); const inDialog = space();
  $("about-dialog").close();
  document.activeElement.blur();
  const shown = () => map.hasLayer(layers.route);
  const before = shown(); send("keydown", " "); const held = shown(); send("keyup", " ");
  return [button, box, clicked, inDialog, [before, held, shown()]];""",
    )
    assert button == box == in_dialog == [True, True]
    assert clicked == [False, False]  # the map's key, as before
    assert on_map == [True, False, True]


def test_the_maps_keys_rest_behind_a_dialog(tmp_path):
    lat, edit, step, saves, left, window_keys, after = use(
        tmp_path,
        SEND
        + """
  await openProject("A"); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] = 42.7; }); await wait(200);
  const lat = () => app.projects.A.stages[0].trace[0][1];
  const windowKeys = [];
  addEventListener("keydown", (e) => windowKeys.push(e.key)); // as terrain.js, rally.js and planting.js listen
  $("about-dialog").showModal();
  const left = [send("keydown", "F5"), send("keydown", "r", { ctrlKey: true }), send("keydown", "s", { ctrlKey: true }),
    send("keydown", "Escape"), send("keydown", "Tab"), send("keydown", "Enter")];
  send("keydown", "e"); send("keydown", "4", { ctrlKey: true }); send("keydown", "z", { ctrlKey: true });
  await wait(300);
  const behind = [lat(), !!state.edit, state.stepNo, app.calls.filter((c) => c[0] === "save").length, left, [...windowKeys]];
  $("about-dialog").close();
  document.activeElement.blur();
  send("keydown", "z", { ctrlKey: true }); await wait(300);
  return [...behind, lat()];""",
    )
    assert [lat, edit, step, saves] == [42.7, False, 1, 0]
    assert window_keys == ["F5", "r"]
    assert left == [False, False, False, True, True, True]  # no reload, no "save page"; the dialog's own keys are left
    assert after == 42  # closed: the map's again


def test_undo_in_menu_and_install_leaves_the_route(tmp_path):
    got = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] = 42.7; }); await wait(200);
  const lat = () => app.projects.A.stages[0].trace[0][1];
  const at = [];
  let edges = 0; // the edges' tool stays on when Route is left
  edgeEdit.undo = () => (edges += 1);
  for (const step of [STEP.menu, STEP.install, STEP.route]) {
    state.stepNo = step; // the step alone: its panel needs more than the stand-in has
    if (step !== STEP.route) { edgeEdit.on = true; await pressKey("z", { ctrlKey: true }); edgeEdit.on = false; }
    await pressKey("z", { ctrlKey: true });
    at.push(lat());
  }
  return [at, edges];""",
    )
    assert got == [[42.7, 42.7, 42], 0]


def test_moving_the_start_or_a_surface_in_build_ends_the_redo(tmp_path):
    start, surface = use(
        tmp_path,
        """
  for (const f of ["drawPins", "renderBuilt", "loadSidePreview"]) window[f] = () => {};
  build.select = async (o) => { state.stage = o; markSelected(); };
  await openProject("A"); await pickStage("SS1"); setStep(STEP.build); await wait(200);
  window.loadBuilt = async () => {};
  along.text = () => "";
  build.view = {};
  const stage = app.projects.A.stages[0];
  // as the app reads the names
  app.answers.set_marks = (label, marks) => {
    stage.marks = marks.map((m) => ({ ...m, timing: m.name === "Start" ? "start" : null, surface: m.name === "Gravel" ? "Gravel" : null }));
    return { edited: true };
  };
  const out = [];
  for (const move of [(to) => moveStart(state.stage, { lat: to, lon: 9, m: 0 }), (to) => changeSurfaceMark(state.stage, 0, { lat: to, lon: 9, m: 0 })]) {
    if (out.length) app.answers.set_marks("SS1", [{ name: "Gravel", lat: 42, lon: 9 }]), await refreshOutline(state.stage);
    await move(43); await pressKey("z", { ctrlKey: true });
    await move(44); await pressKey("y", { ctrlKey: true });
    out.push(stage.marks.map((m) => m.lat));
  }
  return out;""",
    )
    assert start == surface == [44]


def test_the_welcome_card_closed_with_esc_has_been_seen(tmp_path):
    waits, asked, seen = use(
        tmp_path,
        """
  app.answers.welcome = () => ({ version: "1" });
  const esc = () => $("welcome-dialog").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  app.calls = [];
  const calls = () => app.calls.filter((c) => c[0] === "welcome_seen").length;
  await showWelcome(() => () => {});
  const before = calls();
  const waits = [esc()]; // kept from the browser during the countdown, left to it after
  await wait(6000); waits.push(esc());
  closeDialog("welcome-dialog"); // as Esc does: not with the button
  await welcomeClosed;
  return [waits, before, calls()];""",
    )
    assert waits == [False, True]
    assert [asked, seen] == [0, 1]


def test_the_lidar_download_in_the_language_chosen(tmp_path):
    none, size, korean, asked = use(
        tmp_path,
        """
  app.answers.settings = () => ({ language: "fr", view3d: {}, remote: { on: false, name: null, where: "" } });
  app.answers.remote_copies = () => ({ apps: [], copies: [] });
  app.answers.scenery = () => ({ data: { lidar: 5e6 } });
  let asked = "";
  window.confirm = (text) => ((asked = text), false);
  await setLanguage("fr");
  const line = () => $("st-lidar").textContent;
  await state.showSettings(); await wait(200); const none = line();
  await openProject("A");
  await state.showSettings(); await wait(200); const size = line();
  $("st-lidar-delete").onclick();
  await setLanguage("ko");
  return [none, size, line(), asked];""",
    )
    assert none == "Aucun projet ouvert."
    assert size.endswith("sur ce PC") and "{{" not in size
    assert korean.startswith("이 PC에")  # changed in Settings itself: at once
    assert asked.startswith("Supprimer le téléchargement LiDAR") and "{{" not in asked


def test_the_canopy_legend_names_the_road_once(tmp_path):
    rows = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  for (const f of ["drawJunctions", "drawRoad"]) window[f] = () => {};
  app.answers.canopy_view = () => ({ exists: true, tiles: [], res: 1, buffer_m: 50, show_m: 1, tree_m: 3, full_m: 15 });
  state.stepNo = STEP.build; build.show = "canopy";
  await drawCanopy({ built: false });
  return legendRows.map((r) => r.textContent).filter((text) => text);""",
    )
    assert len(rows) == len(set(rows)) == 8
