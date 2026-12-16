// C03 frontal gesture, seconds. Anatomical L appears on screen right.
const smooth=x=>{x=Math.max(0,Math.min(x,1));return x*x*(3-2*x)};
export const rest={raise:0,wave:0,gather:0,lean:0};
export function gesture(t){
  const pulse=(a,b,c,d)=>smooth((t-a)/(b-a))-smooth((t-c)/(d-c));
  const raise=pulse(.36,1.28,3.17,4.08);
  const wave=pulse(1.12,1.39,3.05,3.4)*Math.sin((t-1.27)*2*Math.PI/.67);
  const gather=pulse(6.43,7.02,7.34,7.97);
  const lean=-.2*pulse(.08,.33,.35,.67)+.87*pulse(.38,1.4,2.95,4.11)+.1*wave
    -.72*pulse(4.25,5.18,5.47,6.65)+.18*pulse(6.5,6.9,7,7.79);
  return {raise,wave,gather,lean};
}
const rad=Math.PI/180;
function matrix([x,y],[X,Y],degrees,sx=1,sy=1){
  const c=Math.cos(rad*degrees),s=Math.sin(rad*degrees);
  return [c*sx,-s*sy,X-c*sx*x+s*sy*y,s*sx,c*sy,Y-s*sx*x-c*sy*y];
}
const at=([a,b,u,c,d,v],[x,y])=>[a*x+b*y+u,c*x+d*y+v];
export function solve(bind,side,p,step){
  const s=side==='L'?1:-1;
  const {shoulder,elbow,wrist,tip}=bind;
  const g=p.gather, r=s>0?p.raise*(1-g):0;
  const shift=[shoulder[0]+p.lean*17+(shoulder[0]-554)*p.breath*.011,
    shoulder[1]-5*p.breath-7*g-4*s*p.lean];
  const stride=step.active?(1-g)*(1-r)*step.drive:0;
  const swing=step.swingArm*s*stride;
  const lift=s*(-4*stride-9*swing)+s*(-51*r+16*g-10*Math.sin(Math.PI*g)-4*p.wave*r);
  const upper=matrix(shoulder,shift,lift);
  const E=at(upper,elbow);
  const angle=s*(-8*stride-16*swing)+s*(-(129*r+12*r*p.wave)+153*g);
  const fore=matrix(elbow,E,angle);
  const W=at(fore,wrist);
  const open=smooth((r-.37)/.42);
  const palm=matrix(wrist,W,angle+s*(24-10*p.wave)*open,.64+.36*open,.86+.14*open);
  const hand=matrix(wrist,W,angle+s*8*g);
  return {stride,shift,E,W,tip:at(palm,tip),upper,fore,palm,hand,open,r,g,angle};
}
const id=[1,0,0,0,1,0];
export class Arms{
  constructor(data,model){
    this.data=data;this.parts=[];this.urls={};
    this.base=new Map(model.geometry.parts.map(p=>[p.id,p]));
    for(const key of ['SeamR','SeamL','UpperR','UpperL','Cape','ForeR','RestR','PalmR','BandR','ForeL','RestL','PalmL','BandL']){
      if(key==='Cape'){
        this.parts.push({...this.base.get('Collar'),id:key});
        this.urls[key]=model.textures.Collar;continue;
      }
      const {bounds,url}=data.layers[key],[x,y,X,Y]=bounds;
      if(key.startsWith('Seam')){
        this.parts.push({...this.base.get('StageResidual'),id:key});
        this.urls[key]=url;continue;
      }
      this.parts.push({id:key,bounds,geometry:{vertices:[[x,y],[X,y],[x,Y],[X,Y]],triangles:[[0,1,2],[1,3,2]]}});
      this.urls[key]=url;
    }
  }
  apply(frame,p,step){
    const bones={},extra={};
    const base=new Map(frame.parts.map(q=>[q.id,q]));
    for(const q of frame.parts){
      const rest=this.base.get(q.id).geometry.vertices;
      if(p.lean||p.gather)q.vertices=q.vertices.map(([x,y],i)=>{
        const [u,v]=rest[i],w=smooth((1056-v)/192);
        return [x+w*p.lean*(17+10*smooth((870-v)/430)),y-w*(7*p.gather+(u-554)*.031*p.lean)];
      });
    }
    for(const side of ['R','L']){
      const q=bones[side]=solve(this.data.skeleton[side],side,p,step);
      const active=q.r>0||q.g>0||q.stride>0;
      if(active)for(const name of ['Hand','Cuff','BreathShoulder'])base.get(name+side).opacity=0;
      const add=(name,matrix,opacity=1)=>extra[name+side]={id:name+side,matrix,opacity:active?opacity:0};
      add('Seam',id);extra['Seam'+side].vertices=base.get('StageResidual').vertices;add('Upper',q.upper);add('Fore',q.fore);
      add('Rest',q.hand,1-smooth((q.open-.29)/.27));add('Palm',q.palm,smooth((q.open-.16)/.22));add('Band',q.fore);
    }
    extra.Cape={...base.get('Collar'),id:'Cape',opacity:p.raise||p.gather||step.active?1:0};
    for(const {id} of this.parts)frame.parts.push(extra[id]);
    this.bones=bones;
    this.lastStage=base.get("StageResidual").vertices;
  }
}
