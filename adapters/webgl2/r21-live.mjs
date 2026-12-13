import {Studio} from './r21.mjs';
import {loadLiveRenderer} from '/package/right/r05-live.mjs';
import {bindS05Upper, amplitude, upperValues} from '/package/right/r08-s05-upper.mjs';
import {planUpperBody} from '/upper-motion.mjs';

const get=id=>document.getElementById(id);
const screen=get('stage'), display=screen.getContext('2d');
const turnCanvas=document.createElement('canvas'), walkCanvas=document.createElement('canvas');
const now=()=>performance.now();
async function post(path,data){
    const result=await fetch(path,{method:'POST',body:JSON.stringify(data)});
    if(!result.ok)throw Error('Studio '+result.status);
    return result.json();
}
const companion=!!get('nod');
let ticket=0,speech,speechControls=[];
const names={Idle:'回稳',Turn:'转身',Scrub:'角度检查',Starting:'起步',Walking:'行走',Braking:'刹停'};
let studio,walk,key,ack=null,epoch=0,dead=false,busy=false,held=false,hidden=false,last;
let commands=[],size=564,dirty=true,auto=true,init;
function blank(){display.clearRect(0,0,screen.width,screen.height);}
async function load(){
    const h={186:248,372:496,564:728}[size];
    turnCanvas.width=screen.width=size;
    turnCanvas.height=screen.height=h;
    studio=new Studio(turnCanvas);
    try{init=await studio.load();}
    catch(err){studio.dispose();throw err;}
}
function status(p){
    const q=p.frame?.yaw??90;
    get('angle').value=q.toFixed(2)+'°';
    get('yaw').value=q;
    get('state').textContent=p.paused?'已暂停':names[p.mode]??p.mode;
    get('source').textContent=p.walk?'R09 · D36':companion?
        (studio.spec.artProfile==='r25-study'?'R25 · 美术试验':'R25 · 发尾精修'):'R21 · WebGL2';
    if(companion){
        get('nod').disabled=get('idle').disabled=p.paused||p.mode!=='Idle'||p.facing!=='front';
        if(p.motion&&!p.paused)get('state').textContent=p.motion==='Acknowledge'?'点头认可':'自然待机';
    }
    if(studio.spec.turn26)get('source').textContent='R26 · 转身美术';
    if(studio.spec.turn27)get('source').textContent='R27 · 转身研究';
    if(get('wave')){
        get('source').textContent='R26 · 正面动作';
        const label={WaveL:'挥手问候',ListenEnter:'进入倾听',ListenHold:'倾听中',ListenExit:'结束倾听'};
        if(!p.paused&&label[p.motion])get('state').textContent=label[p.motion];
        const listen=['ListenEnter','ListenHold'].includes(p.motion);
        get('wave').disabled=get('nod').disabled||!!label[p.motion]||p.motion==='Acknowledge';
        get('listen').disabled=get('wave').disabled&&!listen||p.paused;
        get('listen').dataset.action=listen?'ListenExit':'ListenEnter';
        get('listen').textContent=listen?'结束倾听':'倾听';
    }
    if(get('think')){
        get('source').textContent=p.walk?'R09 · D36':'R27 · WebGL2';
        const states={ThinkEnter:'进入思考',ThinkHold:'思考中',ThinkExit:'结束思考'};
        const thinking=['ThinkEnter','ThinkHold'].includes(p.motion);
        const blocked=get('nod').disabled;
        const running=p.cue!=null||!!p.motion&&p.motion!=='Idle';
        get('think').dataset.action=thinking?'ThinkExit':'ThinkEnter';
        get('think').textContent=thinking?'结束思考':'思考';
        get('think').disabled=blocked||running&&!thinking;
        if(running)get('wave').disabled=get('nod').disabled=true;
        if(running&&!['ListenEnter','ListenHold'].includes(p.motion))get('listen').disabled=true;
        get('sequence').disabled=blocked||running||!!p.channels?.face.some(x=>x!==0);
        const mouth=p.channels?.face[4]??0;
        for(const button of get('faces').children){
            button.disabled=blocked;
            button.setAttribute('aria-pressed',button.dataset.action===(mouth>0?'Smile':mouth<0?'Focused':'Neutral'));
        }
        if(!p.paused&&states[p.motion])get('state').textContent=states[p.motion];
        if(!p.paused&&p.cue!=null)get('state').textContent='连续演示　/　'+get('state').textContent;
    }
    get('support').textContent=({R:'右脚',L:'左脚',double:'双脚'})[p.support]??'—';
    get('root').textContent=p.root[2].toFixed(4);
    get('pose').textContent=p.frame?p.frame.cpu.toFixed(2)+' ms':'D36';
    get('time').value=p.mode==='Turn'?p.elapsed:0;
    get('yaw').disabled=!!(held||hidden||!['Scrub','Idle'].includes(p.mode));
    get('pause').textContent=held?'恢复':'暂停';
}
// The D36 adapter owns another context. The temporary lease generates
// only a legal starting pose, at a generation older than every live draw.
let walkTimer,walkCount=0;
const walkTimes=[],inFlight=[],firstUse=[];
let maxQueue=0,invalid=0;
function pollWalk(){
    const g=walk.adapter.gl;
    if(!walkTimer)return;
    const bad=g.getParameter(walkTimer.GPU_DISJOINT_EXT);
    while(inFlight.length){
        const [query,row]=inFlight[0];
        if(!bad&&!g.getQueryParameter(query,g.QUERY_RESULT_AVAILABLE))break;
        inFlight.shift();
        if(bad)invalid++;
        else{
            row.gpu=g.getQueryParameter(query,g.QUERY_RESULT)/1e6;
            row.observedComplete=now();
            walkTimes.push(row.gpu);
        }
        g.deleteQuery(query);
    }
}
function drawWalk(p,warm,timed){
    const g=walk.adapter.gl,detail=warm||walkCount++===0;
    const row={warm,start:now(),motion:p.walk.time,mode:p.mode,generation:p.generation,sequence:p.sequence};
    const events={},restore=[];
    if(detail){
        row.calls=events;
        for(const key of ['bindTexture','useProgram','texSubImage2D','bufferSubData','drawElements']){
            const original=g[key];
            restore.push(()=>{g[key]=original;});
            g[key]=function(...args){
                const start=now(),v=original.apply(this,args);
                const entry=events[key]??={first:start,count:0,ms:0};
                entry.count++;entry.ms+=now()-start;entry.last=now();
                return v;
            };
        }
    }
    const query=(timed||detail)&&walkTimer&&inFlight.length<12?g.createQuery():null;
    if(query)g.beginQuery(walkTimer.TIME_ELAPSED_EXT,query);
    try{
        const arm=amplitude(planUpperBody(p.walk,walk.chart.upper));
        row.ready=now();
        const d=walk.draw(p.walk,p.generation,{registered:true,values:upperValues(arm)});
        row.submitted=now();
        if(d.status!=='ok')throw Error(d.status);
        Object.assign(row,{walk:true,mask:d.maskMs,patch:d.maskAndPatchMs,pose:d.poseMs,
            submit:d.drawMs,bytes:d.uploadBytes,arm});
        if(detail)firstUse.push(row);
    }finally{
        for(const release of restore)release();
        if(query){g.endQuery(walkTimer.TIME_ELAPSED_EXT);inFlight.push([query,row]);maxQueue=Math.max(maxQueue,inFlight.length);}
    }
    return row;
}
async function drainWalk(){
    const g=walk.adapter.gl,f=g.fenceSync(g.SYNC_GPU_COMMANDS_COMPLETE,0),t=now();
    g.flush();
    for(;;){
        const status=g.clientWaitSync(f,0,0);
        if(status===g.WAIT_FAILED||now()-t>5000)throw Error('Walk fence failed');
        pollWalk();
        if(status!==g.TIMEOUT_EXPIRED&&!inFlight.length)break;
        await new Promise(r=>setTimeout(r,1));
    }
    g.deleteSync(f);
    return {firstUse,walkTimes,maxQueue,invalid,pending:inFlight.length,drain:now()-t,error:g.getError()};
}
async function prewarm(){
    const {key}=await post('/lease',{});
    let ack=null;
    try{
        for(const time of [0,1,1500,1501,1502,1510,1660]){
            const p=await post('/pose',{key,time,ack,commands:time?[]:['play']});
            ack=[p.generation,p.sequence];
            if(!p.walk||time<1660)continue;
            p.generation=p.walk.generation=-1;
            const row=drawWalk(p,true,true);
            const canvas=document.createElement('canvas');
            canvas.width=screen.width;canvas.height=screen.height;
            canvas.getContext('2d').drawImage(walkCanvas,0,0,canvas.width,canvas.height);
            row.copied=now();
            await drainWalk();
            walkTimes.length=0;
            return;
        }
        throw Error('No D36 start');
    }finally{await post('/pose',{key,time:1700,commands:['revoke']});}
}

function present(p,token,timed=false){
    if(dead||hidden||token!==epoch||p.hidden||p.retired||
       (ack&&(ack[0]>p.generation||ack[1]>=p.sequence)))return false;
    let result;
    if(inFlight.length)pollWalk();
    if(p.frame){
        result=studio.draw(p.frame,p.generation,p.sequence,timed);
        if(!result)return false;
        blank();display.drawImage(turnCanvas,0,0);
    }else{
        result=drawWalk(p,false,timed);
        const [x,y,w,h]=p.rect;
        blank();display.drawImage(walkCanvas,x*size/564,y*screen.height/728,w*size/564,h*screen.height/728);
        result.copied=now();
    }
    ack=[p.generation,p.sequence];last=p;status(p);
    return result;
}
async function step(time,timed=false){
    if(dead||busy)return false;
    busy=true;
    try{
        const token=epoch,queue=commands.splice(0);
        const voice=speech?.sample(last);
        const t=now(),p=await post('/pose',{time,key,ack,voice,commands:queue,lead:get('lead').value});
        const response=now()-t;
        if(dead||token!==epoch)return false;
        const result=present(p,token,timed);
        if(result)speech?.present(p,voice,t,t+response,now());
        dirty=commands.length>0||!!(result&&!p.paused&&(p.motion||p.mode==='Turn'||!['Idle','Scrub'].includes(p.mode)
            ||queue.some(c=>['front','right','play','stop','show','resume'].includes(c))
            ||p.events.some(e=>['accepted','completed'].includes(e.status))));
        return {p,result,response};
    }finally{busy=false;}
}
function command(action){
    if(dead)return;
    speech?.action(action);
    if(action==='hide'){hidden=true;blank();get('state').textContent='已隐藏';}
    if(action==='show')hidden=false;
    if(action==='pause')held=true;
    if(action==='resume')held=false;
    if(['acknowledge','WaveL','ListenEnter','ListenExit','ThinkEnter','ThinkExit','Smile','Neutral','Focused','Sequence',...speechControls].includes(action))action={[action]:++ticket,generation:last.generation};
    if(action?.yaw!==undefined&&commands.at(-1)?.yaw!==undefined)commands.pop();
    commands.push(action);dirty=true;epoch++;
}
async function revoke(){
    if(dead)return;
    speech?.release();
    dead=true;epoch++;auto=false;blank();
    const release=studio.dispose();
    for(const [query] of inFlight)walk.adapter.gl.deleteQuery(query);
    inFlight.length=0;
    walk.adapter.dispose();
    const ownership=walk.adapter.ownership();
    walk=null;
    last=null;
    get('state').textContent='已撤权';
    get('controls').disabled=true;
    const receipt=await post('/pose',{key,commands:['revoke'],time:now()});
    return {release,ownership,receipt};
}
async function resize(width){
    if(dead||busy||![186,372,564].includes(width))return false;
    busy=true;blank();
    try{
        const release=studio.dispose();
        size=width;await load();
        dirty=true;epoch++;
        return {release,init};
    }finally{busy=false;}
}
function fail(err){
    speech?.release();
    auto=false;
    get('state').textContent='求值中断';
    get('notice').textContent=err.message;console.error(err);
}
function loop(){
    if(!auto||dead)return;
    if(dirty&&!busy)step(now()).catch(fail);
    requestAnimationFrame(loop);
}
async function boot(){
    ({key}=await post('/lease',{}));
    await load();
    walk=await loadLiveRenderer(walkCanvas,'/package/right/',{bind:bindS05Upper});
    walkTimer=walk.adapter.gl.getExtension('EXT_disjoint_timer_query_webgl2');
    if(location.hash!=='#cold')await prewarm();
    if(get('Speech')){
        const module=await import('/speech.mjs');
        speech=new module.Speech(command);
        speechControls=module.controls;
    }
    get('controls').disabled=false;
    get('yaw').oninput=e=>command({yaw:Number(e.target.value)});
    get('resolution').onchange=async e=>{
        const next=Number(e.target.value);
        while(busy)await new Promise(r=>setTimeout(r,2));
        resize(next).catch(fail);
    };
    get('pause').onclick=()=>command(held?'resume':'pause');
    get('hide').onclick=()=>{
        command(hidden?'show':'hide');
        get('hide').textContent=hidden?'显示':'隐藏';
    };
    get('revoke').onclick=()=>revoke().catch(fail);
    for(const node of document.querySelectorAll('[data-action]'))node.onclick=()=>command(node.dataset.action);
    for(const node of document.querySelectorAll('[data-yaw]'))node.onclick=()=>command({yaw:Number(node.dataset.yaw)});
    if(companion)get('ground').onchange=e=>screen.parentElement.dataset.ground=e.target.value;
    let pageHeld=false;
    document.addEventListener('visibilitychange',()=>{
        if(document.hidden&&!hidden){pageHeld=true;command('hide');if(!busy)step(now()).catch(fail);}
        else if(!document.hidden&&pageHeld){pageHeld=false;command('show');}
    });
    window.addEventListener('pagehide',()=>{if(!dead){speech?.release();dead=true;studio.dispose();walk.adapter.dispose();
        navigator.sendBeacon('/pose',JSON.stringify({key,commands:['revoke'],time:now()}));}});
    await step(companion&&location.hash!=='#manual'?now():0);
    if(companion&&location.hash==='#manual')auto=false;
    window.review={speech,drainWalk,step,command,present,revoke,resize,manual(){auto=false;},
        get init(){return init;},get studio(){return studio;},get last(){return last;},
        get epoch(){return epoch;},get walkInit(){return walk.initialization;}};
    get('notice').textContent=companion?'正面停稳后可点头。停止后按「自然待机」恢复呼吸和眨眼。':'拖动角度检查姿态。转身从已停稳的朝向开始。';
    if(get('wave'))get('notice').textContent='正面停稳后可问候或倾听。倾听会自动结束，也可提前收势。';
    if(get('think'))get('notice').textContent='思考与倾听会自动结束。再次点击可提前收势。表情可单独切换，停止后按自然待机恢复。';
    if(speech)get('notice').textContent='语音按播放时钟控制开合。嘴形时间轴为独立示例。隐藏会暂停，显示后续播。';
    document.documentElement.dataset.ready='true';loop();
}
boot().catch(fail);
