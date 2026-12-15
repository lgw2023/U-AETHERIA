const coarse=v=>Math.round(v*4096)/4096;
// The pose service supplies only vertices, strip controls and angles.
const vs=`#version 300 es
precision highp float;
flat out float firstRow;
flat out vec4 lowX,lowY;
flat out vec2 midLowX,midLowY;
uniform highp sampler2D coeff;
flat out vec2 anchor;
flat out vec4 base0,baseX,baseY;
flat out vec2 mid0,midX,midY,midFrac;
flat out vec4 baseFrac;
vec4 cell(int i){return texelFetch(coeff,ivec2(i,gl_VertexID/6),0);}
void main(){
    anchor=cell(0).xy;mid0=cell(0).zw;
    baseFrac=cell(5);midFrac=cell(6).xy;
    base0=cell(1);baseX=cell(2);baseY=cell(3);
    midX=cell(4).xy;midY=cell(4).zw;
    vec4 rect=cell(7);
    firstRow=cell(6).z;
    lowX=cell(8);midLowX=cell(9).xy;
    lowY=vec4(cell(9).zw,cell(10).xy);midLowY=cell(10).zw;
    int i=gl_VertexID%6;
    vec2 point=vec2(i==1||i==2||i==4?rect.z:rect.x,i==2||i==4||i==5?rect.w:rect.y);
    gl_Position=vec4(point*vec2(2.,-2.)+vec2(-1.,1.),0,1);
}`;
const quad=`#version 300 es
void main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}`;
const copy=`#version 300 es
precision highp float;
uniform highp sampler2D layer;
out vec4 color;
void main(){color=texelFetch(layer,ivec2(gl_FragCoord.xy),0)/255.;}`;
function curves({seats,curves}){
    let src=seats.map(([x,y],i)=>'const vec2 seat'+(i?'B':'A')+'=vec2('+x+','+y+');').join('\n');
    for(const [name,pts] of Object.entries(curves)){
        src+='\nfloat '+name+'(float x){';
        for(let i=1;i<pts.length;i++){
            const [a,b]=pts[i-1],[c,d]=pts[i];
            if(i+1<pts.length)src+='if(x<'+c+'.)';
            src+='return interp(x,'+[a,c,b,d].map(v=>v.toFixed(6)).join(',')+');';
        }
        src+='}';
    }
    return src;
}
function line(curve,v){
    for(let i=1;i<curve.length;i++){
        const [x,y]=curve[i-1],[r,b]=curve[i];
        if(v<=r)return y+(b-y)*Math.max(0,v-x)/(r-x);
    }
    return curve.at(-1)[1];
}
const now=()=>performance.now();
// Horizontal intersections in binary64. Each run represents a triangle's
// geometry only; no UV, coverage values or paint are evaluated on the host.
export class Bands {
    constructor(pool){
        this.pool=pool;
        if(++pool.batch>=0xffffffff){pool.batch=1;pool.marks.fill(0);}
        this.cursor=0;
    }
    append(a,b,c,C,o){
        const {w,h,marks,spans,batch}=this.pool;
        const [width,height]=this.pool.stage;
        const sx=w/width,sy=h/height;
        const top=Math.max(0,Math.floor((Math.min(a[1],b[1],c[1])+.5)*sy));
        const end=Math.min(h,Math.ceil((Math.max(a[1],b[1],c[1])+.5)*sy)+1);
        if(this.cursor+end-top>spans.length||w>=2048)throw Error('Span capacity');
        C[o+26]=this.cursor-top;
        const dx=b[0]-a[0],dy=b[1]-a[1],ex=c[0]-a[0],ey=c[1]-a[1];
        const det=dx*ey-ex*dy;
        if(!Number.isFinite(det)||det===0)throw Error('Degenerate triangle');
        const gx=ey/det,gy=-ex/det,hx=-dy/det,hy=dx/det;
        let min=w,max=0;
        for(let r=top;r<end;r++){
            const y=(r+.5)/sy-.5-a[1];
            let left=0,right=w;
            for(let k=0;k<3;k++){
                const d=k===0?gx:k===1?hx:-gx-hx;
                const v=k===0?gy*y:k===1?hy*y:1-(gy+hy)*y;
                // This is the existing CPU barycentric membership predicate.
                if(d===0){if(v < -1e-8)right=0;continue;}
                const x=(a[0]-(v+1e-8)/d+.5)*sx-.5;
                if(d>0)left=Math.max(left,Math.ceil(x));
                else right=Math.min(right,Math.floor(x)+1);
            }
            const base=r*w;
            // Adjacent non-folded triangles intersect at run ends or
            // share the whole horizontal edge. First semantic index wins.
            while(left<right&&marks[base+left]===batch)left++;
            while(left<right&&marks[base+right-1]===batch)right--;
            if(left<right){
                marks.fill(batch,base+left,base+right);
                min=Math.min(min,left);max=Math.max(max,right);
                spans[this.cursor++]=left+2048*right;
            }else spans[this.cursor++]=0;
        }
        C[o+28]=min/w;C[o+29]=top/h;C[o+30]=Math.max(min,max)/w;C[o+31]=end/h;
    }
}

// Binary64 per-row affine segments. Finite differences use the same
// rounded interpolation as the central sample. No material lookup here.
function scan(grid,box,shift,out,op){
    const n=grid.length/2,m=grid[0].length,top=Math.floor(box[1]+shift[1]);
    const height=Math.ceil(box[3]+shift[1])-top;
    if(height>320||m>16)throw Error('Section capacity');
    let i=0,l=0;
    for(let y=top;y<top+height;y++){
        const v=y-shift[1];
        while(i<n-2&&v>=grid[i+1][0][1])i++;
        const a=grid[i],b=grid[i+1],s=grid[i+n],t=grid[i+1+n];
        const f=Math.min(1,Math.max(0,(v-a[0][1])/(b[0][1]-a[0][1])));
        for(let j=0;j<m;j++){
            const k=Math.min(j+1,m-1);
            const x=a[j][0]*(1-f)+b[j][0]*f;
            const diag=a[j][0]*(1-f)+b[k][0]*f;
            const right=a[k][0]*(1-f)+b[k][0]*f;
            const ha=Math.round(x),hb=Math.round(diag);
            out[l++]=op==="face"?Math.ceil(x):x;out[l++]=op==='face'?diag:x-Math.fround(x);out[l++]=ha;out[l++]=hb;
            for(let c=0;c<4;c+=2){
                const u=s[j][c]*(1-f)+t[j][c]*f,r=s[k][c]*(1-f)+t[k][c]*f;
                const du=(r-u)/(right-x||1);
                const va=(s[k][c]-s[j][c])/(a[k][0]-a[j][0]||1);
                const vb=(t[k][c]-t[j][c])/(b[k][0]-b[j][0]||1);
                const z=s[j][c]*(1-f)+t[k][c]*f;
                out[l++]=s[j][c+1]*(1-f)+t[j][c+1]*f;
                if(op==="face"){
                    // Split each half-plane at the nearest integer to its
                    // diagonal. Add the low word only after the gradient.
                    const hi=z+(hb-diag)*va,lo=z+(hb-diag)*vb;
                    out[l++]=va-coarse(va);out[l++]=vb-coarse(vb);
                    out[l++]=coarse(hi);out[l++]=coarse(lo);
                    out[l++]=hi-coarse(hi);out[l++]=lo-coarse(lo);
                    out[l++]=coarse(va);out[l++]=coarse(vb);out[l++]=u;out[l++]=r;out[l++]=0;
                    continue;
                }
                const sy=s[j][c+1]*(1-f)+t[j][c+1]*f;
                out[l++]=Math.round(u);out[l++]=u-Math.round(u)+(ha-x)*du;
                out[l++]=du;out[l++]=0;out[l++]=0;out[l++]=0;out[l++]=0;
                out[l++]=0;out[l++]=u;out[l++]=r;out[l++]=sy-Math.fround(sy);
                if(c===2){
                    const left=(s[j][0]+s[j][2])*.5*(1-f)+(t[j][0]+t[j][2])*.5*f;
                    const end=(s[k][0]+s[k][2])*.5*(1-f)+(t[k][0]+t[k][2])*.5*f;
                    const rate=(end-left)/(right-x||1);
                    const start=left-box[0]+(ha-x)*rate;
                    const my=.5*((s[j][1]+s[j][3])*(1-f)+(t[j][1]+t[j][3])*f)-box[1];
                    out[l-8]=Math.round(start);out[l-7]=start-Math.round(start);
                    out[l-6]=Math.round(rate*4096)/4096;out[l-5]=my;out[l-4]=rate-out[l-6];
                }
            }
        }
    }
    return [7*m,height,top];
}

export class Studio {
    constructor(canvas,diag=false){
        this.canvas=canvas;
        this.diag=diag;
        this.gl=canvas.getContext('webgl2',{antialias:false,depth:false,stencil:false,alpha:true,premultipliedAlpha:true});
        const g=this.gl;
        if(!g||!g.getExtension('EXT_color_buffer_float'))
            throw Error('Requires WebGL2 float render targets');
        this.timer=g.getExtension('EXT_disjoint_timer_query_webgl2');
        this.renderer=g.getParameter(g.getExtension('WEBGL_debug_renderer_info')?.UNMASKED_RENDERER_WEBGL??g.RENDERER);
        this.resources=[];this.programs={};this.images={};this.buffers={};this.bytes={images:0,targets:0,debug:0,mesh:0};
        this.pending=[];this.times=[];this.invalid=0;this.maxPending=0;
        this.generation=0;this.sequence=-1;
    }
    alloc(type){
        const o=this.gl['create'+type]();
        if(!o)throw Error('Allocation failure '+type);
        this.resources.push([type,o]);return o;
    }
    program(name,frag){
        const g=this.gl,p=this.alloc('Program');
        for(const [kind,code] of [[g.VERTEX_SHADER,name==='patch'?vs:quad],[g.FRAGMENT_SHADER,frag]]){
            const s=g.createShader(kind);g.shaderSource(s,code);g.compileShader(s);
            const why=g.getShaderInfoLog(s),ok=g.getShaderParameter(s,g.COMPILE_STATUS);
            if(ok)g.attachShader(p,s);
            g.deleteShader(s);
            if(!ok)throw Error(name+' '+why);
        }
        g.linkProgram(p);
        if(!g.getProgramParameter(p,g.LINK_STATUS))throw Error(g.getProgramInfoLog(p));
        const loc={};
        for(let i=0;i<g.getProgramParameter(p,g.ACTIVE_UNIFORMS);i++){
            const {name}=g.getActiveUniform(p,i);loc[name]=g.getUniformLocation(p,name);
        }
        this.programs[name]={p,loc};
        g.useProgram(p);
        for(const [field,key] of Object.entries({phaseFlow:'flow',phasePaint:'paint',phaseFive:'signedPaint',phaseMask:'mask'}))
            if(loc[field])g.uniform1i(loc[field],Number(this.spec.phases[key]===32));
    }
    tex(w,h,n,data,slot){
        const g=this.gl,t=this.alloc('Texture');
        g.bindTexture(g.TEXTURE_2D,t);
        g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.NEAREST);
        g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.NEAREST);
        if(data instanceof Uint8Array){
            g.texImage2D(g.TEXTURE_2D,0,g.RGBA8,w,h,0,g.RGBA,g.UNSIGNED_BYTE,data);
            this.bytes[slot]+=w*h*4;return t;
        }
        g.texImage2D(g.TEXTURE_2D,0,[0,g.R32F,g.RG32F,0,g.RGBA32F][n],w,h,0,[0,g.RED,g.RG,0,g.RGBA][n],g.FLOAT,data);
        this.bytes[slot]+=w*h*n*4;
        return t;
    }
    buffer(target,data){
        const g=this.gl,b=this.alloc('Buffer');g.bindBuffer(target,b);
        g.bufferData(target,data,typeof data==='number'?g.DYNAMIC_DRAW:g.STATIC_DRAW);
        this.bytes.mesh+=data.byteLength??data;return b;
    }
    target(count){
        const g=this.gl,fb=this.alloc('Framebuffer'),textures=[],slots=[];
        g.bindFramebuffer(g.FRAMEBUFFER,fb);
        for(let i=0;i<count;i++){
            const t=this.tex(this.w,this.h,4,null,i?'debug':'targets');
            textures.push(t);slots.push(g.COLOR_ATTACHMENT0+i);
            g.framebufferTexture2D(g.FRAMEBUFFER,slots[i],g.TEXTURE_2D,t,0);
        }
        g.drawBuffers(slots);
        if(g.checkFramebufferStatus(g.FRAMEBUFFER)!==g.FRAMEBUFFER_COMPLETE)throw Error('Incomplete float targets');
        return {fb,textures};
    }
    async load(){
        const start=now(),g=this.gl;
        this.w=this.canvas.width;this.h=this.canvas.height;
        const spec=this.spec=await (await fetch('/surface')).json();
        if(spec.version!=='studio.surface/20.1'||Object.values(spec.phases).some(x=>![0,32].includes(x)))throw Error('Contract mismatch');
        const rules=spec.binding;
        if(rules.version!=='studio.projection/21.1'||rules.references.some(k=>!(k in spec)))throw Error('Invalid projection');
        this.stage=spec.stage;
        const {profile,depth}=rules;
        const study=spec.artProfile==='r25-study'||spec.turn26;
        const definitions=`
${spec.turn27?'#define TURN27':''}
${spec.turn26?'#define TURN26':''}
${spec.mouth28?'#define MOUTH28':''}
${spec.face27?'#define FACE27':''}
${spec.eyes25?'#define EYES25':''}
${study||spec.artProfile==='r25-nape'?'#define NAPE25':''}
${study?'#define STUDY25':''}
#define STAGE_W ${spec.stage[0]}.
#define STAGE_H ${spec.stage[1]}.
#define LOCK_DEPTH vec2(${depth.locks})
#define LINING_Z float(${depth.lining})
#define DEPTH_TIE ${depth.tie}
#define SLOT vec4(${profile.window[0]},${profile.root},${profile.window[2]},${profile.tip})
#define SLOT_ROW ${profile.window[1]}
`;
        const src=(await (await fetch('/r21.frag')).text()).replace('300 es','300 es'+definitions).replace('// LINEAR_CURVES',curves(spec.seams));
        for(const op of ['patch','under','seat','shaft','seam','fork','face','profile','locks','lining','garment','panel',...(study?['arc']:[])]){
            this.program(op,src.replace('300 es','300 es\n#define '+op.toUpperCase()));
        }
        this.program('compose',copy.replace('out vec4 color;', 'uniform highp sampler2D prior; out vec4 color;')
            .replace('color=texelFetch(layer,ivec2(gl_FragCoord.xy),0)/255.;',
                'ivec2 p=ivec2(gl_FragCoord.xy);vec4 a=texelFetch(layer,p,0);color=a+texelFetch(prior,p,0)*(1.-a.a/255.);'));
        this.program('show',copy);
        this.zero=this.tex(1,1,4,new Float32Array(4),'images');
        this.strips=this.tex(112,320,4,null,'mesh');
        this.scanBuffer=new Float32Array(112*320*4);
        this.grid=this.tex(32,48,4,null,'mesh');
        this.rest=this.tex(this.w,this.h,4,null,'targets');
        this.history=this.tex(this.w,this.h,4,null,'targets');
        this.layer=this.target(this.diag?4:1);
        this.result=this.target(1);
        this.runs=this.tex(256,256,1,null,'mesh');
        this.spans=new Float32Array(65536);
        this.marks=new Uint32Array(this.w*this.h);
        this.batch=0;
        this.coeff=this.tex(11,1024,4,null,'mesh');
        this.coeffs=new Float32Array(44*1024);

        let upload=0;
        for(const [key,{shape:[h,w,c]}] of Object.entries(spec.textures)){
            const data=await (await fetch('/texture/'+key)).arrayBuffer();
            if(data.byteLength!==(c===4?1:4)*w*h*c)throw Error('Truncated atlas');
            const digest=await crypto.subtle.digest('SHA-256',data);
            if([...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,'0')).join('')!==key)throw Error('Atlas hash mismatch');
            if(this.dead)throw Error('Retired');
            const t=now();this.images[key]=this.tex(w,h,c,c===4?new Uint8Array(data):new Float32Array(data),'images');upload+=now()-t;
        }
        if(g.getError())throw Error('Upload failed');
        return {renderer:this.renderer,timer:!!this.timer,bytes:{...this.bytes},count:Object.keys(this.images).length,load:now()-start,upload};
    }
    use(op,samplers){
        const {p,loc}=this.programs[op],g=this.gl;
        g.useProgram(p);
        if(loc.sourceCrop)g.uniform4fv(loc.sourceCrop,['first','second'].flatMap(name=>this.spec.textures[samplers[name]]?.box?.slice(0,2)??[0,0]));
        samplers.products=this.spec.table;
        let i=0;
        for(const [name,key] of Object.entries(samplers)){
            if(!loc[name])continue;
            g.activeTexture(g.TEXTURE0+i);
            g.bindTexture(g.TEXTURE_2D,typeof key==='string'?this.images[key]:key??this.zero);
            g.uniform1i(loc[name],i++);
        }
        return loc;
    }
    region(box,shift){
        const [x,y,r,b]=box,[dx,dy]=shift;
        const l=Math.max(0,Math.floor((x+dx)*this.w/this.stage[0])),t=Math.max(0,Math.floor((y+dy)*this.h/this.stage[1]));
        const right=Math.min(this.w,Math.ceil((r+dx)*this.w/this.stage[0])),bottom=Math.min(this.h,Math.ceil((b+dy)*this.h/this.stage[1]));
        return [l,this.h-bottom,right-l,bottom-t];
    }
    mesh({key,i,u,xy,back,eye,expression,brows,lipUp,mouth28}){
        const g=this.gl,part=this.spec.patch[key],pair=part.pairs[i];
        const [a,d,ba]=part.views[i],[b,e,bb]=part.views[i+1];
        const [flowA,flowB,mapA,mapB]=pair.fields;
        const loc=this.use('patch',{eyes25:this.spec.eyes25,runs:this.runs,coeff:this.coeff,first:a,second:b,distA:d,distB:e,backA:ba,backB:bb,flowA,flowB,mapA,mapB,eye,face27:this.spec.face27});
        if(loc.zone26)g.uniform1i(loc.zone26,i===0?(key==='head'?1:key==='torso'?2:0):0);
        if(loc.brows)g.uniform4fv(loc.brows,brows??[0,0,0,0]);
        if(loc.mouth28)g.uniform2fv(loc.mouth28,mouth28??[0,0]);
        if(loc.lipUp)g.uniform2fv(loc.lipUp,lipUp??[0,0]);
        if(loc.expression)g.uniform2fv(loc.expression,expression??[0,0]);
        const h=Math.min(u,1-u),m=h<.12?h*h/.12*(2-h/.12):h;
        g.uniform2f(loc.tracking,u>.5?1-m:m,u>.5?m:1-m);
        const material=u*u*(3-2*u);
        g.uniform2f(loc.amounts,1-material,material);
        const gate=Math.min(1,12*h),influence=gate*gate*(3-2*gate);
        g.uniform2f(loc.influence,influence,influence-Math.fround(influence));
        g.uniform1f(loc.strength,Math.min(1,10*Math.min(material,1-material)));
        g.uniform1i(loc.interior,!part.flat&&u>0&&u<1);
        g.uniform1i(loc.wide,part.wide??false);
        g.uniform1i(loc.aperture,Number(!!eye));g.uniform1i(loc.warp,Number(!!flowA&&u>0&&u<1));
        g.uniform1i(loc.hasBack,Number(!!(back&&(ba||bb))));g.uniform1f(loc.backing,back);
        g.uniform1f(loc.u,u);g.uniform1f(loc.material,u*u*(3-2*u));g.uniform4fv(loc.crop,part.origins.slice(i,i+2).flat());
        // WebGL snaps triangle endpoints for raster coverage. Interpolating
        // UV with those snapped locations can change a 1/32 remap phase.
        // Derive local affine gradients from unsnapped shared indices.
        const idx=this.spec.indices[part.indices],uv=pair.uv;
        const C=this.coeffs;
        const band=new Bands(this);
        // Evaluate the affine map in integer output pixels. Rounding a scaled
        // stage coordinate in the fragment can flip a 1/32 texture phase.
        const sx=this.w/this.stage[0],sy=this.h/this.stage[1];
        if(idx.length>3072||xy.length!==uv.length)throw Error('Invalid mesh');
        for(let j=0,o=0;j<idx.length;j+=3,o+=44){
            const a=idx[j],b=idx[j+1],c=idx[j+2];
            const x=xy[a][0],y=xy[a][1],dx=xy[b][0]-x,dy=xy[b][1]-y,ex=xy[c][0]-x,ey=xy[c][1]-y;
            const det=dx*ey-ex*dy;
            if(!(det>0))throw Error('Folded mesh');
            const ax=Math.round((x+.5)*sx-.5),ay=Math.round((y+.5)*sy-.5);
            C[o]=ax;C[o+1]=ay;
            band.append(xy[a],xy[b],xy[c],C,o);
            for(let l=0;l<6;l++){
                const d=uv[b][l]-uv[a][l],e=uv[c][l]-uv[a][l];
                const gx=(d*ey-e*dy)/det/sx,gy=(e*dx-d*ex)/det/sy;
                const value=uv[a][l]+gx*(ax+.5-(x+.5)*sx)+gy*(ay+.5-(y+.5)*sy);
                C[o+(l<4?4+l:l-2)]=Math.fround(value);
                C[o+20+l]=value-Math.fround(value);
                C[o+(l<4?8+l:12+l)]=gx;
                C[o+(l<4?12+l:14+l)]=gy;
                C[o+32+l]=gx-Math.fround(gx);C[o+38+l]=gy-Math.fround(gy);
            }
        }
        const t=now();
        g.uniform2f(loc.size,this.w,this.h);
        // R27 uses all 16 units. Restore the product LUT after the upload.
        g.activeTexture(g.TEXTURE0+15);g.bindTexture(g.TEXTURE_2D,this.coeff);
        g.texSubImage2D(g.TEXTURE_2D,0,0,0,11,idx.length/3,g.RGBA,g.FLOAT,C);
        g.bindTexture(g.TEXTURE_2D,this.runs);
        const rows=Math.ceil(band.cursor/256);
        if(rows)g.texSubImage2D(g.TEXTURE_2D,0,0,0,256,rows,g.RED,g.FLOAT,this.spans);
        if(this.spec.face27)g.bindTexture(g.TEXTURE_2D,this.images[this.spec.table]);
        this.traffic+=idx.length/3*176+rows*1024;this.upload+=now()-t;
        g.drawArrays(g.TRIANGLES,0,idx.length*2);
    }
    resolve(pass,shift){
        const g=this.gl,{op,box,images,xf,u,q,k,grid,extra,org}=pass;
        const rect=this.region(box,shift);
        if(rect[2]<=0||rect[3]<=0)return;
        g.activeTexture(g.TEXTURE0);g.bindTexture(g.TEXTURE_2D,this.history);
        g.copyTexSubImage2D(g.TEXTURE_2D,0,rect[0],rect[1],...rect);
        if(op==='garment'&&k){
            g.bindTexture(g.TEXTURE_2D,this.rest);
            g.copyTexSubImage2D(g.TEXTURE_2D,0,rect[0],rect[1],...rect);
        }
        const [first,second,flowA,flowB]=images;
        const loc=this.use(op,{first,second,flowA,flowB,clean:this.spec.ornament?.[0],gold:this.spec.ornament?.[1],sideCloth:this.spec.ornament?.[2],sideGold:this.spec.ornament?.[3],strips:this.strips,grid:this.grid,history:this.history,rest:this.rest});
        g.uniform1f(loc.u,u);g.uniform1f(loc.q,q);g.uniform1i(loc.k,k);
        g.uniform2fv(loc.shift,shift);g.uniform2f(loc.size,this.w,this.h);
        if(org||loc.crop)g.uniform4fv(loc.crop,org?.flat()??[0,0,0,0]);
        if(loc.activeRect)g.uniform4iv(loc.activeRect,rect);
        if(pass.cut)g.uniform1fv(loc['cut[0]'],pass.cut);
        if(pass.rim){
            g.uniform2fv(loc['projectedRim[0]'],pass.rim);
            g.uniform1i(loc.rimLeft,rect[0]);
            this.traffic+=4*pass.rim.length;
        }
        if(extra)g.uniform4fv(loc.extra,extra);
        if(xf.length){g.uniform4fv(loc.transformA,xf[0]);g.uniform4fv(loc.transformB,xf[1]);}
        if(loc['collarEdge[0]']){
            const {collar:[a,b],collarRange:[start,span,left,length]}=this.spec.binding;
            const t=Math.min(1,Math.max(0,(q-start)/span)),w=t*t*(3-2*t);
            const edge=Float32Array.from({length},(_,i)=>line(a,left+i)*(1-w)+line(b,left+i)*w);
            g.uniform1fv(loc['collarEdge[0]'],edge);
            this.traffic+=edge.byteLength;
        }
        if(op==='profile'){
            let l=0,r=0;
            const rows=grid.length/2;
            for(let y=box[1];y<box[3];y++){
                while(r<rows-2&&grid[r+1][0][1]<=y)r++;
                const f=(y-grid[r][0][1])/(grid[r+1][0][1]-grid[r][0][1]);
                const value=(j,k)=>grid[r+rows][j][k]*(1-f)+grid[r+rows+1][j][k]*f;
                const far=value(0,1)-value(0,0)+u*value(0,2),near=value(1,0)-value(0,0);
                for(let i=0;i<2;i++){
                    const [scale,,dx,dy]=xf[i],x0=(i?near:far)*scale+dx+org[i][0];
                    this.scanBuffer[l++]=Math.round(x0);
                    this.scanBuffer[l++]=x0-Math.round(x0);
                    this.scanBuffer[l++]=scale;this.scanBuffer[l++]=y*scale+dy+org[i][1];
                    this.scanBuffer[l++]=0;this.scanBuffer[l++]=0;
                    this.scanBuffer[l++]=scale-Math.fround(scale);this.scanBuffer[l++]=0;
                }
            }
            g.activeTexture(g.TEXTURE0+13);g.bindTexture(g.TEXTURE_2D,this.strips);
            g.texSubImage2D(g.TEXTURE_2D,0,0,0,4,l/16,g.RGBA,g.FLOAT,this.scanBuffer);
            g.uniform1i(loc.curveRows,box[1]);this.traffic+=4*l;
        }else if(loc.curveRows){
            const {op,box,u,extra,xf,org}=pass;
            const table=this.scanBuffer;
            let l=0;
            for(let y=box[1];y<box[3];y++){
                for(let i=0;i<2;i++){
                    const [scale,,dx,dy]=xf[i];
                    let x0,sy,slope,ref,step=0;
                    if(op==='shaft'){
                        const [sx,ty]=extra;
                        const [cx,cy]=this.spec.seams.seats[i],bend=4*u*(1-u);
                        const row=cy+(y-ty)*(cy-(i?84:85))/(ty-61-u);
                        const curve=this.spec.seams.stem[i];
                        let axis=curve[0][1];
                        for(let j=1;j<curve.length;j++){
                            const [a,b]=curve[j-1],[c,d]=curve[j];
                            axis=b+(d-b)*Math.max(0,Math.min(1,(row-a)/(c-a)));
                            if(row<=c)break;
                        }
                        const h=Math.max(0,Math.min(1,(ty-y)/58));
                        const bow=8*bend**5*Math.sin(1.18*Math.PI*h)*h;
                        const width=1-(this.spec.turn26 ? .56 : .74)*bend**2+.083*bend**6;
                        ref=Math.round(sx);slope=scale/width;
                        x0=axis+((ref-sx-bow)*scale-(1-bend**3)*(axis-cx))/width-org[i][0];
                        sy=row-org[i][1];const tap=Math.min(1,4*bend);
                        step=.2*tap*tap*(3-2*tap)*slope;
                    }else{
                        const v=u-.27*u*(1-u)**2,h=1-v;
                        ref=i?367:390;
                        const row=i?380+(y-380+h*(36*h*h+6))/(1-.45*h):370+(y-370+10*v)/(1-.49*v);
                        slope=scale/(i?1+.13*h:1-.30*v);
                        x0=ref*scale+Math.fround(dx)+slope*(i?-49*h:v*(52+.38*(row-370)));
                        sy=row*scale+Math.fround(dy);
                    }
                    table[l++]=Math.round(x0);table[l++]=x0-Math.round(x0);
                    table[l++]=slope;table[l++]=sy;
                    table[l++]=ref;table[l++]=step;table[l++]=slope-Math.fround(slope);table[l++]=0;
                }
            }
            g.activeTexture(g.TEXTURE0+13);g.bindTexture(g.TEXTURE_2D,this.strips);
            g.texSubImage2D(g.TEXTURE_2D,0,0,0,4,l/16,g.RGBA,g.FLOAT,table);
            g.uniform1i(loc.curveRows,box[1]);this.traffic+=4*l;
        }
        if(loc.extraScale){
            const loss=v=>v-Math.fround(v);
            g.uniform4fv(loc.extraScale,xf.flatMap(a=>a.slice(0,2)).map(loss));
            g.uniform4fv(loc.extraBias,['face','locks','profile'].includes(op)?[0,0,0,0]:xf.flatMap(a=>a.slice(2)).map(loss));
        }
        if(loc.phaseWeights){
            const weight=c=>{const x=Math.min(1,Math.max(0,(u-(c-.2))/((c+.2)-(c-.2))));return x*x*(3-2*x);};
            g.uniform3f(loc.phaseWeights,...this.spec.binding.transition.map(weight));
        }
        g.uniform2f(loc.clockTail,u-Math.fround(u),1-u-Math.fround(1-Math.fround(u)));
        if(grid&&loc.strips&&op!=='profile'&&this.w===this.stage[0]){
            const t=now(),[w,h,top]=scan(grid,box,shift,this.scanBuffer,op);
            g.activeTexture(g.TEXTURE0+13);g.bindTexture(g.TEXTURE_2D,this.strips);
            g.texSubImage2D(g.TEXTURE_2D,0,0,0,w,h,g.RGBA,g.FLOAT,this.scanBuffer);
            g.uniform1i(loc.stripTop,top);this.traffic+=16*w*h;this.upload+=now()-t;
        }
        if(grid){
            const t=now(),data=new Float32Array(grid.flat(2));
            const h=grid.length,w=grid[0].length;
            if(h>48||w>32||!data.every(Number.isFinite))throw Error('Grid out of range');
            g.activeTexture(g.TEXTURE0+14);g.bindTexture(g.TEXTURE_2D,this.grid);
            g.texSubImage2D(g.TEXTURE_2D,0,0,0,w,h,g.RGBA,g.FLOAT,data);
            g.uniform1i(loc.rows,h/2);g.uniform1i(loc.cols,w);
            this.traffic+=data.byteLength;this.upload+=now()-t;
        }
        g.enable(g.SCISSOR_TEST);g.scissor(...rect);
        g.drawArrays(g.TRIANGLES,0,3);g.disable(g.SCISSOR_TEST);
    }
    draw(frame,generation,sequence,timed=false,inspect=null){
        const g=this.gl;
        if(this.dead||g.isContextLost()||generation<this.generation||sequence<=this.sequence)return false;
        this.generation=generation;this.sequence=sequence;this.traffic=this.upload=0;
        const query=timed&&this.timer&&this.pending.length<12?g.createQuery():null;
        if(query)g.beginQuery(this.timer.TIME_ELAPSED_EXT,query);
        const start=now();
        try{
            g.viewport(0,0,this.w,this.h);
            g.bindFramebuffer(g.FRAMEBUFFER,this.result.fb);g.clear(g.COLOR_BUFFER_BIT);
            for(const {id,base,passes} of frame.layers){
                g.bindFramebuffer(g.FRAMEBUFFER,this.layer.fb);g.clear(g.COLOR_BUFFER_BIT);
                if(base){
                    if(base.domain){
                        g.enable(g.SCISSOR_TEST);
                        g.scissor(...this.region(base.domain,frame.shift));
                    }
                    this.mesh(base);
                    if(base.domain)g.disable(g.SCISSOR_TEST);
                }
                for(const pass of passes)this.resolve(pass,frame.shift);
                if(inspect)inspect(id,this);
                // The last pass no longer needs its history. Reuse that
                // texture for the prior composite within this layer only.
                const box=[Infinity,Infinity,-Infinity,-Infinity];
                const grow=(x,y)=>{
                    box[0]=Math.min(x,box[0]);box[1]=Math.min(y,box[1]);
                    box[2]=Math.max(x,box[2]);box[3]=Math.max(y,box[3]);
                };
                if(base)for(const [x,y] of base.xy)grow(x,y);
                for(const {box:[x,y,r,b]} of passes){
                    grow(x+frame.shift[0],y+frame.shift[1]);grow(r+frame.shift[0],b+frame.shift[1]);
                }
                const rect=this.region(box, [0,0]);
                if(rect[2]<=0||rect[3]<=0)continue;
                g.bindFramebuffer(g.FRAMEBUFFER,this.result.fb);
                g.activeTexture(g.TEXTURE0);g.bindTexture(g.TEXTURE_2D,this.history);
                g.copyTexSubImage2D(g.TEXTURE_2D,0,rect[0],rect[1],...rect);
                g.enable(g.SCISSOR_TEST);g.scissor(...rect);
                this.use('compose',{layer:this.layer.textures[0],prior:this.history});
                g.drawArrays(g.TRIANGLES,0,3);
                g.disable(g.SCISSOR_TEST);
            }
            g.bindFramebuffer(g.FRAMEBUFFER,null);
            this.use('show',{layer:this.result.textures[0]});g.drawArrays(g.TRIANGLES,0,3);
        }finally{
            if(query){g.endQuery(this.timer.TIME_ELAPSED_EXT);this.pending.push(query);}
        }
        this.maxPending=Math.max(this.maxPending,this.pending.length);
        return {submit:now()-start,mesh:this.traffic,upload:this.upload,cpu:frame.cpu};
    }
    read(layer=false,index=0,rect=[0,0,this.w,this.h]){
        if(index&&!this.diag)throw Error('Diagnostic binding required');
        const g=this.gl,buf=new Float32Array(rect[2]*rect[3]*4);
        g.bindFramebuffer(g.FRAMEBUFFER,layer?this.layer.fb:this.result.fb);
        g.readBuffer(g.COLOR_ATTACHMENT0+index);g.readPixels(...rect,g.RGBA,g.FLOAT,buf);
        g.readBuffer(g.COLOR_ATTACHMENT0);
        const error=g.getError();if(error)throw Error('Readback '+error);
        return buf;
    }
    poll(){
        if(!this.timer)return;
        const g=this.gl,bad=g.getParameter(this.timer.GPU_DISJOINT_EXT);
        this.pending=this.pending.filter(t=>{
            if(!bad&&!g.getQueryParameter(t,g.QUERY_RESULT_AVAILABLE))return true;
            if(bad)this.invalid++;else this.times.push(g.getQueryParameter(t,g.QUERY_RESULT)/1e6);
            g.deleteQuery(t);return false;
        });
    }
    clear(){
        const g=this.gl;g.bindFramebuffer(g.FRAMEBUFFER,null);g.clear(g.COLOR_BUFFER_BIT);
    }
    dispose(){
        this.dead=true;this.clear();
        const g=this.gl;
        for(const t of this.pending)g.deleteQuery(t);
        this.pending=[];g.useProgram(null);
        for(const [type,obj] of this.resources.reverse())g['delete'+type](obj);
        const survivors=this.resources.filter(([type,obj])=>g['is'+type](obj)).length;
        this.resources=[];this.spec=this.images=this.programs=this.buffers=this.layer=this.result=null;
        this.scanBuffer=this.spans=this.marks=this.coeffs=this.grid=this.strips=this.runs=this.coeff=null;
        this.rest=this.history=this.zero=null;this.times=[];
        for(const k in this.bytes)this.bytes[k]=0;
        return {survivors,error:g.getError(),pending:this.pending.length};
    }
}
