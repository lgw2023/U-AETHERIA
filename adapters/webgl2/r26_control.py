"""Lease acceptance against the local front Studio. No desktop capture."""

from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from .r20_perf import save_json

SCRIPT = """async clip=>{
    const r=review,canvas=document.querySelector('canvas'),rows=[];
    const tick=async(t,...commands)=>{
        for(const cmd of commands)r.command(cmd);
        const {p,result}=await r.step(t);
        if(!result&&!p.hidden)throw Error('Missing pose');
        const {root,contact,motion,channels,generation,sequence,motionEvents,mode,paused,hidden}=p;
        rows.push({t,commands,root,contact,motion,channels,generation,sequence,motionEvents,mode,paused,hidden});
        return p;
    };
    const pixels=()=>canvas.toDataURL();
    const initial=await tick(0),neutral=pixels();
    const old=await tick(50,clip);
    await tick(130,clip);
    await tick(550,'pause');
    const held=pixels();
    await tick(1060);
    const stable=held===pixels()&&neutral!==held;
    await tick(1080,'resume');
    await tick(1090,{[clip]:100,generation:initial.generation});
    const before=await tick(1160);await tick(1160,'hide');
    const clear=document.createElement('canvas');
    clear.width=canvas.width;clear.height=canvas.height;
    const blank=pixels()===clear.toDataURL();
    await tick(1550);
    const after=await tick(1610,'show');
    const frozen=JSON.stringify(after.channels)===JSON.stringify(before.channels);
    await tick(2710);
    if(clip==='ListenEnter'){
        await tick(2750,'ListenExit');
        await tick(2820,'ListenExit');
    }
    await tick(4250);
    const restored=pixels()===neutral;
    await tick(4400,clip);
    await tick(5000,'stop');
    const stopped=pixels()===neutral;
    await tick(5210,clip);
    await tick(6190,'right');
    const takeover=await tick(6240);
    const oldRejected=!r.present(old,r.epoch);
    await tick(7680);
    await tick(7750,'front');
    await tick(9220);
    await tick(9300);await tick(9320,clip);
    const pending=await tick(9930);
    const release=await r.revoke();
    const retired=!r.present(pending,r.epoch)&&pixels()===clear.toDataURL();
    return {rows,stable,blank,frozen,restored,stopped,oldRejected,retired,
        direction:takeover.mode==='Turn'&&!takeover.motion,release};
}"""


def run(url, out):
    out.mkdir(parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal", "--disable-background-networking"],
        )
        for clip in ("WaveL", "ListenEnter"):
            page = browser.new_page()
            page.goto(url + "#manual")
            page.locator("html[data-ready=true]").wait_for(
                state="attached", timeout=60000
            )
            result = page.evaluate(SCRIPT, clip)
            save_json(out / (clip + ".json"), result)
            page.close()
            flags = {k: v for k, v in result.items() if isinstance(v, bool)}
            events = [
                event for row in result["rows"] for event in row.get("motionEvents", [])
            ]
            print(clip, flags, events, flush=True)
            assert all(flags.values())
            assert events == ["accepted", "duplicate", "stale"] + (
                ["exiting", "duplicate"] if clip == "ListenEnter" else []
            ) + [
                "completed",
                "accepted",
                "interrupted",
                "accepted",
                "interrupted",
                "accepted",
            ]
            release = result["release"]
            assert (
                release["receipt"]["retired"]
                and not any(release["ownership"].values())
                and not any(release["release"].values())
            )
        browser.close()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
