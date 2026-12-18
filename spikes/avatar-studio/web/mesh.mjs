// The compiler emits a rectangular triangulated disk. Positive triangles and
// a simple boundary certify the piecewise-linear map is locally and globally injective.
const identity = [1, 0, 0, 0, 1, 0];
const cross = ([ax, ay], [bx, by], [cx, cy]) =>
  (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);

function intersects(a, b, c, d) {
  const overlaps = axis => Math.max(Math.min(a[axis], b[axis]), Math.min(c[axis], d[axis])) <=
    Math.min(Math.max(a[axis], b[axis]), Math.max(c[axis], d[axis]));
  return overlaps(0) && overlaps(1) && cross(a, b, c) * cross(a, b, d) <= 0 &&
    cross(c, d, a) * cross(c, d, b) <= 0;
}

export function meshGuard({vertices: rest, triangles, grid: [cols, rows]}) {
  const boundary = [];
  for (let x = 0; x < cols; x++) boundary.push(x);
  for (let y = 1; y < rows; y++) boundary.push(y * cols + cols - 1);
  for (let x = cols - 2; x >= 0; x--) boundary.push((rows - 1) * cols + x);
  for (let y = rows - 2; y > 0; y--) boundary.push(y * cols);
  const edges = boundary.map((a, i) => [a, boundary[(i + 1) % boundary.length]]);
  const minAreas = triangles.map(([a, b, c]) => cross(rest[a], rest[b], rest[c]) * .01);
  return (positions, id) => {
    if (positions?.length !== rest.length || positions.some(point => point?.length !== 2 ||
      point.some(value => !Number.isFinite(value) || Math.abs(value) > 1e7))) {
      throw Error('Invalid mesh vertices: ' + id);
    }
    const vertices = Array.from(positions, point => Array.from(point, Math.fround));
    if (triangles.some(([a, b, c], i) => cross(vertices[a], vertices[b], vertices[c]) < minAreas[i])) {
      throw Error('Folded or degenerate triangle: ' + id);
    }
    for (const [i, [a, b]] of edges.entries()) {
      for (let j = i + 2; j < edges.length; j++) {
        const [c, d] = edges[j];
        if (a !== d && intersects(vertices[a], vertices[b], vertices[c], vertices[d])) {
          throw Error('Self-intersecting mesh boundary: ' + id);
        }
      }
    }
    return vertices;
  };
}

export function deform(part, values, world, local, affine) {
  const {vertices} = part.geometry;
  const {controls = {}, vertex_weights: weights, max_offset_px: limit} = part.deformation;
  const offsets = new Map();
  for (const [parameter, points] of Object.entries(controls).sort(([a], [b]) => a < b ? -1 : Number(a > b))) {
    const value = values[parameter] ?? 0;
    if (value === 0) continue;
    for (const {vertex, offset: [dx, dy]} of points) {
      const point = offsets.get(vertex) ?? [0, 0];
      point[0] += dx * value;
      point[1] += dy * value;
      offsets.set(vertex, point);
    }
  }
  return vertices.map(([px, py], i) => {
    const [dx, dy] = offsets.get(i) ?? [0, 0];
    const [a, b, x, c, d, y] = affine;
    let targetX = a * (px + dx) + b * (py + dy) + x;
    let targetY = c * (px + dx) + d * (py + dy) + y;
    if (weights) {
      const [l0, l1, lx, l3, l4, ly] = local;
      const vx = l0 * (px + dx) + l1 * (py + dy) + lx;
      const vy = l3 * (px + dx) + l4 * (py + dy) + ly;
      targetX = targetY = 0;
      for (const [joint, weight] of Object.entries(weights[i]).sort(([a], [b]) => a < b ? -1 : Number(a > b))) {
        const [j0, j1, jx, j3, j4, jy] = world.get(joint);
        targetX += weight * (j0 * vx + j1 * vy + jx);
        targetY += weight * (j3 * vx + j4 * vy + jy);
      }
    }
    if (Math.hypot(dx, dy) > limit ||
        Math.hypot(targetX - (a * px + b * py + x), targetY - (c * px + d * py + y)) > limit) {
      throw Error('Mesh exceeds displacement limit: ' + part.id);
    }
    return [targetX, targetY];
  });
}

export {identity as meshIdentity};
