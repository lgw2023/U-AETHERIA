"""Timed independent contexts. Use a new browser page per comparison."""

import sys
from datetime import datetime
from pathlib import Path
from playwright.sync_api import sync_playwright
from .r20_perf import PLAY, CONTROL, save_json


def run(url, out):
    out.mkdir(mode=0o700, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=[
                "--use-angle=metal",
                "--disable-background-networking",
                "--enable-precise-memory-info",
            ],
        )
        for name, hz, duration, walk in [
            ("control", 0, 0, False),
            ("cold", 30, 6500, True),
            ("warm", 30, 6500, True),
            ("short", 0, 3000, False),
            ("continuation", 30, 60500, True),
            ("turn30", 30, 60500, False),
            ("turn60", 60, 60500, False),
        ]:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(url + ("#cold" if name == "cold" else ""))
            page.locator("html[data-ready=true]").wait_for(state="attached")
            page.evaluate("review.manual()")
            if name == "control":
                page.screenshot(path=out / "studio.png")
                rec = page.evaluate(CONTROL)
                save_json(out / "control.json", rec)
                assert all(
                    rec[k]
                    for k in (
                        "stable",
                        "restored",
                        "blank",
                        "stale",
                        "oldRejected",
                        "retired",
                    )
                )
                assert {"Walking", "Starting", "Braking", "Idle", "Turn"} <= {
                    v["mode"] for v in rec["rows"]
                }
                assert rec["rows"][-1]["mode"] == "Idle"
                release = rec["release"]
            else:
                for w, rate in (
                    [(w, h) for w in (186, 372, 564) for h in (60, 30)]
                    if name == "short"
                    else [(564, hz)]
                ):
                    label = f"{w}-{rate}" if name == "short" else name
                    start = datetime.now().astimezone().isoformat()
                    rec = page.evaluate(PLAY, [w, rate, duration, walk])
                    rec.update(
                        walkTiming=page.evaluate("review.drainWalk()"),
                        start=start,
                        end=datetime.now().astimezone().isoformat(),
                    )
                    save_json(out / (label + ".json"), rec)
                    print(
                        label,
                        len(rec["samples"]),
                        len(rec["gpu"]),
                        rec["walkTiming"]["pending"],
                        flush=True,
                    )
                    assert rec["elapsed"] >= duration and not any(
                        rec["previous"].values()
                    )
                    assert not rec["error"] and not rec["walkTiming"]["error"]
                    if walk:
                        assert rec["modes"]["Walking"] and rec["modes"]["Turn"]
                release = page.evaluate("review.revoke()")
            save_json(out / (name + "-release.json"), release)
            assert not any(release["release"].values()) and not any(
                release["ownership"].values()
            )
            page.close()
        browser.close()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
