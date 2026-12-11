"""Run the bidirectional rolling candidate on one R09 LOCO session."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import HTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

from r05_live import HERE
from r09_full_body import FullBodySession, FullBodyWorkshop, registered_catalog
from r11_feet import PROFILE, SOLE, contact_packet, directed_masks
from r12_feet import S04_JOINTS, S04_SOLE, rolling_mask

SCRIPTS = {"r11-foot-rig.mjs", "joint-rig.mjs", "joint-mask-pose.mjs"}
WEB = {"leg-joints.mjs", "sole-roll.mjs"}


class RollingFullBodySession(FullBodySession):
    def sample(self, action=None, presented=None, request_id=None):
        value = super().sample(action, presented, request_id)
        return contact_packet(value, self.plan.snapshot(), self.plan.reach)


class RollingFullBodyWorkshop(FullBodyWorkshop):
    def __init__(self, *args, preview, **kwargs):
        self.preview = preview
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        name = path.rsplit("/", 1)[-1]
        if self.local() and path == "/foot-preview.json":
            self.send_data(json.dumps(self.preview).encode())
        elif self.local() and (path == "/r12-live-feet.mjs" or
                               path.startswith("/package/left/") and name in SCRIPTS):
            self.send_data((HERE / name).read_bytes(), "text/javascript")
        elif self.local() and path == f"/{name}" and name in WEB:
            self.send_data((HERE.parents[1] / "web" / name).read_bytes(), "text/javascript")
        else:
            super().do_GET()


def assets():
    return {side: dict(definition=json.loads(joints.read_bytes()), profile=json.loads(sole.read_bytes()))
            for side, joints, sole in (("left", S04_JOINTS, S04_SOLE), ("right", PROFILE, SOLE))}


@contextmanager
def server_for(materials, registrations, roll, port=0, *, clock=None):
    if roll not in (2, 4):
        raise ValueError("Use the 2° or 4° rolling preset")
    catalog, views, rigs = registered_catalog(materials, registrations)
    left, right = (catalog[side]["files"] for side in ("left", "right"))
    left["mask-recipe.json"] = rolling_mask(left["mask-recipe.json"])
    right["mask-recipe.json"] = directed_masks(rigs["right"], json.loads(right["chart.json"])["motionLimit"])
    preview = dict(id="QIGUANG-C03-R12-BIDIRECTIONAL-D36-FEET", limits=dict(roll=roll, swing=1), views=assets())
    handler = partial(RollingFullBodyWorkshop, session=RollingFullBodySession(views, clock),
                      catalog=catalog, preview=preview)
    with HTTPServer(("127.0.0.1", port), handler) as server:
        yield server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("materials", "s04", "s05"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--roll", type=int, choices=(2, 4), default=2)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    with server_for(args.materials, {"left": args.s04, "right": args.s05}, args.roll, args.port) as server:
        print(f"http://127.0.0.1:{server.server_port}/live", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
