#version 300 es
precision highp int;
precision highp float;
uniform highp sampler2D sourceHD;
uniform highp usampler2DArray layers;
uniform int num, den;
uniform ivec2 origin;
out vec4 color;

// Exact rational box overlap in units of 1/num source pixels.
// den <= 16 keeps even the 255*255*den^2 numerator within a signed int.
ivec4 divideEven(ivec4 sum,ivec4 divisor) {
    ivec4 q=sum/divisor;
    ivec4 twice=2*(sum-q*divisor);
    return q+ivec4(greaterThan(twice+(q&1),divisor));
}
void main() {
    ivec2 lo=(ivec2(gl_FragCoord.xy)-origin)*den;
    ivec2 hi=lo+den;
    ivec4 total=ivec4(0);
    uint support=0u;
    for(int j=0;j<3;j++) for(int i=0;i<3;i++) {
        ivec2 p=lo/num+ivec2(i,j);
        ivec2 span=min(hi,(p+1)*num)-max(lo,p*num);
        if(any(lessThanEqual(span,ivec2(0)))) continue;
        support|=texelFetch(layers,ivec3(p,3),0).r;
        ivec4 v=ivec4(round(texelFetch(sourceHD,p,0)*255.));
        total+=ivec4(v.rgb*v.a,v.a)*(span.x*span.y);
    }
    if(support==0u) discard; // never write an unrelated work texel
    ivec4 result=divideEven(total,ivec4(ivec3(max(1,total.a)),den*den));
    color=result.a==0 ? vec4(0) : vec4(result)/255.;
}
