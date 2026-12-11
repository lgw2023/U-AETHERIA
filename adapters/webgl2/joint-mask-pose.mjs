// Project registered alpha into the same local raster space as the GPU clip atlas.
// Pose vertices use edge coordinates. Recipe bounds and samples use integer centers.
const matrixPoint = ([a,b,x,c,d,y], [u,v]) => [a*u + b*v + x, c*u + d*v + y];
const byte = (alpha, w, h, x, y) => x < 0 || y < 0 || x >= w || y >= h ? 0 : alpha[y*w+x];

function sample(alpha, w, h, x, y) {
  const ix = Math.floor(x), iy = Math.floor(y);
  const fx = x - ix, fy = y - iy;
  const top = byte(alpha, w, h, ix, iy) * (1-fx) + byte(alpha, w, h, ix+1, iy) * fx;
  const bottom = byte(alpha, w, h, ix, iy+1) * (1-fx) + byte(alpha, w, h, ix+1, iy+1) * fx;
  return Math.round(top * (1-fy) + bottom * fy);
}

function inverseTriangles(rest, posed, triangles) {
  const maps = triangles.map(([i,j,k]) => {
    const [x,y] = posed[i], [u,v] = posed[j], [w,z] = posed[k];
    const a = u-x, b = w-x, c = v-y, d = z-y;
    const determinant = a*d-b*c;
    if (!(determinant > 0)) throw Error('Folded mask triangle');
    const [sx,sy] = rest[i], [tx,ty] = rest[j], [rx,ry] = rest[k];
    return {x,y,a,b,c,d,determinant,sx,sy,tx,ty,rx,ry};
  });
  return (px,py) => {
    let result, nearest = Infinity;
    for (const m of maps) {
      const x = px - m.x, y = py - m.y;
      const u = (m.d*x-m.b*y)/m.determinant, v = (m.a*y-m.c*x)/m.determinant;
      const entry = Math.max(0,-u,-v,u+v-1);
      if (entry >= nearest) continue;
      nearest = entry;
      result = [m.sx + u*(m.tx-m.sx) + v*(m.rx-m.sx),
        m.sy + u*(m.ty-m.sy) + v*(m.ry-m.sy)];
      if (entry === 0) break;
    }
    // Extrapolate at the 1px texture sampling border. Interior points always
    // use their own triangle.
    return result;
  };
}

export function projectMaskPart(layer, part, target) {
  const {vertices, triangles} = part.geometry;
  const points = target.vertices ?? vertices.map(point => matrixPoint(target.matrix, point));
  const inverse = inverseTriangles(vertices, points, triangles);
  const xs = points.map(point => point[0]), ys = points.map(point => point[1]);
  const box = [Math.floor(Math.min(...xs))-1, Math.floor(Math.min(...ys))-1,
    Math.ceil(Math.max(...xs))+1, Math.ceil(Math.max(...ys))+1];
  const [sx,sy,r,b] = layer.box;
  const w = r-sx, h = b-sy;
  let alpha;
  if (layer.alpha) {
    alpha = new Uint8Array((box[2]-box[0]) * (box[3]-box[1]));
    let i = 0;
    for (let y = box[1]; y < box[3]; y++) {
      for (let x = box[0]; x < box[2]; x++) {
        const [u,v] = inverse(x+.5,y+.5);
        alpha[i++] = sample(layer.alpha,w,h,u-.5-sx,v-.5-sy);
      }
    }
  }
  const sourcePoint = (x,y) => inverse(x+.5,y+.5).map(value => value-.5);
  return {box, alpha, sourcePoint, sourceRow: (x,y) => sourcePoint(x,y)[1]};
}
