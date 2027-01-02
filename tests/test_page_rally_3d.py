"""Props' rally items put in the 3D view (rally_3d.js): what its mouse does, with a stand-in for viewer3d.js."""

from browser_page import use

# the 3D view over Props, with a stage of one cone; drawn(): the pieces are the server's for the list as it is; shown: the
# last arrangeRally
VIEW = """
  await openProject("A"); await pickStage("SS1");
  const lon = Array.from({ length: 12 }, (_, i) => 9 + i * 0.0002), lat = lon.map(() => 42);
  let shown = null, over3d = true;
  window.viewer3d = { arrangeRally: (...a) => (shown = a), setBox: () => {}, state: { drive: {} } };
  Object.assign(rally, { in3d: () => over3d, show: () => rally.draw3d(), show3d: () => {}, render: () => {}, here: () => false });
  terrain.view = { built: true, line: { lon, lat, m: lon.map((_, i) => i * 16.5) } };
  rally.label = state.stage.label;
  rally.data = { config: { enabled: true }, objects: [{ kind: "cone", at: [9, 42], heading: 0 }], groups: {}, models: {}, notes: [] };
  const drawn = () => rally.view3d.drawn({ objects: rally.data.objects, spares: rally3d.toMake() });
  const mouse = [9.001, 42.00001];
  drawn();
"""


def test_a_click_puts_what_is_under_the_cursor(tmp_path):
    waits, ghost, put, next_one, other = use(
        tmp_path,
        VIEW
        + """
  rally.startAdd("cone");
  rally.view3d.over(mouse);
  const waits = shown[1]; // no pieces for it yet
  drawn();
  const ghost = [shown[1], shown[0].get(1).to, shown[0].get(2), shown[0].get(3)];
  rally.view3d.put(mouse, Infinity);
  const put = [rally.data.objects.length, rally.data.objects[1].at, rally3d.now, shown[1]]; // at once, in the spare's pieces
  rally.view3d.over([9.0012, 42]);
  const next = shown[1];
  rally.startAdd("stop"); // what was ready was of the other tool
  rally.view3d.over(mouse);
  return [waits, ghost, put, next, [rally3d.spares, shown[1], rally3d.now]];""",
    )
    assert waits == []
    assert ghost == [[1], [9.001, 42.00001], None, None]  # one of the three; the others wait unseen
    assert put == [2, [9.001, 42.00001], [0, 1, None, None], []]
    assert next_one == [2]
    assert other == [[], [], [0, 1, None, None]]


def test_a_line_is_clicked_and_ends_on_its_last_point(tmp_path):
    clicked, busy, done = use(
        tmp_path,
        VIEW
        + """
  rally.startAdd("tape");
  drawn();
  rally.view3d.put([9.0002, 42], Infinity);
  rally.view3d.put([9.0004, 42], 50);
  rally.view3d.over([9.0006, 42]);
  const clicked = [rally.view3d.tool(), shown[3].map((l) => [l.pts.length, l.dots])];
  rally.busy++; // an undo on its way
  rally.view3d.put([9.0004, 42], 2);
  const busy = [rally.adding.pts.length, rally.data.objects.length];
  rally.busy--;
  rally.view3d.put([9.0004, 42], 2);
  return [clicked, busy, [rally.adding.pts.length, rally.data.objects[1].line, shown[3].map((l) => [l.pts.length, !!l.dots])]];""",
    )
    assert clicked == [{"line": True, "last": [9.0004, 42]}, [[3, 2]]]  # on to the cursor
    assert busy == [2, 1]  # its points stay
    assert done == [0, [[9.0002, 42], [9.0004, 42]], [[2, False]]]  # seen until the server has made it


def test_the_points_of_a_line_picked_are_dragged(tmp_path):
    knobs, dragging, back, bent, moved, out, whole, undoing = use(
        tmp_path,
        VIEW
        + """
  rally.data.objects.push({ kind: "tape", line: [[9.0002, 42], [9.0006, 42]] });
  drawn();
  const V = rally.view3d, near = (l) => l.map((p) => p.map((v) => +v.toFixed(6)));
  const line = () => near(rally.data.objects[1].line), ks = () => shown[4].map((n) => [+n.at[0].toFixed(6), n.k, n.bend]);
  V.pick(1);
  const knobs = [ks(), shown[1]];
  const grab = (n) => V.grab(1, rally3d.knobs[n]);
  grab(2);
  V.drag([9.0004, 42.0001]);
  const dragging = [shown[0].get(1), shown[1], shown[3].map((l) => near(l.pts)), ks().length, V.has(1), line().length];
  V.drop(false);
  const back = [shown[1], shown[3].length, ks().length, line().length];
  grab(2);
  V.drag([9.0004, 42.0001]);
  V.drop(true);
  const bent = [line(), shown[1], shown[3].length, ks().length]; // the server has not placed it yet
  drawn();
  grab(0);
  V.drag([9.0003, 42]);
  V.drop(true);
  const moved = [line()[0], shown[3].length];
  drawn();
  V.unbend(rally3d.knobs[4]); // between two: nothing to take out
  V.unbend(rally3d.knobs[1]);
  const out = [line(), shown[3].length];
  drawn();
  V.unbend(rally3d.knobs[0]); // the last two stay
  V.grab(1);
  V.drag([9.0004, 42.0001]);
  const whole = [near([shown[0].get(1).to])[0], shown[1], shown[3].length, line().length];
  V.drop(false);
  const some = ks().length;
  rally.undo(null); // on its way: nothing is picked
  return [knobs, dragging, back, bent, moved, out, whole, [some, ks().length, rally.hl]];""",
    )
    a, mid, b = [9.0002, 42], [9.0004, 42.0001], [9.0006, 42]
    assert knobs == [[[9.0002, 0, False], [9.0006, 1, False], [9.0004, 1, True]], [1]]
    assert dragging == [None, [], [[a, mid, b]], 3, False, 2]  # its pieces give way to the line as it would be
    assert back == [[1], 0, 3, 2]
    assert bent == [[a, mid, b], [], 1, 5]
    assert moved == [[9.0003, 42], 1]
    assert out == [[[9.0003, 42], b], 1]
    assert whole == [[9.0004, 42.0001], [1], 0, 2]  # moved as one: its own pieces
    assert undoing == [3, 0, None]


def test_a_view_that_cannot_be_made_again_is_kept(tmp_path):
    first, kept, later, lost = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  const sent = [];
  window.viewer3d = { arrangeRally: () => {}, setBox: () => {}, state: { drive: {}, rally: null }, setRally: (_, drive, rs) => sent.push(rs && rs.objects.length) };
  Object.assign(rally, { in3d: () => true, show: () => {}, here: () => false });
  const objects = [{ kind: "cone", at: [9, 42], heading: 0 }];
  rally.label = state.stage.label;
  rally.data = { config: { enabled: true }, objects, groups: {}, models: {}, notes: [] };
  state.stepNo = STEP.props;
  $("view3d").hidden = false;
  const fails = () => { throw new Error("made to fail"); };
  app.answers.rally_scene = fails;
  await rally.show3d();
  const first = sent.splice(0); // nothing of it there yet: the last build's
  viewer3d.state.rally = {};
  await rally.show3d();
  const kept = sent.splice(0);
  app.answers.rally_scene = () => ({ exists: true, items: {} });
  await rally.show3d();
  const later = sent.splice(0);
  rally.hl = 0;
  app.answers.rally_view = fails;
  await rally.load(state.stage);
  return [first, kept, later, [rally.data.objects.length, rally.hl]];""",
    )
    assert (first, kept, later) == ([None], [], [1])
    assert lost == [0, None]  # the one picked is not in a list that could not be read
