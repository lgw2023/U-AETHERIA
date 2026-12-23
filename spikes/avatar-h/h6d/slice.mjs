// Offline, no service, no anchor frame in the extension. Inputs are pinned
// to the reviewed RGBA pair, the neutral master and the H01 release.
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {field,calibrate,fade,clamp} from './calibrate.mjs';
import assert from 'node:assert/strict';
const [master,board,release,out]=process.argv.slice(2);
const hash=b=>createHash('sha256').update(b).digest('hex');
function read(f,d) { const b=readFileSync(f); assert.equal(hash(b),d);return b; }
const src=read(release,'c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c');
const n=Number(src.readBigUInt64LE(8)),stage=JSON.parse(src.subarray(48,48+n));
function rgba(input,w,h){
  const b=execFileSync('magick',['png:-','-depth','8','rgba:-'],{input,maxBuffer:9000000});
  assert.equal(b.length,w*h*4);
  return (x,y)=>{const k=4*(w*Math.round(y)+Math.round(x));return Array.from(b.subarray(k,k+4))};
}
const neutral=rgba(read(master,'6ffdddb26cff5f2867965c99d5f58b84a0871fd3a3fc63851fa8313aa2508636'),1152,1536);
const pair=read(board,'9c88374be3ba366f2b6c56eb0b7b5a8f10b0553f57b797e9553d898ea1210219');
const sample=rgba(pair,1774,887);
const im=stage.images.find(v=>v.id==='neckFill'),start=48+n+im.offset;
const fill=rgba(src.subarray(start,start+im.length),118,58);
const tiles=[], layers=[], map=Buffer.alloc(72*54*2*10);
const mesh=Buffer.alloc(145*109*8),project=field();
const mix=(a,b,t)=>a.map((v,k)=>v*(1-t)+b[k]*t);
function layer(name,x0,y0,x1,y1,fn){
  const j=layers.length,first=tiles.length;
  for(let y=y0&~15;y<y1;y+=16)for(let x=x0&~15;x<x1;x+=16){
    let live=false;
    const tile=Buffer.alloc(1024);
    for(let v=0;v<16;v++)for(let u=0;u<16;u++){
      const a=x+u,b=y+v;
      if(a<x0||a>=x1||b<y0||b>=y1)continue;
      const c=fn(a,b);
      if(!c||c[3]<0.5)continue;
      const i=4*(16*v+u);
      for(let k=0;k<3;k++)tile[i+k]=Math.round(c[k]*c[3]/255);
      tile[i+3]=Math.round(c[3]);live=true;
    }
    if(live)map.writeUInt16LE(tiles.push(tile),2*(j*72*54+(y>>4)*72+(x>>4)));
  }
  assert(tiles.length>first,name); layers.push(name);
  console.log(name,tiles.length-first);
}
// The compact cloth page uses local origins, no partial-tile overhead.
// Keep the actual rim and inner shadow. Interpolate weave along the folds
// only inside the two old hair silhouettes.
function cloth(x,y) {
  let c=neutral(x,y);
  if(x>=498&&x<676){
    if(x<517||x>=658) {
      const edge=x<517?501-Math.max(0,y-812)*.10:672+Math.max(0,y-812)*.12;
      const top=x<517?790+.035*(517-x)**2:790+.035*(x-658)**2;
      if(y<top||(x<517?x<edge:x>edge)){
        if(y>=834&&c[2]-c[0]<18)return c;
        return;
      }
    }
    return c;
  }
  const left=x<498;
  // Tangents on the two unoccluded sections of white piping.
  const top=left? (x<=401?818+.014*(401-x)**2:818+Math.max(0,x-415)*.222):
    (x<731?818+(731-x)*.235:818+.010*(x-736)**2);
  if((left&&(x<387||x>476))||(!left&&(x<684||x>728)))return c;
  if(y<top-1)return;
  const imprint=left?((x>=391&&x<=417&&y<=825)||(x>=432&&x<=476&&y<=840)):
                       (x>=684&&x<=728&&y<=836);
  if(imprint&&(c[2]-c[0]>12||c[3]<225||y<top+1)){
    const back=neutral(x,Math.max(843,Math.round(top)+7));
    c=mix([202,187,192,255],back,fade(0,6,y-top));
    c[3]=255*fade(-1,.35,y-top);
  }
  return c;
}
layer('mantle',0,0,304,48,(u,v)=>{
  if(u<144)return v<32?cloth(u+354,v+809):null;
  if(u<240)return v<32?cloth(u-144+676,v+811):null;
  if(u<272)return u<259?cloth(u-240+498,v+789):null;
  return u<290?cloth(u-272+658,v+789):null;
});
assert(tiles.length<=42);
// Locate the neutral ink boundary rather than assuming the whole neck
// bounding box is covered. Preserve it as a moving foreground edge.
const seam=[];
for(let x=486;x<=690;x++){
  const mid=Math.round(784-Math.abs(x-588)*.55);
  let y=mid;
  for(let k=mid-8;k<=mid+6;k++)if(neutral(x,k)[1]<neutral(x,y)[1])y=k;
  seam[x]=y;
}
layer('neck',517,726,658,837,(x,y)=>{
  const start=seam[x]+6;
  if(y>=start)return neutral(x,y);
  const c=neutral(x,start);
  if(x>519&&x<655){
    for(let k=0;k<3;k++)c[k]=[-2,-1,0,1,2].reduce((v,i)=>
      v+neutral(x+i,seam[x+i]+6)[k]/5,0);
  }
  const d=fill(Math.max(0,Math.min(117,x-529)),Math.max(0,Math.min(57,y-746)));
  return mix(c,d,fade(start,start-26,y)*.19);
});
layer('lower',280,720,886,840,(x,y)=>{
  const c=neutral(x,y);
  if(x>=517&&x<658&&y>seam[x]+1){
    const l=x<588,d=l?x-517:657-x;
    const tip=789-d*.8;
    if(y>tip)return;
    const back=neutral(l?516-d:658+d,y);
    back[3]*=fade(tip,tip-10,y);
    return back;
  }
  if(y>=776 && (x>=498&&x<517||x>=658&&x<676)){
    const u=x<517?517-x:x-658;
    const end=784+.23*u+2*Math.sin(.4*u);
    c[3]*=fade(end+1,end-3,y);
    return c;
  }
  if(y>=810){
    if(x<370||x>779||c[2]-c[0]<18)return;
    if(x>=496&&x<=679)return;
    if(y>=817&&c[2]-c[0]<29)c[3]*=fade(17,29,c[2]-c[0]);
    if((x>=498&&x<676)||y>=839)return;
  }
  return c;
});
const offsets=[[122.23882675,83.14115348],[-725.33122221,83.62938508]];
function anchor(j,x,y){
  const a=(x-offsets[j][0])/.97646319,b=(y-offsets[j][1])/.97646319;
  assert(a>=j*887&&a<(j+1)*887-1&&b>0&&b<886);
  const i=Math.floor(a),k=Math.floor(b);
  return mix(mix(sample(i,k),sample(i+1,k),a-i),mix(sample(i,k+1),sample(i+1,k+1),a-i),b-k);
}
const soft=(x,y,u,v,w,h)=>fade(1,.69,Math.hypot((x-u)/w,(y-v)/h));
for(let j=0;j<2;j++){
  layer(j?'right':'left',302,292,854,781,(x,y)=>{
    // Never bring any authored anchor eye, mouth or central face into a plate.
    if(y>=520&&y<=630&&x>=408&&x<=772)return;
    if(x>=514&&x<660&&y>=667&&y<=734)return;
    const a=Math.abs(x-588);
    const ear=(j?soft(x,y,380,602,37,82)*fade(409,400,x):soft(x,y,789,618,31,76)*fade(771,780,x));
    const jaw=fade(35,12,Math.abs(y-(784-.55*a-.001*a*a)))*fade(35,80,a)*fade(154,114,a);
    const bangs=soft(x,y,565,365,113,69);
    const rear=Math.max(soft(x,y,378,695,51,68),soft(x,y,753,696,43,64));
    const star=soft(x,y,749,372,71,68)*fade(433,414,y);
    const bow=soft(x,y,806,377,23,23)*.23;
    const w=Math.max(ear,bangs*.3,rear*.47,star*.28,bow*.32,jaw*.27);
    if(w<.01)return;
    const dx=project(x,y)[j?2:0];
    let X=x+dx,Y=y+(j?8:1)*Math.max(star,bow);
    if(star>0||bow>0){
      const scale=j?.688:1.195;
      const d=x-750;
      X=(j?784:743)+scale*d+(y-375)*(j?.070:-.014);
      Y=(j?383:376)+(y-375)*1.044;
    }
    if(star>0||bow>0){
      // Hold silhouette and high-contrast linework in the moving mesh.
      // Only registered interior facets contribute painted colour.
      const a=neutral(x,y),b=anchor(j,X,Y);
      if(Math.abs(a[0]-b[0])>26||Math.abs(a[1]-b[1])>30)return;
    }
    if(ear>0){
      X=j?386+(x-383)*1.17:787+(x-786)*1.07;
      Y=y+(j?-5:-2);
    }
    if(Y>=523&&Y<=634&&X>(j?433:384)&&X<(j?795:749))return;
    if(Y>654&&Y<735&&Math.abs(X-(j?640:563))<66)return;
    const c=anchor(j,X,Y);
    if(c[3]<245||neutral(x,y)[3]<245)return;
    c[3]=255*w;return c;
  });
}
// Plaque in neutral material space. Each cut has its own measured edge
// taper and hanging axis. Include the hinge, exclude both ribbons.
const tag=(x,y)=>{
  const t=clamp((y-442)/96);
  const edge=21.6-Math.max(0,Math.abs(y-489)-44)*.57;
  return Math.min(edge-Math.abs(x-(782.5+17*t)),y-438.5,540.4-y);
};
for(let i=0;i<3;i++){
  layer(['tag','near','far'][i],755,435,827,544,(x,y)=>{
    const d=tag(x,y);
    if(d< -1)return;
    const t=(y-442)/96,u=x-782.5-17*clamp(t);
    const c=i===0?neutral(x,y):i===1?
      anchor(0,781.5+12*t+u*1.178,446+96*t-.028*u):
      anchor(1,805.5+18*t+u*.648,454+96*t-.04*u);
    c[3]=255*fade(-1,.5,d);return c;
  });
}
layer('behind',748,432,835,550,(x,y)=>{
  if(tag(x,y)<-5)return;
  const t=clamp((y-442)/96),axis=782+17*t;
  const l=neutral(axis-30,y),r=neutral(axis+30,y);
  const c=mix(l,r,fade(-22,22,x-axis));
  c[3]=255*fade(-5,-2,tag(x,y));return c;
});
layer('strand',736,423,788,555,(x,y)=>{
  const v=(y-423)/132,mid=749+26*v-4*Math.sin(v*Math.PI);
  const w=4.9*Math.sin(v*Math.PI)**.55+1,dx=x-mid;
  if(Math.abs(dx)>w+1)return;
  const c=neutral(727+v*22+dx,y);
  c[3]=255*fade(w+1,w-1,Math.abs(dx))*fade(0,.23,v)*fade(1,.84,v);
  return c;
});
assert.equal(layers.length,10);
for(let i=0;i<145*109;i++){
  const x=(i%145)*8,y=Math.floor(i/145)*8;
  const [l,r]=project(x,y);
  // Fixed-point shifts, independent secondary dynamics and depth for pitch.
  const hair=fade(130,230,Math.abs(x-586))*fade(410,680,y);
  const z=76+42*soft(x,y,588,606,214,194)+61*soft(x,y,586,657,54,56);
  [l,r,z,hair].forEach((v,k)=>mesh.writeInt16LE(Math.round(v*128),8*i+2*k));
}
assert(tiles.length<=3008);
console.log(calibrate(),tiles.length,'tiles');
const doc={version:'H6D.1',board:hash(pair),base:hash(src),
  face:'e9a94524339fdb45526b98e5d7609fd64cbf48e808cb56d40a92cfe9c3fec77c',
  book:'d0e3659aea6f2c50f7c49ae0f39d4739235986c364573404c7220de22baa0949',
  gain:calibrate().weight,layers,table:map.toString('base64'),mesh:mesh.toString('base64'),
  colors:Buffer.concat(tiles).toString('base64')};
writeFileSync(out,JSON.stringify(doc),{flag:'wx',mode:0o600});
