# Public history archive. Ellipses replace local character registration data.
"""CPU local oracle and static WebGL inputs. No rendered image is sent to WebGL."""

from pathlib import Path
import json
import sys
import numpy as np
from adapters.loco import r16_surfaces as s, r18_cloth as cloth, r18_head
from adapters.loco.r17_head import ramp
from adapters.loco.r17_depth import raster, depth_pair
from adapters.loco.multiview import strip_triangles
from adapters.loco.r17_trace import arguments, SIZE


def phase_count(channels):
    """Probe the same float remap path as the oracle, before padding flow to RGBA."""
    ramp = np.arange(64, dtype="f")[None, :, None]
    pixels = np.broadcast_to(ramp, (64, 64, channels)).copy()
    x = np.array([[3.1, 7.23, 11.99]], dtype="f")
    observed = s.sample(pixels, x, x)[..., 0]
    for count, expected in [(32, np.rint(x * 32) / 32), (0, x)]:
        if np.allclose(observed, expected, atol=2e-6, rtol=0):
            return count
    raise ValueError(f"Unsupported {channels}-channel remap phases: {observed}")


def xy(box):
    l, t, r, b = box
    y, x = np.mgrid[t:b, l:r].astype("f")
    return x, y


def material(a, b, w, inside):
    trust = inside * ramp(np.minimum(a[..., 3], b[..., 3]), 208, 252)
    wa = (1 - w) * (1 - trust * (1 - a[..., 3] / 255))
    wb = w * (1 - trust * (1 - b[..., 3] / 255))
    return wb / (wa + wb)


def quad(box, z0, z1):
    l, t, r, b = box
    x, y = np.meshgrid([l - 1, r], [t - 1, b])
    return np.dstack([x, y, np.broadcast_to(z0, x.shape), np.broadcast_to(z1, x.shape)])


def zpair(mesh):
    return np.dstack([mesh, mesh[..., 2]])


class Cases:
    def __init__(self, out):
        self.out = out
        self.data = dict(
            images={}, indices={}, cases=[],
            phases=dict(flow=phase_count(2), paint=phase_count(4)),
        )
        self.tex = {}

    def texture(self, name, im, scale=1, offset=(0, 0), origin=(0, 0), roi=None):
        offset = np.array(offset)
        origin = np.array(origin)
        if roi:
            left, top, right, bottom = roi
            pos = (
                np.array([[left, top], [right, bottom]]) * scale + offset - origin
            ).astype(int)
            x, y = np.maximum(pos[0] - 4, 0)
            im = im[y : pos[1, 1] + 4, x : pos[1, 0] + 4]
            origin = origin + [x, y]
        if im.shape[2] == 2:
            im = np.pad(im, [(0, 0), (0, 0), (0, 2)])
        im.astype("<f4").tofile(self.out / (name + ".bin"))
        self.data["images"][name] = im.shape[1::-1]
        self.tex[name] = ([scale, scale, *(offset - origin).tolist()], origin.tolist())

    def add(
        self,
        name,
        kind,
        q,
        u,
        box,
        vertices,
        attrs,
        images,
        rgba,
        uv,
        z,
        raw,
        weights,
        visible=None,
    ):
        m, n = vertices.shape[:2]
        self.data["indices"][f"{m}x{n}"] = strip_triangles(m, n).ravel().tolist()
        a, b = map(self.tex.get, images[:2])
        grid = np.vstack([vertices, attrs]).astype("f")
        packet = dict(
            name=name,
            kind=kind,
            q=float(q),
            u=float(u),
            box=box,
            rows=m,
            cols=n,
            grid=grid.ravel().tolist(),
            images=images,
            transforms=[a[0], b[0], a[1] + b[1]],
        )
        self.data["cases"].append(packet)
        if visible is None:
            visible = raw * weights
        truth = np.stack(
            [rgba, uv, np.dstack([z, raw]), np.dstack([visible, weights])]
        ).astype("f")
        assert np.isfinite(truth).all()
        np.savez_compressed(self.out / (name + ".npz"), truth=truth, grid=grid)
        return packet

    def synthetic(self):
        box = (100, 120, 164, 152)
        x, y = xy(box)
        a = np.zeros((*x.shape, 4), "f")
        b = a.copy()
        a[:] = [30, 100, 235, 253]
        b[:] = [230, 110, 50, 255]
        a[:9] *= 0.35
        b[6:15] *= 0.63
        for name, v in [("a", a), ("b", b)]:
            self.texture(name, v)
        for label, k, sep in [
            ("tie", 0, 0),
            ("near", 0, -0.003),
            ("cross", 0, 1),
            ("paint", 7, 0),
        ]:
            mesh = quad(box, 0.0, 0.0)
            if label == "cross":
                mesh[..., 2] = (mesh[..., 0] - 132) / 20
            else:
                mesh[..., 2] = sep
            attr = np.tile(mesh[..., :2] - [100, 120], 2)
            fields, _ = raster(mesh, np.dstack([attr, mesh[..., 2:]]), x, y)
            z = fields[..., 4:]
            if k:
                w = material(a, b, 0.42, 1)
                rgba = cloth.material(a, b, 0.42, 1)
                weights = np.dstack([1 - w, w])
            else:
                rgba, (va, vb) = depth_pair(
                    a, z[..., 0], b, z[..., 1], ids=("a", "b"), footprint=1
                )
                weights = np.dstack([va / a[..., 3], vb / b[..., 3]])
            self.add(
                label,
                k,
                0,
                0.42,
                box,
                mesh,
                attr,
                ["a", "b"],
                rgba,
                fields[..., :4],
                z,
                np.dstack([a[..., 3], b[..., 3]]),
                weights,
            )

    def head(self, h, old):
        contract = json.loads((old / "scan/surfaces.json").read_text())
        assert json.loads(json.dumps(h.contract())) == contract
        with np.load(old / "scan/flow.npz") as fields:
            for i in range(2):
                flow = fields[f"arr_{i + 2}"]
                np.testing.assert_array_equal(flow, h.flows[1][i])
                self.texture("flow" + str(i), flow)
        for i, args in enumerate(h.textures):
            self.texture("head" + str(i), *args, roi=(160, 265, 460, 470))
        for q in ...:
            k = int(q >= 67.5)
            u = h.progress(k, (q - 45) / 22.5 - k)
            mesh = s.resolved(*h.keys[k : k + 2], u)
            d = np.load(old / f"scan/E-{round(q * 1000)}.npz")
            np.testing.assert_allclose(d["shared"], mesh, atol=1e-9)
            h.timing = dict(sample=0, vertices=0, depth=0)
            if q in (67.5, 78.5, 78.75):
                # Central difference uses one neighbour on each side.
                box = (227, 315, 315, 372)
                x, y = xy((226, 314, 316, 373))
                loc = {}
                samples = []

                def capture(frame, event, arg):
                    if event != "return":
                        return
                    if frame.f_code is h.registered.__code__:
                        loc.update(frame.f_locals)
                    if frame.f_code is h.read.__code__:
                        samples.append(frame.f_locals["xy"])

                prev = sys.getprofile()
                try:
                    sys.setprofile(capture)
                    rgba = h.registered(k, u, mesh, x, y)
                finally:
                    sys.setprofile(prev)
                uv = np.dstack(
                    [
                        p * scale + offset
                        for p, (_, scale, offset, _) in zip(
                            samples, h.textures[1:], strict=True
                        )
                    ]
                )
                z = raster(mesh, zpair(mesh)[..., 2:], x, y)[0]
                a, b = loc["samples"]
                w = loc["weight"]
                self.add(
                    f"face-{q}",
                    1,
                    q,
                    u,
                    box,
                    zpair(mesh),
                    np.dstack([v[..., :2] for v in h.keys[1:]]),
                    ["head1", "head2", "flow0", "flow1"],
                    *[
                        v[1:-1, 1:-1]
                        for v in [
                            rgba,
                            uv,
                            z,
                            np.dstack([a[..., 3], b[..., 3]]),
                            np.dstack([1 - w, w]),
                        ]
                    ],
                )
            if not k:
                box = (288, 368, 417, 436)
                x, y = xy(box)
                rgba = h.fan(u, x, y)
                sl = np.s_[3:71, 1:130]
                gate = (
                    d["fanOwnership"][sl]
                    * d["neckKeep"][...]
                )
                uv = []
                raw = []
                for i in range(2):
                    a = h.fields[f"fan{i}XY"]
                    np.testing.assert_allclose(a, d[f"fan{i}XY"][sl], atol=0.0001)
                    tex, scale, off, org = h.textures[i]
                    uv.append(a * scale + off)
                    raw.append(h.read(i, a)[..., 3])
                    np.testing.assert_allclose(h.fans[i], d[f"fan{i}"])
                weights = np.dstack([gate * (1 - h.fields["shortRaw"] / 255), gate])
                self.add(
                    f"fan-{q}",
                    4,
                    q,
                    u,
                    box,
                    quad(box, -3, -2),
                    np.zeros((2, 2, 4)),
                    ["head0", "head1"],
                    rgba * gate[..., None],
                    np.dstack(uv),
                    np.dstack([0 * x - 3, 0 * x - 2]),
                    np.dstack(raw),
                    weights,
                    np.dstack([d["longVisible"][sl], d["shortVisible"][sl]]),
                )
            elif q > 67.5:
                box = (266, 320, 395, 431)
                x, y = xy(box)
                rgba, own = h.occlusion(u, mesh, x, y)
                r = h.fields
                gate = own * d["neckKeep"][171:282, 240:369]
                for name in ["profileZ", "farZ", "farXY", "profileUV"]:
                    np.testing.assert_allclose(
                        r[name], d[name][171:282, 1:130], atol=0.0002
                    )
                # The translated charts preserve horizontal scale. Carry their
                # common bridge, sweep and nose-plane advance as row attributes.
                attrs = np.zeros_like(zpair(mesh))
                attrs[:, 0, :] = np.column_stack(
                    ...
                )
                attrs[:, 1, 0] = h.keys[2][:, 9, 0]
                dz = r["farZ"] - r["profileZ"]
                front = np.where(abs(dz) <= 1e-6, 1, np.clip(0.5 + dz, 0, 1))
                weights = (
                    np.dstack(
                        [
                            1
                            - (1 - front)
                            * r["profileRaw"]
                            * np.clip(r["profileZ"] + 0.5, 0, 1)
                            / 255,
                            1 - front * r["farRaw"] / 255,
                        ]
                    )
                    * gate[..., None]
                )
                self.add(
                    f"profile-{q}",
                    6,
                    q,
                    u,
                    box,
                    zpair(mesh),
                    attrs,
                    ["head1", "head2"],
                    rgba * gate[..., None],
                    np.dstack([(r["farXY"] - [73, 42]) / 0.196, r["profileUV"]]),
                    np.dstack([r["farZ"], r["profileZ"]]),
                    np.dstack([r["farRaw"], r["profileRaw"]]),
                    weights,
                    np.dstack(
                        ...
                    ),
                )
            d.close()

    def coat(self, rig, old):
        t = rig.renderer.tracks["torso"].track
        for i, (p, tex) in enumerate(zip(t.patches, t.cloth, strict=True)):
            scale = p.view.height / 620
            self.texture(
                f"coat{i}",
                tex,
                scale,
                np.asarray(p.view.anchor) - s.ORIGIN * scale,
                p.crop_origin,
            )
        self.texture("lining", t.hidden, 4, roi=(40, 30, 398, 550))
        for q in [24.25, 24.5, *[60 + i / 4 for i in range(41)]]:
            yaw = rig.view_yaw("torso", q)
            vert = t.points(yaw, s.ORIGIN, 620)
            k, v = t.locate(yaw)
            u = s.tracking_weight(v)
            d = {}
            canvas = np.zeros((*SIZE[::-1], 4), "f")
            cloth.garment(t, yaw, vert, canvas, trace=d)
            panels = cloth.panels(t, k)
            mesh = zpair(d["coatXYZ"])
            attrs = np.dstack([cloth.depth_strip(p.rows, 0)[..., :2] for p in panels])
            box = ...
            x, y = xy(box)
            sl = np.s_[...]
            a, b = d["coatA"], d["coatB"]
            w = material(a, b, d["coatWeight"], d["interior"])
            z = raster(mesh, mesh[..., 2:], x, y)[0]
            packet = self.add(
                f"coat-{q:g}",
                2 + k,
                q,
                u,
                box,
                mesh,
                attrs,
                [f"coat{k}", f"coat{k + 1}"],
                d["coat"][sl],
                np.dstack([d[f"coatUV{k}"], d[f"coatUV{k + 1}"]])[sl],
                z,
                np.dstack([a[..., 3], b[..., 3]])[sl],
                np.dstack([1 - w, w])[sl],
            )
            if q == 60:
                keys = [
                    zpair(cloth.depth_strip(p.rows, np.linspace(4, 2, mesh.shape[1])))
                    .ravel()
                    .tolist()
                    for p in panels
                ]
                self.data["live"] = dict(
                    **{n: a for n, a in packet.items() if n != "grid"},
                    keys=keys,
                    attributes=attrs.ravel().tolist(),
                )
            if k:
                canvas.fill(0)
                cloth.lining(t, yaw, vert, canvas, trace=d)
                box = (247, 410, 385, 570)
                x, y = xy(box)
                sl = np.s_[...]
                mesh = np.dstack([d["liningXYZ"], d["socketXYZ"][..., 2]])
                attrs = np.tile(cloth.depth_strip(t.sheet.rows, 0)[..., :2], 2)
                # Section inverse clamps outside the strip. Extend the empty
                # margin using constant lateral UV and the true socket plane.
                attrs = np.pad(attrs, ((0, 0), (1, 1), (0, 0)), mode="edge")
                mesh = np.pad(mesh, ((0, 0), (1, 1), (0, 0)), mode="edge")
                for j, edge in [(0, 210), (-1, 420)]:
                    mesh[:, j, 3] -= 0.045 * (edge - mesh[:, j, 0])
                    mesh[:, j, 0] = edge
                z = raster(mesh, mesh[..., 2:], x, y)[0]
                np.testing.assert_allclose(
                    z[..., 0] - z[..., 1], d["liningZ"][sl], atol=1e-5
                )
                weight = np.clip(0.5 + d["liningZ"][sl], 0, 1)
                assert 0.12 < v < 0.75
                sleeve = self.add(
                    f"socket-{q:g}",
                    5,
                    q,
                    v,
                    box,
                    mesh,
                    attrs,
                    ["lining", "lining"],
                    canvas[410:570, 247:385],
                    np.tile(d["liningUV"][sl], 2),
                    z,
                    np.dstack([d["liningRaw"][sl], x * 0]),
                    np.dstack([weight, weight * 0]),
                )
                if q == 60:
                    self.data["sleeve"] = dict(
                        **{n: a for n, a in sleeve.items() if n != "grid"},
                        rest=s.SLEEVE_TARGET,
                        attributes=attrs.ravel().tolist(),
                    )
            path = old / f"audit/{q:g}.npz"
            if path.exists():
                with np.load(path) as ref:
                    for key in ("coatXYZ", "coatWeight", "coat", "liningUV", "liningZ"):
                        if key in d:
                            np.testing.assert_allclose(d[key], ref[key], atol=1e-5)


if __name__ == "__main__":
    old = Path(sys.argv.pop())
    rig, args = arguments()
    cases = Cases(args.out)
    cases.synthetic()
    cases.head(r18_head.Strands(rig.renderer.tracks["head"]), old)
    cases.coat(rig, old)
    (args.out / "spec.json").write_text(json.dumps(cases.data))
