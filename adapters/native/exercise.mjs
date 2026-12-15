// Acceptance only. Operate AppKit controls, observe the same frame stream as live.
import {now} from './candidate.mjs';
export async function exercise(o,advance,log,stale,pet) {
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
    // Enqueue the next pose while the native control handles the real send.
    const prior=pet.response?.audit?.acceptedOperation;
    const command=ui('send');
    const [,first]=await Promise.all([command,advance()]);
    const started=p=>{
      const a=p.audit, op=a?.acceptedOperation;
      return p.authorized && op && op!==prior && (a.product?.operation===op ||
        (a.generating && a.intent?.job) || p.media?.id?.operation===op);
    };
    const accepted=started(first)?first:await wait('validated new operation',started);
    await log('observed',{operation:accepted.audit.acceptedOperation,decision:accepted.audit.decision});

  };
  const speech=()=>wait('speaking',p=>p.motion==='SpeakingActive' && p.position>.55);
  const idle=()=>wait('idle',p=>p.motion==='Idle' && !p.playback && !p.audit?.generating && !p.audit?.load);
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
  if(['historya','historyb'].includes(o.mode)){
  const old=async text=>{
    await ready();
    await ui('input',{text});
    await ui('send');
  };
  const again=async name=>{
    await ready();
    await log('retry',{plan:[name]});
    await submit('你好，栖光。');
    await speech();
    await menu('stop');
    await idle();
    await log('recovered',{plan:[name]});
    await run(220);
  };
  const lose=async (n,point='conversation_status')=>{
    for(let i=0;i<n;i++){
      pet.fault=[i?'conversation_status':point,550,1];
      await wait('protected',p=>!p.faultPending&&!p.authorized&&!p.playback);
      await wait('reacquired',p=>p.authorized);
      await run(170);
    }
  };
  const finish=async()=>{await run(2850);await ready();};
  const start=name=>log('case',{name});
  if(o.mode==='historya'){
  await start('dialogue2');
  pet.fault=['workshop_state',1000,1];
  await wait('first late bind',p=>p.authorized);
  await run(650);
  await again('dialogue2');
  await start('normal3');
  await submit('等一下，我想重新说。');
  await wait('cancel enabled',async()=> (await ui('inspect')).cancel);
  await ui('cancel');
  await wait('cancelled',p=>p.audit?.product?.state==='cancelled');
  await old('有件事想和你说。');
  await lose(3,'conversation_status');await finish();await again('normal3');
  await start('dialogue3');
  await lose(1);
  await old('你好，栖光。');await lose(1,'conversation_status');await finish();await again('dialogue3');
  await start('interrupt0');
  await lose(1);
  await submit('有件事想和你说。');await speech();await menu('stop');await idle();
  await submit('你好，栖光。');await run(1100);await lose(1,'workshop_state');await finish();await again('interrupt0');
  }else{
  await wait('bound',p=>p.authorized);
  await start('scope1');
  await submit('你好，栖光。');await speech();await menu('revoke');
  await wait('revoked',p=>!p.authorized);
  await run(750);await menu('restore');await run(900);await bind(1);
  await wait('restore',p=>p.authorized);await lose(1);
  await bind(2);await wait('other',p=>!p.authorized);await bind(1);
  await wait('restored',p=>p.authorized);await lose(3);
  await old('有件事想和你说。');await lose(2,'conversation_status');await finish();await again('scope1');
  await start('interrupt1');
  await submit('有件事想和你说。');await speech();await menu('stop');await idle();
  await old('你好，栖光。');await lose(1,'conversation_status');await finish();await again('interrupt1');
  await start('interrupt2');
  await submit('你好，栖光。');await run(750);await lose(5,'workshop_validate');await finish();await again('interrupt2');
  await start('interrupt3');
  await submit('有件事想和你说。');await lose(4,'workshop_state');await finish();await again('interrupt3');
  await start('normal4');
  await submit('你好，栖光。');
  await wait('delta',p=>p.audit?.decision==='text');
  await lose(1,'get');await finish();await again('normal4');
  }
  return menu('quit');
  }
  if(o.mode==='initial'){
    pet.fault=['conversation_status',1000,1];
    await wait('initial authorization',p=>p.authorized,400);
  }
  if(o.mode==='matrixa')pet.fault=['conversation_status',550,1];
  await wait("initial authorization" ,p=>p.authorized);
  await run(800);
  const speakTurn=async text=>{
    await submit(text);
    await wait('scheduled reply',p=>p.playback);
    await wait('voiced',p=>p.channels?.mouth?.[0]>.12);
    await idle();
    await run(480);
  };
  if(o.mode==='waiting'){
    await submit('画展选上了！');
    if(pet.response.audit.generating || pet.response.playback)throw Error('missed wait');
    await ui('prefixProbe');
    await run(280);
    if(!pet.response.interruptible)throw Error('programmatic interruption');
    await log('case',{name:'waiting',plan:[pet.response.sequence]});
    await ui('input',{text:'等'});
    await run(180);
    await ui('input',{text:'等等'});
    await run(200);
    await ui('input',{text:''});
    await run(5000);
    if(pet.response.playback || pet.response.audit.generating)throw Error('late speech');
    await speakTurn('有件事想和你说。');
  }else if(o.mode.startsWith('full')){
    for(const text of ['窗边有风。','画完了。','有件事想和你说。','几点出发？','在吗？','今天好累。',
      '陪我走走吧。','画展选上了！','有个新计划。','要带什么？']){
      await speakTurn(text);
    }
  }else if(o.mode==='chain'){
    for(const fraction of [0,.10,.25,.40,.50,.65,.80,.95,1]){
      await submit('画展选上了！');
      const at=await wait('progress',p=>p.audit?.intent?.elapsed>=.16+1.95*fraction);
      await log('case',{name:'chain',plan:[fraction,at.sequence,at.audit.intent.elapsed]});
      await menu('revoke');
      await wait('fenced',p=>!p.authorized&&!p.playback);
      await run(650);await menu('restore');await run(1000);
      // Archived history is not an eligible projection until a new submission.
      await ready();
      await log('retry',{plan:[fraction]});
      await speakTurn('有件事想和你说。');
      await log('recovered',{plan:[fraction]});
    }
  }else if(o.mode.startsWith('edit')){
    for(const stage of ['prepare','early','middle','late','open']){
      await submit('画展选上了！');
      const at=await wait(stage,p=>stage==='prepare'?p.audit?.generating:
        stage==='open'?p.position>.9&&p.channels?.mouth?.[0]>.65:
        p.position>({early:.22,middle:2.5,late:4.9})[stage]);
      await log('case',{name:stage,plan:[at.sequence,at.position]});
      if(stage==='early'){
        await ui('draftProbe');await run(170);
        await ui('composeProbe');await run(210);
        if(!pet.response.playback)throw Error('composition interrupted');
        await ui('commitProbe');
      }else await ui('input',{text:'等等'});
      await wait('edit closed',p=>!p.playback&&!p.audit?.generating,500);
      await run(160);
      await ui('input',{text:'等一下'});
      await run(930);
      await ui('input',{text:''});
      await run(1050);
    }
    await submit('给我留盏灯。');await speech();
    await ui('input',{text:'在吗？'});await ui('send');
    await wait('short reply',p=>p.position>0 && p.channels?.mouth?.[0]>.12);
    await idle();await run(800);
    await submit('今天好累。');await speech();await menu('stop');await idle();await run(600);
  }else if(o.mode==='comforter'){
    for(const text of ['今天好累。','我办到了。','几点出发？','慢慢想。','有件事想和你说。'])
      await speakTurn(text);
    await submit('给我留盏灯。');await speech();
    await ui('input',{text:'我'});await run(1100);
    await ui('input',{text:'我想问'});await run(1000);
    await speakTurn('要带什么？');await speakTurn('总算结束了。');await run(2200);
  }else if(o.mode==='care'){
    for(const text of ['歇会儿吧。','我办到了。','选一张吧。','白忙了。','临时有变。','再说一次。'])
      await speakTurn(text);
  }else if(['paired','muted','silent','missing','quiet'].includes(o.mode)){
    for(const text of ['歇会儿吧。','我办到了。','选一张吧。','后来呢。','你喜欢什么天气？']){
      if(o.mode==='paired')await speakTurn(text);
      else {
        if(o.mode==='silent')pet.audioFault='decode';
        await submit(text);
        await wait('intent',p=>p.audit?.intent);
        await run(3000);
      }
    }
  }else if(o.mode==='stress'){
    for(const ms of [110,250,550]){
      await submit('有件事想和你说。');await speech();
      await ui('reflow',{delta:12,width:564});
      await log('case',{name:'stall',plan:[ms]});
      const end=now()+ms;while(now()<end){}
      await idle();await run(600);
    }
    await speakTurn('在吗？');
  }else if(o.mode.startsWith('sweep')){

    let scope=0;
    for(const fraction of [0,.10,.25,.40,.50,.65,.80,.95,1]){
      await wait('authorized',p=>p.authorized);
      await submit('画展选上了！');
      const at=await wait('offer progress',p=>{
        const a=p.audit?.intent;
        return a?.variant==='offer' && a.elapsed!=null && a.elapsed>=.16+1.95*fraction;
      });
      await log('case',{name:o.mode,plan:[fraction,at.sequence,at.audit.intent.elapsed]});
      if(o.mode==='sweepstop')await menu('stop');
      if(o.mode==='sweepinput'||o.mode==='sweepsend'){
        await ui('input',{text:'在吗？'});
        if(o.mode==='sweepsend'){await ui('send');await speech();await idle();}
        else {await run(850);await ui('input',{text:''});await menu('stop');}
      }
      if(o.mode==='sweeprevoke'){
        await menu('revoke');await wait('fenced',p=>!p.authorized&&!p.playback);
        await run(500);await menu('restore');await run(700);
      }
      if(o.mode==='sweepend')await idle();
      if(o.mode!=='sweepswitch')await run(850);
      scope=1-scope;await bind(scope);
    }
  }else if(['attentive','gentle'].includes(o.mode)){
    for(const text of ['新','新画','新画好看吗？']){
      await ui('input',{text});await run(780);
    }
    await wait('held',p=>p.motion==='ListenHold');
    await run(3900);
    await ui('input',{text:''});await idle();await run(800);
    await ui('input',{text:'等一下。'});await run(2400);
    await ui('blur');await idle();await run(900);
    await ui('input',{text:'慢慢想。'});await run(3060);
    await ui('send');await speech();await idle();await run(800);
  }else if(o.mode==='cold'){
    await speakTurn('你好，栖光。');
    await speakTurn('我办到了。');
    await speakTurn('选一张吧。');
  }else if(o.mode==='retire'){
    await speakTurn('几点出发？');await run(25000);await speakTurn('有点紧张。');
  }else if(o.mode==='returnvoice'){
    await speakTurn('你好，栖光。');
    await submit('慢慢想。');await wait('generation',p=>p.audit.generating);
    await menu('stop');await wait('release',p=>!p.audit.generating&&!p.playback);
    await submit('画展选上了！');await speech();await menu('stop');await idle();
    pet.audioFault='decode';await submit('给我留盏灯。');
    await wait('failed',p=>p.audit.audio==='close');await idle();
    await speakTurn('我办到了。');
  }else if(['context','comfort'].includes(o.mode)){
    for(const text of ['我办到了。','新画好看吗？','我过关了！','今天好累。','总算结束了。','选一张吧。','我去哪里？','再说一次。','教教我。'])
      await speakTurn(text);
  }else if(['hands','middle','little','study'].includes(o.mode)){
    await speakTurn('画展选上了！');await run(800);
    await speakTurn('有点紧张。');
  }else if(o.mode==='palm'){
    await submit('画展选上了！');
    await wait('wide',p=>p.position>.92&&p.channels?.mouth?.[0]>.68);
    await menu('stop');await speakTurn('出门吧。');
  }else if(o.mode==='phrases'){
    for(const text of ['陪我走走吧。','画展选上了！','有个新计划。','给我留盏灯。','要带什么？','慢慢想。'])
      await speakTurn(text);
  }else if(['company','compact','regular','emotions','wide'].includes(o.mode)){
    await ready();
    for(const text of ['窗','窗边','窗边有风。']){
      await ui('input',{text});
      await run(870);
    }
    await wait('listen',p=>p.motion==='ListenHold');
    await ui('send');
    await speech();
    await idle();
    await run(600);
    await speakTurn('画完了。');
    await idle();
    if(o.mode==='company'){
      for(const text of ['我看见一朵像鲸鱼的云。','慢慢想。','出门吧。'])
        await speakTurn(text);
      await submit('今天好累。');await speech();await menu('stop');
      await ui('input',{text:'还想再聊聊。'});await run(3020);
      await speakTurn('总算结束了。');
    }else{
      for(const text of ['有件事想和你说。','几点出发？']) await speakTurn(text);
    }
    await run(1400);
  }else if(o.mode==='variety'){
    const n=crypto.getRandomValues(new Uint16Array(1))[0]%80+10;
    for(const text of ['在吗？','写点代码。','记个数'+n,'我看见'+(n+1)+'盏灯。','我看见'+(n+2)+'只小鸟。','几点出发？','念两行。'])
      await speakTurn(text);
  }else if(o.mode==='cut'){
    await submit('慢慢想。');
    await wait('synthesis',p=>p.audit.generating);
    await run(90);
    await menu('stop');
    await wait('retired',p=>!p.audit.generating&&!p.playback);
    await submit('画展选上了！');
    await wait('wide',p=>p.position>.92&&p.channels?.mouth?.[0]>.68);
    await menu('stop');
    await speakTurn('出门吧。');
    await run(700);
  }else if(o.mode==='rhythm'){
    for(const text of ['在吗？','窗边有风。','慢慢想。'])await speakTurn(text);
    for(const text of ['这条只要文字。','这条音频不可用。']){
      await submit(text);
      await wait('text',p=>p.audit.product?.state==='completed'&&!p.playback);
      await run(800);
    }
    await speakTurn('画完了。');
    await run(900);
  }else if(o.mode==='rapid'){
    await submit('窗边有风。');
    await wait('generating',p=>p.audit.generating);
    await ready();
    await ui('input',{text:'在吗？'});
    await ui('send');
    await wait('new grant',p=>p.audit.load);
    await wait('new voice',p=>p.channels?.mouth?.[0]>.1);
    await idle();
    // Replace an audible operation while the old expression is still visible.
    await submit('我看见一只蓝色的风筝。');
    await ready();
    await ui('input',{text:'出门吧。'});
    const prior=await wait('open',p=>p.position>.35&&p.channels?.mouth?.[0]>.55);
    await ui('send');
    // The AppKit send action returns before its worker reaches the audio
    // barrier. Keep advancing, then check the first tick begun after stop.
    if(pet.started())await wait('old source stopped',()=>!pet.started());
    const closed=await advance();
    if(closed.channels?.mouth?.[0]>0 || closed.playback===prior.playback)
      throw Error('retired mouth survived new submit');
    await speech();
    await idle();
    await submit('画完了。');
    await wait('generating',p=>p.audit.generating);
    await menu('hide');
    await wait('hidden',p=>!p.authorized);
    await run(750);
    await menu('show');
    await wait('restored',p=>p.authorized&&!p.playback);
    await run(750);
    await speakTurn('出门吧。');
  }else if(o.mode==='race'){
    await submit('窗边有风。');
    await wait('generating',p=>p.audit.generating);
    await ui('conversation',{id:o.ids[1].conversation_id});
    await ui('bind');
    await wait('early switch',async()=> (await ui('inspect')).scope.conversation_id===o.ids[1].conversation_id);
    await bind(0);
    await submit('窗边有风。');
    await wait('decode fence',p=>p.audit.load);
    await ui('conversation',{id:o.ids[1].conversation_id});
    await ui('bind');
    await wait('late switch',async()=> (await ui('inspect')).scope.conversation_id===o.ids[1].conversation_id);
    await bind(0);
    await submit('写点代码。');
    await wait('generating',p=>p.audit.generating);
    await menu('revoke');
    await wait('archived',p=>!p.authorized);
    await run(600);
    await menu('restore');
    await run(600);
    await bind(0);
    await speakTurn('画完了。');
  }else if(o.mode==='reflow'){
    await submit('你好，栖光。');
    await ui('reflow',{delta:64,width:372});
    await run(850);
    await ui('reflow',{delta:-64,width:564});
    await speech();
    await ui('blockMain');
    await wait('guard',p=>!p.playback);
    await wait('restored',p=>p.authorized);
    await ready();
    await speakTurn('出门吧。');
  }else if(o.mode==='edge'){
    await submit('你好，栖光。');
    await wait('grant',p=>p.audit?.load);
    const limit=now()+800;
    while(!pet.started() && now()<limit)await advance();
    if(!pet.started())throw Error('no scheduled source');
    await menu('stop');
    await idle();
    for (const fault of ['decode','start']){
      pet.audioFault=fault;
      await submit('你好，栖光。');
      await wait('failure fallback',p=>p.audit.audio==='close');
      await idle();
    }
    await submit('有件事想和你说。');
    await speech();
    const prior=pet.response.media.id;
    await pet.retryGrant(prior,pet.response.until);
    await log('case',{name:'page-block'});
    const until=now()+620;
    while(now()<until){}
    await wait('retired',p=>!p.playback);
    await wait('rebind',p=>p.authorized);
    await pet.retryGrant(prior,until-620);
    await run(580);
    await submit('你好，栖光。');
    await speech();
    await ui('blockMain');
    await wait('main stop',p=>!p.playback);
    await wait('main rebind',p=>p.authorized);
    await run(680);
    await submit('你好，栖光。');
    await speech();
    await menu('pause');
    await run(310);
    await menu('resume');
    await run(310);
    await menu('hide');
    await wait('hidden',p=>!p.authorized);
    await menu('show');
    await wait('restored',p=>p.authorized&&!p.playback);
  } else if(o.mode==='natural'){
    await ready();
    await ui('input',{text:'我'});
    await wait('attention',p=>p.motion==='ListenHold');
    await ui('input',{text:'我想'});
    await run(780);
    await ui('input',{text:''});
    await idle();
    await submit('有件事想和你说。');
    await speech();
    await idle();
    await run(350);
    await ready();
    await ui('input',{text:'还有一件事。'});
    await wait('listen',p=>p.motion==='ListenHold');
    await ui('send');
    await speech();
    await ui('input',{text:'今天把那件事做完了。'});
    await wait('wide',p=>p.position>1.5 && p.channels.mouth?.[0]>.55);
    await menu('stop');
    await ready();
    await ui('send');
    await wait('new request',p=>p.audit.decision==='wait');
    await speech();
    await wait('speech ended',p=>!p.playback);
    await idle();
    for(const text of ['收到。','好。']){
      await submit(text);
      await wait('text',p=>p.audit.product?.state==='completed'&&!p.playback);
    }
    await idle();
    await run(950);
  } else if(o.mode.startsWith('matrix') || o.mode==='recovery'){
    if(o.mode==='matrixa'){
      await log('retry',{plan:['initial',550,1]});
      await submit('你好，栖光。');
      await speech();
      await menu('stop');
      await idle();
      await log('recovered',{plan:['initial',550,1]});
    }
    const cases=o.mode.startsWith('matrix') ? [
      ...[100,250,450,480,490,499,500,501,510,550,1000,3000].map(ms=>['conversation_status',ms,1]),
      ['chat_snapshot',1000,3], ['workshop_receipt',550,1],
      ['workshop_validate',250,3], ['get',550,1],
      ['workshop_state',1000,1],
    ].slice(...({matrixa:[0,6],matrixb:[6,12],matrixc:[12,17]}[o.mode])) : [['workshop_state',550,1],['disconnect',1000,1]];
    for (const plan of cases){
      const [point,ms,count]=plan;
      await log('case',{plan});
      if(point==='workshop_receipt')pet.fault=plan;
      await submit('有件事想和你说。');
      if(point==='disconnect'){
        await speech();
        await menu('disconnect');
        await wait('offline',p=>!p.authorized&&!p.playback);
        await run(ms);
        await menu('connect');
        await wait('new host',p=>p.authorized);
        await run(660);
        await ready();
      }else{
        if(point!=='workshop_receipt'){
          if(o.mode==='recovery')await speech();
          pet.fault=plan;
        }
        await wait('injection consumed',p=>!p.faultPending);
        await run(ms+600);
        await wait('authority',p=>p.authorized);
        await run(1600);
        await idle();
      }
      await ready();
      await log('retry',{plan});
      await submit('你好，栖光。');
      await speech();
      await menu('stop');
      await idle();
      await log('recovered',{plan});
    }
  } else if(['thinkquit','audioquit','windowclose','crash','forced','webgone','timeout'].includes(o.mode)){
    await submit('有件事想和你说。');
    if(o.mode!=='thinkquit')await speech();
    if(o.mode==='timeout')await wait('injected condition',()=>false,180);
    if(!o.mode.endsWith('quit')){
      await ui(o.mode);
      return;
    }
  } else if(['handoff','small','medium'].includes(o.mode)){
    const cue=async name=>{
      pet.control=name;
      const p=await advance();
      if(p.audit.synthetic!==name || !p.motionEvents.includes('accepted'))throw Error('cue '+name);
    };
    await cue('greeting');
    await wait('wave smile',p=>p.motion==='WaveL'&&p.channels.face[4]>.95);
    await idle();
    await cue('focus');
    await wait('listening',p=>p.motion==='ListenHold');
    await submit('画展选上了！');
    await wait('focused',p=>p.channels?.face[4]<-.36);
    await speech();
    await ui('input',{text:'你好，栖光。'});
    await wait('smile open',p=>p.position>=1.56 && p.channels.mouth?.[0]>.55 && p.channels.face[4]>.9);
    await menu('stop');
    await ready();
    await ui('send');
    await wait('handoff',p=>p.audit?.decision==='wait' && p.audit.blendFrom);
    await speech();
    await menu('pause');
    await run(280);
    await menu('resume');
    await run(350);
    await menu('stop');
    await idle();
    await cue('acknowledge');
    await wait('nod',p=>p.motion==='Acknowledge');
    await idle();
    await run(380);
  } else if(['normal','window','views','dialogue'].includes(o.mode)){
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
    await wait('voiced stop',p=>p.position>1.5 && p.channels?.mouth?.[0]>=.56);
    await menu('stop');
    await idle();
    await run(450);
    await submit('今天把那件事做完了。');
    await speech();
    const p=await advance(stale());
    if(p.audit.audio!=='stale')throw Error('late audio callback');
    await idle();
    await run(1100);
  } else if(o.mode==='interrupt'){
    const mark=name=>log('case',{name});
    const mouth=p=>p.channels?.mouth?.[0]??0;
    const cut=async (name,ok,text='你好，栖光。')=>{
      await mark(name);
      await submit(text);
      await wait(name,ok);
      await menu('stop');
      await idle();
    };
    await mark('wide-smile');
    await submit('画展选上了！');
    await speech();
    await ui('input',{text:'你好，栖光。'});
    await wait('wide',p=>p.position>=1.56 && mouth(p)>=.56 && p.channels.face[4]>.8);
    await menu('stop');
    await ready();
    await ui('send');
    await wait('new think',p=>p.audit?.decision==='wait');
    await speech();
    const late=await advance(stale());
    if(late.audit.audio!=='stale'||!late.playback)throw Error('late ended');
    await idle();
    await cut('medium',p=>p.position>.495 && mouth(p)>=.28 && mouth(p)<.61);
    await cut('pause-in-sentence',p=>p.position>.71 && mouth(p)<.01);
    await cut('tail',p=>p.position>2.23);
    await cut('before-start',p=>!!p.audit?.load);
    await mark('suspend');
    await submit('今天把那件事做完了。');
    await speech();
    await menu('pause');
    await run(260);
    await menu('stop');
    await idle();
    await menu('resume');
    await run(250);
    await mark('hide');
    await submit('你好，栖光。');
    await speech();
    await menu('hide');
    await wait('hidden',p=>!p.authorized&&!p.playback);
    await menu('stop');
    await run(420);
    await menu('show');
    await wait('recovered',p=>p.authorized&&!p.playback);
    await run(700);
  } else if(o.mode==='scope'){
    await submit('你好，栖光。');
    await speech();
    await menu('revoke');
    await wait('revoked',p=>!p.authorized&&!p.playback);
    await run(950);
    await menu('restore');
    await run(750);
    await bind(1);
    await wait('restored',p=>p.authorized);
    await bind(2);
    await wait('other',p=>!p.authorized);
    await run(800);
    await bind(1);
    await wait('bound',p=>p.authorized);
    await submit('有件事想和你说。');
    await speech();
    await menu('disconnect');
    await wait('offline',p=>!p.authorized&&!p.playback);
    await run(1000);
    await menu('connect');
    await wait('restart',p=>p.authorized);
    await run(850);
    await bind(1);
    await run(1500);
    await submit('今天把那件事做完了。');
    await speech();
    await idle();
    await run(950);
    await ui('compete');
    await wait('replacement',p=>!p.authorized);
    await run(680);
  } else if(o.mode==='lifecycle'){
    await submit('这条只要文字。');
    await wait('silent',p=>p.audit?.product?.state==='completed'&&!p.playback);
    await submit('这条音频不可用。');
    await wait('missing',p=>p.audit?.audio==='close'||p.audit?.product?.state==='completed'&&!p.playback);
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
