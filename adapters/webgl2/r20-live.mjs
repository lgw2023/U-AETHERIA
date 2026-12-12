import {Studio} from './r20.mjs';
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
    get('source').textContent=p.walk?'R09 · D36':'R20 · WebGL2';
    get('support').textContent=({R:'右脚',L:'左脚',double:'双脚'})[p.support]??'—';
    get('root').textContent=p.root[2].toFixed(4);
    get('pose').textContent=p.frame?p.frame.cpu.toFixed(2)+' ms':'D36';
    get('time').value=p.mode==='Turn'?p.elapsed:0;
    get('yaw').disabled=!!(held||hidden||!['Scrub','Idle'].includes(p.mode));
    get('pause').textContent=held?'恢复':'暂停';
}
function present(p,token,timed=false){
    if(dead||hidden||token!==epoch||p.hidden||p.retired||
       (ack&&(ack[0]>p.generation||ack[1]>=p.sequence)))return false;
    let result;
    if(p.frame){
        result=studio.draw(p.frame,p.generation,p.sequence,timed);
        if(!result)return false;
        blank();display.drawImage(turnCanvas,0,0);
    }else{
        const arm=amplitude(planUpperBody(p.walk,walk.chart.upper));
        const d=walk.draw(p.walk,p.generation,{registered:true,values:upperValues(arm)});
        if(d.status!=='ok')throw Error(d.status);
        const [x,y,w,h]=p.rect;
        blank();display.drawImage(walkCanvas,x*size/564,y*screen.height/728,w*size/564,h*screen.height/728);
        result={walk:true,mask:d.maskMs,pose:d.poseMs,submit:d.drawMs,bytes:d.uploadBytes,arm};
    }
    ack=[p.generation,p.sequence];last=p;status(p);
    return result;
}
async function step(time,timed=false){
    if(dead||busy)return false;
    busy=true;
    try{
        const token=epoch,queue=commands.splice(0);
        const t=now(),p=await post('/pose',{time,key,ack,commands:queue,lead:get('lead').value});
        const response=now()-t;
        if(dead||token!==epoch)return false;
        const result=present(p,token,timed);
        dirty=!!(result&&!p.paused&&(p.mode==='Turn'||!['Idle','Scrub'].includes(p.mode)
            ||queue.some(c=>['front','right','play','stop','show','resume'].includes(c))
            ||p.events.some(e=>['accepted','completed'].includes(e.status))));
        return {p,result,response};
    }finally{busy=false;}
}
function command(action){
    if(dead)return;
    if(action==='hide'){hidden=true;blank();get('state').textContent='已隐藏';}
    if(action==='show')hidden=false;
    if(action==='pause')held=true;
    if(action==='resume')held=false;
    if(typeof action==='object'&&typeof commands.at(-1)==='object')commands.pop();
    commands.push(action);dirty=true;epoch++;
}
async function revoke(){
    if(dead)return;
    dead=true;epoch++;auto=false;blank();
    const release=studio.dispose();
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
    let pageHeld=false;
    document.addEventListener('visibilitychange',()=>{
        if(document.hidden&&!hidden){pageHeld=true;command('hide');if(!busy)step(now()).catch(fail);}
        else if(!document.hidden&&pageHeld){pageHeld=false;command('show');}
    });
    window.addEventListener('pagehide',()=>{if(!dead){dead=true;studio.dispose();walk.adapter.dispose();
        navigator.sendBeacon('/pose',JSON.stringify({key,commands:['revoke'],time:now()}));}});
    await step(0);
    window.review={step,command,present,revoke,resize,manual(){auto=false;},
        get init(){return init;},get studio(){return studio;},get last(){return last;},
        get epoch(){return epoch;},get walkInit(){return walk.initialization;}};
    get('notice').textContent='拖动角度检查姿态。转身从已停稳的朝向开始。';
    document.documentElement.dataset.ready='true';loop();
}
boot().catch(fail);
