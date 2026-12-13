// Integer pixel centres. A vertex stores corresponding points in the two atlases.
export function requireThat(ok, why) {
    if (!ok) throw Error(why);
}
const check = requireThat;
const eps = 1e-10;
function area(poly, axis=0) {
    let a=0;
    for (let i=2;i<poly.length;i++) {
        const p=poly[0], b=poly[i-1], c=poly[i];
        a+=(b[axis]-p[axis])*(c[axis+1]-p[axis+1])-
           (b[axis+1]-p[axis+1])*(c[axis]-p[axis]);
    }
    return a/2;
}
const move=(p,t)=>[p[0]+t*(p[2]-p[0]),p[1]+t*(p[3]-p[1])];

function topology({rows,w,h,curves,minArea,anchors}) {
    const vertices=[], ids=new Map(), edges=new Map(), faces=[];
    const intern=p=>{
        const key=p.join(',');
        if (!ids.has(key)) {
            ids.set(key, vertices.length);
            vertices.push(p);
        }
        return ids.get(key);
    };
    check(Number.isFinite(minArea) && minArea>0,'material floor');
    check(curves.length<=7 && curves.filter(x=>x==='opening').length===1 &&
          curves.every(x=>['opening','linear','smooth'].includes(x)),'bands');
    let minimum=Infinity;
    for (const row of rows) {
        const k=row[0];
        check(row.length===13 && row.every(Number.isFinite) && Number.isInteger(k) && curves[k],'triangle');
        const poly=[1,5,9].map(i=>row.slice(i,i+4));
        for (const p of poly) check(p.every((x,i)=>x>=-.5 && x<=(i%2?h:w)-.5),'bounds');
        const hole=curves[k]==='opening';
        // Signed area = a + bt + ct². Include interior minima, even between scan ticks.
        const a=area(poly), end=area(poly,2);
        const c=2*(a+end-2*area(poly.map(p=>move(p,.5)))), b=end-a-c;
        const t=c>0 ? -b/(2*c) : -1;
        const low=Math.min(a,end,t>0 && t<1 ? a+t*(b+c*t) : Infinity);
        if (hole) check(Math.abs(a)<eps && end>0 && b>=-eps,'opening fold');
        else {
            check(low>=minArea,'material fold/thickness');
            minimum=Math.min(low,minimum);
        }
        const v=poly.map(intern);
        const boundary=v.map((u,i)=>{
            const z=v[(i+1)%3], key=Math.min(u,z)+':'+Math.max(u,z);
            if (!edges.has(key)) edges.set(key,{id:edges.size,u,z,count:1});
            else {
                const e=edges.get(key);
                check(e.count===1 && e.u===z && e.z===u,'edge direction');
                e.count++;
            }
            return edges.get(key).id;
        });
        faces.push({k,v,boundary,hole,a,b,c});
    }
    const rim=[...edges.values()].filter(e=>e.count===1);
    const fixed=new Set(anchors.map(p=>p.join(',')));
    for(const [x,y] of anchors)
        check(ids.has([x,y,x,y].join(',')),'unknown frozen anchor');
    // A fixed simple boundary plus a consistently oriented disk excludes
    // non-local self-intersections for every positive parameter.
    for (const e of rim) for (const f of rim) {
        if(e.id>=f.id || [e.u,e.z].some(i=>i===f.u || i===f.z)) continue;
        const [a,b,c,d]=[e.u,e.z,f.u,f.z].map(i=>vertices[i]);
        if([0,1].some(i=>Math.max(a[i],b[i])<Math.min(c[i],d[i]) ||
                         Math.max(c[i],d[i])<Math.min(a[i],b[i]))) continue;
        check(area([a,b,c])*area([a,b,d])>0 || area([c,d,a])*area([c,d,b])>0,'crossed rim');
    }
    const next=new Map();
    for (const {u,z} of rim) {
        const [x,y,s,r]=vertices[u];
        check(x===s && y===r && fixed.has([x,y].join(',')) && !next.has(u),'unpaired edge or anchor');
        next.set(u,z);
    }
    check(rim.length>=3 && faces.some(f=>f.hole) && Number.isFinite(minimum),'empty mesh');
    let id=rim[0].u;
    while (next.has(id)) {
        const old=id;
        id=next.get(old);
        next.delete(old);
    }
    check(id===rim[0].u && !next.size && vertices.length-edges.size+faces.length===1,'broken ring');
    return {vertices,faces,rim,minimum,edges:[...edges.values()]};
}

function clip(poly,axis,k,sign) {
    const out=[];
    let a=poly.at(-1);
    for (const b of poly) {
        const inside=(b[axis]-k)*sign>=0;
        if (inside!==((a[axis]-k)*sign>=0)) {
            const t=(k-a[axis])/(b[axis]-a[axis]);
            const p=a.map((x,i)=>x+t*(b[i]-x));
            p[axis]=k;
            out.push(p);
        }
        if (inside) out.push(b);
        a=b;
    }
    return out;
}
function strips(poly,d,fn) {
    const coords=poly.map(p=>p[d]);
    const stop=Math.ceil(Math.max(...coords)+.5);
    for (let i=Math.floor(Math.min(...coords)+.5);i<stop;i++) {
        const q=clip(clip(poly,d,i-.5,1),d,i+.5,-1);
        if (q.length>=3) fn(i,q);
    }
}
function cells(poly,d,w,fn) {
    strips(poly,d,(x,col)=>strips(col,d+1,(y,q)=>{
        const weight=area(q,d);
        if (weight>1e-13) fn(x+y*w,q,weight);
    }));
}

// Integrate a straight edge in a unit cell. This is -integral(clamp(y,0,1) dx).
function edge(x,y,u,v) {
    if (u===x) return 0;
    if (x>u) return -edge(u,v,x,y);
    const l=Math.max(x,0), r=Math.min(u,1);
    if (l>=r) return 0;
    const m=(v-y)/(u-x), a=y+(l-x)*m, b=y+(r-x)*m;
    const lo=Math.min(a,b), hi=Math.max(a,b);
    if (hi<=0) return 0;
    if (lo>=1) return l-r;
    if (lo>=0 && hi<=1) return (l-r)*(lo+hi)*.5;
    const p=Math.max(lo,0), q=Math.min(hi,1);
    return (l-r)*((q-p)*(q+p)*.5+Math.max(hi-1,0))/(hi-lo);
}
function aperture(mesh,w,n) {
    const holes=mesh.faces.filter(f=>f.hole).map(f=>f.v.map(i=>mesh.vertices[i]));
    return t=>{
        const cover=new Float64Array(n);
        if (t===0) return cover;
        for (const poly of holes) {
            const [[a,b],[c,d],[e,f]]=poly.map(p=>move(p,t));
            const right=Math.ceil(Math.max(a,c,e)+.5), bottom=Math.ceil(Math.max(b,d,f)+.5);
            for (let y=Math.floor(Math.min(b,d,f)+.5);y<bottom;y++) {
                const j=y-.5;
                for (let x=Math.floor(Math.min(a,c,e)+.5);x<right;x++) {
                    const i=x-.5;
                    const s=edge(a-i,b-j,c-i,d-j)+edge(c-i,d-j,e-i,f-j)+edge(e-i,f-j,a-i,b-j);
                    if (s>1e-13) cover[y*w+x]+=s;
                }
            }
        }
        return cover;
    };
}

export function compile(input) {
    const scene=structuredClone(input);
    const {w,h,rest,speech,base,mask,oral,seam,teeth,neighbors,turnover,curves}=scene;
    check([w,h].every(i=>Number.isInteger(i)&&i>0&&i<=4096),'size');
    const n=w*h;
    for (const a of [rest,speech,base]) check(a instanceof Uint8Array && a.length===4*n,'RGBA');
    for (const a of [mask,oral,seam,teeth])
        check(a instanceof Uint8Array && a.length===n && a.every(v=>v<=1),'flags');
    check(Number.isFinite(turnover) && turnover>0 && turnover<=1,'turnover');
    const mesh=topology(scene), coverage=aperture(mesh,w,n), end=coverage(1);
    const fallback=new Int32Array(n).fill(-1);
    for (const [s,r] of neighbors) {
        check([s,r].every(i=>Number.isInteger(i) && i>=0 && i<n && mask[i]) &&
              teeth[s] && !teeth[r] && end[s]>eps && end[s]<1-eps && end[r]<1-eps &&
              fallback[s]<0,'invalid edge source');
        fallback[s]=r;
    }
    const outside=new Float64Array(n).fill(1), pieces=[], suspect=[];
    const valid=(a,i)=>a[4*i+3]===255;
    function add(poly,r,s,k) {
        const piece={poly,r,s,k};
        pieces.push(piece);
        if (!valid(rest,r) || !valid(speech,s) || (fallback[s]>=0 && !valid(speech,fallback[s])))
            suspect.push(piece);
    }
    for (const {k,v,hole} of mesh.faces) {
        const p=v.map(i=>mesh.vertices[i]);
        cells(p,2,w,(s,q,a)=>{
            check(mask[s],'outside active mask');
            outside[s]-=a;
            if (!hole) cells(q,0,w,(r,z)=>{check(mask[r],'source domain');add(z,r,s,k);});
        });
    }
    for (let i=0;i<n;i++) {
        check(outside[i]>=-eps && end[i]<=1+eps,'overlap');
        if (!mask[i]) continue;
        check(valid(base,i),'nonopaque material');
        if (valid(rest,i)) for (let c=0;c<3;c++)
            check(base[4*i+c]===rest[4*i+c],'neutral mismatch');
        if (teeth[i]) check(end[i]>eps && (end[i]>=1-eps || fallback[i]>=0),'tooth rule');
        if (outside[i]>eps) add(null,i,i,7);
    }
    const smooth=t=>t*t*(3-2*t);
    const share=(r,k,t)=>seam[r]?smooth(Math.min(t/turnover,1)):curves[k]==='linear'?t:smooth(t);
    function pose(t,frame=0) {
        check(Number.isFinite(t) && t>=0 && t<=1,'parameter');
        const cover=coverage(t);
        const missing=[];
        function fail(layer,d,s,area,reason) {
            const xy=i=>[i%w,Math.floor(i/w)];
            missing.push({frame,t,layer,target:xy(d),source:xy(s),kernel:'unit cell / exact area',area,reason});
        }
        for (let i=0;i<n;i++) {
            const a=cover[i];
            if (a<=1e-13) continue;
            if (!oral[i] || !valid(speech,i) || a>end[i]+eps)
                fail(teeth[i]?'teeth':'oral',i,i,a>end[i]+eps?a-end[i]:a,
                     a>end[i]+eps?'outside endpoint support':'missing fixed sample');
        }
        for (const {poly,r,s,k} of suspect) {
            const z=share(r,k,t);
            function test(d,_,a) {
                const g=fallback[s]<0?1:d===s?Math.min(1,cover[d]/end[s]):0;
                if (z<1 && !valid(rest,r)) fail(k,d,r,a*(1-z),'missing rest');
                if (z*g>0 && !valid(speech,s)) fail(k,d,s,a*z*g,'missing material');
                if (z*(1-g)>0 && !valid(speech,fallback[s])) fail(k,d,fallback[s],a*z*(1-g),'missing neighbor');
            }
            if (poly) cells(poly.map(p=>move(p,t)),0,w,test);
            else test(r,null,outside[r]);
        }
        if (missing.length) throw Object.assign(Error(JSON.stringify(missing[0])),{missing});
        return cover;
    }
    // Optional double precision source ledger. No readback or colour computation.
    function trace(t,emit) {
        const cover=pose(t);
        const hole=curves.indexOf('opening');
        for (let i=0;i<n;i++) if (cover[i]>0) emit(i,-1,i,hole,cover[i],1);
        for (const {poly,r,s,k} of pieces) {
            const z=share(r,k,t);
            function record(d,_,a) {
                const g=fallback[s]<0?1:d===s?Math.min(1,cover[d]/end[s]):0;
                if(g>0) emit(d,r,s,k,a*g,z);
                if(g<1) emit(d,r,fallback[s],k,a*(1-g),z);
            }
            if (poly) cells(poly.map(p=>move(p,t)),0,w,record);
            else record(r,null,outside[r]);
        }
    }
    return {mesh,scene,pieces,end,outside,fallback,share,pose,trace,
            positions:t=>mesh.vertices.map(p=>move(p,t))};
}

// Conservative swept bounds over time intervals. Store only polygon IDs, never poses or colours.
export function indexPieces({scene:{w,h},mesh,pieces},steps=16) {
    const holes=mesh.faces.filter(f=>f.hole).map(f=>({
        r:-1,s:-1,k:f.k,poly:f.v.map(i=>mesh.vertices[i])
    }));
    const polys=holes.concat(pieces.filter(p=>p.poly));
    const n=w*h, spans=new Uint32Array(n*steps+1), data=[];
    const ids=[];
    for (const {poly,r,s,k} of polys) {
        ids.push(data.length/4);
        data.push(r,s,k,poly.length);
        for (const p of poly) data.push(...p);
    }

    const list=[];
    for (let j=0;j<steps;j++) {
        const bins=Array.from({length:n},()=>[]);
        polys.forEach(({poly},i)=>{
            let l=w,r=0,b=0,u=h;
            for (const p of poly) for (let m=j;m<=j+1;m++) {
                const x=p[0]+m/steps*(p[2]-p[0]), y=p[1]+m/steps*(p[3]-p[1]);
                l=Math.min(l,x); r=Math.max(r,x); b=Math.max(b,y); u=Math.min(u,y);
            }
            for(let y=Math.floor(u+.5);y<Math.ceil(b+.5);y++)
                for(let x=Math.floor(l+.5);x<Math.ceil(r+.5);x++) bins[y*w+x].push(ids[i]);
        });
        for(let i=0;i<n;i++) {
            spans[j*n+i]=list.length;
            for(const id of bins[i]) list.push(id);
        }
    }
    spans[n*steps]=list.length;
    return {spans,steps,list:new Uint32Array(list),data:new Float32Array(data)};
}
