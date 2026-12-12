# Public history archive. Ellipses replace local character registration data.
"""R20 Studio packet compiler. No pixel evaluation or readback in pose()."""

import hashlib
import json
from time import perf_counter

import numpy as np

from adapters.loco import r16_surfaces as s
from adapters.loco import r18_cloth as cloth
from adapters.loco import r19, r19_panels
from adapters.loco.multiview import areas, tracking_weight
from adapters.loco.r17_head import ramp

from .r19_cases import phase_count


def encode(x):
    return json.dumps(
        x, default=lambda a: a.tolist(), allow_nan=False, separators=(",", ":")
    ).encode()


def strip(rows):
    return cloth.depth_strip(rows, 0)[..., :2]


def transform(p):
    scale = p.view.height / 620
    return [scale, scale, *(np.array(p.view.anchor) - s.ORIGIN * scale - p.crop_origin)]


def lattice(dst, a, b, depth=(0, 0)):
    data = np.dstack([dst, np.broadcast_to(depth, dst.shape)])
    return np.vstack([data, np.dstack([a, b])]).astype("f")


def single_phase():
    x = np.array([[3.1, 7.23, 11.99]], "f")
    v = s.sample(np.tile(np.arange(64, dtype="f"), (64, 1)), x, x)
    for phase, target in [(0, x), (32, np.rint(x * 32) / 32)]:
        if np.allclose(v, target, rtol=0, atol=2e-6):
            return phase
    raise ValueError(v)


class Model:
    lattice = staticmethod(lattice)

    def __init__(self, rig, chart, registrations):
        self.rig = rig
        self.blobs = {}
        self.spec = dict(
            version="studio.surface/20.1",
            stage=[564, 728],
            height=620,
            phases=dict(
                flow=phase_count(2),
                paint=phase_count(4),
                signedPaint=phase_count(5),
                mask=single_phase(),
            ),
            textures={},
            indices={},
            tracks={},
            order=rig.order,
            curves=rig.visual_yaw,
            headLocal=rig.head_yaws,
            views=chart["views"],
            registration=registrations,
            surfaces=rig.renderer.tracks["head"].proxy.contract(),
            coordinates=dict(
                uv="native pixel centres minus crop",
                xy="top left, integer centres",
                z="toward camera, local only",
                distance="signed native contour distance, positive inside",
            ),
            cpu="adapters.loco.r19_witness.builder",
            composition="premultiplied ordered over, local pairs only",
        )
        self.patch = {}
        for n in rig.order:
            t = rig.renderer.tracks[n]
            if n == "far-lining":
                continue
            self.patch[n] = self.register(n, t)
            if hasattr(t, "frozen"):
                self.patch[n + "-key"] = self.register(n + "-key", t.frozen)
            bind = rig.bindings[n]
            self.spec["tracks"][n] = dict(
                driver=bind.driver,
                side=bind.side,
                keys=t.yaws,
                semantics=chart["parts"][n].get("semanticMembers", []),
                local=t.local,
            )
        self.spec["tracks"]["far-lining"] = dict(
            driver="body", side="L", parent="torso", seam="socket"
        )
        self.spec["patch"] = self.patch
        self.spec["art"] = dict(s.REFERENCES, G02=chart["headReference"]["sha256"])
        head = rig.renderer.tracks["head"]
        self.h = head.proxy
        self.nape = head.draw.func.__self__
        self.eyes = self.image("aperture", head.far_eye)
        self.arc = [
            self.image("crown.E02", head.early),
            self.image("crown.G02", head.crown),
        ]
        self.face = []
        for i, (tex, scale, offset, org) in enumerate(self.h.textures):
            self.face.append(
                (
                    self.image("head." + str(i), tex),
                    [scale, scale, *(offset - org)],
                    org,
                )
            )
        self.hflow = [
            [self.image(f"face.residual.{i}.{j}", a) for j, a in enumerate(pair)]
            for i, pair in enumerate(self.h.flows)
        ]
        self.rear = [
            self.image("nape." + str(i), p[0]) for i, p in enumerate(self.nape.paint)
        ]
        self.rear += [
            self.image("nape.flow." + str(i), p) for i, p in enumerate(self.nape.flow)
        ]
        self.tip = self.image("fork.E02", self.nape.fork[0][0])
        self.spec["seams"] = dict(
            curves=CURVES,
            nape=r19.NAPE,
            fork=r19.FORK,
            stem=s.STEM,
            seats=s.SEATS,
            face=[a.rows for a in head.charts],
            panels=r19_panels.PINS,
            socket=s.SLEEVE_TARGET,
        )
        self.clothes()

    def image(self, name, data):
        if data is None:
            return None
        if data.ndim == 2:
            data = data[..., None]
        raw = data.astype("<f4", copy=False).tobytes()
        key = hashlib.sha256(raw).hexdigest()
        record = self.spec["textures"].setdefault(
            key, dict(shape=data.shape, sha256=key, uses=[])
        )
        assert record["shape"] == data.shape
        record["uses"].append(name)
        self.blobs.setdefault(key, raw)
        return key

    def register(self, n, t):
        def images(i, im, b):
            key = f"{n}.{i}"
            return [
                self.image(key, im[..., :4]),
                self.image(key + ".distance", im[..., 4]),
                self.image(key + ".back", b),
            ]

        self.spec["indices"].setdefault(t.id, t.triangles.ravel())
        if any(v.shape[2] != 5 for v in t.samples) or any(
            p.opacity != 1 for p in t.patches
        ):
            raise ValueError(
                "Requires signed silhouette patches without opacity animation"
            )
        views = [
            images(i, v, b)
            for i, (v, b) in enumerate(zip(t.samples, t.backing, strict=True))
        ]
        pairs = []
        for i, r in enumerate(t.residuals):
            mid = np.zeros_like(t.uv[i]) if r is None else r.mid
            fields = (
                []
                if r is None
                else [
                    self.image(f"{n}.{i}.field{j}", im)
                    for j, im in enumerate((*r.flows, *r.maps))
                ]
            )
            pairs.append(dict(uv=np.hstack([*t.uv[i : i + 2], mid]), fields=fields))
        return dict(
            views=views,
            pairs=pairs,
            indices=t.id,
            origins=[p.crop_origin for p in t.patches],
        )

    def base(self, n, t, yaw, v, back):
        i, u = t.locate(yaw)
        if np.min(areas(v, t.triangles)) <= 1e-6:
            raise ValueError("folded mesh " + n)
        if n == "rear-hem":
            back = min(1, back * 8)
            if 45 < yaw < 90:
                x, y = t.points(yaw, s.ORIGIN, 620).T
                dx = 7 * ramp(yaw, 62, 85) * (1 - ramp(yaw, 88, 90))
                v = v.copy()
                v[:, 0] += (
                    dx * ramp(x, 213, 242) * ramp(y, 521, 558) * (1 - ramp(y, 586, 618))
                )
        if n == "leg.L" and yaw > 45:
            back = min(1, back * 8)
        key = n + "-key" if yaw in (0, 45, 90) and n + "-key" in self.patch else n
        return dict(
            key=key,
            i=i,
            u=u,
            xy=v,
            back=back,
            eye=self.eyes if n == "head" and i else None,
        )

    def nape_pass(self, add, q, head):
        u = tracking_weight(q / 45)

        def grid(rows):
            a, b = map(strip, rows)
            return self.lattice(s.resolved(a, b, u), a, b)

        xf = [[z, z, x, y] for _, z, x, y in self.nape.paint]
        origins = []
        for p in self.h.track.patches[:2]:
            origins.append(np.floor(s.uv(p, 110, 380) + np.array(p.crop_origin)))
        add(
            "seam",
            (116, 386, 249, 460),
            self.rear,
            xf,
            u,
            q,
            grid(r19.NAPE),
            int(head),
            org=origins,
        )
        if head:
            a, b = self.h.track.patches[:2]
            trans = transform(a)
            trans[2:] += np.asarray(self.nape.fork[0][1])
            add(
                "fork",
                (315, 382, 448, 451),
                [self.tip, self.patch["head"]["views"][1][0]],
                [trans, transform(b)],
                u,
                q,
                grid(r19.FORK),
                org=[np.array(a.crop_origin) - self.nape.fork[0][1], b.crop_origin],
            )

    def hair(self, add, t, yaw):
        if yaw in (0, 45, 90):
            return
        q = float(np.interp(yaw, t.curve[:, 1], t.curve[:, 0]))
        u = tracking_weight(q / 45 if q < 45 else min(1, (q - 45) / 22.5))
        if q < 67.5:
            add(
                "seat",
                (30, 48, 469, 145),
                self.arc,
                [],
                u,
                q,
                extra=[s.crown_seat(u)[0] - 6.5 - 12.75 * u, 0, 0, 0],
            )
        if q < 45:
            self.nape_pass(add, q, True)
            return
        k = int(q >= 67.5)
        v = (q - 45) / 22.5 - k
        imgs, xf, org = map(list, zip(*self.face[k : k + 2]))
        # Only the upper transition retains the underlying R16 chart.
        h = tracking_weight(v)
        a, b = [strip(m.rows) for m in t.charts[k : k + 2]]
        dst = s.resolved(a, b, h)
        dst[1:-1, 1, 0] -= 3 * np.sin(np.pi * h)
        add(
            "under",
            (30, 149, 469, 206),
            imgs,
            xf,
            h,
            q,
            self.lattice(dst, a, b),
            k,
            org=org,
        )
        u = self.h.progress(k, v)
        a, b = self.h.keys[k : k + 2]
        mesh = s.resolved(a, b, u)
        d = self.lattice(mesh[..., :2], a[..., :2], b[..., :2], mesh[..., 2:3])
        add("face", (26, 149, 468, 448), imgs + self.hflow[k], xf, u, q, d, k, org=org)
        if not k:
            add("locks", (287, 365, 468, 448), imgs, xf, u, q, org=org)
        else:
            attrs = np.zeros_like(d[12:])
            attrs[:, 0, :] = np.column_stack(
                ...
            )
            attrs[:, 1, 0] = b[:, 9, 0]
            add(
                "profile",
                (265, 149, 468, 448),
                imgs,
                xf,
                u,
                q,
                np.vstack([d[:12], attrs]),
                k,
                org=org,
            )

    def arch(self, add, t, yaw):
        u = tracking_weight((yaw - 45) / 22.5)
        p = t.patches[1:3]
        add(
            "shaft",
            (201, 48, 353, 150),
            [x[0] for x in self.patch["forelock"]["views"][1:3]],
            [transform(m) for m in p],
            u,
            yaw,
            extra=[*s.crown_seat(u), 0, 0],
            org=[m.crop_origin for m in p],
        )

    def pose(self, yaw, origin=s.ORIGIN, **kw):
        begin = perf_counter()
        draws, info = self.rig.pose_parts(yaw, np.asarray(origin), 620, **kw)
        layers = []
        shift = np.array(origin) - s.ORIGIN
        for n, angle, v, back in draws:
            t = self.rig.renderer.tracks[n]
            passes = []

            def add(
                op, box, textures, trans, u, q, grid=None, k=0, extra=None, org=None
            ):
                # Preserve the strict half-open ownership rule even when
                # the continuous rim is a few ulps above an integer. The
                # packet carries geometry, never a rasterized owner mask.
                rim = None
                if op == "seam":
                    sample_x = (
                        np.arange(
                            np.floor(box[0] + shift[0]), np.ceil(box[2] + shift[0])
                        )
                        - shift[0]
                    )
                    ends = [
                        np.interp(sample_x, *np.array(CURVES[name]).T)
                        for name in ("rimA", "rimB")
                    ]
                    line = s.resolved(*ends, u) + shift[1]
                    rim = np.column_stack(
                        (np.floor(line), line - np.floor(line))
                    ).ravel()
                passes.append(
                    dict(
                        op=op,
                        rim=rim,
                        box=box,
                        images=textures,
                        xf=trans,
                        u=u,
                        q=q,
                        grid=grid,
                        k=k,
                        extra=extra,
                        org=org,
                    )
                )

            base = None
            if n == "forelock" and 45 < angle < 67.5:
                self.arch(add, t, angle)
            elif n == "far-lining":
                if not 45 < angle < 90:
                    continue
                self.sleeve(add, t, angle)
            else:
                base = self.base(n, t, angle, v, back)
                if n == "head":
                    self.hair(add, t, angle)
                    if angle not in (0, 45, 90):
                        base["domain"] = [30, 48, 469, 462]
                elif n == "torso" and angle not in (0, 45, 90):
                    self.coat(add, t, angle)
                    base["domain"] = [132, 382, 429, 591]
            layers.append(dict(id=n, base=base, passes=passes, angle=angle))
        return dict(
            yaw=yaw,
            shift=np.array(origin) - s.ORIGIN,
            layers=layers,
            head=info["head"],
            cpu=1000 * (perf_counter() - begin),
        )

    def clothes(self):
        t = self.rig.renderer.tracks["torso"]
        self.coats = [self.image(f"coat.{i}", im) for i, im in enumerate(t.cloth)]
        self.flow = [
            self.image(f"panel.flow.{i}", im)
            for i, im in enumerate(t.late.project.flow)
        ]
        self.lining = self.image("lining.L", t.hidden)
        self.panels = [[strip(p.rows) for p in cloth.panels(t, i)] for i in (0, 1)]
        self.spec["seams"].update(garment=self.panels, sleeveUV=s.SLEEVE_UV)

    def sleeve(self, add, t, yaw):
        rows = r19.sleeve_pose(yaw)
        u = (yaw - 45) / 45
        dst = strip(rows)
        src = strip(t.sheet.rows)
        socket = np.interp(u, [0, 0.5, 1], [425, 431, 440])
        z = np.full_like(dst, -3)
        z[..., 1] -= (dst[..., 1] - socket) * 0.25 + (dst[..., 0] - rows[1, 3]) * 0.045
        add(
            "lining",
            (220, 392, 410, 626),
            [self.lining],
            [[4, 4, 0, 0]] * 2,
            u,
            yaw,
            self.lattice(dst, src, src, z),
            extra=[socket, rows[1, 3], 0, 0],
        )

    def coat(self, add, t, yaw):
        k, v = t.locate(yaw)
        q = float(
            np.interp(
                yaw,
                self.rig.visual_yaw["torso"][:, 1],
                self.rig.visual_yaw["torso"][:, 0],
            )
        )
        u = tracking_weight(v)
        imgs = self.coats[k : k + 2]
        xf = [transform(p) for p in t.patches[k : k + 2]]
        origins = [p.crop_origin for p in t.patches[k : k + 2]]
        a, b = self.panels[k]
        z = np.linspace(4, 2, a.shape[1])[None, :, None]
        add(
            "garment",
            (132, 382, 429, 591),
            imgs,
            xf,
            u,
            q,
            self.lattice(s.resolved(a, b, u), a, b, z),
            k,
            org=origins,
        )
        if not k:
            self.nape_pass(add, q, False)
            return
        u += 0.047 * np.sin(2 * np.pi * u)
        a, b = map(strip, r19_panels.PINS)
        add(
            "panel",
            (132, 382, 429, 591),
            imgs + self.flow,
            xf,
            u,
            q,
            self.lattice(s.resolved(a, b, u), a, b, 3),
            1,
            org=origins,
        )


CURVES = dict(
    rimA=...,
    rimB=...,
    jawA=...,
    jawB=...,
    temple=...,
    parallax=...,
    slot=...,
    stemA=s.STEM[0],
    stemB=s.STEM[1],
    neckLine=...,
    trimA=...,
    trimB=...,
    outerA=...,
    outerB=...,
)
