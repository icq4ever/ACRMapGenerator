// The rally items picked and moved in the 3D view (viewer3d.js, over 3 · Props): what the mouse does there, and how the
// pieces show until the server has placed them again. Which item a piece is of comes with the pieces (`items`,
// builds/rally_draft.py), as its number in the list they were made from; what a pick or a move is, rally_3d.js says
// (rally.view3d). A click picks one; the one picked is dragged over the ground, or a point of it when it is a line (the
// right button takes one out); any other drag turns the view as always.
// With a tool on, a click puts one where the cursor is, or a point of a line.
import * as THREE from "three";
import { heightAt } from "./ground_rays.js";

const NEAR = 8; // px: a click this near a piece is on it (a sign far away is a few pixels, a tape a line)
const KNOB = 10; // px: as near a point of the line picked
const SLACK = 4; // px: a mouse moved less than this did not drag
const HULL = 0.06; // m: how far the glow stands out of the pieces picked
const RING = 18; // px: the ring's radius at least, however far away
const GLOW = 0xffd400; // as on the map

// v3: viewer3d.js's state; wake: draw again; rayAt: a ray from the camera through a place on the screen
export function rallyEdit(v3, wake, rayAt) {
  const canvas = v3.renderer.domElement;
  const page = () => (typeof rally === "undefined" ? null : rally.view3d);
  let day = null, // the group of pieces, their `items` and `lonlat` in its userData.rs
    pieces = new Map(), // item -> [{mesh, i, at: its matrix as placed, now: as it is, by: from one to the other}]
    places = new Map(), // items not where the pieces were placed: {from, to: [lon, lat], turn: degrees}, or null: gone
    picked = [], // items
    knobs = [], // the points of the line picked, as rally3d.knobs, and where they are seen: {knob, p}
    frame = null, // where the ring goes: {at: [lon, lat], heading}
    drag = null,
    down = null; // where the button went down, and whether it dragged one
  const marks = new THREE.Group(), // the glow, the ring and the lines below
    glows = new THREE.Group();
  marks.visible = false;
  marks.add(glows);
  v3.scene.add(marks);
  const models = () => v3.sets.rallyNow.models; // the game's, drawn in place of the pieces near the camera (gameModels)
  const on = () => !!(day && day.visible && !v3.drive.on && page() && page().on());

  // --- places: longitude and latitude (the stage file's) and x, z (the view's), by the server's sums ---
  // of the terms u^i v^j: both, and how they grow along u and v
  function sums({ lon, lat }, u, v) {
    const out = [0, 0, 0, 0, 0, 0];
    let k = 0;
    for (let i = 0; i < 4; i++)
      for (let j = 0; j < 4 - i; j++, k++) {
        const term = u ** i * v ** j,
          du = i ? i * u ** (i - 1) * v ** j : 0,
          dv = j ? j * u ** i * v ** (j - 1) : 0;
        [lon[k], lat[k]].forEach((c, n) => {
          out[n] += c * term;
          out[2 + n] += c * du;
          out[4 + n] += c * dv;
        });
      }
    return out;
  }
  function lonlat(p) {
    const f = day.userData.rs.lonlat;
    return sums(f, (p.x - f.middle[0]) / f.half, (p.z - f.middle[1]) / f.half).slice(0, 2);
  }
  function xz([lon, lat]) {
    const f = day.userData.rs.lonlat;
    let u = 0,
      v = 0;
    for (let n = 0; n < 4; n++) {
      // nearly straight: each step is far nearer than the last
      const [x, y, xu, yu, xv, yv] = sums(f, u, v);
      const det = xu * yv - xv * yu;
      u += ((lon - x) * yv - (lat - y) * xv) / det;
      v += ((lat - y) * xu - (lon - x) * yu) / det;
    }
    return new THREE.Vector3(f.middle[0] + u * f.half, 0, f.middle[1] + v * f.half);
  }

  // --- the ground ---
  const terrain3d = () => v3.root && v3.root.getObjectByName("ground");
  const ground = (ray) => {
    const g = terrain3d();
    return g ? ray.intersectObject(g, true)[0] : undefined;
  };
  // the height there, the one nearest to `near`; null: off it
  function height(p, near) {
    const g = terrain3d();
    return g ? heightAt(g, p.x, p.z, near) : null;
  }

  // --- the pieces where the items are now ---
  const m = new THREE.Matrix4(),
    turned = new THREE.Matrix4(),
    away = new THREE.Matrix4();
  // next: where the items are (places); items: those picked; where: what the ring is for; lines, points: trace's
  function arrange(next, items, where, lines, points) {
    picked = items.filter((k) => pieces.has(k)); // one far from the road is not built
    frame = where;
    if (!picked.length && !points.length) drag = null; // removed or undone while it was dragged
    if (!day) return;
    trace(lines, points);
    for (const k of new Set([...places.keys(), ...next.keys()])) {
      const place = next.get(k),
        mine = pieces.get(k) || [];
      if (!mine.length || (place === null && places.get(k) === null)) continue; // none, or gone already
      if (place) {
        const p = xz(place.from),
          q = xz(place.to),
          y0 = mine[0].at.elements[13];
        const was = height(p, y0),
          is = was === null ? null : height(q, was);
        turned.makeRotationY((-place.turn * Math.PI) / 180);
        away.makeTranslation(-p.x, 0, -p.z);
        m.makeTranslation(q.x, is === null ? 0 : is - was, q.z).multiply(turned).multiply(away);
      } else if (place === null) m.makeScale(0, 0, 0);
      else m.identity();
      for (const piece of mine) {
        piece.now.multiplyMatrices(piece.by.copy(m), piece.at);
        put(piece);
      }
    }
    places = next;
    v3.rallyDrawn++; // their shadows too
    glow();
  }
  // a piece drawn where it is now, and the game's model that stands for it
  const ball = new THREE.Sphere();
  function put({ mesh, i, now, by }) {
    mesh.boundingSphere.union(ball.copy(mesh.geometry.boundingSphere).applyMatrix4(now));
    if (models()?.move(mesh, i, now, by)) return;
    mesh.setMatrixAt(i, now);
    mesh.instanceMatrix.needsUpdate = true;
  }
  // the game's models came, where the pieces were placed, or went
  function modelled() {
    for (const mesh of models()?.group.children || []) mesh.renderOrder = 4; // as the pieces'
    for (const k of places.keys()) (pieces.get(k) || []).forEach(put);
    glow();
  }

  // --- lines with no pieces yet: a band on the ground and one as high as a tape, and a dot at each point clicked ---
  // and the points of the line picked, a fainter one between each two
  const traced = new THREE.Group();
  marks.add(traced);
  const STEP_M = 2, // how often it is put on the ground
    MOST = 60; // times from a point to the next
  // kept: one thrown away and made again at each move is compiled each time
  const dot = (size, opacity = 1) => new THREE.PointsMaterial({ color: GLOW, size, sizeAttenuation: false, depthTest: false, transparent: true, opacity, fog: false });
  const [dotted, point, between] = [dot(9), dot(13), dot(10, 0.6)],
    bands = new Map(); // color -> its material
  function band(color) {
    if (!bands.has(color)) bands.set(color, new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide, transparent: true, opacity: 0.5, fog: false }));
    return bands.get(color);
  }
  function trace(lines, points) {
    for (const o of traced.children) o.geometry.dispose();
    traced.clear();
    let y = 0;
    const on = (p) => p.setY((y = height(p, y) ?? y)); // the nearest to the one before
    const add = (o) => {
      o.frustumCulled = false;
      o.renderOrder = 5;
      traced.add(o);
    };
    const shape = (xyz) => new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(xyz, 3));
    for (const { pts, color, dots } of lines) {
      y = v3.controls.target.y;
      const at = pts.map(xz);
      const way = [on(at[0].clone())];
      for (let i = 1; i < at.length; i++) {
        const n = Math.max(1, Math.min(MOST, Math.ceil(at[i].distanceTo(at[i - 1]) / STEP_M)));
        for (let k = 1; k <= n; k++) way.push(on(at[i - 1].clone().setY(0).lerp(at[i].clone().setY(0), k / n)));
      }
      const strips = [[], []]; // two vertices at each place
      way.forEach((p, i) => {
        const [a, b] = [way[Math.max(0, i - 1)], way[Math.min(way.length - 1, i + 1)]];
        const long = Math.hypot(b.x - a.x, b.z - a.z) || 1,
          [dx, dz] = [(0.12 * (b.z - a.z)) / long, (-0.12 * (b.x - a.x)) / long];
        strips[0].push(p.x, p.y, p.z, p.x, p.y + 0.9, p.z);
        strips[1].push(p.x + dx, p.y + 0.06, p.z + dz, p.x - dx, p.y + 0.06, p.z - dz);
      });
      const index = way.slice(1).flatMap((_, i) => [2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 1, 2 * i + 3, 2 * i + 2]);
      for (const xyz of strips) add(new THREE.Mesh(shape(xyz).setIndex(index), band(color)));
      if (dots) {
        y = v3.controls.target.y;
        add(new THREE.Points(shape(at.slice(0, dots).flatMap((p) => on(p).toArray())), dotted));
      }
    }
    y = v3.controls.target.y;
    knobs = points.map((knob) => ({ knob, p: on(xz(knob.at)) }));
    for (const [bend, material] of [[true, between], [false, point]]) {
      const xyz = knobs.filter((n) => n.knob.bend === bend).flatMap((n) => n.p.toArray());
      if (xyz.length) add(new THREE.Points(shape(xyz), material));
    }
  }

  // a place on the ground, by the height one of its item's pieces is at
  function standing(k, at) {
    const p = xz(at),
      near = pieces.get(k)[0].now.elements[13];
    p.y = height(p, near) ?? near;
    return p;
  }

  // --- the one picked: its pieces in a glow, a ring on the ground that points where it looks ---
  // both after the ground and before the pieces (renderOrder), leaving no depth: the pieces are drawn over them, so the
  // glow shows around each one, and the ring, never under the ground, behind them
  const hull = new THREE.MeshBasicMaterial({ color: GLOW, side: THREE.DoubleSide, depthWrite: false, fog: false });
  const ring = new THREE.Mesh(ringShape(), new THREE.MeshBasicMaterial({ color: GLOW, side: THREE.DoubleSide, depthTest: false, depthWrite: false, fog: false }));
  ring.renderOrder = 2;
  ring.frustumCulled = false;
  ring.onBeforeRender = (_r, _s, camera) => {
    // the same size on the screen from far away
    const { at, turn, least } = ring.userData;
    const px = (2 * camera.position.distanceTo(at) * Math.tan((camera.fov * Math.PI) / 360)) / canvas.clientHeight;
    ring.matrixWorld.makeRotationY(turn).scale(new THREE.Vector3().setScalar(Math.max(least, RING * px))).setPosition(at);
  };
  const shown = () => (marks.visible = !!day && day.visible && !v3.drive.on);
  function glow() {
    wake();
    shown();
    glows.clear();
    if (!day) return;
    const size = new THREE.Vector3(),
      middle = new THREE.Vector3(),
      scale = new THREE.Vector3();
    let least = 0.8; // m
    // the game's model, or the simple shape's pieces
    const shapes = new Map();
    for (const { mesh, i, now } of picked.flatMap((k) => pieces.get(k))) {
      const p = models()?.placeOf(mesh, i);
      if (p) shapes.set(p, [p.levels[0].mesh.geometry, p.matrix]);
      else shapes.set(now, [mesh.geometry, now]);
    }
    for (const [geometry, now] of shapes.values()) {
      const box = geometry.boundingBox || (geometry.computeBoundingBox(), geometry.boundingBox);
      box.getSize(size);
      box.getCenter(middle);
      const o = new THREE.Mesh(geometry, hull);
      o.matrix.copy(now);
      scale.setFromMatrixScale(o.matrix);
      if (picked.length === 1) least = Math.max(least, 0.3 + Math.hypot(size.x * scale.x, size.z * scale.z) / 2);
      const grow = new THREE.Vector3(...["x", "y", "z"].map((a) => 1 + (2 * HULL) / Math.max(size[a] * scale[a], 0.02)));
      o.matrix.multiply(m.makeTranslation(middle.x, middle.y, middle.z)).scale(grow).multiply(m.makeTranslation(-middle.x, -middle.y, -middle.z));
      o.matrixAutoUpdate = false;
      o.renderOrder = 3;
      glows.add(o);
    }
    if (!frame || !picked.length) return;
    const at = standing(picked[0], frame.at);
    at.y += 0.05;
    ring.userData = { at, turn: (-frame.heading * Math.PI) / 180, least };
    glows.add(ring);
  }

  // --- the mouse ---
  function itemOf({ object, instanceId: n }) {
    const { places, shown, of } = object.userData;
    if (!places) return of[shown ? shown[n] : n];
    const [{ mesh, i }] = places[n].shapes; // a game's model
    return mesh.userData.of[i];
  }
  const there = (k) => k !== null && page().has(k); // not what a tool is about to put
  const onScreen = ({ x, y, z }) => {
    const p = new THREE.Vector3(x, y, z).project(v3.camera),
      r = canvas.getBoundingClientRect();
    return [r.left + ((p.x + 1) * r.width) / 2, r.top + ((1 - p.y) * r.height) / 2];
  };
  // the item under the cursor, or (loose) the nearest within NEAR; null: none, or the ground is before it
  function itemAt(e, loose = true) {
    const ray = rayAt(e);
    const seen = (d) => {
      const g = ground(ray);
      return !g || d < g.distance * 1.02 + 2;
    };
    const hit = ray.intersectObjects([...day.children, ...(models()?.group.children || [])], false).find((h) => there(itemOf(h)));
    if (hit) return seen(hit.distance) ? itemOf(hit) : null;
    if (!loose) return null;
    const r = canvas.getBoundingClientRect();
    const x = e.clientX - r.left,
      y = e.clientY - r.top;
    const a = new THREE.Vector3(),
      b = new THREE.Vector3();
    let best = null,
      least = NEAR,
      far = 0;
    for (const [k, mine] of pieces) {
      if (!there(k)) continue;
      for (const { mesh, now } of mine) {
        const [p, q] = (mesh.userData.ends ||= longest(mesh.geometry));
        a.copy(p).applyMatrix4(now);
        b.copy(q).applyMatrix4(now);
        const d = a.distanceTo(v3.camera.position);
        a.project(v3.camera);
        b.project(v3.camera);
        if (a.z > 1 || b.z > 1) continue; // behind the camera
        for (const v of [a, b]) v.set(((v.x + 1) * r.width) / 2, ((1 - v.y) * r.height) / 2, 0);
        const ux = b.x - a.x,
          uy = b.y - a.y;
        const f = Math.max(0, Math.min(1, ((x - a.x) * ux + (y - a.y) * uy) / (ux * ux + uy * uy || 1)));
        const px = Math.hypot(x - a.x - f * ux, y - a.y - f * uy);
        if (px < least) [best, least, far] = [k, px, d];
      }
    }
    return best !== null && seen(far) ? best : null;
  }

  // the knob under the cursor, or null
  function knobAt(e) {
    let best = null,
      least = KNOB;
    const way = new THREE.Vector3();
    for (const n of knobs) {
      if (way.copy(n.p).project(v3.camera).z > 1) continue; // behind the camera
      const [x, y] = onScreen(n.p);
      const px = Math.hypot(x - e.clientX, y - e.clientY);
      if (px < least) [best, least] = [n, px];
    }
    return best;
  }

  // with a tool on: {k: the item a click there picks, null: none, at: or the place it puts something at, null: none}
  function aimed(e, tool) {
    const k = tool.line ? null : itemAt(e, false);
    const hit = k === null && ground(rayAt(e));
    return { k, at: hit ? lonlat(hit.point) : null };
  }

  canvas.addEventListener(
    "pointerdown",
    (e) => {
      if (drag) return e.stopImmediatePropagation(); // another finger meanwhile
      down = { x: e.clientX, y: e.clientY, dragged: false };
      if (e.button !== 0 || e.ctrlKey || e.shiftKey || e.metaKey || !(picked.length || knobs.length) || !on()) return;
      const n = knobAt(e),
        k = n ? null : itemAt(e);
      if (!n && (k === null || !picked.includes(k))) return;
      const at = page().grab(k, n && n.knob);
      const [x, y] = onScreen(n ? n.p : standing(k, at));
      drag = { id: e.pointerId, dx: x - e.clientX, dy: y - e.clientY }; // it does not jump under the cursor
      canvas.setPointerCapture(e.pointerId); // off the canvas too
      e.stopImmediatePropagation(); // the view stays
    },
    { capture: true } // before the view's own (viewer3d.js wirePivot, the orbit's)
  );
  let asked = null; // once a frame: the mouse sends more
  canvas.addEventListener("pointermove", (e) => {
    if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > SLACK) down.dragged = true;
    if (e.buttons && !drag) return;
    if (!asked) requestAnimationFrame(moved);
    asked = { clientX: e.clientX, clientY: e.clientY };
  });
  function moved() {
    const e = asked;
    asked = null;
    if (!e) return; // dropped meanwhile
    if (!drag) return hover(e);
    if (!down.dragged) return;
    canvas.style.cursor = "grabbing";
    const hit = ground(rayAt({ clientX: e.clientX + drag.dx, clientY: e.clientY + drag.dy }));
    if (hit) page().drag(lonlat(hit.point)); // over the sky: it stays
  }
  function hover(e) {
    const tool = on() && page().tool();
    if (tool) {
      const { k, at } = aimed(e, tool);
      canvas.style.cursor = k === null ? "crosshair" : "pointer";
      canvas.title = k === null ? "" : page().name(k);
      return page().over(at);
    }
    const n = on() && knobAt(e);
    if (n) {
      canvas.style.cursor = "grab";
      canvas.title = page().knobName(n.knob);
      return;
    }
    const k = on() ? itemAt(e) : null;
    canvas.style.cursor = k === null ? "" : picked.includes(k) ? "grab" : "pointer";
    canvas.title = k === null ? "" : page().name(k);
  }
  canvas.addEventListener("pointerleave", () => {
    if (drag) return;
    asked = null;
    if (on() && page().tool()) page().over(null);
  });
  const end = (keep) => {
    if (!drag) return;
    if (asked && keep) moved(); // the last one, not drawn yet
    asked = drag = null;
    canvas.style.cursor = "";
    if (down.dragged) page().drop(keep);
  };
  canvas.addEventListener("pointerup", (e) => drag && e.pointerId === drag.id && end(true));
  // cancelled, or the button's release went to another window
  canvas.addEventListener("lostpointercapture", (e) => drag && e.pointerId === drag.id && end(false));
  addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Escape" || !drag) return;
      e.stopImmediatePropagation(); // back where it was, still picked
      down.dragged = true; // the button's release picks nothing
      end(false);
    },
    { capture: true }
  );
  canvas.addEventListener("contextmenu", (e) => {
    if (!on() || drag || !down || down.dragged) return; // dragged: the view
    const n = knobAt(e);
    if (n) page().unbend(n.knob);
  });
  canvas.addEventListener("click", (e) => {
    if (!on() || !down || down.dragged) return;
    const tool = page().tool();
    if (!tool) return knobAt(e) ? undefined : page().pick(itemAt(e)); // on a point of the one picked: it stays so
    const { k, at } = aimed(e, tool);
    if (k !== null) return page().pick(k);
    if (!at) return;
    const last = tool.last && xz(tool.last);
    if (last) last.y = height(last, v3.controls.target.y) ?? 0;
    const [x, y] = last ? onScreen(last) : [Infinity, 0];
    page().put(at, Math.hypot(x - e.clientX, y - e.clientY));
  });

  return {
    // the pieces there now (null: none), as made from rs
    drawn(group, rs) {
      day = group;
      pieces = new Map();
      places = new Map();
      picked = []; // by the numbers of those before (page().drawn says it again)
      knobs = [];
      if (group) {
        group.userData.rs = rs;
        for (const mesh of group.children) {
          mesh.renderOrder = 4; // over their glow
          (mesh.userData.of || []).forEach((k, i) => {
            if (k === null) return; // what every drive shares, with a variant shown
            const at = new THREE.Matrix4().fromArray(mesh.userData.at, 16 * i);
            if (!pieces.has(k)) pieces.set(k, []);
            pieces.get(k).push({ mesh, i, at, now: at.clone(), by: new THREE.Matrix4() });
          });
        }
      }
      glow();
      if (page()) page().drawn(group ? rs : null);
    },
    arrange,
    modelled,
    shown, // the pieces came or went (the legend's box, driving)
  };
}

// the two ends of a shape's longest side, through its middle
function longest(geometry) {
  const box = geometry.boundingBox || (geometry.computeBoundingBox(), geometry.boundingBox);
  const size = box.getSize(new THREE.Vector3()),
    middle = box.getCenter(new THREE.Vector3());
  const side = ["x", "y", "z"].reduce((a, b) => (size[b] > size[a] ? b : a));
  return [box.min, box.max].map((p) => {
    const end = middle.clone();
    end[side] = p[side];
    return end;
  });
}

// a ring of radius 1 on the ground with a nose to the north
function ringShape() {
  const outer = new THREE.Shape(),
    nose = 0.32; // radians to either side
  outer.moveTo(0, 1.55);
  outer.lineTo(Math.sin(nose), Math.cos(nose));
  outer.absarc(0, 0, 1, Math.PI / 2 - nose, Math.PI / 2 + nose - 2 * Math.PI, true);
  outer.closePath();
  const hole = new THREE.Path();
  hole.absarc(0, 0, 0.84, 0, 2 * Math.PI, false);
  outer.holes.push(hole);
  return new THREE.ShapeGeometry(outer, 32).rotateX(-Math.PI / 2);
}
