// Local PCM only. The decoded buffer and its envelope share a sample rate.
const by=id=>document.getElementById(id);
const audioCommands=['Speech','Dialogue','Interrupt'];
const controls=[...audioCommands,'Timeline','Inspect','EndSpeech'];
const clamp=x=>Math.min(1,Math.max(0,x));

export function envelope(buffer){
    const x=buffer.getChannelData(0), hop=Math.round(buffer.sampleRate*.01);
    const raw=[];
    for(let i=0;i<x.length;i+=hop){
        let energy=0;
        for(let j=Math.max(0,i-hop);j<Math.min(i+hop,x.length);j++)energy+=x[j]*x[j];
        raw.push(clamp((Math.sqrt(energy/(2*hop))-.008)/.198));
    }
    // Centred 70 ms triangular filter. Silence is an exact closed key.
    return raw.map((_,i)=>{
        let v=0;
        for(let j=-3;j<=3;j++)v+=(raw[i+j]??0)*(4-Math.abs(j));
        return .86*v/16;
    });
}

export class Speech {
    constructor(command){
        this.active=null;
        this.held=this.hidden=false;
        this.closed=0;
        this.starts=0;
        this.history=[];
        for(const id of ['open','shape'])by(id).oninput=()=>{
            if(!this.inspect)command('Inspect');
        };
    }
    context(){
        if(!this.ctx)this.ctx=new AudioContext({latencyHint:'interactive'});
        return this.ctx;
    }
    release(){
        const a=this.active;
        this.active=null;
        if(a){
            a.abort.abort();
            if(a.node){
                a.node.onended=null;
                a.node.stop();
                a.node.disconnect();
                a.node.buffer=null;
            }
        }
        const ctx=this.ctx;
        this.ctx=null;
        if(ctx)this.closing=ctx.close().then(()=>this.closed++);
    }
    action(name){
        if(name==='pause')this.held=true;
        if(name==='resume')this.held=false;
        if(name==='hide')this.hidden=true;
        if(name==='show')this.hidden=false;
        if(['front','right','play','stop','revoke','EndSpeech'].includes(name)||name?.yaw!==undefined){
            this.release();
            return;
        }
        try{
            if(audioCommands.includes(name)&&!this.ctx)this.context();
            if(this.active)this.active.since=performance.now();
            if(this.ctx&&['pause','resume','hide','show'].includes(name)){
                const ctx=this.ctx;
                (this.held||this.hidden?ctx.suspend():ctx.resume()).catch(()=>{
                    if(this.ctx===ctx&&this.active)this.active.failed=true;
                });
            }
        }catch{by('notice').textContent='无法启动本机音频';}
    }
    async play(a){
        try{
            const ctx=this.context();
            const res=await fetch('/'+by('sample').value+'.wav',{signal:a.abort.signal});
            if(!res.ok)throw Error('missing');
            const buffer=await ctx.decodeAudioData(await res.arrayBuffer());
            if(!buffer.length||!buffer.duration)throw Error('empty');
            if(this.active!==a)return;
            a.levels=envelope(buffer);
            a.duration=buffer.duration;
            const node=a.node=ctx.createBufferSource();
            node.buffer=buffer;
            node.connect(ctx.destination);
            node.onended=()=>{if(this.active===a)a.ended=true;};
            a.start=ctx.currentTime+.035;
            node.start(a.start);
            this.starts++;
        }catch{
            if(this.active===a)a.failed=true;
        }
    }
    clock(){
        const a=this.active;
        return a?.node?Math.max(0,Math.min(a.duration,this.ctx.currentTime-a.start)):0;
    }
    sample(p){
        if(!p?.serial)return;
        const id={generation:p.generation,serial:p.serial};
        if(p.source==='Inspect')return {...id,time:0,open:+by('open').value,form:+by('shape').value};
        const a=this.active;
        if(!a||a.serial!==p.serial||p.source!=='Speech')return;
        const time=this.clock(), now=performance.now();
        if(this.held||this.hidden||time!==a.previous){
            a.since=now;
            a.previous=time;
        }else if(now-a.since>5000)a.failed=true;
        const pos=time*100,i=Math.floor(pos),u=pos-i;
        return {...id,time,form:0,open:(a.levels?.[i]??0)*(1-u)+(a.levels?.[i+1]??0)*u,
            tail:time>=a.duration-.15,done:!!(a.failed||a.ended||time>=a.duration)};
    }
    present(p,voice,request,received,submit){
        if(this.active?.failed)by('notice').textContent='音频不可用，已结束本次播放。';
        if(voice&&this.active?.node&&p.voiceReply==='sampled'&&!p.paused&&!voice.done){
            const clock=this.clock();
            this.history.push({serial:voice.serial,target:voice.time,clock,request,received,submit,
                evaluation:p.evaluationMs,poseAt:p.poseAt,open:voice.open,error:1000*(clock-voice.time)});
            if(this.history.length>4096)this.history.splice(0,1024);
        }
        if(p.source==='Speech'){
            if(this.active?.serial!==p.serial){
                if(this.active)this.release();
                this.active={serial:p.serial,abort:new AbortController(),since:performance.now()};
                this.play(this.active);
            }
        }else if(this.active||(!p.plan&&this.ctx))this.release();
        if(this.ctx&&!this.active&&p.plan==='Interrupt'&&p.cue===3)this.release();
        this.inspect=p.source==='Inspect';
        const blocked=p.paused||p.mode!=='Idle'||p.facing!=='front';
        const running=p.cue!=null||p.motion&&p.motion!=='Idle';
        for(const name of controls){
            const b=by(name);
            b.disabled=blocked||(name==='EndSpeech'?!p.source:!!running);
            if(['Interrupt','Dialogue'].includes(name)&&p.channels?.face.some(x=>x))b.disabled=true;
        }
        for(const id of ['open','shape'])by(id).disabled=blocked||!!running&&!this.inspect;
        by('sample').disabled=!!running;
        by('source').textContent=p.walk?'R09 · D36':'R28 · WebGL2';
        const state={SpeakingEnter:'准备说话',SpeakingActive:'说话中',SpeakingExit:'收口',Inspect:'口型检查'};
        if(!p.paused&&state[p.motion])by('state').textContent=state[p.motion];
        by('meter').value=p.channels?.mouth?.[0]??0;
        by('stamp').textContent=(p.position??0).toFixed(2)+' s';
    }
}
export {controls};
