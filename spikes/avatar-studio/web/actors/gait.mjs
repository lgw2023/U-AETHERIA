// Six alternating contacts, half stride at start/brake. Reverse the same
// footprints to return. A stance boot is fixed in scene coordinates.
export const clamp=x=>Math.max(0,Math.min(1,x));
const smooth=x=>{x=clamp(x);return x*x*(3-2*x)};
export function course(t){
  return clamp((t-.30)/3)-clamp((t-3.96)/3);
}
export function gait(progress,low=0,high=5){
  const q=Math.min(high+1,Math.max(low,clamp(progress)*6)),i=Math.min(high,Math.floor(q)),u=q-i;
  const L=i%2===0,sign=L?1:-1;
  const v=clamp((u-.065)/.87),arc=Math.sin(Math.PI*v)**2;
  const power=i===low||i===high?.83:1;
  const step=Math.max(low,i-1)+(i===low||i===high?1:2)*smooth(v);
  const ground=k=>[30*k,6*k];
  const anchor=ground(i),swing=ground(step);
  const root=i===low?low+.5*u*u:i===high?high-.5+u-.5*u*u:i-.5+u;
  const shift=ground(root);
  const bob=Math.sin(Math.PI*u)**2;
  const x=Math.round(shift[0]-sign*11*bob),y=Math.round(shift[1]-10*bob);
  const feet={};
  for(const side of ['L','R']){
    const moving=(side==='L')===L;
    const [gx,gy]=moving?swing:anchor;
    const lift=moving?42*arc*power:0;
    const X=gx+(moving?sign*9*arc:0),Y=gy-lift;
    feet[side]={gx,gy,X,Y,lift,dx:X-x,dy:Y-y,contact:lift<1e-7};
  }
  const swingArm=-Math.cos(Math.PI*u)*sign*smooth(q-low)*smooth(high+1-q);
  return {feet,x,y,root,drive:smooth(q-low)*smooth(high+1-q),phase:q,bob,weight:-sign*bob,swingArm,active:q>low&&q<high+1};
}
export function section(y,side,g){
  const s=side==='L'?1:-1,f=g.feet[side];
  // Lock the shorts edge, carry the knee slightly out, and keep the boot rigid.
  const k=clamp((y-1096)/66),a=clamp((y-1162)/28);
  const bend=f.lift/42;
  const dx=.60*f.dx+s*6*bend,dy=.59*f.dy;
  return [dx*k+(f.dx-dx)*a,dy*k+(f.dy-dy)*a];
}
export class Legs {
  constructor(data){
    this.data=data;this.urls={};this.parts=[];
    for(const id of ['UnderSkirt','StrideL','StrideR','ShortsFront']){
      const {bounds,url}=data.layers[id],[x,y,X,Y]=bounds;
      const vertices=[],triangles=[],ys=id.startsWith('Stride')?[1080,1096,1110,1134,1162,1190,1210,1344]:[y,Y],rows=ys.length;
      for(let j=0;j<rows;j++){
        const n=2*j,v=ys[j];
        vertices.push([x,v],[X,v]);
        if(j)triangles.push([n-2,n-1,n],[n,n-1,n+1]);
      }
      this.parts.push({id,bounds,geometry:{vertices,triangles,grid:[2,rows]},deformation:true});
      this.urls[id]=url;
    }
  }
  apply(frame,g){
    const opacity=Number(g.active);
    if(g.active)for(const part of frame.parts)if(/^(Thigh|Calf|Boot|BootLip)[LR]$/.test(part.id))part.opacity=0;
    for(const {id,geometry} of this.parts){
      const vertices=id.startsWith('Stride')?geometry.vertices.map(([x,y])=>{
        const [dx,dy]=section(y,id.at(-1),g);
        return [x+dx,y+dy];
      }):geometry.vertices;
      frame.parts.push({id,vertices,opacity,matrix:[1,0,0,0,1,0]});
    }
    this.last=g;
  }
}
