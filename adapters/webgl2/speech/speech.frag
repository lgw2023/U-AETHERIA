#version 300 es
precision highp float;
precision highp int;
uniform highp usampler2DArray layers;
uniform highp usampler2D spans, indices;
uniform highp sampler2D geometry, support, aperture;
uniform int offset, linearBands, openingBand;
uniform float t, turnover;
layout(location=0) out vec4 hd;
layout(location=1) out vec4 bandsA;
layout(location=2) out vec4 bandsB;
layout(location=3) out vec4 audit;
ivec2 at(int i) { return ivec2(i%1024,i/1024); }
ivec2 cell(int i) { int w=textureSize(aperture,0).x; return ivec2(i%w,i/w); }
vec3 sampleRGB(ivec2 p,int layer) { return vec3(texelFetch(layers,ivec3(p,layer),0).rgb); }
float smoothWeight(float x) { return x*x*(3.-2.*x); }

// Green's theorem on a unit box. Restrict x first, then integrate the
// piecewise-linear clamped ordinate (including the plateau at y=1).
float integral(vec2 a, vec2 b) {
    vec2 p=a.x<b.x?a:b, q=a.x<b.x?b:a;
    float l=max(p.x,0.), r=min(q.x,1.);
    if(l>=r) return 0.;
    float dx=a.x<b.x?l-r:r-l;
    vec2 heights=p.y+(vec2(l,r)-p.x)*((q.y-p.y)/(q.x-p.x));
    float lo=min(heights.x,heights.y), hi=max(heights.x,heights.y);
    if(hi<=0.) return 0.;
    if(lo>=1.) return dx;
    if(lo>=0. && hi<=1.) return dx*(lo+hi)*.5;
    float u=max(lo,0.), v=min(hi,1.);
    return dx*((v-u)*(v+u)*.5+max(hi-1.,0.))/(hi-lo);
}
vec2 vertex(int i,vec2 origin) {
    vec4 p=texelFetch(geometry,at(i),0);
    return mix(p.xy-origin,p.zw-origin,t);
}
float mass(int id,int n,vec2 origin) {
    vec2 a=vertex(id+n,origin);
    float sum=0.;
    for(int j=1;j<=n;j++) {
        vec2 b=vertex(id+j,origin);
        sum+=integral(a,b);
        a=b;
    }
    return max(0.,sum);
}
void main() {
    ivec2 p=ivec2(gl_FragCoord.xy);
    hd=vec4(texelFetch(layers,ivec3(p,0),0))/255.;
    bandsA=bandsB=audit=vec4(0.); vec4 first=vec4(0.),last=vec4(0.);
    if(texelFetch(layers,ivec3(p,3),0).r==0u) return;
    int k=p.y*textureSize(aperture,0).x+p.x+offset;
    int start=int(texelFetch(spans,at(k),0).r), stop=int(texelFetch(spans,at(k+1),0).r);
    vec2 origin=vec2(p)-.5;
    // Aperture triangles precede the material list in each bin. The binary
    // support test is performed in double precision before any fixed fetch.
    float supportClass=texelFetch(aperture,p,0).r;
    float hole=0.;
    while(start<stop) {
        int id=int(texelFetch(indices,at(start),0).r);
        ivec4 desc=ivec4(texelFetch(geometry,at(id),0));
        if(desc.x>=0) break;
        hole+=mass(id,desc.w,origin);
        start++;
    }
    // Near either plateau, cancellation can erase a sliver altogether.
    // Use the preflight integral of the same geometry there (no colour input).
    if(supportClass<1.e-5 || supportClass>1.-1.e-5) hole=supportClass;
    else hole=min(1.,hole);
    vec3 color=vec3(0.);
    if(hole>0.) color=hole*sampleRGB(p,2);
    audit.y=hole; // total rest, total donor, accelerated seam, gated tooth exterior
    float weight=hole;
    if(openingBand<4) first[openingBand]=hole; else last[openingBand-4]=hole;
    for(int j=start-1;j<stop;j++) {
        int band=7;
        float w;
        ivec2 r=p,s=p;
        if(j<start) {
            w=texelFetch(support,p,0).x;
        } else {
            int id=int(texelFetch(indices,at(j),0).r);
            ivec4 desc=ivec4(texelFetch(geometry,at(id),0));
            w=mass(id,desc.w,origin);
            r=cell(desc.x); s=cell(desc.y); band=desc.z;
        }
        if(w<=0.) continue;
        bool seam=texelFetch(layers,ivec3(r,3),0).g!=0u;
        float z=seam?smoothWeight(min(t/turnover,1.)):
            ((linearBands & (1<<band))!=0?t:smoothWeight(t));
        float a=w*(1.-z), b=w*z;
        if(a>0.) color+=a*sampleRGB(r,1);
        if(b>0.) {
            vec4 meta=texelFetch(support,s,0);
            float gate=1.;
            if(meta.z>=0.) {
                gate=all(equal(s,p))?min(1.,hole/meta.y):0.;
                if(gate<1.) color+=b*(1.-gate)*sampleRGB(cell(int(meta.z)),2);
                audit.w+=b*gate;
            }
            if(gate>0.) color+=b*gate*sampleRGB(s,2);
        }
        audit.xyz+=vec3(a,b,seam?a:0.);
        if(band<4) first[band]+=w; else last[band-4]+=w;
        weight+=w;
    }
    // Remove only floating-point summation drift. Preserve straight alpha.
    bandsA=first; bandsB=last;
    hd.rgb=roundEven(color/weight)/255.;
}
