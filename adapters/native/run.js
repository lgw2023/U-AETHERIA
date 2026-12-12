async ([width,ms,actions,hz])=>{
 const r=review;r.manual();
 const resize=width===document.querySelector('#stage').width?null:await r.resize(width);
 const g=r.studio,gl=g.gl,now=()=>performance.now(),sleep=t=>new Promise(f=>setTimeout(f,t));
 let mode='Scrub',entry=0,wait='',paused=false,hidden=false,cycle=0;
 let start=now(),wall=Date.now(),due=start,count=0,rows=[],batch=start;
 while(now()-start<ms){
   if(now()<due-.5)await sleep(due-now()-.5);
   const t=now(),dt=t-start,commands=[];
   if(actions.length&&dt>=actions[0][0]){
     let a=actions.shift()[1];commands.push(a);
     if(a==='pause'||a==='resume')paused=a==='pause';else hidden=a==='hide';
   }else if(paused||hidden){await sleep(15);due=now();continue;}
   else if(!wait){
     if(mode==='Scrub'||(mode==='Idle'&&r.last.facing==='front')){
       commands.push('play');wait='Walking';cycle++;
       document.getElementById('lead').value=cycle%2?'L':'R';
     }else if(mode==='Walking'&&dt-entry>=850){
       if(cycle%5===0){commands.push('stop');wait='Idle';}
       else {commands.push('front');wait='front';}
     }else if(mode==='Idle'&&r.last.facing==='right'&&dt-entry>=500){
        commands.push('front');wait='front';
     }
   }
   commands.forEach(a=>r.command(a));
   g.poll();
   const {p,result,response}=await r.step(t,true);
   const end=now();
   if(!result&&!p.hidden)throw Error('dropped packet');
   if(!p.hidden){
     if(mode!==p.mode){mode=p.mode;entry=dt;}
     if(wait===mode||(wait==='front'&&mode==='Idle'&&p.facing==='front'))wait='';
     count++;
   }
   rows.push({t,dt,end,commands,mode:p.hidden?'Hidden':p.mode,paused:p.paused,
     facing:p.facing,generation:p.generation,sequence:p.sequence,root:p.root,yaw:p.frame?.yaw,
     lead:p.lead,events:p.events,response,pending:g.pending.length,...result});
   if(end-batch>=5000){await window.saveBatch({width,start,wall,rows,heap:performance.memory?.usedJSHeapSize});batch=end;rows=[];}
   due+=1000/hz;if(now()-due>1000/hz)due=now();
 }
 const elapsed=now()-start;
 if(rows.length)await window.saveBatch({width,start,wall,rows});
 const fence=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0),stamp=now();
 gl.flush();
 for(;;){
   await sleep(1);g.poll();
   const s=gl.clientWaitSync(fence,0,0);
   if(s===gl.WAIT_FAILED||now()-stamp>5000)throw Error('GPU fence');
   if(s!==gl.TIMEOUT_EXPIRED&&!g.pending.length)break;
 }
 gl.deleteSync(fence);
 const walk=await r.drainWalk();
 return {width,ms,hz,start,wall,elapsed,count,resize,init:r.init,walkInit:r.walkInit,walk,drain:now()-stamp,
   pending:g.pending.length,maxQueue:g.maxPending,invalid:g.invalid,gpu:g.times,error:gl.getError()};
}
