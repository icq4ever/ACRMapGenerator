// Where a ray meets the 3D view's ground, and its height at a place (viewer3d.js inPieces, rally_edit3d.js). A piece of
// it has tens of thousands of triangles, and three.js tries them all for each piece a ray crosses: here each piece has
// its triangles by the squares they lie over, made the first time it is asked, and a ray tries those of the squares it
// passes over, the nearest first, until it meets one.
import * as THREE from "three";

const EACH = 8; // triangles a square, about

function squaresOf(geometry) {
  if (geometry.userData.squares) return geometry.userData.squares;
  const { min, max } = geometry.boundingBox,
    { start, count } = geometry.drawRange,
    p = geometry.attributes.position.array,
    idx = geometry.index.array;
  const [w, d] = [max.x - min.x, max.z - min.z];
  const size = Math.max(1, Math.sqrt((w * d * EACH * 3) / count));
  const [nx, nz] = [Math.floor(w / size) + 1, Math.floor(d / size) + 1];
  const first = new Uint32Array(nx * nz + 1); // where each square's begin in `list`
  // each triangle with the squares its bounds lie over
  const each = (fn) => {
    for (let t = start; t < start + count; t += 3) {
      const a = 3 * idx[t],
        b = 3 * idx[t + 1],
        c = 3 * idx[t + 2];
      const i1 = Math.floor((Math.max(p[a], p[b], p[c]) - min.x) / size),
        j1 = Math.floor((Math.max(p[a + 2], p[b + 2], p[c + 2]) - min.z) / size);
      const j0 = Math.floor((Math.min(p[a + 2], p[b + 2], p[c + 2]) - min.z) / size);
      for (let i = Math.floor((Math.min(p[a], p[b], p[c]) - min.x) / size); i <= i1; i++) for (let j = j0; j <= j1; j++) fn(i * nz + j, t);
    }
  };
  each((k) => first[k + 1]++);
  for (let k = 0; k < nx * nz; k++) first[k + 1] += first[k];
  const list = new Uint32Array(first[nx * nz]),
    next = first.slice();
  each((k, t) => (list[next[k]++] = t));
  return (geometry.userData.squares = { size, nx, nz, first, list });
}

const sphere = new THREE.Sphere(),
  inverse = new THREE.Matrix4(),
  ray = new THREE.Ray(),
  [a, b, c, at, met] = Array.from({ length: 5 }, () => new THREE.Vector3());

// a piece's own raycast: the nearest triangle alone, as nothing here asks for those behind it
export function raycast(raycaster, hits) {
  const g = this.geometry;
  if (!raycaster.ray.intersectsSphere(sphere.copy(g.boundingSphere).applyMatrix4(this.matrixWorld))) return;
  ray.copy(raycaster.ray).applyMatrix4(inverse.copy(this.matrixWorld).invert());
  const { min } = g.boundingBox,
    { origin: o, direction: d } = ray;
  if (g.boundingBox.containsPoint(o)) at.copy(o);
  else if (!ray.intersectBox(g.boundingBox, at)) return;
  const { size, nx, nz, first, list } = squaresOf(g),
    p = g.attributes.position,
    idx = g.index.array,
    front = this.material.side === THREE.FrontSide;
  const within = (v, n) => Math.max(0, Math.min(n - 1, Math.floor(v / size)));
  let i = within(at.x - min.x, nx),
    j = within(at.z - min.z, nz);
  // how far along the ray the next square begins, along x and along z
  const edge = (n, axis) => (d[axis] ? (min[axis] + (n + (d[axis] > 0 ? 1 : 0)) * size - o[axis]) / d[axis] : Infinity);
  let best = Infinity; // how far the nearest one is, met at `at`
  while (i >= 0 && j >= 0 && i < nx && j < nz) {
    const k = i * nz + j;
    for (let n = first[k]; n < first[k + 1]; n++) {
      const t = list[n];
      a.fromBufferAttribute(p, idx[t]);
      b.fromBufferAttribute(p, idx[t + 1]);
      c.fromBufferAttribute(p, idx[t + 2]);
      if (!ray.intersectTriangle(a, b, c, front, met)) continue;
      const far = met.distanceTo(o);
      if (far >= best) continue;
      best = far;
      at.copy(met);
    }
    const x = edge(i, "x"),
      z = edge(j, "z");
    if (best <= Math.min(x, z) || (x === Infinity && z === Infinity)) break; // met in this square, or straight down
    if (x < z) i += Math.sign(d.x);
    else j += Math.sign(d.z);
  }
  if (best === Infinity) return;
  const point = at.clone().applyMatrix4(this.matrixWorld),
    distance = raycaster.ray.origin.distanceTo(point);
  if (distance >= raycaster.near && distance <= raycaster.far) hits.push({ distance, point, object: this });
}

// the height of these pieces (a group of them, where it stands as placed) at x, z, the one nearest to `near` (a bridge
// and what is under it); null: none there
export function heightAt(pieces, x, z, near) {
  let best = null;
  pieces.traverse((o) => {
    const box = o.isMesh && o.geometry.boundingBox;
    if (!box || x < box.min.x || x > box.max.x || z < box.min.z || z > box.max.z) return;
    const { size, nz, first, list } = squaresOf(o.geometry),
      p = o.geometry.attributes.position.array,
      idx = o.geometry.index.array;
    const k = Math.floor((x - box.min.x) / size) * nz + Math.floor((z - box.min.z) / size);
    for (let n = first[k]; n < first[k + 1]; n++) {
      const [q, r, s] = [3 * idx[list[n]], 3 * idx[list[n] + 1], 3 * idx[list[n] + 2]];
      const [cx, cz] = [p[s], p[s + 2]];
      const det = (p[r + 2] - cz) * (p[q] - cx) + (cx - p[r]) * (p[q + 2] - cz);
      const u = ((p[r + 2] - cz) * (x - cx) + (cx - p[r]) * (z - cz)) / det,
        v = ((cz - p[q + 2]) * (x - cx) + (p[q] - cx) * (z - cz)) / det;
      if (!(u >= -1e-6 && v >= -1e-6 && u + v <= 1 + 1e-6)) continue; // beside it, or it is upright
      const y = u * p[q + 1] + v * p[r + 1] + (1 - u - v) * p[s + 1];
      if (best === null || Math.abs(y - near) < Math.abs(best - near)) best = y;
    }
  });
  return best;
}
