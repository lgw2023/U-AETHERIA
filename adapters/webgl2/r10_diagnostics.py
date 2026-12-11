"""Short R09 diagnostics for draw gaps and direction request lifecycles."""
import argparse
from pathlib import Path
from threading import Thread
from time import sleep

from r05_live import DEFAULT_CHROME, save, sync_playwright
from r09_full_body import server_for
from r09_full_body_check import motion


def exercise(page, url):
    page.goto(url + "?diagnostics")
    motion(page, "Idle", "left")
    startup = page.evaluate("avatarStudio.diagnostics().lifecycle")
    assert [event["kind"] for event in startup if event["kind"].startswith("load-")] == [
        "load-start", "load-end", "load-start", "load-end"]
    page.evaluate("avatarStudio.request('play')")
    motion(page, "Walking", "left")

    def delay(route):
        sleep(.09)
        route.continue_()

    pattern = "**/motion?presented=*"
    page.route(pattern, delay, times=1)
    page.wait_for_function("""() => avatarStudio.diagnostics().gaps.some(gap =>
        gap.events.some(event => event.kind === 'response' && event.durationMs >= 85))""")

    page.evaluate("""() => {
        avatarStudio.request('face-right');
        avatarStudio.request('face-right');
        avatarStudio.request('face-left');
        avatarStudio.request('face-right');
    }""")
    motion(page, "Walking", "right")
    page.evaluate("avatarStudio.request('pause')")
    paused = motion(page, "Paused", "right")
    page.wait_for_timeout(140)
    page.evaluate("avatarStudio.request('resume')")
    motion(page, "Walking", "right")
    assert page.evaluate("old => avatarStudio.present(old)", paused["packet"]) == "stale"

    page.evaluate("""() => {
        Object.defineProperty(document, 'hidden', {value: true, configurable: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(140)
    page.evaluate("""() => {
        delete document.hidden;
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_function("""() => avatarStudio.diagnostics().gaps.some(gap =>
        gap.events.some(event => event.kind === 'visibility' && event.action === 'show'))""")
    page.evaluate("avatarStudio.request('stop')")
    motion(page, "Idle", "right")
    report = page.evaluate("avatarStudio.diagnostics()")
    events = [item for item in report["lifecycle"] if item["kind"] == "direction"]
    by_status = {status: [event["request"] for event in events if event["status"] == status]
                 for status in ("accepted", "replaced", "retired", "completed", "current-direction")}
    assert len(by_status["accepted"]) == 3
    assert sorted(by_status["accepted"]) == sorted(by_status["replaced"] + by_status["retired"] + by_status["completed"])
    assert all(len(by_status[status]) == 1 for status in ("replaced", "retired", "completed", "current-direction"))
    presented = [event for event in report["lifecycle"] if event["kind"] == "view-presented"]
    assert [event["request"] for event in presented] == by_status["completed"]
    assert len(report["gaps"]) <= 64 and all(gap["intervalMs"] > 50 for gap in report["gaps"])
    assert any(event["kind"] == "stale" for event in report["lifecycle"])
    report["directionLifecycle"] = by_status
    report["injectedDelayMs"] = 90
    report["released"] = page.evaluate("avatarStudio.dispose().released")
    assert all(not any(items.values()) for items in report["released"].values())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("materials","s04","s05","output"):
        parser.add_argument(arg,type=Path)
    args = parser.parse_args()
    with server_for(args.materials, {"left":args.s04, "right":args.s05}) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking","--use-angle=metal"])
                try:
                    page = browser.new_page()
                    report = exercise(page, f"http://127.0.0.1:{server.server_port}/live")
                    save(args.output, report)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
