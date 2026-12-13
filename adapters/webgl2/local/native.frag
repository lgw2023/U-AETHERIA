#version 300 es
precision highp int;
precision highp float;
uniform highp usampler2DArray layers;
uniform highp sampler2D columns, filaments;
uniform float blink, correction;
uniform vec2 offset;
uniform bool movable;
layout(location=0) out vec4 rgba;
layout(location=1) out vec4 visible; // aperture, uncovered, pupil, glint

vec4 get(ivec2 p,int layer) {
    if(any(lessThan(p,ivec2(0))) || any(greaterThanEqual(p,textureSize(layers,0).xy)))
        return vec4(0);
    return vec4(texelFetch(layers,ivec3(p,layer),0));
}
float trace(ivec2 p) {
    if(p.y<0 || p.y>=textureSize(filaments,0).y) return 0.;
    return texelFetch(filaments,p,0).r;
}
vec4 pm(vec3 rgb,float a) {return vec4(rgb*a,a);}
vec4 fringe(ivec2 p,bool closed) {
    if(!closed) return pm(get(p,0).rgb,get(p,3).b/255.);
    vec4 v=get(p,2);
    // Registered fixed filaments must not travel with the upper fringe.
    return pm(v.rgb,trace(p)==0. ? v.a/255. : 0.);
}
vec4 transport(ivec2 p,float dy,bool closed) {
    int j=int(floor(-dy));
    return mix(fringe(p+ivec2(0,j),closed),fringe(p+ivec2(0,j+1),closed),fract(-dy));
}
vec4 corrected(ivec2 p,int layer) {
    vec4 v=get(p,layer);
    // These two ownership planes are binary by contract, including the hidden rim.
    if(v.a==0.) return vec4(0);
    return vec4(v.rgb+(get(p,layer+1).rgb-v.rgb)*correction,1.);
}
void main() {
    ivec2 p=ivec2(gl_FragCoord.xy);
    vec4 base=get(p,0), mask=get(p,3)/255.;
    visible=vec4(0);
    rgba=base/255.;
    if(mask.r==0.) return;
    vec4 curve=texelFetch(columns,ivec2(p.x,0),0);
    float y=float(p.y), t=blink, easing=t*t*(3.-2.*t);
    float finish=smoothstep(.85,1.,t);
    float upper=curve.x+curve.w*t;
    float lower=mix(curve.y,curve.z,t);
    float opening=mask.g*clamp(y-upper+1.,0.,1.)*clamp(lower+1.-y,0.,1.)*(1.-finish);
    vec3 globe=base.rgb;
    vec2 marks=get(p,8).rg/255.;
    float missing=0.;
    if(movable && mask.g>0.) {
        vec4 disc=vec4(0);
        marks=vec2(0);
        ivec2 origin=p+ivec2(floor(-offset));
        vec2 f=fract(-offset);
        for(int i=0;i<4;i++) {
            ivec2 d=ivec2(i&1,i>>1);
            float weight=(d.x==0?1.-f.x:f.x)*(d.y==0?1.-f.y:f.y);
            vec4 tap=corrected(origin+d,4);
            disc+=tap*weight;
            missing+=(1.-tap.a)*weight;
            marks+=vec2(ivec2(get(origin+d,8).rg)/255)*weight;
        }
        vec4 white=corrected(p,6);
        missing*=1.-white.a;
        globe=disc.rgb+white.rgb*(1.-disc.a);
    }
    vec4 lid=get(p,1);
    vec4 joinColor=get(p,9);
    vec3 skin=mix(mix(base.rgb,joinColor.rgb,joinColor.a/255.),lid.rgb,lid.a/255.);
    vec3 z=mix(skin,globe,opening);
    z=mix(z,base.rgb,mask.a*(1.-easing));
    vec4 a=transport(p,curve.w*t,false);
    vec4 line=get(p,2);
    float fixedPart=trace(p);
    vec4 b=transport(p,curve.w*(t-1.),true)*(1.-fixedPart)+pm(line.rgb,fixedPart);
    b=mix(b,pm(line.rgb,line.a/255.),finish);
    vec4 lash=mix(a,b,easing);
    float exposure=opening*(1.-lash.a);
    visible=vec4(1.,missing,marks)*exposure;
    // Local material replacement inside the original silhouette.
    rgba=vec4(roundEven(z*(1.-lash.a)+lash.rgb),base.a)/255.;
}
