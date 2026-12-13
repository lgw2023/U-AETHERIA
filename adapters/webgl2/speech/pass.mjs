import {compile,indexPieces,requireThat as check} from './geometry.mjs';

const quad=`#version 300 es
void main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}`;

export async function shaders() {
    return Promise.all(['speech.frag','../local/area.frag'].map(async name=>{
        const response=await fetch(new URL(name,import.meta.url));
        check(response.ok,name);
        return response.text();
    }));
}

// Validate every active rational footprint before touching the destination.
function checkWork({base,work,mask,w,h,num,den}) {
    const even=(v,d)=>{
        const q=Math.floor(v/d), r=2*(v%d);
        return q+Number(r>d || (r===d && q%2===1));
    };
    let dst=0;
    for(let y=0;y<h*num;y+=den) for(let x=0;x<w*num;x+=den,dst+=4) {
        const sum=[0,0,0,0];
        let live=false;
        for(let j=y;j<y+den;j++) for(let i=x;i<x+den;i++) {
            const k=Math.floor(j/num)*w+Math.floor(i/num), a=base[4*k+3];
            live ||= !!mask[k];
            sum[3]+=a;
            for(let c=0;c<3;c++) sum[c]+=base[4*k+c]*a;
        }
        if(!live) continue;
        const alpha=even(sum[3],den*den);
        check(alpha===work[dst+3] && [0,1,2].every(c=>
            work[dst+c]===(alpha?even(sum[c],sum[3]):0)),'neutral work mismatch');
    }
}

// Dedicated context, top-down data in texture memory, flipped only for presentation.
export class SpeechPass {
    constructor(canvas,input,sources) {
        const plan=compile(input);
        const {w,h,mask,base,rest,speech,seam,curves,num,den,work}=plan.scene;
        const width=w*num/den, height=h*num/den;
        check([num,den,width,height].every(Number.isSafeInteger) && num>0 && num<=den &&
              den<=16 && den<=2*num && work instanceof Uint8Array && work.length===width*height*4,'work scale');
        checkWork(plan.scene);
        this.plan=plan;
        canvas.width=width; canvas.height=height;
        const gl=canvas.getContext('webgl2',{antialias:false,depth:false,premultipliedAlpha:false});
        check(gl && gl.getExtension('EXT_color_buffer_float'),'float WebGL2');
        this.gl=gl;
        this.resources=[];
        this.bytes=0;
        this.onLoss=e=>{e.preventDefault();this.lost=true;};
        canvas.addEventListener('webglcontextlost',this.onLoss);
        const own=(type,obj)=>{
            check(obj,'allocation');
            this.resources.push([type,obj]);
            return obj;
        };
        const program=frag=>{
            const p=own('Program',gl.createProgram());
            for(const [type,code] of [[gl.VERTEX_SHADER,quad],[gl.FRAGMENT_SHADER,frag]]) {
                const s=gl.createShader(type);
                try {
                    gl.shaderSource(s,code); gl.compileShader(s);
                    check(gl.getShaderParameter(s,gl.COMPILE_STATUS),gl.getShaderInfoLog(s));
                    gl.attachShader(p,s);
                } finally {gl.deleteShader(s);}
            }
            gl.linkProgram(p);
            check(gl.getProgramParameter(p,gl.LINK_STATUS),gl.getProgramInfoLog(p));
            return p;
        };
        const texture=(x,y,format,data=null)=>{
            const array=format===gl.RGBA8UI;
            const target=array?gl.TEXTURE_2D_ARRAY:gl.TEXTURE_2D;
            const tex=own('Texture',gl.createTexture());
            gl.bindTexture(target,tex);
            gl.texParameteri(target,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
            gl.texParameteri(target,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
            if (array) gl.texImage3D(target,0,format,x,y,4,0,gl.RGBA_INTEGER,gl.UNSIGNED_BYTE,data);
            else gl.texImage2D(target,0,format,x,y,0,
                format===gl.R32UI?gl.RED_INTEGER:format===gl.R32F?gl.RED:gl.RGBA,
                format===gl.R32UI?gl.UNSIGNED_INT:format===gl.RGBA8?gl.UNSIGNED_BYTE:gl.FLOAT,data);
            this.bytes+=x*y*(array || format===gl.RGBA32F?16:4);
            return tex;
        };
        const table=(a,size=1)=>{
            const rows=Math.max(1,Math.ceil(a.length/(1024*size)));
            const padded=new a.constructor(rows*1024*size);
            padded.set(a);
            return texture(1024,rows,size===1?gl.R32UI:gl.RGBA32F,padded);
        };
        const target=(...textures)=>{
            const f=own('Framebuffer',gl.createFramebuffer());
            gl.bindFramebuffer(gl.FRAMEBUFFER,f);
            gl.drawBuffers(textures.map((tex,i)=>{
                gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0+i,gl.TEXTURE_2D,tex,0);
                return gl.COLOR_ATTACHMENT0+i;
            }));
            check(gl.checkFramebufferStatus(gl.FRAMEBUFFER)===gl.FRAMEBUFFER_COMPLETE,'framebuffer');
            return f;
        };
        try {
            gl.disable(gl.DITHER);
            this.material=program(sources[0]);
            this.reduce=program(sources[1]);
            const {steps,spans,list,data}=indexPieces(plan);
            const n=w*h, layers=new Uint8Array(16*n), support=new Float32Array(4*n);
            layers.set(base); layers.set(rest,4*n); layers.set(speech,8*n);
            for(let i=0;i<n;i++) {
                layers[12*n+4*i]=mask[i];
                layers[12*n+4*i+1]=seam[i];
                support.set([plan.outside[i]>1e-10?plan.outside[i]:0,plan.end[i],plan.fallback[i],0],4*i);
            }
            this.steps=steps;
            this.hd=texture(w,h,gl.RGBA8);
            this.full=target(this.hd,...Array.from({length:3},()=>texture(w,h,gl.RGBA32F)));
            this.work=target(texture(width,height,gl.RGBA8,work));
            this.cover=texture(w,h,gl.R32F);
            const maps={layers:texture(w,h,gl.RGBA8UI,layers),geometry:table(data,4),
                spans:table(spans),indices:table(list),support:texture(w,h,gl.RGBA32F,support),aperture:this.cover};
            gl.useProgram(this.material);
            const uniform=name=>gl.getUniformLocation(this.material,name);
            Object.entries(maps).forEach(([name,tex],i)=>{
                gl.activeTexture(gl.TEXTURE0+i);
                gl.bindTexture(i===0?gl.TEXTURE_2D_ARRAY:gl.TEXTURE_2D,tex);
                gl.uniform1i(uniform(name),i);
            });
            gl.uniform1i(uniform('openingBand'),curves.indexOf('opening'));
            gl.uniform1i(uniform('linearBands'),curves.reduce((v,c,i)=>v|(c==='linear'?1<<i:0),0));
            gl.uniform1f(uniform('turnover'),plan.scene.turnover);
            this.offset=uniform('offset');
            this.param=uniform('t');
            gl.useProgram(this.reduce);
            for (const [name,value] of Object.entries({num,den,layers:0,sourceHD:6}))
                gl.uniform1i(gl.getUniformLocation(this.reduce,name),value);
            gl.activeTexture(gl.TEXTURE6);
            gl.bindTexture(gl.TEXTURE_2D,this.hd);
            check(gl.getError()===gl.NO_ERROR,'upload');
        } catch(e) {this.dispose();throw e;}
    }
    draw(t,frame) {
        const gl=this.gl;
        check(!this.lost && !this.retired && !gl.isContextLost(),'inactive');
        const {w,h,num,den}=this.plan.scene, x=w*num/den, y=h*num/den;
        check(gl.drawingBufferWidth===x && gl.drawingBufferHeight===y,'resized');
        const cover=this.plan.pose(t,frame);
        gl.activeTexture(gl.TEXTURE5);
        gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,w,h,gl.RED,gl.FLOAT,new Float32Array(cover));
        gl.bindFramebuffer(gl.FRAMEBUFFER,this.full);
        gl.viewport(0,0,w,h);
        gl.useProgram(this.material);
        gl.uniform1f(this.param,t);
        gl.uniform1i(this.offset,Math.min(this.steps-1,Math.floor(t*this.steps))*w*h);
        gl.drawArrays(gl.TRIANGLES,0,3);
        gl.bindFramebuffer(gl.FRAMEBUFFER,this.work);
        gl.viewport(0,0,x,y);
        gl.useProgram(this.reduce);
        gl.drawArrays(gl.TRIANGLES,0,3);
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER,null);
        gl.blitFramebuffer(0,0,x,y,0,y,x,0,gl.COLOR_BUFFER_BIT,gl.NEAREST);
        check(gl.getError()===gl.NO_ERROR && !gl.isContextLost(),'draw failed');
        return cover;
    }
    read(i=0) {
        const gl=this.gl, {w,h,num,den}=this.plan.scene;
        const scale=i===-1?num/den:1;
        const a=i>0?new Float32Array(4*w*h):new Uint8Array(4*w*h*scale*scale);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER,i===-1?this.work:this.full);
        gl.readBuffer(gl.COLOR_ATTACHMENT0+Math.max(0,i));
        gl.readPixels(0,0,w*scale,h*scale,gl.RGBA,i>0?gl.FLOAT:gl.UNSIGNED_BYTE,a);
        check(gl.getError()===gl.NO_ERROR && !gl.isContextLost(),'read failed');
        return a;
    }
    dispose() {
        if(this.retired) return;
        this.retired=true;
        const gl=this.gl;
        gl.canvas.removeEventListener('webglcontextlost',this.onLoss);
        gl.useProgram(null);
        gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        for (const [type,obj] of this.resources.reverse()) gl['delete'+type](obj);
        this.resources.length=this.bytes=0;
        this.plan=null;
    }
}
