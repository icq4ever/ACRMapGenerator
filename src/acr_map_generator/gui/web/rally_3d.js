// Props' rally items changed in the 3D view (#420): the one clicked there is picked, with its card over the view;
// dragged over the ground, turned and removed as on the map, by the same changes (rally.change, rally.changeGroup). The
// map's tools for them are over the view too: what the next click puts is seen under the cursor, and a line's points
// are clicked on the ground; those of the line picked are dragged there. rally_edit3d.js has the mouse and the pieces;
// here is which item of the list each one is, and what is done to it.
// Loaded after rally_groups.js.
"use strict";

// the 3D view is over the map here, to look around (not driving): items are picked and changed in it
rally.in3d = () => state.stepNo === STEP.props && !!state.stage && !$("view3d").hidden && !!window.viewer3d && !window.viewer3d.state.drive.on;

// The pieces there were made by the server from a list (rally.show3d): the stage's items, and after them some of what
// the tool on is about to put (spares), seen under the cursor one at a time
const rally3d = {
  made: null, // what each of that list is an item of the stage's: as it was there, null a spare; or null: no pieces
  placed: [], // where the server put each: the same list, the spares too
  now: [], // each of them: its index in the list as it is now, null when it is gone or a spare
  spares: [], // [the places in the list of one's objects]: the next one's first, in the order of the tool's looks
  grabbed: null, // the one being dragged: {i, members, knob: one of its knobs alone, by: [lon, lat] from where it was, null: not moved yet}
  knobs: [], // the points of the line picked: {at: [lon, lat], k: which, bend: between that one and the one before, to bend it there}
  bent: new Set(), // those of the list whose points are not as the server had them: drawn as a line until it places them
};
const rallyPlace = (o) => o.at || o.line[0];
const rallyBearing = ({ line, heading = 0 }) => {
  if (!line) return heading;
  const [a, b] = [line[0], line.at(-1)];
  return (Math.atan2((b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180), b[1] - a[1]) * 180) / Math.PI;
};
const rallyMove = (a, b) => ({ from: rallyPlace(a), to: rallyPlace(b), turn: rallyBearing(b) - rallyBearing(a) });
// whether a line has other points than it had, not all of them moved as one (a group's are turned with it)
const rallyBent = (a, b) =>
  !!b.line && !b.group && (!a.line || a.line.length !== b.line.length || b.line.some((p, n) => p.some((v, c) => Math.abs(v - b.line[0][c] - a.line[n][c] + a.line[0][c]) > 5e-7)));
const rallyKnobs = (line) => [
  ...line.map((at, k) => ({ at, k, bend: false })),
  ...line.slice(1).map((p, k) => ({ at: [(p[0] + line[k][0]) / 2, (p[1] + line[k][1]) / 2], k: k + 1, bend: true })),
];
// which item each of the pieces' is now: the same one, or, in a list as long, the changed one in its place
rally3d.follow = function () {
  const same = (o) => JSON.stringify(Object.entries(o).sort(), (_, v) => (typeof v === "number" ? +v.toFixed(7) : v)); // as an undo brings it back
  const left = new Map();
  rally.data.objects.forEach((o, i) => {
    const key = same(o);
    if (left.has(key)) left.get(key).push(i);
    else left.set(key, [i]);
  });
  const now = this.made.map((o) => (o && (left.get(same(o)) || []).shift()) ?? null);
  if (this.made.filter(Boolean).length === rally.data.objects.length) {
    const taken = new Set(now);
    now.forEach((i, k) => i === null && this.made[k] && !taken.has(k) && (now[k] = k));
  }
  this.now = now;
};
// the members of the one dragged, where it is now
rally3d.dragged = function ({ members, knob, by }, objects) {
  const all = members.map((i) => objects[i]);
  return knob ? [{ ...all[0], line: all[0].line.toSpliced(knob.k, knob.bend ? 0 : 1, [knob.at[0] + by[0], knob.at[1] + by[1]]) }] : rally.movedGroup(all, ...by);
};
// the pieces where the list's items are, the one being turned or dragged as it is now, and the one picked marked; or what
// the next click puts, under the cursor
rally3d.show = function () {
  if (!this.made) return;
  const objects = rally.data.objects.slice();
  const [n, g, a] = [rally.nudging, this.grabbed, rally.adding];
  if (n && n.i === rally.hl) n.members.forEach((i, k) => (objects[i] = n.turned[k]));
  if (g && g.by) this.dragged(g, objects).forEach((o, k) => (objects[g.members[k]] = o));
  const places = new Map();
  this.bent.clear();
  this.now.forEach((i, k) => {
    if (i !== null && rallyBent(this.placed[k], objects[i])) this.bent.add(k);
    if (i === null || this.bent.has(k)) return places.set(k, null);
    const to = rallyMove(this.placed[k], objects[i]);
    if (to.turn || to.from[0] !== to.to[0] || to.from[1] !== to.to[1]) places.set(k, to);
  });
  const marked = (members) => {
    const o = members[0];
    return o.group ? rally.groupFrame(members) : o.line ? null : { at: o.at, heading: o.heading || 0 };
  };
  let [picked, frame] = [[], null];
  this.knobs = [];
  if (rally.hl !== null && objects[rally.hl]) {
    const members = rally.members(rally.hl);
    picked = this.now.flatMap((i, k) => (members.includes(i) && !this.bent.has(k) ? [k] : []));
    frame = marked(members.map((i) => objects[i]));
    const { line, group } = objects[rally.hl];
    if (line && !group) this.knobs = rallyKnobs(line).filter((n) => !n.bend || !(g && g.by)); // dragged: its points alone
  } else if (rally.placing() && a.at && this.spares.length) {
    const there = terrain.at(a.at);
    if (there.away <= RALLY_REACH) {
      picked = this.spares[0];
      const next = rally.nextAt(a.at, there);
      picked.forEach((k, j) => places.set(k, rallyMove(this.placed[k], next[j])));
      frame = marked(next);
    }
  }
  // a line being clicked, and those the server has not made yet, or not with these points
  const drawn = new Set(this.now.filter((_, k) => !this.bent.has(k)));
  const lines = objects.filter((o, i) => o.line && !drawn.has(i)).map((o) => ({ pts: o.line, color: rally.lineColor(o) }));
  if (a && a.pts && a.pts.length) lines.push({ pts: a.at ? [...a.pts, [a.at.lng, a.at.lat]] : a.pts, color: rally.lineColor(a), dots: a.pts.length });
  window.viewer3d.arrangeRally(places, picked, frame, lines, this.knobs);
};
// the list as it is, until the server has placed it (rally.show3d)
rally.draw3d = function () {
  if (!rally3d.made || !rally.data || rally.label !== state.stage.label) return;
  rally3d.follow();
  const g = rally3d.grabbed;
  if (g && !g.members.includes(rally.hl)) rally3d.grabbed = null; // removed or undone while it was dragged
  rally3d.show();
};
// what the server is to make beside the stage's items: one of each look the tool has ready, on the road (the page moves
// them from there), in the middle of the stage or of the variant shown; [[its objects], ...]
rally3d.toMake = function () {
  if (!rally.in3d() || !rally.placing()) return [];
  const L_ = terrain.view.line;
  const on = L_.m.flatMap((m, i) => (variants.inside(L_, m) ? [i] : []));
  const at = L.latLng(terrain.pointAt(on[on.length >> 1] ?? 0).toReversed());
  const there = terrain.at(at);
  return rally.adding.looks.map((look) => rally.nextAt(at, there, look));
};
// the tool, or what it puts, is another
rally3d.remake = function () {
  this.spares = [];
  if (rally.in3d()) rally.show3d();
};
// the next one's pieces are these objects' from now on
rally3d.take = function (objects) {
  (this.spares.shift() || []).forEach((k, j) => (this.made[k] = objects[j]));
};
// the 3D view came over the map or went (build.js set3d), or drives: the card and the tools go along, and the one picked
// stays so
rally.place3d = function () {
  const on = rally.in3d();
  if (on === !!rally3d.home) return;
  if (on) {
    if (planting.hl !== null) rally.closeCard(); // trees are changed on the map
    rally3d.home = [rally.box, $("tools-props")].map((e) => [e, e.parentNode, e.nextSibling]);
    $("view3d").append(rally.box);
    $("v3-tools").append($("tools-props"));
  } else {
    terrain.cancelAdd(true);
    for (const [e, parent, next] of rally3d.home) parent.insertBefore(e, next);
    rally3d.home = null;
  }
  rally.draw();
  if (rally.hl !== null && (on || rally.here())) rally.card(rally.hl); // it has a little less in 3D
};

// what the 3D view's mouse does (rally_edit3d.js); an item is there its number in the list the pieces were made from
rally.view3d = {
  on: () => rally.in3d() && rally.on(),
  drawn(rs) {
    const spares = rs ? rs.spares : [];
    let k = rs && rs.objects ? rs.objects.length : 0;
    Object.assign(rally3d, {
      made: rs && rs.objects && [...rs.objects, ...spares.flat().map(() => null)],
      placed: rs && rs.objects ? [...rs.objects, ...spares.flat()] : [],
      spares: spares.map((objects) => objects.map(() => k++)),
    });
    if (rally.in3d()) rally.draw3d();
  },
  has: (k) => (rally3d.now[k] ?? null) !== null && !rally3d.bent.has(k),
  name(k) {
    const o = rally.data.objects[rally3d.now[k]];
    return o ? RALLY[o.group ? GROUP_KIND : o.kind].name : "";
  },
  pick(k) {
    terrain.cancelAdd(true); // a click on one picks it with a tool on too, as on the map
    if (k === null) return rally.closeCard();
    const i = rally3d.now[k];
    rally.pick(i);
    const o = rally.data.objects[i];
    setStatus(t(o.line && !o.group ? "props.status.linePicked3d" : "props.status.picked3d", { name: this.name(k) }));
  },
  // the tool on: {last: the last point clicked of its line, [lon, lat], or null; line: it is one of points}, or null
  tool: () => rally.adding && { line: !!rally.adding.pts, last: rally.adding.pts?.at(-1) || null },
  // the cursor is over this place, or (null) none a click would put something at
  over(at) {
    rally.adding.at = at && L.latLng(at[1], at[0]);
    rally3d.show();
  },
  // away: px from the last point of its line
  put: ([lon, lat], away) => rally.addAt(L.latLng(lat, lon), away < ADD_AGAIN),
  // what a knob of the line picked (rally3d.knobs) is for
  knobName({ bend }) {
    return t(bend ? "props.map.lineBend" : rally.data.objects[rally.hl].line.length > 2 ? "props.map.linePoint" : "props.map.lineEnd");
  },
  // where the one about to be dragged stands; knob: that one of the line picked, alone
  grab(k, knob = null) {
    rally.settle(); // a turn shown only
    const i = knob ? rally.hl : rally3d.now[k];
    rally3d.grabbed = { i, members: rally.members(i), knob, by: null };
    return rallyPlace(rally.data.objects[i]);
  },
  // a point of the line picked taken out
  unbend({ k, bend }) {
    if (!bend) rally.removePoint(rally.hl, k);
  },
  drag([lon, lat]) {
    const g = rally3d.grabbed;
    if (terrain.at(L.latLng(lat, lon)).away > RALLY_REACH) return setStatus(t("props.status.tooFar")); // it stays there
    const [x, y] = g.knob ? g.knob.at : rallyPlace(rally.data.objects[g.i]);
    g.by = [lon - x, lat - y];
    rally3d.show();
  },
  drop(keep) {
    rally.settle(); // turned while it was dragged
    const g = rally3d.grabbed;
    const { i, members, knob, by } = g;
    rally3d.grabbed = null;
    if (!keep || !by) return rally.draw3d();
    if (knob) return rally.movePoint(i, knob.k, L.latLng(knob.at[1] + by[1], knob.at[0] + by[0]), knob.bend);
    const objects = rally3d.dragged(g, rally.data.objects);
    if (rally.data.objects[i].group) return rally.changeGroup(members, objects, "props.did.moved");
    rally.change((a) => (a[i] = objects[0]), t("props.did.moved", { name: RALLY[objects[0].kind].name }));
  },
};
