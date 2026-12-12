"""Studio review via the same visible control loop. No pixel reads during timing."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from adapters.loco.r14_witness import save_json

CONTROL = """async()=>{
 const r=review;r.manual();
 const rows=[];
 const tick=async(t,...commands)=>{
    for(let c of commands)r.command(c);
    const {p,result}=await r.step(t);
    rows.push({t,commands,mode:p.mode,paused:p.paused,yaw:p.frame?.yaw,phase:p.phase,root:p.root,
        support:p.support,contact:p.contact,events:p.events,arm:result?.arm,seq:p.sequence,gen:p.generation});
    return p;
 };
 const canvas=document.querySelector('canvas');
 const hash=()=>canvas.toDataURL();
 document.getElementById('lead').value='L';
 await tick(1,'right');
 let first=await tick(2);
 await tick(82);await tick(140);
 const paused=await tick(444,'pause'),held=hash();
 await tick(544);const stable=held===hash();
 const token=r.epoch;
 await tick(545,'hide');
 const blank=!canvas.getContext('2d').getImageData(0,0,564,728).data.some(Boolean);
 const oldRejected=!r.present(paused,token);
 await tick(846,'show');const restored=held===hash();
 await tick(900,'resume');
 const stale=!r.studio.draw(first.frame,first.generation,first.sequence+100);
 await tick(1818);
 await tick(1820,'play');await tick(2500);
 await tick(2810,'front');
 for(let t=2850;t<=4700;t+=50)if((await tick(t)).mode==='Turn')break;
 await tick(6200);await tick(6201);
 document.getElementById('lead').value='R';
 await tick(6300,'play');await tick(6440);await tick(7660);await tick(7680);
 await tick(8500);await tick(8600,'stop');
 for(let t=8700;t<=11000;t+=100)if((await tick(t)).mode==='Idle')break;
 const release=await r.revoke();
 const retired=!r.present(first,r.epoch)&&!r.studio.draw(first.frame,999,999);
 return {rows,stable,restored,blank,stale,oldRejected,retired,release};
}"""

PLAY = """async ([width,hz,duration,walk])=>{
 const r=review;r.manual();
 const reload=await r.resize(width),g=r.studio,gl=g.gl;
 const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 const samples=[],modes={},events=[],roots=[],heap=[];
 const now=()=>performance.now();
 let last=null,mode='Scrub',stamp=0,target='front',waiting=false;
 let start=now(),due=start;
 while(now()-start<duration){
    if(now()<due-1)await sleep(due-now()-1);
    const t=now(),dt=t-start;
    if(walk){
        if(!waiting&&(mode==='Idle'||mode==='Scrub'||(mode==='Walking'&&dt-stamp>600))){
            r.command(target==='front'?'front':'play');waiting=true;
            target=target==='front'?'right':'front';
            document.getElementById('lead').value=target==='front'?'L':'R';
        }
    }else{
        const a=(dt/1360)%2;
        r.command({yaw:90*(1-Math.abs(a-1))});
    }
    g.poll();
    const {p,result,response}=await r.step(t,true);
    if(!result)throw Error('Dropped lease');
    if(p.mode!==mode){
        events.push([dt,p.mode,p.facing]);roots.push(p.root);
        mode=p.mode;stamp=dt;
        if(mode==='Turn'||mode==='Walking')waiting=false;
    }
    modes[mode]=(modes[mode]||0)+1;
    samples.push({time:dt,interval:last===null?null:t-last,response,total:now()-t,
        yaw:p.frame?.yaw,pending:g.pending.length,mode,...result});
    if(samples.length%60===1)heap.push(performance.memory?.usedJSHeapSize);
    last=t;due+=1000/hz;
    if(now()-due>1000/hz)due=now();
 }
 const drain=now(),fence=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0);
 gl.flush();
 let status;
 do{
    await sleep(1);g.poll();status=gl.clientWaitSync(fence,0,0);
    if(status===gl.WAIT_FAILED||now()-drain>3000)throw Error('GPU fence failed');
 }while(status===gl.TIMEOUT_EXPIRED||g.pending.length);
 gl.deleteSync(fence);
 return {width,hz,duration,elapsed:drain-start,drain:now()-drain,samples,modes,events,roots,heap,
    init:reload.init,walkInit:r.walkInit,previous:reload.release,invalid:g.invalid,
    queue:g.maxPending,pending:g.pending.length,gpu:g.times,error:gl.getError()};
}"""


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
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("pageerror", lambda e: print(e, flush=True))

        def load():
            page.goto(url)
            page.locator("html[data-ready=true]").wait_for(state="attached")
            page.evaluate("review.manual()")

        load()
        page.screenshot(path=out / "studio.png")
        record = page.evaluate(CONTROL)
        save_json(out / "control.json", record)
        assert all(
            record[k]
            for k in ("stable", "restored", "blank", "stale", "oldRejected", "retired")
        )
        assert not any(record["release"]["release"].values()) and not any(
            record["release"]["ownership"].values()
        )
        assert {"Walking", "Starting", "Braking", "Idle", "Turn"} <= {
            row.get("mode") for row in record["rows"]
        }
        assert record["rows"][-1]["mode"] == "Idle"
        load()
        for width in (186, 372, 564):
            for hz in (60, 30):
                rec = page.evaluate(PLAY, [width, hz, 3000, False])
                save_json(out / f"{width}-{hz}.json", rec)
                print(width, hz, len(rec["samples"]), len(rec["gpu"]), flush=True)
                assert not any(rec["previous"].values()) and not rec["error"]
        rec = page.evaluate(PLAY, [564, 30, 60500, True])
        save_json(out / "continuation.json", rec)
        assert (
            rec["elapsed"] >= 60000
            and not rec["error"]
            and rec["modes"]["Walking"] > 0
            and rec["modes"]["Turn"] > 0
        )
        save_json(out / "release.json", page.evaluate("review.revoke()"))
        browser.close()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
