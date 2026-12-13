"""Standalone R20 Studio. A single acknowledged LOCO clock per browser lease."""

import argparse
import json
from dataclasses import replace
from fractions import Fraction
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from threading import RLock
from time import monotonic

import cv2
import numpy as np
from r05_live import packet
from r09_full_body import FullBodyWorkshop, registered_catalog
from s04_walk import StaggeredPlan

from adapters.loco.r14_witness import SIZE, STAGE
from adapters.loco.r19_witness import builder
from adapters.loco.turn import TurnPlan, TurnProfile
from adapters.loco.turn_control import TurnSession
from adapters.loco.turn_witness import PROFILE

from .r20 import Model, encode

HERE = Path(__file__).parent
PROFILE_DATA = json.loads(PROFILE.read_text())


class Clock(TurnSession):
    lead = "R"

    def issue(self, now):
        prior = self.plan
        p = super().issue(now)
        if p and prior is None and self.plan and self.lead == "L":
            self.plan = TurnPlan(
                self.profile,
                self.facing,
                self.active.target,
                p.root_world,
                self.walk.stage,
                lead=self.lead,
            )
            self.in_flight = p = replace(p, turn=self.plan.sample(self.elapsed))
        return p


class Lease:
    def __init__(self, views, model):
        walk = StaggeredPlan(*views["right"], STAGE)
        self.clock = Clock(
            walk,
            {"right": views["right"]},
            TurnProfile.read(PROFILE_DATA),
            {("front", "right"), ("right", "front")},
        )
        self.model = model
        self.request = 0
        self.last = monotonic()
        self.scrub = 45.0

    def sample(self, msg):
        self.last = monotonic()
        c = self.clock
        at = Fraction(round(float(msg["time"]) * 1000), 1000000)
        if c.in_flight:
            p = c.in_flight
            c.submit(p, drawn=[p.generation, p.sequence] == msg.get("ack"))
        if msg.get("lead") in ("L", "R"):
            c.lead = msg["lead"]
        for action in msg.get("commands", []):
            if action == "revoke":
                c.retire(max(at, c.now))
                return dict(retired=True)
            if isinstance(action, dict):
                yaw = float(action["yaw"])
                if not 0 <= yaw <= 90:
                    raise ValueError("Outside calibrated arc")
                if (
                    c.plan is None
                    and c.pending is None
                    and c.walk.snapshot().status == "Idle"
                ):
                    self.scrub = yaw
            elif action in ("front", "right", "play"):
                if self.scrub is not None:
                    # A drag displays an unplanted inspection pose. Start
                    # the next four-step route at its registered source.
                    c.facing = "right" if action == "front" else "front"
                    if c.facing == "front":
                        c.parked_pose = TurnPlan(
                            c.profile,
                            "front",
                            "right",
                            c.walk.snapshot().root_world,
                            STAGE,
                            lead=c.lead,
                        ).sample(0)
                    c.neutral_presented = False
                self.scrub = None
                target = "right" if action == "play" else action
                if target != c.facing or c.active or c.pending:
                    self.request += 1
                    c.command("face", at, target=target, request=self.request)
                if action == "play":
                    c.command("play", at)
            elif action in ("pause", "resume", "stop", "hide", "show"):
                if action == "stop":
                    self.scrub = None
                c.command(action, at)
            else:
                raise ValueError("Unknown command")
        p = c.issue(at)
        if p is None:
            return dict(hidden=True)
        root = p.root_world
        # Side-follow camera only cancels horizontal world travel. Foot
        # contact and root remain in the absolute R13 coordinate system.
        camera = STAGE.project(root)[0] - STAGE.origin_xy_px[0]
        state = dict(
            generation=p.generation,
            sequence=p.sequence,
            events=p.events,
            paused=p.paused,
            root=root,
            camera=camera,
            facing=p.facing,
            lead=c.lead,
        )
        if self.scrub is not None:
            return dict(**state, mode="Scrub", frame=self.model.pose(self.scrub))
        if p.turn or p.neutral:
            pose = p.turn or p.neutral
            feet = tuple(
                replace(f, stage_xy=(f.stage_xy[0] - camera, f.stage_xy[1]))
                for f in pose.feet
            )
            origin = np.array(STAGE.project(root)) - [camera, 0]
            return dict(
                **state,
                mode="Turn" if p.turn else "Idle",
                phase=pose.phase,
                support=pose.support,
                elapsed=float(c.elapsed),
                contact={
                    f.side: [f.contact, f.contact_yaw, f.yaw, f.world] for f in feet
                },
                frame=self.model.pose(pose.yaw, origin, feet=feet, root_depth=root[0]),
            )
        view = PROFILE_DATA["views"][p.facing]
        scale = 620 / view["bodyHeightPx"]
        ax, ay = view["anchorPx"]
        walk = packet(p.walk, p.generation, view["bodyHeightPx"])
        walk["sequence"] = p.sequence
        return dict(
            **state,
            mode=p.walk.status,
            walk=walk,
            rect=[282 - scale * ax, 680 - scale * ay, 1086 * scale, 1448 * scale],
        )


def server_for(model, catalog, views, port=0):
    revision = getattr(model, "revision", "r20")
    leases = {}
    lock = RLock()
    spec = encode(model.spec)

    class Local(FullBodyWorkshop):
        def log_request(self, *args):
            pass

        def do_GET(self):
            if not self.local():
                return self.send_error(403)
            name = self.path[1:]
            if name in getattr(model, "local_assets", {}):
                return self.send_data(*model.local_assets[name])
            if name == "surface":
                return self.send_data(spec)
            if name.startswith("texture/") and name[8:] in model.blobs:
                return self.send_data(model.blobs[name[8:]], "application/octet-stream")
            if name in (
                "",
                revision + ".mjs",
                revision + "-live.mjs",
                "r20.css",
                revision + ".frag",
            ):
                file = HERE / (name or getattr(model, "page", revision + ".html"))
                typ = {".html": "text/html", ".css": "text/css"}.get(
                    file.suffix, "text/javascript"
                )
                return self.send_data(file.read_bytes(), typ + "; charset=utf-8")
            if name.startswith("motion") or name == "live":
                return self.send_error(404)
            super().do_GET()

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            if (
                not self.local()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or not 0 < size < 4096
            ):
                return self.send_error(403)
            msg = json.loads(self.rfile.read(size))
            with lock:
                if self.path == "/lease":
                    for key, lease in list(leases.items()):
                        if monotonic() - lease.last > 3600:
                            leases.pop(key)
                    if len(leases) >= 12:
                        return self.send_error(429)
                    key = token_urlsafe()
                    leases[key] = getattr(model, "lease", Lease)(views, model)
                    return self.send_data(encode(dict(key=key)))
                key = msg.get("key")
                if self.path != "/pose" or key not in leases:
                    return self.send_error(410)
                try:
                    data = leases[key].sample(msg)
                except (KeyError, TypeError, ValueError, OverflowError):
                    return self.send_error(400)
                if data.get("retired"):
                    del leases[key]
            self.send_data(encode(data))

    return ThreadingHTTPServer(
        ("127.0.0.1", port), partial(Local, catalog=catalog, session=None)
    )


def create(args, model_class=Model):
    cv2.setNumThreads(1)
    rig, ch, _, __, reg = builder(
        args.front,
        args.side,
        args.middle,
        args.package,
        SIZE,
        head_reference=args.g02,
        art=args.art,
    )
    model = model_class(rig, ch, reg)
    catalog, views, _ = registered_catalog(
        args.materials, {"left": args.s04, "right": args.s05}
    )
    return server_for(model, catalog, views, args.port)


def parse(*, r25=False):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (
        "front",
        "side",
        "middle",
        "package",
        "g02",
        "art",
        "materials",
        "s04",
        "s05",
    ):
        parser.add_argument(key, type=Path)
    parser.add_argument("--port", type=int, default=0)
    if r25:
        parser.add_argument("--garment", type=Path)
    return parser.parse_args()


if __name__ == "__main__":
    with create(parse()) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
