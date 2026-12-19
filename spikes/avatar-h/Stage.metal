#include <metal_stdlib>
using namespace metal;

float3 linearRGB(float3 s) {
    return select(pow((s+0.055f)/1.055f, 2.4f), s/12.92f, s<=0.04045f);
}

kernel void clearStage(texture2d<float,access::write> dst [[texture(0)]],
                       uint2 p [[thread_position_in_grid]]) {
    dst.write(float4(0),p);
}

kernel void over(texture2d<float,access::read_write> dst [[texture(0)]],
                 texture2d<float,access::read> src [[texture(1)]],
                 constant uint2 &origin [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float4 a=src.read(p);
    if (a.a==0) return;
    uint2 q=p+origin;
    dst.write(float4(linearRGB(a.rgb)*a.a,a.a)+dst.read(q)*(1-a.a),q);
}

// Plates share the local coordinate frame of a single eye or lip region.
kernel void expression(texture2d<float,access::read_write> dst [[texture(0)]],
                       texture2d<float,access::read> mask [[texture(1)]],
                       texture2d<float,access::read> base [[texture(2)]],
                       texture2d<float> target [[texture(3)]],
                       texture2d<float> detail [[texture(4)]],
                       constant float4 *params [[buffer(0)]],
                       uint2 p [[thread_position_in_grid]]) {
    uint2 q = p+uint2(params[0].xy);
    float4 a=dst.read(q);
    if (a.a==0) return;
    float3 rgb=a.rgb/a.a;
    float4 m=mask.read(p);
    float4 t=target.read(p);
    float drive=params[1].x;
    constexpr sampler s(coord::pixel,filter::linear,address::clamp_to_zero);
    if (params[1].y==1) {
        float4 smile=detail.read(p);
        float3 skin=linearRGB(base.read(p).rgb);
        float3 open=mix(skin,linearRGB(t.rgb),m.r);
        rgb=mix(rgb,open,drive*m.a);
        rgb=mix(rgb,linearRGB(smile.rgb),params[1].z*m.a);
    } else {
        float4 iris=detail.sample(s,float2(p)+0.5f-params[0].zw);
        float3 eye=mix(linearRGB(base.read(p).rgb),linearRGB(iris.rgb),iris.a);
        if (any(params[0].zw!=0)) rgb=mix(rgb,eye,m.r);
        // Local curved wipe, with the lash line descending toward the closed arc.
        if (drive>0) {
            float y=float(p.y);
            float lift=(1.0f-drive)*(7.0f+20.0f*m.g);
            float arc=51.0f+9.0f*m.g-lift;
            float close=smoothstep(0.54f,0.96f,drive);
            float cover=1.0f-smoothstep(arc+2.0f,arc+6.0f,y);
            float2 uv=float2(p)+float2(0.5f,0.5f+lift*smoothstep(0.0f,27.0f,y));
            float3 moving=linearRGB(target.sample(s,uv).rgb);
            float lower=mix(83.0f,arc+2.0f,close)+9.0f*(m.g-0.6f)*(1.0f-close);
            float lowerCover=smoothstep(lower-4.0f,lower+3.0f,y)*smoothstep(0.50f,0.72f,drive);
            float offset=(1.0f-smoothstep(0.83f,1.0f,drive))*max(0.0f,81.0f-y);
            float3 skin=linearRGB(target.sample(s,float2(p)+float2(0.5f,0.5f+offset)).rgb);
            float3 lid=mix(skin,moving,cover);
            float opacity=max(max(cover,lowerCover),smoothstep(0.84f,0.98f,drive))
                *smoothstep(0.0f,0.14f,drive);
            rgb=mix(rgb,lid,opacity*m.a);
        }
    }
    dst.write(float4(rgb*a.a,a.a),q);
}

kernel void straight(texture2d<float,access::read> src [[texture(0)]],
                     texture2d<float,access::write> dst [[texture(1)]],
                     constant uint2 &origin [[buffer(0)]],
                     uint2 p [[thread_position_in_grid]]) {
    uint2 q=p-origin;
    float4 a=all(q<uint2(src.get_width(),src.get_height()))?src.read(q):float4(0);
    float3 c=a.a>0?a.rgb/a.a:float3(0);
    float3 rgb=select(1.055f*pow(c,1.0f/2.4f)-0.055f,12.92f*c,c<=0.0031308f);
    dst.write(float4(rgb,a.a),p);
}

struct Quad { float4 pos [[position]]; float2 uv; };
vertex Quad presentVertex(uint i [[vertex_id]],constant float4 &rect [[buffer(0)]]) {
    float2 uv=float2(i%2,i/2);
    return {float4(uv*float2(2,-2)+float2(-1,1),0,1),rect.xy+rect.zw*uv};
}
fragment float4 presentStage(Quad in [[stage_in]],texture2d<float> frame [[texture(0)]]) {
    constexpr sampler s(coord::normalized,filter::linear,address::clamp_to_zero);
    return frame.sample(s,in.uv);
}
