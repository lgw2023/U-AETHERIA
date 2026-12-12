"""Exercise actual browser canvas commits for R14 and the registered R09 walk."""

import argparse
from base64 import b64decode, b64encode
from fractions import Fraction as F
from functools import partial
from http.server import HTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from PIL import Image
from s04_walk import StaggeredPlan

from .r14_assets import build, load_json
from .r14_witness import SIZE, STAGE, save_json
from .turn import TurnProfile
from .turn_control import TurnSession
from .turn_preview import TurnPreview
from .turn_witness import PROFILE


class CanvasSink:
    def __init__(self, page, output):
        self.page = page
        self.output = output
        self.trace = []
        self.capture = False

    def clear(self):
        self.page.evaluate("r14Surface.clear()")

    def commit(self, frame):
        from r05_live import packet as walking_packet

        packet = frame.presentation
        info = dict(
            sequence=packet.sequence,
            generation=packet.generation,
            yaw=packet.turn.yaw if packet.turn else None,
            walkState=packet.walk.status if packet.walk else None,
            events=list(packet.events),
        )
        payload = dict(sequence=packet.sequence, generation=packet.generation)
        if frame.pixels is not None:
            buffer = BytesIO()
            Image.fromarray(frame.pixels).save(buffer, format="PNG", compress_level=1)
            payload["pixels"] = b64encode(buffer.getvalue()).decode()
        else:
            rendered = packet.walk
            view = load_json(PROFILE)["views"][packet.facing]
            scale = STAGE.body_height_px / view["bodyHeightPx"]
            x, y = STAGE.project(rendered.root_world)
            ax, ay = view["anchorPx"]
            payload["walk"] = walking_packet(
                rendered, packet.generation, view["bodyHeightPx"]
            )
            payload["walk"]["sequence"] = packet.sequence
            payload["walkRect"] = [
                x - scale * ax,
                y - scale * ay,
                1086 * scale,
                1448 * scale,
            ]
        receipt = self.page.evaluate("frame => r14Surface.commit(frame)", payload)
        if not receipt:
            return False
        self.trace.append(dict(**info, **{"readback": receipt}))
        if self.capture:
            png = self.page.evaluate("r14Surface.png()")
            (self.output / f"canvas-{packet.sequence:04}.png").write_bytes(
                b64decode(png)
            )
        return True


def exercise(session, sink, rig):
    preview = TurnPreview(session, rig, sink)
    now = F(0)

    def command(action, **request):
        return preview.command(action, now, **request)

    def present(capture=False):
        packet = preview.issue(now)
        assert packet is not None
        sink.capture = capture
        assert preview.publish(preview.draw(packet))
        return packet, sink.trace[-1]["readback"]["sha"]

    assert present()[0].walk.status == "Idle"
    command("face", target="front", request=1)
    assert present(True)[0].turn.yaw == 90
    now += F(37, 100)
    stale = preview.draw(preview.issue(now))
    previous_display = sink.page.evaluate("r14Surface.read()")
    command("pause")
    assert not preview.publish(stale)
    assert sink.page.evaluate("r14Surface.read()") == previous_display
    held, held_sha = present(True)
    now += F(1, 5)
    assert present()[1] == held_sha
    before_hide = preview.draw(preview.issue(now))
    command("hide")
    assert (
        preview.issue(now) is None and sink.page.evaluate("r14Surface.read()") is None
    )
    now += F(1, 2)
    command("show")
    assert not preview.publish(before_hide)
    assert sink.page.evaluate("r14Surface.read()") is None
    assert present()[1] == held_sha
    command("resume")
    command("face", target="right", request=2)
    command("face", target="front", request=3)
    command("face", target="right", request=4)
    command("stop")
    now += F(1, 2)
    assert 0 < present(True)[0].turn.yaw < held.turn.yaw
    now += F(1)
    assert present(True)[0].turn.ended and session.facing == "front"
    assert present()[0].neutral.yaw == 0
    command("face", target="right", request=5)
    command("play")
    assert present(True)[0].turn.yaw == 0
    now += F(3, 4)
    assert 0 < present(True)[0].turn.yaw < 90
    now += F(3, 4)
    assert present(True)[0].turn.ended
    assert present(True)[0].walk.status == "Starting"
    now += F(7, 10)
    assert present(True)[0].walk.status == "Walking"
    running = now
    command("face", target="front", request=6)
    states = []

    for _ in range(40):
        now += F(1, 15)
        packet, _ = present(capture=len(states) < 3)
        if packet.turn is not None:
            assert "Braking" in states and "Idle" in states and now > running
            break
        states.append(packet.walk.status)
    else:
        raise AssertionError("No actual brake-to-turn frame")
    now += F(71, 100)
    assert 0 < present(True)[0].turn.yaw < 90
    now += F(1)
    assert present(True)[0].turn.ended
    command("face", target="right", request=7)
    assert present(True)[0].turn.yaw == 0
    now += F(3, 5)
    stale = preview.draw(preview.issue(now))
    command("policy-revoked")
    assert preview.issue(now) is None and not preview.publish(stale)
    assert sink.page.evaluate("r14Surface.read()") is None
    assert not command("play")
    events = [event for frame in sink.trace for event in frame["events"]]
    assert {row["request"] for row in events if row["status"] == "completed"} == {
        1,
        5,
        6,
    }
    return dict(
        commits=len(sink.trace),
        events=events,
        brakeStates=states,
        heldPixelHash=held_sha,
        staleGenerationRejected=True,
        hiddenSurfaceCleared=True,
        policyRevocationCleared=True,
        leaseRetirement=session.events,
        frames=sink.trace,
    )


def main(asset_builder=build, argv=None):
    # Reuse the frozen R09 WebGL2 loader and immutable registered atlas files.
    from r05_live import DEFAULT_CHROME, sync_playwright
    from r09_full_body import FullBodySession, FullBodyWorkshop, registered_catalog

    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "front",
        "side",
        "middle",
        "side_package",
        "materials",
        "s04",
        "s05",
        "output",
    ):
        parser.add_argument(name, type=Path)
    args = parser.parse_args(argv)
    args.output.mkdir(mode=0o700)
    turn, *_ = asset_builder(args.front, args.side, args.middle, args.side_package, SIZE)
    catalog, views, _ = registered_catalog(
        args.materials, {"left": args.s04, "right": args.s05}
    )
    profile = TurnProfile.read(load_json(PROFILE))

    class Workshop(FullBodyWorkshop):
        def do_GET(self):
            path = urlsplit(self.path).path
            if self.local() and path == "/turn-canvas":
                w, h = SIZE
                self.send_data(
                    (
                        f'<!doctype html><meta charset="utf-8"><title>R14 Studio</title>'
                        f'<canvas width="{w}" height="{h}"></canvas>'
                        '<script type="module" src="/r14-turn-canvas.mjs"></script>'
                    ).encode(),
                    "text/html; charset=utf-8",
                )
            elif self.local() and path == "/r14-turn-canvas.mjs":
                module = Path(__file__).parents[1] / "webgl2/r14-turn-canvas.mjs"
                self.send_data(module.read_bytes(), "text/javascript")
            else:
                super().do_GET()

    handler = partial(Workshop, session=FullBodySession(views), catalog=catalog)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--use-angle=metal"],
                )
                try:
                    page = browser.new_page()
                    page.on("pageerror", lambda error: print(error, flush=True))
                    page.goto(f"http://127.0.0.1:{server.server_port}/turn-canvas")
                    page.locator("html[data-turn-ready=true]").wait_for(
                        state="attached"
                    )
                    walk = StaggeredPlan(*views["right"], STAGE)
                    session = TurnSession(
                        walk,
                        {"right": views["right"]},
                        profile,
                        {("front", "right"), ("right", "front")},
                    )
                    report = exercise(session, CanvasSink(page, args.output), turn)
                    resources = page.evaluate("r14Surface.dispose()")
                    assert not any(resources.values()), resources
                    report["released"] = resources
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
    save_json(args.output / "control.json", report)
    print(report["commits"], report["brakeStates"])


if __name__ == "__main__":
    main()
