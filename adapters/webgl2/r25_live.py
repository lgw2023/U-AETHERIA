"""Run the R25 study or its nape-only fallback in the local R21 Studio."""

from fractions import Fraction
from functools import partial
from hashlib import sha256
import json

from PIL import Image
import numpy as np

from adapters.loco.r25_idle import Companion, apply
from adapters.loco.turn_parts import premultiply
from . import r20_live as live
from .r25 import Model


def eyes(root):
    """Register closed lashes, backing, aperture and iris in native E02 space."""

    def checked(file, expected):
        if sha256(file.read_bytes()).hexdigest() != expected:
            raise ValueError("Unregistered E02 asset " + file.name)
        return file

    files = json.loads(
        checked(
            root / "manifest.json",
            "519b04f819e2456b68e4762929299d578b101457ab7689946d2bdce5f0ffc0fd",
        ).read_bytes()
    )["files"]
    r = json.loads(
        checked(
            root / "recipe.json",
            "a3b9afeaa4a823b25f597077a5691d6bc8c326fb48643e045a7e35d09b2c7418",
        ).read_bytes()
    )

    def stack(keys):
        tile = Image.new("RGBA", (512, 176))
        for key in keys:
            name = "layers/" + key + ".png"
            x, y = r["sources"][key]["offset"]
            with Image.open(checked(root / name, files[name]["sha256"])) as im:
                tile.alpha_composite(im, (x - 304, y - 536))
        return tile

    def both(*patterns):
        return stack([p.format(side) for side in "LR" for p in patterns])

    skin = both("Paint_Screen{}_skin")
    sclera = both("Paint_Screen{}_sclera")
    iris = stack([e["target"] for e in r["parameters"]["gaze"]["effects"]])
    rim = both(
        "Screen{}_sclera", "Screen{}_cover", "Screen{}_upper_lid", "Screen{}_lower_lid"
    )
    closed = both("Paint_ClosedLash{}", "Paint_ClosedFold{}")
    hair = both("Screen{}_hair")
    atlas = np.vstack([np.asarray(t) for t in (skin, sclera, iris, rim, closed, hair)])
    return premultiply(atlas).astype("f")


class Lease(live.Lease):
    def __init__(self, views, model):
        super().__init__(views, model)
        self.scrub = None
        self.motion = Companion()
        self.started = False
        c = self.clock
        c.facing = "front"
        c.parked_pose = live.TurnPlan(
            c.profile, "front", "right", c.walk.snapshot().root_world, live.STAGE
        ).sample(0)

    def ready(self):
        c = self.clock
        return (
            self.scrub is None
            and c.facing == "front"
            and not (c.active or c.pending or c.play_queued or c.hidden or c.paused)
            and c.walk.snapshot().status == "Idle"
        )

    requests = ("acknowledge",)

    def trigger(self, name, generation, ticket, current, ready):
        return self.motion.request(generation, ticket, current, ready)

    def sample(self, msg):
        c, m = self.clock, self.motion
        at = Fraction(round(float(msg["time"]) * 1000), 1000000)
        if "revoke" in msg.get("commands", []):
            return super().sample(dict(msg, commands=["revoke"]))
        if at < c.now:
            raise ValueError("Clock moved backwards")
        notes = []
        actions = msg.get("commands", [])
        takeover = any(
            a in ("stop", "front", "right", "play", "revoke")
            or isinstance(a, dict)
            and "yaw" in a
            for a in actions
        )
        if self.started and self.ready() and m.advance(float(at - c.now)):
            notes.append("completed")
        self.started = True
        forwarded = []
        for a in actions:
            if isinstance(a, dict) and (
                name := next((k for k in self.requests if k in a), None)
            ):
                reply = self.trigger(
                    name,
                    a["generation"],
                    a[name],
                    c.generation,
                    self.ready() and not takeover and not forwarded,
                )
                notes.append(reply)
            elif a == "idle":
                if self.ready() and not takeover:
                    m.enabled = True
            else:
                forwarded.append(a)
        if takeover:
            if m.start is not None:
                notes.append("interrupted")
            m.cancel("stop" in actions)
        # LOCO owns the generation. Invalidate only after its previous
        # presentation has been acknowledged, before issuing the next one.
        if (
            "accepted" in notes
            or "exiting" in notes
            or "completed" in notes
            or "interrupted" in notes
            or "stop" in actions
        ):
            if c.in_flight:
                p = c.in_flight
                c.submit(p, drawn=msg.get("ack") == [p.generation, p.sequence])
            c._invalidate()
        data = super().sample(dict(msg, commands=forwarded))
        data["motionEvents"] = notes
        if (
            data.get("mode") == "Idle"
            and data["facing"] == "front"
            and m.enabled
            and not (c.pending or c.play_queued)
        ):
            data["motion"] = "Acknowledge" if m.start is not None else "Idle"
            data["channels"] = m.pose()
            apply(data["frame"], data["channels"])
        return data


class LiveModel(Model):
    page = "r25.html"
    lease = Lease

    def __init__(self, *args, front, **kw):
        super().__init__(*args, **kw)
        self.spec["eyes25"] = self.image("eyes.E02", eyes(front))


if __name__ == "__main__":
    args = live.parse(r25=True)
    binding = partial(
        LiveModel, front=args.front, study=bool(args.garment), art=args.garment
    )
    with live.create(args, binding) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
