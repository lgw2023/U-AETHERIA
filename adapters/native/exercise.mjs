// Acceptance only. Operate AppKit controls, observe the same frame stream as live.
import {now} from './candidate.mjs';
export async function exercise(o,advance,log,stale) {
  const ui=(chat,body={})=>log('ui',{chat,direct:o.direct,...body});
  const menu=action=>log('ui',{menu:action});
  const wait=async (label,ok,ms=8000)=>{
    const end=now()+ms;
    while(now()<end){
      const p=await advance();
      if(await ok(p))return p;
    }
    throw Error('timeout '+label);
  };
  const run=async ms=>{const end=now()+ms;do{await advance();}while(now()<end);};
  const ready=()=>wait('chat',async()=> (await ui('inspect')).ready);
  const submit=async text=>{
    await ready();
    await ui('input',{text});
    await run(440);
    await ready();
    await ui('send');
    await wait('thinking',p=>p.audit?.decision==='wait');
  };
  const speech=()=>wait('speaking',p=>p.motion==='SpeakingActive' && p.position>.55);
  const idle=()=>wait('idle',p=>p.motion==='Idle' && !p.playback);
  const bind=async idx=>{
    const id=o.ids[idx];
    await wait('choices',async()=>!(await ui('inspect')).busy);
    await ui('character',{id:id.character_id});
    await run(520);
    await wait('selected',async()=>{const r=await ui('inspect');return !r.busy && r.character===id.character_id;});
    await ui('conversation',{id:id.conversation_id});
    await ui('bind');
    await wait('binding',async()=> (await ui('inspect')).scope.conversation_id===id.conversation_id);
    await run(400);
  };
  await run(800);
  if(o.mode==='dialogue'){
    await submit('你好，栖光。');
    await speech();
    await idle();
    await run(780);
    await submit('等一下，我想重新说。');
    await wait('cancel button',async()=> (await ui('inspect')).cancel);
    await run(380);
    await wait('cancel enabled',async()=> (await ui('inspect')).cancel);
    await ui('cancel');
    await wait('cancelled',p=>p.audit?.product?.state==='cancelled');
    await submit('有件事想和你说。');
    await speech();
    await run(310);
    await menu('stop');
    await idle();
    await run(450);
    await submit('今天把那件事做完了。');
    await speech();
    const p=await advance(stale());
    if(p.audit.audio!=='stale')throw Error('late audio callback');
    await idle();
    await run(1100);
  } else if(o.mode==='lifecycle'){
    await submit('这条只要文字。');
    await wait('silent',p=>p.audit?.product?.state==='completed'&&!p.playback);
    await submit('这条音频不可用。');
    await wait('missing',p=>p.audit?.audio==='close');
    await submit('测试失败。');
    await wait('failed',p=>p.audit?.product?.state==='failed');
    await ready();
    await ui('reset');
    await run(750);
    await ui('confirmReset');
    await wait('reset',p=>p.audit?.product?.context_generation===2);
    await ui('drag');
    await menu('hide');
    await wait('hidden',p=>!p.authorized);
    await run(500);
    await menu('show');
    await wait('visible',p=>p.authorized);
    await bind(1);
    await bind(2);
    await wait('other role',p=>!p.authorized);
    await bind(0);
    await submit('你好，栖光。');
    await speech();
    await menu('revoke');
    await wait('revoked',p=>!p.authorized&&!p.playback);
    await run(600);
    await menu('restore');
    await run(600);
    await bind(1);
    await wait('restored',p=>p.authorized);
    await bind(0);
    await submit('你好，栖光。');
    await speech();
    await menu('disconnect');
    await wait('offline',p=>!p.authorized&&!p.playback);
    await run(800);
    await menu('connect');
    await wait('host',p=>p.authorized);
    await run(700);
    await bind(0);
    await run(2500);
    await submit('今天把那件事做完了。');
    await speech();
    await idle();
  } else {await ready();await run(500);}
  await menu('quit');
}
