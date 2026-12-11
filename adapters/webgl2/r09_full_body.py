"""Serve both registered D36 views through one LOCO session and review canvas."""
import argparse
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from http.server import HTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from r05_live import HERE, LiveWorkshop, PlanSession, load_profile, packet

PROFILE_PATH = HERE.parent / "loco/profiles/r09-full-body-d36.json"
SOURCES = {
    "left": ("s04", "s04UpperRegistration"),
    "right": ("s05", "s05UpperRegistration"),
}


class FullBodySession(PlanSession):
    def __init__(self, views, clock=None):
        super().__init__(*views["left"], clock)
        self.views = views
        self.pending = None
        self.restart = False
        self.hidden = False
        self.was_running = False
        self.sequence = 0
        self.idle_frame = None
        self.direction_request = None

    def sample(self, action=None, presented=None, request_id=None):
        now = self.clock()
        self.plan.advance(now)
        direction_events = []

        def direction_event(status, request, side):
            if request is not None:
                direction_events.append(dict(status=status, request=request, side=side,
                                             monotonicSeconds=float(now), generation=self.generation,
                                             sequence=self.sequence + 1))

        if action in ("face-left", "face-right"):
            side = action.removeprefix("face-")
            if side != self.plan.facing:
                if self.pending is None:
                    self.restart = self.plan.cycle is not None and not self.plan.paused
                if self.pending:
                    direction_event("replaced", self.direction_request, self.pending)
                self.pending = side
                self.direction_request = request_id
                self.generation += int(self.plan.stop(now))
                direction_event("accepted", request_id, side)
            elif self.pending and self.pending != side:
                direction_event("retired", self.direction_request, self.pending)
                direction_event("current-direction", request_id, side)
                self.pending = self.direction_request = None
            else:
                direction_event("current-direction", request_id, side)
        elif action == "hide" and not self.hidden:
            self.hidden = True
            self.was_running = self.plan.pause(now)
            self.generation += int(self.was_running)
        elif action == "show" and self.hidden:
            self.hidden = False
            if self.was_running:
                self.generation += int(self.plan.resume(now))
            self.was_running = False
        elif action == "stop":
            self.restart = False
            self.generation += int(self.plan.stop(now))
        elif action == "play":
            if not self.hidden:
                if self.pending or self.restart:
                    self.restart = True
                else:
                    self.generation += int(self.plan.play(now))
        elif action in ("pause", "resume"):
            if not self.hidden and not self.pending and not (action == "pause" and self.restart):
                self.generation += int(getattr(self.plan, action)(now))
        elif action not in (None, "hide", "show"):
            raise ValueError("Unknown full-body action")

        # The browser acknowledges a submitted neutral frame before changing
        # registrations. After the switch it acknowledges the new neutral
        # frame before starting again with the new feet.
        neutral_committed = (self.idle_frame is not None and self.idle_frame[0] == self.generation and
                             presented is not None and self.idle_frame[1] <= presented <= self.sequence)
        if not self.hidden and self.plan.cycle is None and neutral_committed:
            if self.pending:
                spec, candidate = self.views[self.pending]
                if not self.plan.reorient(spec, candidate, now):
                    raise RuntimeError("Could not rebind stopped D36 pose")
                self.generation += 1
                direction_event("completed", self.direction_request, self.pending)
                self.pending = self.direction_request = None
            elif self.restart:
                self.restart = False
                self.generation += int(self.plan.play(now))
        pose = self.plan.snapshot()
        self.sequence += 1
        if pose.status == "Idle":
            if self.idle_frame is None or self.idle_frame[0] != self.generation:
                self.idle_frame = (self.generation, self.sequence)
        else:
            self.idle_frame = None
        state = dict(packet(pose, self.generation, self.plan.scale), sequence=self.sequence, hidden=self.hidden,
                     pending=self.pending, restart=self.restart, cycle=pose.cycle_mode, profile=pose.profile_id)
        if direction_events:
            state["directionEvents"] = direction_events
        return state


class FullBodyWorkshop(LiveWorkshop):
    preview = None
    def log_request(self, code="-", size="-"):
        if not self.path.startswith("/motion"):
            super().log_request(code, size)

    def motion(self, action=None):
        query = parse_qs(urlsplit(self.path).query)
        presented = int(query["presented"][0]) if "presented" in query else None
        request_id = int(query["request"][0]) if "request" in query else None
        return json.dumps(self.session.sample(action, presented, request_id)).encode()

    def do_GET(self):
        path = urlsplit(self.path).path
        if self.local() and path == "/motion":
            self.send_data(self.motion())
        elif self.local() and path == "/full-body-profile.json":
            self.send_data(PROFILE_PATH.read_bytes())
        elif self.local() and path == "/live":
            html = (HERE / "r05-live.html").read_text().replace("/live-page.mjs", "/r09-live-page.mjs")
            html = html.replace('Avatar Studio R05 · 栖光 S05 步态', 'Avatar Studio R09 · 栖光双向 D36')
            html = html.replace('栖光 S05 步态', '栖光双向 D36').replace('Avatar Studio R05</span>', 'Avatar Studio R09</span>')
            start, end = html.index('        <label for="speed">'), html.index('        <output id=')
            html = html[:start] + '''        <label for="direction">方向</label>
        <select id="direction" disabled>
          <option value="left">左向</option>
          <option value="right">右向</option>
        </select>
''' + html[end:]
            if self.preview:
                html = html.replace('栖光双向 D36', '栖光双向足部滚动').replace('Avatar Studio R09', 'Avatar Studio R12')
                html = html.replace("<body>", '<body data-foot-preview="r12">')
            self.send_data(html.encode(), "text/html; charset=utf-8")
        elif self.local() and path in ("/r09-live-page.mjs", "/motion-diagnostics.mjs"):
            self.send_data((HERE / path[1:]).read_bytes(), "text/javascript")
        elif self.local() and path.startswith(("/package/left/", "/package/right/")) and path.rsplit("/", 1)[-1] in {
                "r05-live.mjs", "row-rig.mjs", "r07-near-arm.mjs", "r09-s04-upper.mjs", "r08-s05-upper.mjs"}:
            self.send_data((HERE / path.rsplit("/", 1)[-1]).read_bytes(), "text/javascript")
        else:
            super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self.local() or not path.startswith("/motion/"):
            self.send_data(b"{}", status=403)
            return
        try:
            self.send_data(self.motion(path.removeprefix("/motion/")))
        except ValueError:
            self.send_data(b"{}", status=400)


def registered_catalog(materials, registrations):
    profile = json.loads(PROFILE_PATH.read_bytes())
    catalog, views, rigs = {}, {}, {}
    for side, (view, registration_key) in SOURCES.items():
        candidate, rig, _, _ = load_profile(view, materials, "d36")
        path = registrations[side] / "package"
        files = {entry.name: entry.read_bytes() for entry in path.iterdir() if entry.suffix in (".json", ".png")}
        chart = json.loads(files["chart.json"])
        registration = chart[registration_key]
        source = registration["sourceSha256"] if side == "left" else registration
        expected = profile["views"][side]
        if (source != expected["sourceSha256"] or candidate.profile_id != expected["lowerProfile"] or
                chart["profile"] != candidate.profile_id or chart["facing"] != side or
                sha256(files["chart.json"]).hexdigest() != expected["chartSha256"] or
                sha256(files["mask-recipe.json"]).hexdigest() != expected["maskRecipeSha256"]):
            raise ValueError(f"Unexpected {side} registration in {profile['id']}")
        for part in chart["parts"]:
            if sha256(files[part["texture"]]).hexdigest() != part["padded_png_sha256"]:
                raise ValueError(f"Unexpected texture {part['id']}")
        views[side] = rig.spec, candidate
        rigs[side] = rig
        catalog[side] = {"name": candidate.profile_id, "files": files}
    return catalog, views, rigs


@contextmanager
def server_for(materials, registrations, port=0, *, clock=None):
    catalog, views, _ = registered_catalog(materials, registrations)
    handler = partial(FullBodyWorkshop, session=FullBodySession(views, clock), catalog=catalog)
    with HTTPServer(("127.0.0.1", port), handler) as server:
        yield server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("s04", type=Path)
    parser.add_argument("s05", type=Path)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    with server_for(args.materials, {"left": args.s04, "right": args.s05}, args.port) as server:
        print(f"http://127.0.0.1:{server.server_port}/live", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
