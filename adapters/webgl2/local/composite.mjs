// Independent WebGL2 pass. Owns an exclusive context, including its work target.
const quad = `#version 300 es
void main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}`;
const check = (ok, msg) => { if (!ok) throw Error(msg); };
const integer = (n, low, high) => Number.isInteger(n) && n >= low && n <= high;
const bytes = (a, n) => a instanceof Uint8Array && a.length === n;
const floats = (a, n) => a instanceof Float32Array && a.length === n && a.every(Number.isFinite);

export function validate({width, height, work, tiles}) {
    check(integer(width,1,4096) && integer(height,1,4096) && width*height<=4194304 &&
          bytes(work,width*height*4), 'work');
    check(Array.isArray(tiles) && tiles.length>0 && tiles.length<=8, 'tiles');
    let pixels=0;
    const boxes=[];
    for (const {w,h,x,y,num,den,dx,dy,planes,trace,columns} of tiles) {
        check(integer(w,1,1024) && integer(h,1,1024) && (pixels+=w*h)<=524288, 'budget');
        check(integer(den,1,16) && integer(num,Math.ceil(den/2),den) &&
              w%den===0 && h%den===0, 'scale');
        const r=x+w*num/den, b=y+h*num/den;
        check(integer(x,0,width) && integer(y,0,height) && r<=width && b<=height &&
              boxes.every(([l,t,u,v]) => r<=l || b<=t || x>=u || y>=v), 'bounds');
        boxes.push([x,y,r,b]);
        check(integer(dx,0,w) && integer(dy,0,h), 'motion');
        const n=w*h, step=4*n;
        check(bytes(planes,10*step) && floats(trace,n) && floats(columns,4*w) &&
              columns.every(v=>Math.abs(v)<=2*h), 'layout');
        // Integral count proves coverage for every allowed bilinear footprint.
        const sum=new Int32Array((w+1)*(h+1)), pitch=w+1;
        for(let i=0;i<n;i++) {
            const k=4*i, a=3*step+k, j=i+Math.floor(i/w);
            for(let c=0;c<4;c++) check([0,255].includes(planes[a+c]), 'ownership');
            check(trace[i]>=0 && trace[i]<=1, 'trace');
            const alpha=planes[4*step+k+3];
            check([0,255].includes(alpha) && [0,255].includes(planes[6*step+k+3]),'coverage');
            sum[j+pitch+1]=sum[j+1]+sum[j+pitch]-sum[j]+Number(alpha===255);
            const pupil=planes[8*step+k], glint=planes[8*step+k+1];
            check([0,255].includes(pupil) && [0,255].includes(glint) &&
                  pupil+glint<=((dx || dy)?alpha:planes[a+1]),'marks');
            if(planes[a] && !planes[a+1] && !planes[a+2] && !planes[a+3])
                check(!planes[step+k+3] && !planes[9*step+k+3],'unowned skin');
            if(!planes[a+1]) continue;
            const col=(i%w)*4, row=Math.floor(i/w);
            check(planes[a] && !planes[a+2] && !planes[a+3] && planes[step+k+3]===255 &&
                  columns[col]<=row && row<=columns[col+1], 'aperture');
        }
        if(!dx && !dy) continue;
        for(let i=0;i<n;i++) {
            const k=4*i;
            if(!planes[3*step+k+1]) continue;
            const src=(planes[4*step+k+3]?4:6)*step+k;
            for(let c=0;c<3;c++) check(planes[src+c]===planes[k+c], 'neutral');
            if(planes[6*step+k+3]) continue;
            const l=i%w-dx, t=Math.floor(i/w)-dy, r=l+2*dx+1, b=t+2*dy+1;
            check(l>=0 && t>=0 && r<=w && b<=h &&
                  sum[b*pitch+r]-sum[b*pitch+l]-sum[t*pitch+r]+sum[t*pitch+l]===(r-l)*(b-t),
                  'missing backing');
        }
    }
}

export async function shaders() {
    return Promise.all(['native','area'].map(async name=>{
        const r=await fetch(new URL(name+'.frag',import.meta.url));
        check(r.ok,'shader source');
        return r.text();
    }));
}

export class LocalComposite {
    constructor(canvas, binding, sources) {
        validate(binding);
        const {width,height,work,tiles}=binding;
        canvas.width=width; canvas.height=height;
        const gl=canvas.getContext('webgl2',{antialias:false,alpha:true,premultipliedAlpha:false,
                                             depth:false,stencil:false});
        check(gl && gl.getExtension('EXT_color_buffer_float') &&
              gl.getContextAttributes().premultipliedAlpha===false, 'dedicated WebGL2 float context');
        this.gl=gl;
        this.width=width; this.height=height;
        this.lost=false;
        this.onLoss=()=>{this.lost=true;};
        canvas.addEventListener('webglcontextlost',this.onLoss);
        this.resources=[];
        this.bytes=0;
        const own=(kind,obj)=>{
            check(obj,'allocation');
            this.resources.push([kind,obj]);
            return obj;
        };
        const program=source=>{
            const p=own('Program',gl.createProgram());
            for(const [type,code] of [[gl.VERTEX_SHADER,quad],[gl.FRAGMENT_SHADER,source]]) {
                const s=gl.createShader(type);
                check(s,'shader');
                try {
                    gl.shaderSource(s,code); gl.compileShader(s);
                    check(gl.getShaderParameter(s,gl.COMPILE_STATUS),gl.getShaderInfoLog(s));
                    gl.attachShader(p,s);
                } finally {gl.deleteShader(s);}
            }
            gl.linkProgram(p);
            check(gl.getProgramParameter(p,gl.LINK_STATUS),gl.getProgramInfoLog(p));
            const u={};
            for(let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++) {
                const {name}=gl.getActiveUniform(p,i);
                u[name]=gl.getUniformLocation(p,name);
            }
            return {p,u};
        };
        const tex=(w,h,internal,data=null)=>{
            const a=own('Texture',gl.createTexture()), array=internal===gl.RGBA8UI;
            const target=array?gl.TEXTURE_2D_ARRAY:gl.TEXTURE_2D;
            gl.bindTexture(target,a);
            gl.texParameteri(target,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
            gl.texParameteri(target,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
            if(array) gl.texImage3D(target,0,internal,w,h,10,0,gl.RGBA_INTEGER,gl.UNSIGNED_BYTE,data);
            else gl.texImage2D(target,0,internal,w,h,0,internal===gl.R32F?gl.RED:gl.RGBA,
                               internal===gl.RGBA8?gl.UNSIGNED_BYTE:gl.FLOAT,data);
            this.bytes+=w*h*(array?40:internal===gl.RGBA32F?16:4);
            return a;
        };
        const target=(...attachments)=>{
            const f=own('Framebuffer',gl.createFramebuffer());
            gl.bindFramebuffer(gl.FRAMEBUFFER,f);
            gl.drawBuffers(attachments.map((a,i)=>{
                gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0+i,gl.TEXTURE_2D,a,0);
                return gl.COLOR_ATTACHMENT0+i;
            }));
            check(gl.checkFramebufferStatus(gl.FRAMEBUFFER)===gl.FRAMEBUFFER_COMPLETE,'target');
            return f;
        };
        try {
            gl.disable(gl.DITHER);
            this.hd=program(sources[0]);
            this.area=program(sources[1]);
            this.work=target(tex(width,height,gl.RGBA8,work));
            this.tiles=tiles.map(({w,h,x,y,num,den,dx,dy,planes,trace,columns})=>{
                const src=tex(w,h,gl.RGBA8);
                return {w,h,x,y,num,den,dx,dy,src,fbo:target(src,tex(w,h,gl.RGBA32F)),
                        layers:tex(w,h,gl.RGBA8UI,planes),trace:tex(w,h,gl.R32F,trace),
                        columns:tex(w,1,gl.RGBA32F,columns)};
            });
            check(gl.getError()===gl.NO_ERROR,'upload');
        } catch(e) {this.dispose(); throw e;}
    }

    draw(poses) {
        const gl=this.gl;
        check(!this.retired && !this.lost && !gl.isContextLost() &&
              gl.drawingBufferWidth===this.width && gl.drawingBufferHeight===this.height,'inactive');
        // Reject the entire frame before writing either eye.
        check(Array.isArray(poses) && poses.length===this.tiles.length,'pose count');
        this.tiles.forEach(({dx,dy},i)=>{
            const [t,x,y]=poses[i];
            check([t,x,y].every(Number.isFinite) && t>=0 && t<=1 &&
                  Math.abs(x)<=dx && Math.abs(y)<=dy,'pose');
        });
        const bind=(slot,location,texture,type=gl.TEXTURE_2D)=>{
            gl.activeTexture(gl.TEXTURE0+slot);
            gl.bindTexture(type,texture); gl.uniform1i(location,slot);
        };
        this.tiles.forEach(({w,h,x,y,num,den,dx,dy,src,fbo,layers,trace,columns},i)=>{
            const [blink,a,b]=poses[i], v=Math.min(1,Math.max(Math.abs(a),Math.abs(b))*num/den);
            gl.bindFramebuffer(gl.FRAMEBUFFER,fbo); gl.viewport(0,0,w,h);
            gl.useProgram(this.hd.p);
            const u=this.hd.u;
            bind(0,u.layers,layers,gl.TEXTURE_2D_ARRAY);
            bind(1,u.columns,columns); bind(2,u.filaments,trace);
            gl.uniform1i(u.movable,Number(dx+dy>0)); gl.uniform1f(u.blink,blink);
            gl.uniform2f(u.offset,a,b); gl.uniform1f(u.correction,v*v*(3-2*v));
            gl.drawArrays(gl.TRIANGLES,0,3);
            gl.bindFramebuffer(gl.FRAMEBUFFER,this.work); gl.viewport(x,y,w*num/den,h*num/den);
            gl.useProgram(this.area.p);
            const m=this.area.u;
            bind(0,m.layers,layers,gl.TEXTURE_2D_ARRAY); bind(1,m.sourceHD,src);
            gl.uniform2i(m.origin,x,y); gl.uniform1i(m.num,num); gl.uniform1i(m.den,den);
            gl.drawArrays(gl.TRIANGLES,0,3);
        });
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER,null);
        const {drawingBufferWidth:w,drawingBufferHeight:h}=gl;
        gl.blitFramebuffer(0,0,w,h,0,h,w,0,gl.COLOR_BUFFER_BIT,gl.NEAREST);
        gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    }

    dispose() {
        const gl=this.gl;
        if(this.retired)return;
        this.retired=true;
        gl.canvas.removeEventListener('webglcontextlost',this.onLoss);
        gl.useProgram(null); gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        for(const [kind,obj] of this.resources.reverse()) gl['delete'+kind](obj);
        this.resources.length=0;
        this.bytes=0;
    }
}
