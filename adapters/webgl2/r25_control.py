"""Exercise the actual Studio including old tickets, hidden draws and D36."""

from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from .r20_perf import CONTROL, save_json

RESPONSE = """async()=>{
 const r=review, canvas=document.querySelector('canvas'), frames=[];
 const tick=async(t,...cmd)=>{
    for(const a of cmd)r.command(a);
    const {p,result}=await r.step(t);
    if(!result && !p.hidden)throw Error('Rejected new frame');
    const {mode,generation,sequence,root,contact,channels,motion,motionEvents,paused}=p;
    frames.push({t,mode,generation,sequence,root,contact,channels,motion,motionEvents,paused});
    return p;
 };
 const pixels=()=>canvas.toDataURL();
 const initial=await tick(0), neutral=pixels();
 const first=await tick(120,'acknowledge');
 await tick(180,'acknowledge');
 await tick(480,'pause');
 const held=pixels();
 await tick(800);
 const stable=held===pixels();
 await tick(810,'resume');
 const stale=!r.present(first,r.epoch);
 await tick(880,{acknowledge:20,generation:initial.generation});
 await tick(1600);
 const restored=neutral===pixels();
 await tick(1620,'acknowledge');
 await tick(1900,'stop');
 const stopped=neutral===pixels();
 await tick(2100,'idle');
 await tick(2200,'acknowledge');
 await tick(2450,'right');
 await tick(2460);
 await tick(2680,'stop');
 await tick(3960);
 await tick(3970);
 const release=await r.revoke();
 return {frames,stable,stale,restored,stopped,release};
}"""


def run(url, out):
    out.mkdir(parents=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal", "--disable-background-networking"],
        )
        for name, script in [("idle", RESPONSE), ("turn", CONTROL)]:
            p = b.new_page(viewport={"width": 1280, "height": 970})
            p.goto(url + "#manual")
            p.locator("html[data-ready=true]").wait_for(state="attached")
            p.screenshot(path=out / (name + ".png"))
            rec = p.evaluate(script)
            save_json(out / (name + ".json"), rec)
            p.close()
            assert not any(rec["release"]["release"].values())
            assert not any(rec["release"]["ownership"].values())
            assert rec["release"]["receipt"]["retired"]
            if name == "idle":
                assert all(rec[k] for k in ("stable", "stale", "restored", "stopped"))
                rows = rec["frames"]
                assert len({str(r["root"]) for r in rows[:12]}) == 1
                assert len({str(r["contact"]) for r in rows[:12]}) == 1
                assert [e for r in rows for e in r["motionEvents"]] == [
                    "accepted",
                    "duplicate",
                    "stale",
                    "completed",
                    "accepted",
                    "interrupted",
                    "accepted",
                    "interrupted",
                ]
                assert rows[-1]["mode"] == "Idle" and rows[-1]["motion"] is None
                assert rows[-3]["mode"] == "Turn"
            else:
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
                    r["mode"] for r in rec["rows"]
                }
                assert rec["rows"][-1]["mode"] == "Idle"
        b.close()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
