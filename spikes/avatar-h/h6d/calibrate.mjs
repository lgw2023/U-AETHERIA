// Effective yaw under weak perspective. Common depth is defined by the smaller
// approved excursion. The two views cannot determine absolute focal length.
export const deg = Math.PI / 180;
const mean = (a,b) => (a+b)/2;
export function calibrate() {
  const views = [
    [38.02,24.38,21.23,24.47,99.60,126.94,112,107],
    [71.34,52.76,51.02,39.98,84.96,144.51,107,112]
  ];
  const [l,r] = views.map(([n,m,a,b,f,c,f0,c0]) =>
    [n, m, n-m, mean(a,b), Math.log((c/f)/(c0/f0))]);
  // Internal parallax and cheek asymmetry cancel global framing drift.
  // Downweight absolute shifts, especially the lip and gaze-sensitive pupils.
  const weights = [.15,.04,.42,.14,.25];
  const ratio = r.reduce((s,v,i) => s + weights[i]*v/l[i],0);
  const right = Math.asin(Math.sin(12*deg)*ratio)/deg;
  return {left:-12,right,weight:1/ratio,ratios:r.map((v,i)=>v/l[i])};
}

// Correspondences in neutral coordinates: x,y then shifts at the two
// measured views. The iris positions measure sockets, never texture sources.
const pins = [
 [566,255,-17,32],[565,390,-20,38],[560,495,-25,47],
 [412,575,-21.23,39.31],[540,583,-30.11,53.87],
 [495,580,-21.23,51.02],[630,582,-27.34,50.78],
 [756,569,-13.71,33.16],[674,578,-24.47,39.98],
 [586,662,-38.02,71.34],[587,705,-24.38,52.76],[588,782,-20.49,42],
 [475,705,-11.98,20.25],[694,705,-4.44,30.72],
 [383,605,-14,2],[786,606,2,-1],[435,653,-17,32],[730,650,-10,27],
 [750,375,-6.73,34.28],[784,443,-.7,24.69],[805,538,-5,17],
 [689,383,-14,50],[795,372,7,23],[830,441,10,9],
 [350,423,-10,12],[305,570,-5,7],[351,705,0,5],[837,657,3,0],
 [416,771,0,3],[739,770,0,1],[504,753,-13,26],[660,750,-12,29],
];
// Compact radial interpolation. Fit *mesh* displacements at the actual
// barycentric sample sites, rather than rounding landmarks to 8px nodes.
const basis = (x,y,p) => {
  const t = Math.min(1,Math.hypot(x-p[0],y-p[1])/160);
  return (1-t)**4*(4*t+1);
};
function sample(x,y,p) {
  const u=x%8/8,v=y%8/8,i=x-x%8,j=y-y%8;
  const s=basis(i+8,j,p)*u + basis(i,j+8,p)*v;
  return u+v<=1 ? s+(1-u-v)*basis(i,j,p) :
    (1-u)*basis(i,j+8,p)+(1-v)*basis(i+8,j,p)+(u+v-1)*basis(i+8,j+8,p);
}
export const clamp = v=>Math.max(0,Math.min(1,v));
export const fade = (a,b,v)=>{const t=clamp((v-a)/(b-a));return t*t*(3-2*t)};
export function field() {
  const {weight}=calibrate();
  const m = pins.map(([x,y,l,r],k) => {
    // Match signed facial travel exactly. Independent silhouette evidence
    // remains asymmetric, with bounded residuals outside the five landmarks.
    const target = [5,8,9,10,11].includes(k) ? -l : r*weight;
    return [...pins.map(p=>sample(x,y,p)),l,target,r];
  });
  for(let i=0;i<m.length;i++) {
    const h=m[i][i];
    if(Math.abs(h)<1e-6) throw Error('singular landmark fit');
    m[i]=m[i].map(v=>v/h);
    for(let j=0;j<m.length;j++) if(i!==j) {
      const a=m[j][i];
      m[j]=m[j].map((v,k)=>v-a*m[i][k]);
    }
  }
  return (x,y)=>{
    let l=0,r=0,raw=0;
    for(let i=0;i<pins.length;i++){
      const b=basis(x,y,pins[i]), row=m[i],n=pins.length;
      l+=b*row[n];r+=b*row[n+1];raw+=b*row[n+2];
    }
    const root=fade(320,225,y)*fade(180,75,Math.abs(x-566));
    return [l*(1-root)-17*root,r*(1-root)+32*weight*root,raw*(1-root)+32*root];
  };
}
