// The pose service supplies only vertices, strip controls and angles.
const vs=`#version 300 es
precision highp float;
layout(location=0) in vec2 point;
uniform highp sampler2D coeff;
flat out vec2 anchor;
flat out vec4 base0,baseX,baseY;
flat out vec2 mid0,midX,midY,midFrac;
flat out vec4 baseFrac;
vec4 cell(int i){return texelFetch(coeff,ivec2(i,gl_VertexID/3),0);}
void main(){
    anchor=cell(0).xy;mid0=cell(0).zw;
    baseFrac=cell(5);midFrac=cell(6).xy;
    base0=cell(1);baseX=cell(2);baseY=cell(3);
    midX=cell(4).xy;midY=cell(4).zw;
    gl_Position=vec4((point+.5)/vec2(282.,-364.)+vec2(-1.,1.),0,1);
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
const now=()=>performance.now();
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
        const src=(await (await fetch('/r20.frag')).text()).replace('// LINEAR_CURVES',curves(spec.seams));
        for(const op of ['patch','under','seat','shaft','seam','fork','face','profile','locks','lining','garment','panel']){
            this.program(op,src.replace('300 es','300 es\n#define '+op.toUpperCase()));
        }
        this.program('compose',copy.replace('out vec4 color;', 'uniform highp sampler2D prior; out vec4 color;')
            .replace('color=texelFetch(layer,ivec2(gl_FragCoord.xy),0)/255.;',
                'ivec2 p=ivec2(gl_FragCoord.xy);vec4 a=texelFetch(layer,p,0);color=a+texelFetch(prior,p,0)*((255.-a.a)/255.);'));
        this.program('show',copy);
        this.zero=this.tex(1,1,4,new Float32Array(4),'images');
        this.grid=this.tex(32,48,4,null,'mesh');
        this.rest=this.tex(this.w,this.h,4,null,'targets');
        this.history=this.tex(this.w,this.h,4,null,'targets');
        this.layer=this.target(this.diag?4:1);
        this.result=this.target(1);this.next=this.target(1);
        this.xy=this.buffer(g.ARRAY_BUFFER,8*3072);
        this.coeff=this.tex(7,1024,4,null,'mesh');
        this.coeffs=new Float32Array(28*1024);
        this.points=new Float32Array(6*1024);
        let upload=0;
        for(const [key,{shape:[h,w,c]}] of Object.entries(spec.textures)){
            const data=await (await fetch('/texture/'+key)).arrayBuffer();
            if(data.byteLength!==4*w*h*c)throw Error('Truncated atlas');
            const digest=await crypto.subtle.digest('SHA-256',data);
            if([...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,'0')).join('')!==key)throw Error('Atlas hash mismatch');
            if(this.dead)throw Error('Retired');
            const t=now();this.images[key]=this.tex(w,h,c,new Float32Array(data),'images');upload+=now()-t;
        }
        if(g.getError())throw Error('Upload failed');
        return {renderer:this.renderer,timer:!!this.timer,bytes:{...this.bytes},count:Object.keys(this.images).length,load:now()-start,upload};
    }
    use(op,samplers){
        const {p,loc}=this.programs[op],g=this.gl;
        g.useProgram(p);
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
        const l=Math.max(0,Math.floor((x+dx)*this.w/564)),t=Math.max(0,Math.floor((y+dy)*this.h/728));
        const right=Math.min(this.w,Math.ceil((r+dx)*this.w/564)),bottom=Math.min(this.h,Math.ceil((b+dy)*this.h/728));
        return [l,this.h-bottom,right-l,bottom-t];
    }
    mesh({key,i,u,xy,back,eye}){
        const g=this.gl,part=this.spec.patch[key],pair=part.pairs[i];
        const [a,d,ba]=part.views[i],[b,e,bb]=part.views[i+1];
        const [flowA,flowB,mapA,mapB]=pair.fields;
        const loc=this.use('patch',{coeff:this.coeff,first:a,second:b,distA:d,distB:e,backA:ba,backB:bb,flowA,flowB,mapA,mapB,eye});
        const h=Math.min(u,1-u),m=h<.12?h*h/.12*(2-h/.12):h;
        g.uniform1f(loc.tracking,u>.5?1-m:m);
        g.uniform1i(loc.aperture,Number(!!eye));g.uniform1i(loc.warp,Number(!!flowA&&u>0&&u<1));
        g.uniform1i(loc.hasBack,Number(!!(back&&(ba||bb))));g.uniform1f(loc.backing,back);
        g.uniform1f(loc.u,u);g.uniform1f(loc.material,u*u*(3-2*u));g.uniform4fv(loc.crop,part.origins.slice(i,i+2).flat());
        // WebGL snaps triangle endpoints for raster coverage. Interpolating
        // UV with those snapped locations can change a 1/32 remap phase.
        // Derive local affine gradients from unsnapped shared indices.
        const idx=this.spec.indices[part.indices],uv=pair.uv;
        const C=this.coeffs,P=this.points;
        if(idx.length>3072||xy.length!==uv.length)throw Error('Invalid mesh');
        for(let j=0,o=0;j<idx.length;j+=3,o+=28){
            const a=idx[j],b=idx[j+1],c=idx[j+2];
            const x=xy[a][0],y=xy[a][1],dx=xy[b][0]-x,dy=xy[b][1]-y,ex=xy[c][0]-x,ey=xy[c][1]-y;
            const det=dx*ey-ex*dy;
            if(!(det>0))throw Error('Folded mesh');
            const ax=Math.round(x),ay=Math.round(y);
            C[o]=ax;C[o+1]=ay;
            for(let l=0;l<3;l++){
                P[(j+l)*2]=xy[idx[j+l]][0];P[(j+l)*2+1]=xy[idx[j+l]][1];
            }
            for(let l=0;l<6;l++){
                const d=uv[b][l]-uv[a][l],e=uv[c][l]-uv[a][l];
                const gx=(d*ey-e*dy)/det,gy=(e*dx-d*ex)/det;
                const value=uv[a][l]+gx*(ax-x)+gy*(ay-y);
                C[o+(l<4?4+l:l-2)]=Math.round(value);
                C[o+20+l]=value-Math.round(value);
                C[o+(l<4?8+l:12+l)]=gx;
                C[o+(l<4?12+l:14+l)]=gy;
            }
        }
        const t=now();
        g.uniform2f(loc.size,this.w,this.h);
        g.activeTexture(g.TEXTURE0+12);g.bindTexture(g.TEXTURE_2D,this.coeff);
        g.texSubImage2D(g.TEXTURE_2D,0,0,0,7,idx.length/3,g.RGBA,g.FLOAT,C);
        g.bindBuffer(g.ARRAY_BUFFER,this.xy);g.bufferSubData(g.ARRAY_BUFFER,0,P,0,idx.length*2);
        this.traffic+=idx.length/3*136;this.upload+=now()-t;
        g.enableVertexAttribArray(0);g.vertexAttribPointer(0,2,g.FLOAT,false,0,0);
        g.drawArrays(g.TRIANGLES,0,idx.length);
        g.disableVertexAttribArray(0);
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
        const loc=this.use(op,{first,second,flowA,flowB,grid:this.grid,history:this.history,rest:this.rest});
        g.uniform1f(loc.u,u);g.uniform1f(loc.q,q);g.uniform1i(loc.k,k);
        g.uniform2fv(loc.shift,shift);g.uniform2f(loc.size,this.w,this.h);
        if(org||loc.crop)g.uniform4fv(loc.crop,org?.flat()??[0,0,0,0]);
        if(pass.rim){
            g.uniform2fv(loc['projectedRim[0]'],pass.rim);
            g.uniform1i(loc.rimLeft,rect[0]);
            this.traffic+=4*pass.rim.length;
        }
        if(extra)g.uniform4fv(loc.extra,extra);
        if(xf.length){g.uniform4fv(loc.transformA,xf[0]);g.uniform4fv(loc.transformB,xf[1]);}
        if(grid){
            const t=now(),data=new Float32Array(grid.flat(2));
            const h=grid.length,w=grid[0].length;
            if(h>48||w>32||!data.every(Number.isFinite))throw Error('Grid out of range');
            g.activeTexture(g.TEXTURE0+12);g.bindTexture(g.TEXTURE_2D,this.grid);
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
                g.bindFramebuffer(g.FRAMEBUFFER,this.next.fb);
                this.use('compose',{layer:this.layer.textures[0],prior:this.result.textures[0]});
                g.drawArrays(g.TRIANGLES,0,3);
                [this.result,this.next]=[this.next,this.result];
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
        if(!this.diag)throw Error('Diagnostic binding required');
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
        for(const k in this.bytes)this.bytes[k]=0;
        return {survivors,error:g.getError(),pending:this.pending.length};
    }
}
