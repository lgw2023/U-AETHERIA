#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
uniform sampler2D grid,first,second,flowA,flowB;
uniform vec4 transformA,transformB; // scale.xy, translation.zw to cropped native pixels
uniform vec4 crop; // native crop origins
uniform vec2 size;
uniform int kind,rows,cols;
uniform float u,q;
uniform bool diagnose,coordinates,phaseFlow,phasePaint;
layout(location=0) out vec4 color;
layout(location=1) out vec4 nativeUV;
layout(location=2) out vec4 depthAlpha;
layout(location=3) out vec4 visible;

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
    return mix(mix(fetch0(tex,b),fetch0(tex,b+ivec2(1,0)),f.x),
               mix(fetch0(tex,b+ivec2(0,1)),fetch0(tex,b+ivec2(1)),f.x),f.y);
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
void main(){
    vec2 p=vec2(gl_FragCoord.x,size.y-gl_FragCoord.y)*vec2(564.,728.)/size-.5;
    float x=p.x,y=p.y;
    int i=rowAt(y);
    float f=fraction(i,y);
    vec2 z;
    vec4 uv=chart(p,kind==2||kind==3||kind==5,z);
    float w=u,inside=1.,mask=1.,trim=1.;
    // 0 synthetic, 1 registered cheek, 2 front coat, 3 turning coat,
    // 4 independent hair, 5 sleeve/socket, 6 far temple vs profile.
    if(kind==1){
        vec2 mid=.5*(uv.xy+uv.zw)-vec2(25.,148.);
        vec4 dx=.5*(pairAt(p+vec2(1,0))-pairAt(p-vec2(1,0)));
        vec4 dy=.5*(pairAt(p+vec2(0,1))-pairAt(p-vec2(0,1)));
        vec4 flow=vec4(cv(flowA,mid,phaseFlow).xy,cv(flowB,mid,phaseFlow).xy);
        uv-=vec4(u,u,1.-u,1.-u)*(dx*flow.xxzz+dy*flow.yyww);
        float edge=lineAt(i,3,f).x;
        bool eye=x>=edge&&x<lineAt(i,8,f).x&&y>at(3,0).y-5.&&y<at(6,0).y+5.;
        float phase=x<edge?.30+.14*smoothstep(220.,410.,y):(eye?.51:.64);
        w=smoothstep(phase-.2,phase+.2,u);
    }else if(kind==2||kind==3){
        float axis=lineAt(i,7,f).x;
        inside=smoothstep(0.,4.,x-lineAt(i,3,f).x)*(1.-smoothstep(-4.,0.,x-lineAt(i,9,f).x))
            *smoothstep(421.,425.,y)*(1.-smoothstep(549.,553.,y));
        w=smoothstep(.38,.62,u);
        if(kind==3){
            float inset=.76*smoothstep(.09,.46,u)*(1.-smoothstep(450.,480.,y));
            uv.x+=max(0.,uv.x-304.)*inset/(1.-inset);
            if(x>axis)uv.z=lineAt(i+rows,7,f).z+(x-axis);
            float phase=.49-.08*(1.-smoothstep(450.,485.,y))-.055*smoothstep(20.,80.,axis-x);
            w=mix(smoothstep(phase-.09,phase+.09,u),1.,smoothstep(1.,7.,x-axis)*smoothstep(.05,.32,u)*smoothstep(441.,473.,y));
        }
    }else if(kind==4){
        float sy=370.+(y-370.+10.*u)/(1.-.49*u);
        float h=1.-u;
        uv=vec4(390.+(x-390.+u*(52.+.38*(sy-370.)))/(1.-.30*u),sy,
            367.+(x-367.-49.*h)/(1.+.13*h),380.+(y-380.+h*(36.*h*h+6.))/(1.-.45*h));
        trim=smoothstep(296.,298.,uv.z)*(1.-smoothstep(425.,427.,uv.w));
        float ja=x<310.?413.:x<330.?interp(x,310.,330.,413.,406.):x<350.?interp(x,330.,350.,406.,398.):
            x<370.?interp(x,350.,370.,398.,385.):interp(x,370.,390.,385.,365.);
        float jb=x<322.?406.:x<332.?interp(x,322.,332.,406.,403.):x<346.?interp(x,332.,346.,403.,392.):
            x<354.?interp(x,346.,354.,392.,384.):interp(x,354.,365.,384.,364.);
        mask=smoothstep(0.,4.,y-mix(ja,jb,u))*smoothstep(0.,5.,x-mix(322.,296.,u))*smoothstep(365.,387.,y)*neck(p);
    }else if(kind==5){
        mask=smoothstep(0.,.12,u)*(1.-smoothstep(.75,1.,u))*sat(.5+z.x-z.y);
    }else if(kind==6){
        // Row values store the registered bridge, sweep and forward travel.
        vec4 row=lineAt(i+rows,0,f);
        float lower=smoothstep(382.,405.,y);
        float seam=mix(row.x,291.-15.*smoothstep(.08,.64,u),lower);
        float sx=x-row.x+row.y+u*row.z;
        float axis=y<347.?interp(y,310.,347.,360.,358.):y<377.?interp(y,347.,377.,358.,352.):
            y<395.?interp(y,377.,395.,352.,339.):interp(y,395.,410.,339.,315.);
        float extra=(y<328.?interp(y,311.,328.,0.,14.):y<344.?interp(y,328.,344.,14.,24.):
            y<355.?interp(y,344.,355.,24.,22.):y<380.?interp(y,355.,380.,22.,19.):interp(y,380.,409.,19.,12.))*smoothstep(0.,.55,u);
        sx=mix(sx+extra*smoothstep(axis-extra-6.,axis+6.,sx),x+36.*u,lower);
        uv=vec4(sx,y+25.*smoothstep(0.,.68,u)*lower,x-row.x+lineAt(i+rows,1,f).x,y);
        z=vec2(-smoothstep(axis-1.,axis+2.,sx),row.x+u*row.w-x);
        mask=sat(x-seam+.5)*neck(p);
        trim=sat(z.y+.5);
    }
    vec4 pos=uv*vec4(transformA.xy,transformB.xy)+vec4(transformA.zw,transformB.zw);
    nativeUV=coordinates?vec4(p,uv.xy):pos+crop;
    vec4 a=cv(first,pos.xy,phasePaint),b=cv(second,pos.zw,phasePaint);
    if(kind==5)b=vec4(0);
    depthAlpha=vec4(z,a.a,b.a);
    b*=trim;
    vec2 weights;
    if(kind==1||kind==2||kind==3||kind==7){
        if(kind==1){
            float sweep=.22+.34*smoothstep(215.,430.,y)+.07*smoothstep(200.,385.,x);
            w=mix(w,smoothstep(sweep-.025,sweep+.025,u),smoothstep(45.,190.,abs(a.a-b.a)));
        }else{
            float trust=inside*smoothstep(208.,252.,min(a.a,b.a));
            vec2 m=vec2(1.-w,w)*(1.-trust*(1.-vec2(a.a,b.a)/255.));
            w=m.y/(m.x+m.y);
        }
        weights=vec2(1.-w,w);
    }else{
        float dz=z.x-z.y;
        // First semantic precedes second lexically. Resolve both orders.
        float front=abs(dz)<=1e-6?1.:sat(.5+dz);
        weights=1.-vec2(1.-front,front)*vec2(b.a,a.a)/255.;
    }
    if(kind==5)weights.y=0.;
    weights*=mask;
    visible=vec4(weights*vec2(a.a,b.a),weights);
    color=(a*weights.x+b*weights.y)/(diagnose?1.:255.);
}
