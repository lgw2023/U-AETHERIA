"""Verify a single rolling preview, including masked rendering through rebinds."""
import argparse
from fractions import Fraction
from itertools import count
from pathlib import Path
from threading import Thread

from r05_live import DEFAULT_CHROME, save, sync_playwright
from r09_full_body_check import encode, exercise, motion
from r12_preview import server_for


def park(page):
    page.goto(page.url + "?diagnostics")
    motion(page, "Idle", "right")
    page.click("#play")
    motion(page, "Walking", "right")
    with page.expect_response(lambda response: "/motion/hide" in response.url) as hidden:
        page.evaluate("""() => {
          Object.defineProperties(document, {
            hidden: {value:true,configurable:true}, visibilityState: {value:'hidden',configurable:true},
          });
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
    paused = hidden.value.json()
    assert paused["hidden"] and paused["movement"][2] == "Paused"
    parked = page.evaluate("avatarStudio.snapshot()")
    page.wait_for_timeout(180)
    assert page.evaluate("avatarStudio.snapshot()") == parked
    with page.expect_response(lambda response: "/motion/show" in response.url) as shown:
        page.evaluate("""() => {
          delete document.hidden;
          delete document.visibilityState;
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
    resumed = shown.value.json()
    assert resumed["generation"] == paused["generation"]+1 and not resumed["hidden"]
    for key in ("rootOffset", "feet", "contactTiming"):
        assert resumed[key] == paused[key], key
    motion(page, "Walking", "right")
    assert page.evaluate("old => avatarStudio.present(old)", paused) == "stale"
    page.click("#stop")
    motion(page, "Idle", "right")
    assert all(not any(items.values()) for items in page.evaluate("avatarStudio.dispose().released").values())
    return dict(parkedNoSubmissions=True, frozenRollAndTargets=True, staleRejected=True,
                hiddenGeneration=paused["generation"], resumedGeneration=resumed["generation"])


def verify_rolling(frames):
    peak, rebinding = 0, 0
    states = {side: set() for side in ("left", "right")}
    previous = None
    for frame in frames:
        packet = frame["packet"]
        contacts = frame["contacts"]
        for contact in contacts.values():
            peak = max(peak, contact["lockErrorPx"])
            states[packet["facing"]].add(contact["state"])
        if packet["movement"][2] == "Idle":
            assert all(foot["state"] == "FlatSupport" and foot["angle"] == 0 for foot in contacts.values())
        if previous and previous["packet"]["facing"] != packet["facing"]:
            assert frame["amount"] == previous["amount"] == 0
            assert all(foot["state"] == "FlatSupport" and foot["angle"] == 0
                       for group in (contacts, previous["contacts"]) for foot in group.values())
            rebinding += 1
        previous = frame
    assert peak < 1e-8 and rebinding >= 2
    assert all(options == {"FlatSupport", "HeelContact", "Swing", "ToeContact"} for options in states.values()), states
    return dict(maxWorldAnchorErrorPx=peak, neutralRebindings=rebinding,
                contacts={side:sorted(options) for side, options in states.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("materials", "s04", "s05", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--roll", type=int, choices=(2, 4), required=True)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    ticks = count()
    clock = lambda: Fraction(next(ticks),60)
    with server_for(args.materials, {"left": args.s04, "right": args.s05}, args.roll, clock=clock) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--use-angle=metal"])
                try:
                    page = browser.new_page()
                    summary, frames, footage, final = exercise(page, f"http://127.0.0.1:{server.server_port}/live")
                    summary.update(rolling=verify_rolling(frames), visibility=park(page), rollDegrees=args.roll)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
    save(args.output / "control-frames.json", frames)
    summary["video"] = encode(args.output, footage)
    save(args.output / "control.json", dict(summary=summary,final=final))


if __name__ == "__main__":
    main()
