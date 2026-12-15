#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
uniform sampler2D first,second,flowA,flowB,grid,history;
#if defined(STUDY25) && defined(PANEL)
uniform sampler2D clean,gold;
#ifdef TURN26
uniform sampler2D sideCloth,sideGold;
#endif
#endif
#ifdef TURN26
uniform int zone26;
#endif
uniform vec4 transformA,transformB,crop,extra;
uniform float u,q;
uniform vec2 shift,size;
uniform int k,rows,cols;
uniform ivec4 activeRect;
uniform bool phaseFlow,phasePaint,phaseFive,phaseMask;
layout(location=0) out vec4 color;
layout(location=1) out vec4 nativeUV;
layout(location=2) out vec4 depthAlpha;
layout(location=3) out vec4 visible;
#ifdef PATCH
flat in vec2 anchor;
flat in float firstRow;
flat in vec4 lowX,lowY;
flat in vec2 midLowX,midLowY;
uniform vec2 tracking,amounts;
uniform float strength;
uniform vec2 influence;
uniform bool interior,wide;
uniform sampler2D runs;
flat in vec4 base0,baseX,baseY;
flat in vec2 mid0,midX,midY,midFrac;
flat in vec4 baseFrac;
uniform sampler2D distA,distB,backA,backB,mapA,mapB,eye;
uniform bool warp,hasBack,aperture;
uniform float backing,material;
#endif
#define S smoothstep
float edgeGate(float v){return S(0.,1.,v);}

float sat(float t){return clamp(t,0.,1.);}
uniform sampler2D products;
uniform vec4 sourceCrop;
uniform uint barrierMask;
float fp(float v){return uintBitsToFloat(floatBitsToUint(v)^barrierMask);}
vec2 fp(vec2 v){return uintBitsToFloat(floatBitsToUint(v)^uvec2(barrierMask));}
vec4 fp(vec4 v){return uintBitsToFloat(floatBitsToUint(v)^uvec4(barrierMask));}
// Recover the division remainder with one fused multiply-add on Metal.
vec4 divide(vec4 a,vec4 b){
    vec4 q0=fp(a/b);
    return fp(q0+fp(a-b*q0)/b);
}
float divide(float a,float b){return divide(vec4(a),vec4(b)).x;}
vec4 fetch0(sampler2D tex,ivec2 p){
    if(any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,textureSize(tex,0)))) return vec4(0);
    return texelFetch(tex,p,0);
}
vec4 paint(sampler2D t,ivec2 p){
    ivec4 v=ivec4(round(fetch0(t,p)*255.));
    if(v.w==255||v.w==0)return vec4(v);
    return vec4(texelFetch(products,v.xw,0).r,texelFetch(products,v.yw,0).r,
                texelFetch(products,v.zw,0).r,v.w);
}
// Match each CPU remap path separately. Flow is padded from two to four channels.
vec4 cv(sampler2D tex,vec2 p,bool quantize){
    vec2 pixel=quantize?roundEven(p*32.)/32.:p;
    ivec2 b=ivec2(floor(pixel));
    vec2 f=fract(pixel);
    if(quantize){
        vec4 v=fp(fetch0(tex,b+ivec2(1,0))*(f.x*(1.-f.y)));
        v=fp(fetch0(tex,b)*((1.-f.x)*(1.-f.y))+v);
        v=fp(fetch0(tex,b+ivec2(0,1))*((1.-f.x)*f.y)+v);
        return fp(fetch0(tex,b+ivec2(1))*(f.x*f.y)+v);
    }
    return mix(mix(fetch0(tex,b),fetch0(tex,b+ivec2(1,0)),f.x),
               mix(fetch0(tex,b+ivec2(0,1)),fetch0(tex,b+ivec2(1)),f.x),f.y);
}
vec4 inkAt(sampler2D tex,vec2 p,vec2 origin){
    ivec2 b=ivec2(floor(p))-ivec2(origin);
    vec2 f=fract(p);
    vec4 a=paint(tex,b),c=paint(tex,b+ivec2(1,0));
    vec4 d=paint(tex,b+ivec2(0,1)),e=paint(tex,b+ivec2(1));
    vec4 top=fp(a+(c-a)*f.x),bottom=fp(d+(e-d)*f.x);
    return fp(top+(bottom-top)*f.y);
}
// Preserve the four float products and the CPU left-to-right sum.
// Colour channels here are premultiplied, finite and nonnegative.
vec4 paint5(sampler2D tex,vec2 p){
    if(!phaseFive)return inkAt(tex,p,vec2(0));
    vec2 pixel=roundEven(p*32.)/32.;
    ivec2 b=ivec2(floor(pixel));vec2 f=fract(pixel);
    vec4 a=min(vec4(255),paint(tex,b)*((1.-f.x)*(1.-f.y)));
    vec4 c=min(vec4(255),paint(tex,b+ivec2(1,0))*(f.x*(1.-f.y)));
    vec4 d=min(vec4(255),paint(tex,b+ivec2(0,1))*((1.-f.x)*f.y));
    vec4 e=min(vec4(255),paint(tex,b+ivec2(1))*(f.x*f.y));
    return min(vec4(255),min(vec4(255),a+c)+d)+e;
}
uniform sampler2D strips;
uniform int stripTop;
uniform vec4 extraScale,extraBias;
uniform vec2 clockTail;
uniform vec3 phaseWeights;
vec4 segment(int row,int j){return texelFetch(strips,ivec2(j,row),0);}
vec4 stripUV(vec2 p,bool face,out vec4 tail){
    int row=clamp(int(floor(p.y+shift.y))-stripTop,0,319),j=0;
    for(int c=1;c<cols-1;c++){if(segment(row,c*7).x>p.x)break;j=c;}
    vec4 v=segment(row,j*7);
    vec4 a=segment(row,j*7+1),b=segment(row,j*7+4);
    vec4 e=segment(row,j*7+3),h=segment(row,j*7+6);
    vec2 x;
    tail=vec4(0);
    if(face){
        vec4 c=segment(row,j*7+2),d=segment(row,j*7+5);
        vec2 grad=p.x<v.y?vec2(e.x,h.x):vec2(c.w,d.w);
        vec2 base=p.x<v.y?vec2(c.z,d.z):vec2(c.y,d.y);
        vec2 low=p.x<v.y?vec2(a.z,b.z):vec2(a.y,b.y);
        float dx=p.x-v.w;
        vec2 pivot=p.x<v.y?vec2(c.x,d.x):vec2(a.w,b.w);
        vec2 high=fp(pivot+grad*dx);
        vec2 rem=fp(base+low*dx);
        x=clamp(fp(high+rem),vec2(e.y,h.y),vec2(e.z,h.z));
    }else{
        vec2 anchor=vec2(a.y,b.y);
        vec2 local=fp(vec2(a.z,b.z)+vec2(a.w,b.w)*(p.x-v.z));
        x=fp(anchor+local);
        tail.xz=fp(local-fp(x-anchor));
        tail.yw=vec2(e.w,h.w);
        if(p.x<v.x||p.x>segment(row,(j+1)*7).x){x=clamp(x,vec2(e.y,h.y),vec2(e.z,h.z));tail=vec4(0);}
    }
    return vec4(x.x,a.x,x.y,b.x);
}
uniform int curveRows;
vec2 curveUV(vec2 p,int j,float tap){
    int row=int(p.y)-curveRows;
    vec4 a=segment(row,2*j),b=segment(row,2*j+1);
    float dx=p.x-b.x,high=fp(dx*a.z);
    float low=-fp(fp(-dx)*a.z+high)+b.z*dx+a.y+tap*b.y;
    float x=fp(a.x+high);
    return vec2(fp(x+fp(low+fp(high-fp(x-a.x)))),a.w);
}
vec2 midSection(vec2 p){
    int row=int(p.y+shift.y)-stripTop,j=0;
    for(int c=1;c<cols-1;c++){if(segment(row,c*7).x>p.x)break;j=c;}
    vec4 m=segment(row,j*7+5);
    float dx=p.x-segment(row,j*7).z;
    vec4 tail=segment(row,j*7+6);
    float high=fp(m.x+dx*m.z);
    float correction=fp(m.y+dx*tail.x);
    return vec2(fp(high+correction),m.w);
}
vec4 nativeAt(vec4 uv,vec4 tail){
    vec4 scale=vec4(transformA.xy,transformB.xy),bias=vec4(transformA.zw,transformB.zw);
    vec4 product=fp(uv*scale),main=fp(product+bias);
    vec4 error=(-fp(fp(-uv)*scale+product))+fp(fp(product-main)+bias)+extraScale*uv+extraBias;
    return fp(main+fp(error+tail*scale));
}

vec4 at(int i,int j){return texelFetch(grid,ivec2(j,i),0);}
vec4 lineAt(int i,int j,float f){return mix(at(i,j),at(i+1,j),f);}
int rowAt(float y){
    int i=0;
    for(int r=1;r<rows-1;r++){if(at(r,0).y>y) break;i=r;}
    return i;
}
float fraction(int i,float y){return sat((y-at(i,0).y)/(at(i+1,0).y-at(i,0).y));}
// R17 triangulation and R18 section inversion have different interiors.
vec4 chart(vec2 p,bool section,out vec2 z){
    int i=rowAt(p.y), j=0;
    float f=fraction(i,p.y);
    for(int c=1;c<cols-1;c++){if(lineAt(i,c,f).x>p.x)break;j=c;}
    float diag=mix(at(i,j).x,at(i+1,j+1).x,f);
    int b=p.x<diag?1:0;
    float a=sat(f+(p.x-diag)/(at(i+b,j+1).x-at(i+b,j).x));
    vec3 w=vec3(1.-max(f,a),abs(f-a),min(f,a));
    z=at(i,j).zw*w.x+at(i+b,j+1-b).zw*w.y+at(i+1,j+1).zw*w.z;
    if(section){
        float l=lineAt(i,j,f).x,r=lineAt(i,j+1,f).x;
        return mix(lineAt(i+rows,j,f),lineAt(i+rows,j+1,f),sat((p.x-l)/(r-l)));
    }
    return at(i+rows,j)*w.x+at(i+rows+b,j+1-b)*w.y+at(i+rows+1,j+1)*w.z;
}
vec4 pairAt(vec2 p){
    vec2 z;vec4 tail;
    return size.x==STAGE_W?stripUV(p,true,tail):chart(p,false,z);
}
float interp(float x,float a,float b,float c,float d){return mix(c,d,sat((x-a)/(b-a)));}
uniform float collarEdge[85];
float collar(float x){
    if(size.x==STAGE_W&&x>=218.&&x<=302.)return collarEdge[int(x)-218];
    float a=x<252.?interp(x,218.,252.,420.,409.):x<264.?interp(x,252.,264.,409.,410.):
        x<288.?interp(x,264.,288.,410.,417.):interp(x,288.,300.,417.,414.);
    float b=x<240.?interp(x,218.,240.,418.,408.):x<254.?interp(x,240.,254.,408.,406.):
        x<277.?interp(x,254.,277.,406.,411.):interp(x,277.,287.,411.,414.);
    return mix(a,b,smoothstep(45.,72.,q));
}
float neck(vec2 p){
    float e=293.-(q>=67.5?15.*smoothstep(.08,.64,u):0.);
    float cut=smoothstep(-.5,.5,p.y-collar(p.x));
    float keep=1.-cut*smoothstep(216.,232.,p.x)*(1.-smoothstep(e,e+2.,p.x));
    keep=mix(keep,1.,smoothstep(80.,88.,q));
    if(q>=67.5) keep=mix(keep,1.-cut,smoothstep(218.,231.,p.x)*(1.-smoothstep(e+2.,e+6.,p.x))*(1.-smoothstep(80.,87.,q)));
    return keep;
}

vec4 localUV(vec4 v){return v*vec4(transformA.xy,transformB.xy)+vec4(transformA.zw,transformB.zw);}
// Compensated polynomial evaluation before rounding the shoulder weight.
// Pairs are high and low parts, not additional material channels.
vec2 plusPair(vec2 a,vec2 b){
    float v=fp(a.x+b.x),d=fp(v-a.x);
    float e=fp(fp(a.x-fp(v-d))+fp(b.x-d))+a.y+b.y;
    float r=fp(v+e);
    return vec2(r,fp(e-fp(r-v)));
}
vec2 timesPair(vec2 a,vec2 b){
    float v=fp(a.x*b.x);
    float e=fp(fp(-a.x)*b.x+v);
    return plusPair(vec2(v,0),vec2(fp(a.y*b.x+a.x*b.y)-e,0));
}
vec2 ratioPair(vec2 a,float b){
    float v=fp(a.x/b);
    float e=fp(a.x-b*v)+a.y;
    return plusPair(vec2(v,0),vec2(e/b,0));
}
vec2 smoothPair(vec2 x){
    if(x.x<=0.)return vec2(0);
    if(x.x>=1.)return vec2(1,0);
    return timesPair(timesPair(x,x),plusPair(vec2(3,0),-2.*x));
}
float foldPhase(vec2 pin,float x){
    vec2 r=smoothPair(ratioPair(plusPair(pin,vec2(-x-20.,0)),60.));
    vec2 d=plusPair(plusPair(timesPair(vec2(u,clockTail.x),vec2(1000,0)),vec2(-320,0)),
                    timesPair(r,vec2(55,0)));
    return smoothPair(ratioPair(d,180.)).x;
}
float materialWeight(float w,float inside,vec2 alpha){
    float trust=inside*S(208.,252.,min(alpha.x,alpha.y));
    if(trust==0.||all(equal(alpha,vec2(255))))return w;
    vec2 m=vec2(1.-w,w)*(1.-trust*(1.-alpha/255.));
    return m.y/(m.x+m.y);
}
vec2 ordered(vec2 z,vec2 alpha){
    float dz=z.x-z.y;
    float front=abs(dz)<=DEPTH_TIE?1.:sat(.5+dz);
    return 1.-vec2(1.-front,front)*alpha.yx/255.;
}
void record(vec4 xy,vec2 z,vec2 a,vec2 w){
    nativeUV=xy+crop;
    depthAlpha=vec4(z,a);
    visible=vec4(w*a,w);
}
vec4 old(){return texelFetch(history,ivec2(gl_FragCoord.xy),0);}
vec4 taps(sampler2D t,vec2 p,float factor){
    vec4 v=vec4(0);
    for(int i=-1;i<=1;i+=2)for(int j=-1;j<=1;j+=2)
        v+=inkAt(t,p+.5*vec2(i,j),vec2(0));
    return mix(inkAt(t,p,vec2(0)),.25*v,factor);
}
uniform sampler2D rest;
uniform float cut[51];
#ifdef SEAM
uniform vec2 projectedRim[134];
uniform int rimLeft;
#endif
float patchMask(vec2 p,float l,float r,float t,float b){
    return S(-3.,0.,p.x-l)*(1.-S(0.,3.,p.x-r))*S(-3.,0.,p.y-t)*(1.-S(0.,3.,p.y-b));
}
#if defined(EYES25) && defined(PATCH)
uniform sampler2D eyes25;
uniform vec2 expression;
vec4 eyePart(vec2 p,float row){
    if(p.y<1.||p.y>174.)return vec4(0);
    return inkAt(eyes25,p+vec2(0,176.*row),vec2(0));
}
vec4 over25(vec4 a,vec4 b){return a+b*(1.-a.a/255.);}
#ifdef FACE27
uniform sampler2D face27;
uniform vec4 brows;
uniform vec2 lipUp;
#ifdef MOUTH28
uniform vec2 mouth28;
vec4 lipTile(vec2 p,float i,float j){
    return inkAt(face27,p-vec2(514,704)+vec2(mod(j,6.)*80.,1608.+40.*(17.*floor(j/6.)+i)),vec2(0));
}
vec4 speak(vec2 p,vec4 closed){
    if(mouth28.x<=0.||p.x<=515.||p.x>=592.||p.y<=705.||p.y>=742.)return closed;
    float a=16.*mouth28.x,f=8.*(mouth28.y+1.);
    float i=clamp(floor(a),1.,15.),j=min(15.,floor(f));
    vec4 lo=mix(lipTile(p,i,j),lipTile(p,i,j+1.),f-j);
    vec4 hi=mix(lipTile(p,i+1.,j),lipTile(p,i+1.,j+1.),f-j);
    return mix(closed,mix(lo,hi,max(0.,a-i)),patchMask(p,520.,588.,710.,738.)*sat(a));
}
#endif
vec4 features(vec2 p,vec4 c){
    if(p.x>332.&&p.x<778.&&p.y>477.&&p.y<554.){
        bool left=p.x>550.;
        vec2 b=left?brows.xz:brows.yw;
        float t=sat(left?(p.x-610.)/152.:(p.x-341.)/147.);
        float inner=left?1.-t:t;
        vec2 pt=p-vec2(304.,464.);
        float dy=6.*b.x+b.y*(4.6*sin(3.14159265*t)+4.*(inner-.5));
        vec4 clean=inkAt(face27,pt,vec2(0));
        vec4 ink=inkAt(face27,pt+vec2(0.,96.+dy),vec2(0));
        vec4 fringe=inkAt(face27,pt+vec2(0.,192.),vec2(0));
        float mask=patchMask(p,left?604.:337.,left?767.:490.,483.,547.);
        return mix(c,over25(fringe,over25(ink,clean)),mask*sat(6.*(abs(b.x)+abs(b.y))));
    }
    if(p.x>515.&&p.x<592.&&p.y>705.&&p.y<742.&&lipUp.x!=0.){
        float key=16.*(lipUp.x+1.);
        vec2 pt=p-vec2(514.,704.)+vec2(0.,288.+40.*floor(key));
        vec4 ink=mix(inkAt(face27,pt,vec2(0)),inkAt(face27,pt+vec2(0.,40.),vec2(0)),fract(key));
        return mix(c,ink,patchMask(p,520.,588.,710.,735.)*sat(16.*abs(lipUp.x)));
    }
    return c;
}
#endif
vec4 eyelids(vec2 p,vec4 original){
    if(p.x<1.||p.x>510.||p.y<1.||p.y>174.)return original;
    float blink=expression.x;
    float centre=p.x<250.?90.:88.;
    vec2 uv=vec2(p.x,centre+(p.y-centre-2.*blink)/(1.-.94*blink));
    vec4 skin=eyePart(p,0.);
    vec4 white=eyePart(uv,1.);
    // The lids close over the iris. Its diameter stays constant.
    float up=0.;
#ifdef FACE27
    up=lipUp.y;
#endif
    vec4 iris=eyePart(p-vec2(2.5*expression.y,-up),2.)*(white.a/255.);
    vec4 opened=over25(eyePart(uv,3.),over25(iris,white));
    vec4 lid=eyePart(p,4.)*blink*blink;
    vec4 face=over25(lid,over25(opened*(1.-pow(blink,4.)),skin));
    return mix(original,over25(eyePart(p,5.),over25(face,original)),sat(5.*blink+4.*abs(expression.y)));
}
#endif
// LINEAR_CURVES
vec4 roundoff(vec4 a,vec4 b,vec4 sum){
    vec4 z=fp(sum-a);
    return fp(fp(a-fp(sum-z))+fp(b-z));
}
vec2 roundoff(vec2 a,vec2 b,vec2 sum){
    return roundoff(vec4(a,0,0),vec4(b,0,0),vec4(sum,0,0)).xy;
}
vec2 correctedMid(vec2 mid,vec2 lo,vec2 h){
    vec2 p=fp(mid-h);
    return fp(p+fp(fp(fp(mid-p)-h)+lo));
}
void main(){
    vec2 p=vec2(gl_FragCoord.x,size.y-gl_FragCoord.y)*vec2(STAGE_W,STAGE_H)/size-.5-shift;
    if(size.x==STAGE_W)p=floor(vec2(gl_FragCoord.x,size.y-gl_FragCoord.y))-shift;
    float x=p.x,y=p.y;
    vec2 z=vec2(0),weights;
    vec4 a,b,uv,pos,tail=vec4(0);
    float w=0.,mask=1.;
#ifdef PATCH
    int row=int(firstRow)+int(size.y-gl_FragCoord.y);
    int run=int(texelFetch(runs,ivec2(row%256,row/256),0).r);
    int column=int(gl_FragCoord.x);
    if(column<run%2048||column>=run/2048)discard;
    vec2 delta=floor(vec2(gl_FragCoord.x,size.y-gl_FragCoord.y))-anchor;

    vec2 mx=fp(delta.x*midX),my=fp(delta.y*midY);
    vec2 lo=(-fp(fp(-delta.x)*midX+mx))+(-fp(fp(-delta.y)*midY+my))+delta.x*midLowX+delta.y*midLowY;
    vec2 centre=fp(mid0+mx);
    vec2 rem=roundoff(mid0,mx,centre)+midFrac;
    vec2 full=fp(centre+my);
    vec2 residual=fp(roundoff(centre,my,full)+rem);

    vec2 mid=fp(full+residual);
    lo+=fp(residual-fp(mid-full));
    vec2 renewed=fp(mid+lo);
    lo=fp(lo-fp(renewed-mid));
    mid=renewed;
    vec4 bx=fp(delta.x*baseX),by=fp(delta.y*baseY);
    vec4 ax=fp(base0+bx),raw=fp(ax+by);
    vec4 fine=baseFrac+roundoff(base0,bx,ax)+roundoff(ax,by,raw)+
        (-fp(fp(-delta.x)*baseX+bx))+(-fp(fp(-delta.y)*baseY+by))+delta.x*lowX+delta.y*lowY;
    pos=fp(raw+fine);
    float t=material;
    if(warp){
        vec2 fa=cv(flowA,mid,phaseFlow).xy,fb=cv(flowB,mid,phaseFlow).xy;
        vec4 corrected=vec4(cv(mapA,correctedMid(mid,lo,fp(tracking.x*fa)),phaseFlow).xy,
            cv(mapB,correctedMid(mid,lo,fp(tracking.y*fb)),phaseFlow).xy);
        float blend=influence.x;
        vec4 stepUV=fp(blend*(corrected-raw));
        vec4 endUV=fp(raw+stepUV);
        vec4 carry=fp(stepUV-fp(endUV-raw))+(-fp(fp(-blend)*(corrected-raw)+stepUV));
        vec4 correction=fp(carry+fp(fine*(1.-blend)));
        correction=fp(correction+influence.y*((corrected-raw)-fine));
        pos=blend==1.?corrected:fp(endUV+correction);
    }
    a=paint5(first,pos.xy);
    b=paint5(second,pos.zw);
    weights=amounts;
    float resolvedAlpha=-1.;
    if(hasBack){
        if(a.a<255.)a+=inkAt(backA,pos.xy,vec2(0))*backing*((255.-a.a)/255.);
        if(b.a<255.)b+=inkAt(backB,pos.zw,vec2(0))*backing*((255.-b.a)/255.);
    }else if(interior){
#ifdef TURN26
        if(zone26>0&&u>.21&&u<.81){
            vec2 n=pos.xy+crop.xy;
            float star=S(608.,654.,n.x)*S(176.,218.,n.y)*(1.-S(555.,590.,n.y));
            float bang=S(320.,395.,n.x)*(1.-S(695.,760.,n.x))*S(300.,360.,n.y)*(1.-S(475.,535.,n.y));
            float region=zone26==1?max(star,bang):S(790.,822.,n.y)*(1.-S(905.,955.,n.y));
            float phase=zone26==1?.54-.135*star+.012*S(300.,490.,n.y):.475+.06*S(405.,695.,n.x);
            float own=region*S(248.,255.,min(a.a,b.a))*S(.21,.33,u)*(1.-S(.67,.81,u));
            // Preserve the independently rounded pair at the signed rim.
            if(own>0.){
                t=mix(t,S(-.09,.09,u-phase),own);
#ifdef TURN27
                if(zone26==1){
                    float edge=697.+38.*sat((n.y-300.)/73.)+30.*sat((n.y-373.)/57.)+28.*sat((n.y-430.)/118.);
                    float depth=edge+510.*(u-.405)-n.x;
                    float band=S(274.,303.,n.y)*(1.-S(550.,570.,n.y))*S(649.,678.,n.x)*(1.-S(849.,872.,n.x));
                    float area=band*S(248.,255.,min(a.a,b.a))*S(.21,.31,u)*(1.-S(.64,.81,u));
                    t=mix(t,S(-6.,6.,depth),area);
                }
#endif
                weights=vec2(1.-t,t);
            }
        }
#endif
        if(aperture){
            float exposure=sat(.5+(pos.x+crop.x-(810.-140.*t))*.5);
            t=mix(t,exposure,edgeGate(6.*min(u,1.-u))*cv(eye,pos.xy,phaseMask).r*
                sat((min(a.a,b.a)/255.-.98)/.02));
            weights=vec2(1.-t,t);
        }
        vec2 d=vec2(cv(distA,pos.xy,phaseFive).r,cv(distB,pos.zw,phaseFive).r);
        float contour=fp(fp(d.x*weights.x)+fp(d.y*weights.y));
        vec2 err=divide(vec4(d-contour,0,0),vec4(3)).xy;
        weights=divide(vec4(weights,0,0),vec4(fp(1.+fp(err*err)),1,1)).xy;
        float total=max(1e-7,weights.x+weights.y);
        color=divide(fp(fp(a*weights.x)+fp(b*weights.y)),vec4(total));

        float alpha=color.a;
        resolvedAlpha=fp((1.-strength)*alpha)+fp(strength*fp(255.*sat(contour+.5)));
        float factor=alpha>1e-6?divide(resolvedAlpha,alpha):0.;
        color*=factor;
        // NumPy promotes aperture amounts and the calibrated shaft angle
        // to binary64. Multiplication by common/alpha then rounds only
        // on storage, unlike the float32 boot and leg paths.
        if((wide||aperture)&&alpha>1e-6)color.a=resolvedAlpha;
        weights*=factor/total;
    }
    if(resolvedAlpha<0.)color=fp(a*weights.x)+fp(b*weights.y);
#ifdef EYES25
#ifdef FACE27
    if(any(notEqual(brows,vec4(0)))||lipUp.x!=0.)color=features(pos.xy+crop.xy,color);
#ifdef MOUTH28
    if(mouth28.x>0.)color=speak(pos.xy+crop.xy,color);
#endif
#endif
    if(any(notEqual(expression,vec2(0))))color=eyelids(pos.xy+crop.xy-vec2(304,536),color);
#endif
    record(pos,z,vec2(a.a,b.a),weights);
#elif defined(SEAT)
    vec4 prev=old();
    float d=x-268.-6.*u;
    float offset=x-236.-25.*u;
    pos=vec4(107.+2.*d,2.*(y-115.5-.6*u),135.+5.*offset,43.+5.*(y-118.));
    weights=edgeGate(12.*min(u,1.-u))*vec2((1.-S(13.,19.,abs(d)))*(1.-S(125.,131.,y)),
        (1.-S(14.,20.,abs(offset)))*(1.-S(126.,132.,y)));
    if(q>=45.){
        pos.zw=vec2((x-extra.x)*4.+135.,(y-118.-2.*u)*5.+43.);
        weights=vec2(0,edgeGate(8.*min(u,1.-u))*(1.-S(131.,138.,y))*(1.-S(22.,31.,abs(x-extra.x))));
    }
    a=inkAt(first,pos.xy,sourceCrop.xy); b=inkAt(second,pos.zw,sourceCrop.zw);
    weights.x*=1.-prev.a/255.;
    prev+=a*weights.x;
    weights.y*=1.-prev.a/255.;
    color=prev+b*weights.y;
    record(pos,z,vec2(a.a,b.a),weights);
#elif defined(SHAFT)
    float bend=4.*u*(1.-u),b3=bend*bend*bend;
    float height=sat((extra.y-y)/58.);
    x-=8.*b3*bend*bend*sin(3.707079331*height)*height;
#ifdef TURN26
    float width=1.-.56*bend*bend+.083*b3*b3;
#else
    float width=1.-.74*bend*bend+.083*b3*b3;
#endif
    float side=S(.483,.517,u);
    color=vec4(0);
    vec2 raw;
    for(int j=0;j<2;j++){
        vec2 seat=j==0?seatA:seatB;
        float scale=j==0?transformA.x:transformB.x;
        float row=seat.y+(y-extra.y)*(seat.y-(j==0?85.:84.))/(extra.y-61.-u);
        float axis=j==0?stemA(row):stemB(row);
        float col=axis+((x-extra.x)*scale-(1.-b3)*(axis-seat.x))/width;
        vec2 loc=vec2(col,row)-(j==0?crop.xy:crop.zw);
        vec4 ink=vec4(0.);
        for(int l=-2;l<=2;l++){
            vec2 tap=loc+vec2(float(l)*.2*edgeGate(bend*4.)*scale/width,0);
            if(size.x==STAGE_W)tap=curveUV(p,j,float(l));
            ink+=j==0?inkAt(first,tap,sourceCrop.xy):inkAt(second,tap,sourceCrop.zw);
        }
        float tip=sat(.5+(4.+91.*(1.-b3*b3)-abs(x-extra.x))*.5);
        float lip=108.+(1.-S(.70,.93,bend))*40.;
        float occ=S(lip,lip+9.,row)*S(39.,66.,(col-axis)*(j==0?1.:-1.));
        weights[j]=(j==0?1.-side:side)*tip*(1.-occ);
        raw[j]=ink.a*.2;
        if(j==0)pos.xy=loc;else pos.zw=loc;
        color+=ink*(weights[j]*.2);
    }
    record(pos,z,raw,weights);
#else
    int i=rowAt(y);
    float f=fraction(i,y);
#define PIN(j) lineAt(i,j,f).x
#define SOURCE(j) lineAt(i+rows,j,f)
#ifdef SEAM
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    vec2 meanHi=fp(.5*(uv.xy+uv.zw));
    vec2 meanLo=.5*(fp(uv.xy-fp(2.*meanHi-uv.zw))+tail.xy+tail.zw);
    vec2 midUV=fp(fp(meanHi-at(0,0).xy)+meanLo)+vec2(6);
    vec4 shiftUV=fp(vec4(u,u,1.-u,1.-u)*vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy));
    vec4 uncorrected=uv;
    uv=fp(uv-shiftUV);
    tail+=fp(fp(uncorrected-uv)-shiftUV);
    pos=nativeAt(uv,tail);
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
    float trim=S(.26,.74,u);
#ifdef NAPE25
    if(min(a.a,b.a)<64.){
        float crossing=.41+.10*S(408.,443.,y)+.03*S(173.,217.,x);
        trim=mix(trim,S(crossing-.06,crossing+.06,u),S(40.,190.,abs(a.a-b.a)));
    }
#endif
    w=materialWeight(trim,1.,vec2(a.a,b.a));
    bool above=y<mix(rimA(x),rimB(x),u);
    if(size==vec2(STAGE_W,STAGE_H)){
        vec2 edge=projectedRim[int(gl_FragCoord.x)-rimLeft];
        above=(floor(size.y-gl_FragCoord.y)-edge.x)<edge.y;
    }
    float owner=float(above==(k==1));
    mask=S(116.,145.,x)*(1.-S(222.,249.,x))*S(386.,414.,y)*(1.-S(449.,460.,y))*S(0.,3.,min(q,45.-q));
    weights=vec2(1.-w,w)*owner;
#elif defined(FORK)
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    pos=nativeAt(uv,tail);
    a=taps(first,pos.xy,S(416.,428.,y));b=taps(second,pos.zw,S(416.,428.,y));
    mask=S(382.,419.,y)*S(-4.,4.,x-PIN(1))*(1.-S(-8.,9.,x-PIN(5)))*S(0.,3.,min(q,45.-q));
    w=S(.28,.72,u);
    weights=vec2(1.-w,w);
#elif defined(UNDER)
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    pos=nativeAt(uv,tail);
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
    w=S(.4,.6,u);
    weights=vec2(1.-w,w);
    mask=S(155.,205.,y)*edgeGate(2.*min(90.-q,q-45.));
#elif defined(FACE)
    uv=chart(p,false,z);
    if(size.x==STAGE_W)uv=stripUV(p,true,tail);
    vec2 meanHi=fp(.5*(uv.xy+uv.zw));
    vec2 meanLo=.5*(fp(uv.xy-fp(2.*meanHi-uv.zw))+tail.xy+tail.zw);
    vec2 midUV=meanHi-at(0,0).xy;
    // Use the exact scissor columns. Reprojecting the left edge through
    // a float viewport reciprocal can select an out-of-domain neighbour.
    int column=int(gl_FragCoord.x);
    float right=float(column+1<activeRect.x+activeRect.z);
    float left=float(column>activeRect.x);
    vec4 dx=(pairAt(p+vec2(right,0))-pairAt(p-vec2(left,0)))/(right+left);
    float down=float(y<447.),up=float(y>149.);
    vec4 dy=(pairAt(p+vec2(0,down))-pairAt(p-vec2(0,up)))/(up+down);
    vec4 flow=vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy);
    vec4 adjust=fp(fp(dx*flow.xxzz)+fp(dy*flow.yyww));
    vec4 time=vec4(u,u,1.-u,1.-u);
    vec4 warpUV=fp(uv-fp(time*adjust));
    tail=fp(fp(uv-warpUV)-time*adjust)-clockTail.xxyy*adjust;
    uv=warpUV;
    pos=nativeAt(uv,tail);
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
    float border3=PIN(3),border8=PIN(8),border9=PIN(9),border13=PIN(13);
    if(size.x==STAGE_W){
        int row=int(p.y+shift.y)-stripTop;
        border3=segment(row,21).x;border8=segment(row,56).x;
        border9=segment(row,63).x;border13=segment(row,91).x;
    }
    bool nearEye=x>=border3&&x<border8&&y>at(3,0).y-5.&&y<at(6,0).y+5.;
    bool farEye=x>=border9&&x<border13&&y>=at(3,0).y&&y<at(6,0).y+5.;
    float phase=x<border3?.30+.14*S(220.,410.,y):(y<at(3,0).y?.36+.25*S(190.,355.,x):.64);
    phase=nearEye?.51:farEye?.57:phase;
    w=nearEye?phaseWeights.x:farEye?phaseWeights.y:phase==.64?phaseWeights.z:S(phase-.2,phase+.2,u);
    if(k==0){
        float gate=S(PIN(8),PIN(9),x)*(1.-S(PIN(13),PIN(14),x))*S(234.,268.,y)*(1.-S(-4.,1.,y-at(5,0).y));
        w=mix(w,S(-3.,3.,x-PIN(14)+(PIN(14)-PIN(8))*(u*1.38-.18)),gate);
    }
    float sweep=.22+.34*S(215.,430.,y)+.07*S(200.,385.,x);
    w=mix(w,S(sweep-.025,sweep+.025,u),S(45.,190.,abs(a.a-b.a)));
    mask=S(155.,205.-40.*S(327.,359.,x),y);
    // The profile pass uses the same underlying crown, so factor the
    // three-way ownership partition before replacing the overlap.
    if(k==1&&mask<1.){
        float own=sat(x-PIN(9)+.5);
        mask=mask*(1.-own)/(1.-mask*own);
    }
    weights=vec2(1.-w,w);
    vec4 rgb=fp(a+fp(b-a)*w);
    float keep=neck(p);
    color=fp(old()*(1.-mask))+fp(fp(rgb*keep)*mask);
    record(pos,z,vec2(a.a,b.a),weights*keep*mask);
    return;
#elif defined(LOCKS)
    float v=u-.27*u*(1.-u)*(1.-u),h=1.-v;
    float sy=370.+(y-370.+10.*v)/(1.-.49*v);
    uv=vec4(390.+(x-390.+v*(52.+.38*(sy-370.)))/(1.-.30*v),sy,
        367.+(x-367.-49.*h)/(1.+.13*h),380.+(y-380.+h*(36.*h*h+6.))/(1.-.45*h));
    pos=nativeAt(uv,tail);
    if(size.x==STAGE_W)pos=vec4(curveUV(p,0,0.),curveUV(p,1,0.));
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw)*S(296.,298.,uv.z)*(1.-S(425.,427.,uv.w));
    z=LOCK_DEPTH;
    weights=ordered(z,vec2(a.a,b.a))*neck(p);
    mask=S(0.,4.,y-mix(jawA(x),jawB(x),u))*S(0.,5.,x-mix(322.,296.,u))*S(365.,387.,y);
#elif defined(PROFILE)
    vec4 row=SOURCE(0);
    float lower=S(382.,405.,y);
    float seam=mix(row.x,291.-15.*S(.08,.64,u),lower);
    float sx=x-row.x+row.y+u*row.z;
    float axis=temple(y),extraX=parallax(y)*S(0.,.55,u);
    sx=mix(sx+extraX*S(axis-extraX-6.,axis+6.,sx),x+36.*u,lower);
    uv=vec4(sx,y+25.*S(0.,.68,u)*lower,x-row.x+SOURCE(1).x,y);
    z=vec2(-S(axis-1.,axis+2.,sx),row.x+u*row.w-x);
    pos=nativeAt(uv,tail);
    if(size.x==STAGE_W){
        vec2 source=fp(fp(curveUV(p,0,0.)*.196)+vec2(73.,42.));
        float offsetX=extraX*S(axis-extraX-6.,axis+6.,source.x);
        float moved=fp(source.x+offsetX);
        vec2 farUV=vec2(mix(moved,x+36.*u,lower),fp(source.y+25.*S(0.,.68,u)*lower));
        vec2 low=vec2(fp(offsetX-fp(moved-source.x))*(1.-lower),0.);
        if(lower==1.)low.x=fp(36.*u-fp(farUV.x-x))+36.*clockTail.x;
        pos.xy=nativeAt(vec4(farUV,0,0),vec4(low,0,0)).xy;
        pos.zw=curveUV(p,1,0.)-crop.zw;
    }
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
    if(y>=SLOT.y&&y<SLOT.w&&x>=SLOT.x&&x<SLOT.z&&(size==vec2(STAGE_W,STAGE_H)?x>=cut[int(y)-SLOT_ROW]:uv.z>slot(y))){
        b=vec4(0);
        for(int r=-1;r<=1;r++)for(int c=-1;c<=1;c++)
            b+=inkAt(second,pos.zw+transformB.xy*vec2(r,c)/3.,sourceCrop.zw)/9.;
        z.y=min(z.y,272.+(u-.49)*220.-y);
    }
    b*=sat(z.y+.5);
    weights=ordered(z,vec2(a.a,b.a))*neck(p);
    mask=sat(x-seam+.5)*S(155.,205.-40.*S(327.,359.,x),y);
#elif defined(ARC)
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    pos=nativeAt(uv,tail);
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
    weights=vec2(1.-u,u);
    mask=S(154.,165.,y)*(1.-S(242.,269.,y))*(1.-S(160.,201.,x));
#elif defined(LINING)
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    pos=nativeAt(uv,tail);
#ifdef STUDY25
    vec2 hand=pos.xy*.25;
    float lip=369.5-9.5*sat((hand.x-291.)/14.)-8.5*sat((hand.x-305.)/14.)-6.*sat((hand.x-319.)/13.);
#ifdef TURN26
    float hinge=S(0.,30.,hand.y-lip)*S(270.,295.,hand.x)*(1.-S(409.,426.,hand.y));
    pos.xy+=vec2((.48-u)*50.,4.)*hinge*S(308.,350.,hand.x)*4.*u*(1.-u)*4.;
#ifdef TURN27
    pos.xy+=vec2(5.,9.)*S(.64,.81,u)*S(376.,408.,hand.y)*S(309.,342.,hand.x)*(1.-S(409.,426.,hand.y))*(1.-S(365.,388.,hand.x))*4.;
#endif
#else
    float palm=S(0.,27.,hand.y-lip)*S(278.,292.,hand.x)*(1.-S(412.,430.,hand.y));
    float roll=palm*S(311.,338.,hand.x)*(4.*u*(1.-u));
    pos.xy+=vec2(.095,-.055)*(hand.x-320.)*roll*4.;
#endif
#endif
    a=inkAt(first,pos.xy,sourceCrop.xy);b=vec4(0);
    float dz=(y-extra.x)*.25+(x-extra.y)*.045;
    z=vec2(LINING_Z,LINING_Z-dz);
    weights=vec2(S(0.,.12,u)*(1.-S(.75,1.,u))*sat(.5+dz),0);
#elif defined(GARMENT) || defined(PANEL)
    uv=chart(p,true,z);
    if(size.x==STAGE_W)uv=stripUV(p,false,tail);
    float wrist=PIN(3),button=PIN(4),axis=PIN(7),edge=PIN(8);
    float inside=S(421.,425.,y)*(1.-S(549.,553.,y));
    float key=S(0.,1./24.,min(u,1.-u));
    float throat=S(217.,235.,x)*(1.-S(281.,295.,x))*(1.-S(422.,439.,y));
    float lip=mix(1.,S(-9.,-7.,y-collar(x)),S(221.,235.,x)*(1.-S(284.,302.,x)));
#ifdef GARMENT
    inside*=S(0.,4.,x-wrist)*(1.-S(-4.,0.,x-PIN(9)));
    w=S(.38,.62,u);
    mask=key*S(436.,462.,y);
    if(k==1){
        uv.y+=S(247.,257.,uv.x)*(1.-S(285.,293.,uv.x))*.85*max(0.,neckLine(uv.x)-uv.y)*S(395.,405.,uv.y);
        float inset=.76*S(.09,.46,u)*(1.-S(450.,480.,y));
        uv.x+=max(0.,uv.x-304.)*inset/(1.-inset);
        if(x>axis)uv.z=SOURCE(7).z+x-axis;
        float phase=.49-.08*(1.-S(450.,485.,y))-.055*S(20.,80.,axis-x);
        w=mix(S(phase-.09,phase+.09,u),1.,S(1.,7.,x-axis)*S(.05,.32,u)*S(441.,473.,y));
        if(size.x==STAGE_W&&y<=441.)w=foldPhase(segment(int(y+shift.y)-stripTop,49).xy,x);
        mask=mix(key,1.,throat);
    }
#else
    vec2 meanHi=fp(.5*(uv.xy+uv.zw));
    vec2 meanLo=.5*(fp(uv.xy-fp(2.*meanHi-uv.zw))+tail.xy+tail.zw);
    vec2 midUV=fp(fp(meanHi-at(0,0).xy)+meanLo);
    if(size.x==STAGE_W)midUV=midSection(p);
    float hem=S(-1.,19.,x-wrist)*S(515.,549.,y);
    vec2 deltaUV=fp((y-uv.yw)+vec2(-u,1.-u)*2.5);
    vec2 vertical=fp(uv.yw+fp(deltaUV*hem));
    tail.yw=fp(fp(uv.yw-vertical)+deltaUV*hem)+(1.-hem)*tail.yw;
    uv.yw=vertical;
    vec4 motion=(1.-S(0.,12.,x-edge))*vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy);
    vec4 speed=vec4(u,u,1.-u,1.-u);
    vec4 shifted=fp(uv-fp(speed*motion));
    tail+=fp(fp(uv-shifted)-speed*motion)-clockTail.xxyy*motion;
    uv=shifted;
    float turn=.79*S(.1,.56,u)*(1.-S(450.,485.,y));
    float pivot=SOURCE(8).x;
    if(uv.x>pivot){
        float arc=fp((uv.x-pivot)*turn/(1.-turn));
        float dest=fp(uv.x+arc);
        tail.x=fp(tail.x/(1.-turn)+fp(arc-fp(dest-uv.x)));
        uv.x=dest;
    }
    if(x>edge){
        uv.z=SOURCE(8).z+x-edge;
        tail.z=0.;
    }
    float farFold=S(0.,7.,x-edge)*S(442.,473.,y);
    float sleeve=(1.-S(-4.,6.,x-wrist))*S(472.,505.,y);
    float phase=.475-.08*S(15.,80.,axis-x)+.15*sleeve;
    w=mix(S(phase-.16,phase+.16,u),1.,farFold*S(.06,.19,u));
    mask=S(426.,439.,y);
#endif
    pos=nativeAt(uv,tail);
    a=inkAt(first,pos.xy,sourceCrop.xy);b=inkAt(second,pos.zw,sourceCrop.zw);
#if defined(STUDY25) && defined(PANEL)
    vec2 local=pos.xy+crop.xy-vec2(478,791);
    float open=S(.04,.21,u)*(1.-S(.54,.69,u));
    if(open>0.&&local.x>80.&&local.x<157.&&local.y>45.&&local.y<148.){
        float offset=(local.x-121.)*.095*S(.14,.62,u)+max(local.y-110.,0.)*.112;
        vec4 metal=inkAt(gold,local+vec2(offset,0),vec2(0));
        vec4 backing=inkAt(clean,local,vec2(0));
        a=mix(a,metal+backing*(1.-metal.a/255.),open);
    }
#endif
#if defined(TURN26) && defined(PANEL)
    vec2 pinUV=pos.zw-vec2(190,32);
    float reveal=S(.49,.64,u)*(1.-S(.84,1.,u));
    if(reveal>0.&&pinUV.x>38.&&pinUV.x<99.&&pinUV.y>36.&&pinUV.y<135.){
        float offset=(.038*S(44.,75.,pinUV.y)*(pinUV.x-65.)-.095*max(0.,pinUV.y-99.))*reveal;
#ifdef TURN27
        offset-=.038*S(44.,75.,pinUV.y)*(pinUV.x-65.)*S(81.,94.,pinUV.y)*reveal;
        reveal*=S(248.,255.,b.a);
#endif
        vec4 metal=inkAt(sideGold,pinUV+vec2(offset,0),vec2(0));
        b=mix(b,metal+inkAt(sideCloth,pinUV,vec2(0))*(1.-metal.a/255.),reveal);
    }
#elif defined(TURN26) && defined(GARMENT)
    if(k==0){
        float phase=.45+.08*S(202.,354.,x);
        w=mix(w,S(-.065,.065,u-phase),S(230.,255.,min(a.a,b.a))*(1.-S(471.,522.,y)));
    }
#endif
    if(k==1){
        a*=mix(sat(min(uv.x-trimA(uv.y),outerA(uv.y)-uv.x)+.5),1.,S(433.,445.,uv.y));
        b*=mix(sat(min(uv.z-trimB(uv.w),outerB(uv.w)-uv.z)+.5),1.,S(433.,445.,uv.w));
    }
    w=materialWeight(w,inside,vec2(a.a,b.a));
#ifdef PANEL
    // Nested regions share one fabric sample. Highest occupied local
    // plane owns the material coordinate, without stacking duplicates.
    float gem=patchMask(p,PIN(6)-1.,edge+1.,438.,482.);
    float studs=patchMask(p,button-7.,button+7.,493.,517.);
    float cuff=patchMask(p,135.,wrist+1.,526.+7.*u,575.+10.*u);
    float hood=patchMask(p,135.,wrist+2.,424.,481.);
    float front=cuff>0.?cuff:gem>0.?gem:studs>0.?studs:hood;
    z.x=cuff>0.?6.:gem>0.?5.:studs>0.?4.:hood>0.?3.5:3.;
    float roll=mix(mix(axis,button,studs),PIN(2),max(cuff,hood));
    float side=S(-2.,2.,48.*(u-.62)+(x-roll)*.30);
    w=mix(w,materialWeight(side,1.,vec2(a.a,b.a)),front);
#endif
    float outline=k==1?lip:1.;
    weights=vec2(1.-w,w);
    vec4 cloth=fp(fp(a*weights.x)+fp(b*weights.y))*outline;
    weights*=outline;
#ifdef PANEL
    float fraction=mix(key,1.,throat);
    color=mix(old(),mix(texelFetch(rest,ivec2(gl_FragCoord.xy),0),cloth,fraction),mask);
    record(pos,z,vec2(a.a,b.a),weights*mask*fraction);
    return;
#else
    color=fp(old()*(1.-mask))+fp(cloth*mask);
    record(pos,z,vec2(a.a,b.a),weights*mask);
    return;
#endif

#endif
    color=fp(old()*(1.-mask))+fp(fp(fp(a*weights.x)+fp(b*weights.y))*mask);
    record(pos,z,vec2(a.a,b.a),weights*mask);
#endif
}
