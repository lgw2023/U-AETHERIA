"""Cross-command checks on the real front presenter, including interruptions."""

from pathlib import Path
import sys
from playwright.sync_api import sync_playwright
from .r20_perf import save_json

SCRIPT = """async ()=>{
 const r=review,c=document.getElementById('stage'),rows=[],flags={};
 const tick=async(t,...commands)=>{
   for(const cmd of commands)r.command(cmd);
   const {p,result}=await r.step(t);
   if(!result&&!p.hidden)throw Error('draw');
   const {generation,sequence,motion,motionEvents,channels,mode,root,contact,paused,hidden,cue}=p;
   rows.push({t,commands,generation,sequence,motion,motionEvents,channels,mode,root,contact,paused,hidden,cue});
   return p;
 };
 const pixels=()=>c.toDataURL(),eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 const first=await tick(0),neutral=pixels();
 const clear=document.createElement('canvas');clear.width=c.width;clear.height=c.height;
 await tick(50,'ListenEnter');
 await tick(1610,'ListenExit');
 const end=await tick(2710);
 flags.listenEarly=end.motion==='Idle'&&pixels()===neutral;
 const old=await tick(2720,'ThinkEnter');
 flags.duplicate=(await tick(2950,'ThinkEnter')).motionEvents[0]==='duplicate';
 flags.stale=(await tick(3090,{Smile:900,generation:first.generation})).motionEvents[0]==='stale';
 await tick(4370,'pause');const frozen=pixels();
 flags.pause=(await tick(5100)).paused&&pixels()===frozen&&frozen!==neutral;
 await tick(5200,'resume');
 const before=await tick(5300);await tick(5300,'hide');
 flags.blank=pixels()===clear.toDataURL();
 await tick(6000);
 flags.show=eq(before.channels,(await tick(6120,'show')).channels)&&before.motion==='ThinkHold';
 const early=await tick(6350,'ThinkExit');
 flags.exit=early.motion==='ThinkExit'&&(await tick(6430,'ThinkExit')).motionEvents[0]==='duplicate';
 flags.thinkEarly=(await tick(7550)).motion==='Idle'&&pixels()===neutral;
 const wave=await tick(7600,'WaveL','Smile');
 await tick(8400);
 const smile=pixels();const drop=await tick(8400,'Neutral');
 const middle=await tick(8575),done=await tick(8790);
 flags.waveRevoked=eq(wave.motionEvents,['accepted','accepted'])&&drop.channels.face[4]===1
    &&middle.channels.face[4]>.49&&middle.channels.face[4]<.51&&done.channels.face[4]===0&&done.motion==='WaveL'&&smile!==pixels();
 flags.waveEnd=(await tick(10660)).motion==='Idle'&&pixels()===neutral;
 await tick(10700,'Focused');await tick(11100);
 flags.duplicateFace=(await tick(11101,'Focused')).motionEvents[0]==='duplicate';
 await tick(11120,'stop');flags.stop=pixels()===neutral;
 await tick(11200,'Sequence');await tick(12200);
 await tick(12600,'stop');await tick(13900);
 flags.noReplay=pixels()===neutral&&!r.last.motion;
 await tick(14000,'ThinkEnter');await tick(15700);
 const take=await tick(15800,'right');const turn=await tick(15850);
 flags.takeover=take.motionEvents.includes('interrupted')&&turn.mode==='Turn'&&!turn.motion&&!turn.channels;
 flags.staleFrame=!r.present(old,r.epoch);
 await tick(17300);await tick(17400,'front');await tick(18900);await tick(19000);
 await tick(19100,'ThinkEnter');const pending=await tick(20700,'Focused');
 const release=await r.revoke();
 flags.retired=!r.present(pending,r.epoch)&&pixels()===clear.toDataURL()&&release.receipt.retired
   &&Object.values({...release.release,...release.ownership}).every(x=>x===0);
 return {flags,rows,release};
}"""


def run(url, out):
    out.mkdir(parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal", "--disable-background-networking"],
        )
        for size in (186, 372, 564):
            page = browser.new_page()
            page.goto(url + "#manual")
            page.locator("html[data-ready=true]").wait_for(
                state="attached", timeout=60000
            )
            if size != 564:
                page.evaluate("w=>review.resize(w)", size)
            result = page.evaluate(SCRIPT)
            save_json(out / f"{size}.json", result)
            print(size, result["flags"], flush=True)
            assert all(result["flags"].values())
            page.close()
        browser.close()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
