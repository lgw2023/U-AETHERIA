#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
uniform sampler2D first,second,flowA,flowB,grid,history;
uniform vec4 transformA,transformB,crop,extra;
uniform float u,q;
uniform vec2 shift,size;
uniform int k,rows,cols;
uniform bool phaseFlow,phasePaint,phaseFive,phaseMask;
layout(location=0) out vec4 color;
layout(location=1) out vec4 nativeUV;
layout(location=2) out vec4 depthAlpha;
layout(location=3) out vec4 visible;
#ifdef PATCH
flat in vec2 anchor;
flat in vec4 base0,baseX,baseY;
flat in vec2 mid0,midX,midY,midFrac;
flat in vec4 baseFrac;
uniform sampler2D distA,distB,backA,backB,mapA,mapB,eye;
uniform bool warp,hasBack,aperture;
uniform float backing,tracking,material;
#endif
#define S smoothstep
float edgeGate(float v){return S(0.,1.,v);}

float sat(float t){return clamp(t,0.,1.);}
vec4 fetch0(sampler2D tex,ivec2 p){
    if(any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,textureSize(tex,0)))) return vec4(0);
    return texelFetch(tex,p,0);
}
// Match each CPU remap path separately. Flow is padded from two to four channels.
vec4 cv(sampler2D tex,vec2 p,bool quantize){
    vec2 pixel=quantize?roundEven(p*32.)/32.:p;
    ivec2 b=ivec2(floor(pixel));
    vec2 f=fract(pixel);
    if(quantize){
        return fetch0(tex,b)*((1.-f.x)*(1.-f.y))+fetch0(tex,b+ivec2(1,0))*(f.x*(1.-f.y))
            +fetch0(tex,b+ivec2(0,1))*((1.-f.x)*f.y)+fetch0(tex,b+ivec2(1))*(f.x*f.y);
    }
    return mix(mix(fetch0(tex,b),fetch0(tex,b+ivec2(1,0)),f.x),
               mix(fetch0(tex,b+ivec2(0,1)),fetch0(tex,b+ivec2(1)),f.x),f.y);
}
// Preserve the four float products and the CPU left-to-right sum.
// Colour channels here are premultiplied, finite and nonnegative.
vec4 paint5(sampler2D tex,vec2 p){
    if(!phaseFive)return cv(tex,p,false);
    vec2 pixel=roundEven(p*32.)/32.;
    ivec2 b=ivec2(floor(pixel));vec2 f=fract(pixel);
    vec4 a=min(vec4(255),fetch0(tex,b)*((1.-f.x)*(1.-f.y)));
    vec4 c=min(vec4(255),fetch0(tex,b+ivec2(1,0))*(f.x*(1.-f.y)));
    vec4 d=min(vec4(255),fetch0(tex,b+ivec2(0,1))*((1.-f.x)*f.y));
    vec4 e=min(vec4(255),fetch0(tex,b+ivec2(1))*(f.x*f.y));
    return min(vec4(255),min(vec4(255),a+c)+d)+e;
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
vec4 pairAt(vec2 p){vec2 z;return chart(p,false,z);}
float interp(float x,float a,float b,float c,float d){return mix(c,d,sat((x-a)/(b-a)));}
float collar(float x){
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
float materialWeight(float w,float inside,vec2 alpha){
    float trust=inside*S(208.,252.,min(alpha.x,alpha.y));
    vec2 m=vec2(1.-w,w)*(1.-trust*(1.-alpha/255.));
    return m.y/(m.x+m.y);
}
vec2 ordered(vec2 z,vec2 alpha){
    float dz=z.x-z.y;
    float front=abs(dz)<=1e-6?1.:sat(.5+dz);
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
        v+=cv(t,p+.5*vec2(i,j),phasePaint);
    return mix(cv(t,p,phasePaint),.25*v,factor);
}
uniform sampler2D rest;
#ifdef SEAM
uniform vec2 projectedRim[134];
uniform int rimLeft;
#endif
float patchMask(vec2 p,float l,float r,float t,float b){
    return S(-3.,0.,p.x-l)*(1.-S(0.,3.,p.x-r))*S(-3.,0.,p.y-t)*(1.-S(0.,3.,p.y-b));
}
// LINEAR_CURVES
void main(){
    vec2 p=vec2(gl_FragCoord.x,size.y-gl_FragCoord.y)*vec2(564.,728.)/size-.5-shift;
    float x=p.x,y=p.y;
    vec2 z=vec2(0),weights;
    vec4 a,b,uv,pos;
    float w=0.,mask=1.;
#ifdef PATCH
    vec2 delta=p-anchor;
    vec2 offset=midFrac+delta.x*midX+delta.y*midY;
    vec2 mid=mid0+offset;
    pos=base0+(baseFrac+delta.x*baseX+delta.y*baseY);
    float t=material;
    if(warp){
        vec2 fa=cv(flowA,mid,phaseFlow).xy,fb=cv(flowB,mid,phaseFlow).xy;
        vec4 corrected=vec4(cv(mapA,mid0+(offset-tracking*fa),phaseFlow).xy,
            cv(mapB,mid0+(offset-(1.-tracking)*fb),phaseFlow).xy);
        pos=mix(pos,corrected,edgeGate(12.*min(u,1.-u)));
    }
    a=paint5(first,pos.xy);
    b=paint5(second,pos.zw);
    weights=vec2(1.-t,t);
    float resolvedAlpha=-1.;
    if(hasBack){
        if(a.a<255.)a+=cv(backA,pos.xy,phasePaint)*backing*((255.-a.a)/255.);
        if(b.a<255.)b+=cv(backB,pos.zw,phasePaint)*backing*((255.-b.a)/255.);
    }else if(u>0. && u<1.){
        if(aperture){
            float exposure=sat(.5+(pos.x+crop.x-(810.-140.*t))*.5);
            t=mix(t,exposure,edgeGate(6.*min(u,1.-u))*cv(eye,pos.xy,phaseMask).r*
                sat((min(a.a,b.a)/255.-.98)/.02));
            weights=vec2(1.-t,t);
        }
        vec2 d=vec2(cv(distA,pos.xy,phaseFive).r,cv(distB,pos.zw,phaseFive).r);
        float contour=dot(d,weights);
        vec2 err=(d-contour)/3.;
        weights/=1.+err*err;
        weights/=max(1e-7,weights.x+weights.y);
        float alpha=dot(weights,vec2(a.a,b.a));
        float strength=sat(10.*min(edgeGate(u),1.-edgeGate(u)));
        resolvedAlpha=alpha>1e-6?mix(alpha,255.*sat(contour+.5),strength):0.;
        weights*=alpha>1e-6?resolvedAlpha/alpha:0.;
    }
    color=a*weights.x+b*weights.y;
    if(resolvedAlpha>=0.)color.a=resolvedAlpha;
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
    a=cv(first,pos.xy,phasePaint); b=cv(second,pos.zw,phasePaint);
    weights.x*=1.-prev.a/255.;
    prev+=a*weights.x;
    weights.y*=1.-prev.a/255.;
    color=prev+b*weights.y;
    record(pos,z,vec2(a.a,b.a),weights);
#elif defined(SHAFT)
    float bend=4.*u*(1.-u),b3=bend*bend*bend;
    float height=sat((extra.y-y)/58.);
    x-=8.*b3*bend*bend*sin(3.707079331*height)*height;
    float width=1.-.74*bend*bend+.083*b3*b3;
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
            ink+=j==0?cv(first,tap,phasePaint):cv(second,tap,phasePaint);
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
    vec2 midUV=.5*(uv.xy+uv.zw)-at(0,0).xy+vec2(6);
    uv-=vec4(u,u,1.-u,1.-u)*vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy);
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint);
    w=materialWeight(S(.26,.74,u),1.,vec2(a.a,b.a));
    bool above=y<mix(rimA(x),rimB(x),u);
    if(size==vec2(564.,728.)){
        vec2 edge=projectedRim[int(gl_FragCoord.x)-rimLeft];
        above=(floor(size.y-gl_FragCoord.y)-edge.x)<edge.y;
    }
    float owner=float(above==(k==1));
    mask=S(116.,145.,x)*(1.-S(222.,249.,x))*S(386.,414.,y)*(1.-S(449.,460.,y))*S(0.,3.,min(q,45.-q));
    weights=vec2(1.-w,w)*owner;
#elif defined(FORK)
    uv=chart(p,true,z);
    pos=localUV(uv);
    a=taps(first,pos.xy,S(416.,428.,y));b=taps(second,pos.zw,S(416.,428.,y));
    mask=S(382.,419.,y)*S(-4.,4.,x-PIN(1))*(1.-S(-8.,9.,x-PIN(5)))*S(0.,3.,min(q,45.-q));
    w=S(.28,.72,u);
    weights=vec2(1.-w,w);
#elif defined(UNDER)
    pos=localUV(chart(p,true,z));
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint);
    w=S(.4,.6,u);
    weights=vec2(1.-w,w);
    mask=S(155.,205.,y)*edgeGate(2.*min(90.-q,q-45.));
#elif defined(FACE)
    uv=chart(p,false,z);
    vec2 midUV=.5*(uv.xy+uv.zw)-at(0,0).xy;
    vec4 dx=.5*(pairAt(p+vec2(1,0))-pairAt(p-vec2(1,0)));
    vec4 dy=.5*(pairAt(p+vec2(0,1))-pairAt(p-vec2(0,1)));
    vec4 flow=vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy);
    uv-=vec4(u,u,1.-u,1.-u)*(dx*flow.xxzz+dy*flow.yyww);
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint);
    bool nearEye=x>=PIN(3)&&x<PIN(8)&&y>at(3,0).y-5.&&y<at(6,0).y+5.;
    bool farEye=x>=PIN(9)&&x<PIN(13)&&y>=at(3,0).y&&y<at(6,0).y+5.;
    float phase=x<PIN(3)?.30+.14*S(220.,410.,y):(y<at(3,0).y?.36+.25*S(190.,355.,x):.64);
    phase=nearEye?.51:farEye?.57:phase;
    w=S(phase-.2,phase+.2,u);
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
    weights=vec2(1.-w,w)*neck(p);
#elif defined(LOCKS)
    float v=u-.27*u*(1.-u)*(1.-u),h=1.-v;
    float sy=370.+(y-370.+10.*v)/(1.-.49*v);
    uv=vec4(390.+(x-390.+v*(52.+.38*(sy-370.)))/(1.-.30*v),sy,
        367.+(x-367.-49.*h)/(1.+.13*h),380.+(y-380.+h*(36.*h*h+6.))/(1.-.45*h));
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint)*S(296.,298.,uv.z)*(1.-S(425.,427.,uv.w));
    z=vec2(-3,-2);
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
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint);
    if(uv.z>slot(y)&&y>=272.&&y<319.&&x>=335.&&x<395.){
        b=vec4(0);
        for(int r=-1;r<=1;r++)for(int c=-1;c<=1;c++)
            b+=cv(second,pos.zw+transformB.xy*vec2(r,c)/3.,phasePaint)/9.;
        z.y=min(z.y,272.+(u-.49)*220.-y);
    }
    b*=sat(z.y+.5);
    weights=ordered(z,vec2(a.a,b.a))*neck(p);
    mask=sat(x-seam+.5)*S(155.,205.-40.*S(327.,359.,x),y);
#elif defined(LINING)
    uv=chart(p,true,z);
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=vec4(0);
    float dz=(y-extra.x)*.25+(x-extra.y)*.045;
    z=vec2(-3.,-3.-dz);
    weights=vec2(S(0.,.12,u)*(1.-S(.75,1.,u))*sat(.5+dz),0);
#elif defined(GARMENT) || defined(PANEL)
    uv=chart(p,true,z);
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
        mask=mix(key,1.,throat);
    }
#else
    vec2 midUV=.5*(uv.xy+uv.zw)-at(0,0).xy;
    float hem=S(-1.,19.,x-wrist)*S(515.,549.,y);
    uv.yw=mix(uv.yw,y+vec2(-u,1.-u)*2.5,hem);
    uv-=vec4(u,u,1.-u,1.-u)*(1.-S(0.,12.,x-edge))*vec4(cv(flowA,midUV,phaseFlow).xy,cv(flowB,midUV,phaseFlow).xy);
    float turn=.79*S(.1,.56,u)*(1.-S(450.,485.,y));
    uv.x+=max(0.,uv.x-SOURCE(8).x)*turn/(1.-turn);
    if(x>edge)uv.z=SOURCE(8).z+x-edge;
    float farFold=S(0.,7.,x-edge)*S(442.,473.,y);
    float sleeve=(1.-S(-4.,6.,x-wrist))*S(472.,505.,y);
    float phase=.475-.08*S(15.,80.,axis-x)+.15*sleeve;
    w=mix(S(phase-.16,phase+.16,u),1.,farFold*S(.06,.19,u));
    mask=S(426.,439.,y);
#endif
    pos=localUV(uv);
    a=cv(first,pos.xy,phasePaint);b=cv(second,pos.zw,phasePaint);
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
    weights=vec2(1.-w,w)*(k==1?lip:1.);
#ifdef PANEL
    float fraction=mix(key,1.,throat);
    color=mix(old(),mix(texelFetch(rest,ivec2(gl_FragCoord.xy),0),a*weights.x+b*weights.y,fraction),mask);
    record(pos,z,vec2(a.a,b.a),weights*mask*fraction);
    return;
#endif

#endif
    color=mix(old(),a*weights.x+b*weights.y,mask);
    record(pos,z,vec2(a.a,b.a),weights*mask);
#endif
}
