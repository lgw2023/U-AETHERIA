#include <metal_stdlib>
using namespace metal;

float3 linearRGB(float3 s) {
    return select(pow((s+0.055f)/1.055f, 2.4f), s/12.92f, s<=0.04045f);
}

float3 encodedRGB(float3 c) {
    c=saturate(c);
    return select(1.055f*pow(c,1.0f/2.4f)-0.055f,12.92f*c,c<=0.0031308f);
}

float4 premultiplied(float4 c) {
    return float4(linearRGB(c.rgb)*c.a,c.a);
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
    float4 b=dst.read(q);
    // A disjoint material sample can be copied bit for bit. Overlapping
    // samples still compose in linear, premultiplied space.
    if (b.a==0 || a.a==1) { dst.write(a,q); return; }
    float4 c=premultiplied(a)+premultiplied(b)*(1-a.a);
    dst.write(float4(encodedRGB(c.rgb/c.a),c.a),q);
}

// Sample only along a lash normal. Cubic reconstruction keeps a narrow
// ink stroke stable during fractional translations without a second outline.
float3 lashSample(texture2d<float> tex, float x, float y) {
    constexpr sampler s(coord::pixel,filter::nearest,address::clamp_to_edge);
    float f=fract(y);
    float2 p=float2(x,floor(y))+0.5f;
    float3 a=tex.sample(s,p-float2(0,1)).rgb;
    float3 b=tex.sample(s,p).rgb;
    float3 c=tex.sample(s,p+float2(0,1)).rgb;
    float3 d=tex.sample(s,p+float2(0,2)).rgb;
    float3 v=b+0.5f*f*((c-a)+f*((2*a-5*b+4*c-d)+f*(3*(b-c)+d-a)));
    return linearRGB(clamp(v,min(b,c),max(b,c)));
}

// Each column contains independent neutral upper/lower rims (mask.gb)
// and the registered closed lash baseline (target.a), in normalized y.
float3 eyelids(texture2d<float> base, texture2d<float> target, float2 p,
               float3 eye, float4 m, float baseline, float drive) {
    float height=float(base.get_height()-1);
    float upper=m.g*height, lower=m.b*height;
    float gap=max(0.0f,lower-upper);
    float raise=gap*0.125f*smoothstep(0.46f,1.0f,drive);
    float bottom=lower-raise;
    float contact=baseline*height;
    float travel=max(0.0f,contact-upper);
    float bend=drive+0.105f*sinpi(drive)*smoothstep(0.36f,0.79f,drive);
    float top=upper+travel*bend;
    float dist=p.y-top;
    float feather=max(0.7f,height*0.012f);
    float along=smoothstep(-feather,feather,dist);
    float under=smoothstep(-feather,feather,p.y-bottom);
    float3 low=lashSample(base,p.x,p.y+raise);
    float3 aperture=mix(eye,low,under);

    // The original lash and the authored crescent meet at the same root.
    // Pin the crease above the lid and converge exactly to the target at rest.
    float follow=smoothstep(-height*0.38f,-height*0.16f,dist);
    float3 high=lashSample(base,p.x,p.y-travel*bend);
    float3 ink=lashSample(target,p.x,p.y+travel*(1.0f-bend)*follow);
    float3 skin=linearRGB(target.read(uint2(p)).rgb);
    float lash=smoothstep(-height*0.22f,-height*0.13f,dist);
    float3 lid=mix(mix(skin,ink,follow),mix(high,ink,smoothstep(0.04f,0.25f,drive)),lash);
    float3 result=mix(ink,mix(lid,aperture,along),smoothstep(0.0f,height*0.13f,gap));
    // At contact only the registered closed stroke remains.
    return mix(eye,mix(result,ink,smoothstep(0.85f,1.0f,drive)),smoothstep(0.0f,0.12f,drive));
}

// Plates share the local coordinate frame of a single eye or lip region.
kernel void expression(texture2d<float,access::read_write> dst [[texture(0)]],
                       texture2d<float,access::read> mask [[texture(1)]],
                       texture2d<float> base [[texture(2)]],
                       texture2d<float> target [[texture(3)]],
                       texture2d<float> detail [[texture(4)]],
                       constant float4 *params [[buffer(0)]],
                       uint2 p [[thread_position_in_grid]]) {
    uint2 q = p+uint2(params[0].xy);
    float4 a=dst.read(q);
    if (a.a==0) return;
    float3 rgb=linearRGB(a.rgb);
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
        if (drive>0 && m.a>0) {
            float3 lid=params[1].w==1
                ? eyelids(base,target,float2(p),rgb,m,t.a,drive)
                : mix(rgb,linearRGB(t.rgb),drive);
            rgb=mix(rgb,lid,m.a);
        }
    }
    dst.write(float4(encodedRGB(rgb),a.a),q);
}

kernel void straight(texture2d<float,access::read> src [[texture(0)]],
                     texture2d<float,access::write> dst [[texture(1)]],
                     constant uint2 &origin [[buffer(0)]],
                     uint2 p [[thread_position_in_grid]]) {
    uint2 q=p-origin;
    float4 a=all(q<uint2(src.get_width(),src.get_height()))?src.read(q):float4(0);
    dst.write(a,p);
}

struct Quad { float4 pos [[position]]; float2 uv; };
vertex Quad presentVertex(uint i [[vertex_id]],constant float4 &rect [[buffer(0)]]) {
    float2 uv=float2(i%2,i/2);
    return {float4(uv*float2(2,-2)+float2(-1,1),0,1),rect.xy+rect.zw*uv};
}
vertex Quad skinVertex(uint i [[vertex_id]], constant float4 &rect [[buffer(0)]],
                       device const float4 *vertices [[buffer(1)]],
                       constant float2 &canvas [[buffer(2)]]) {
    float4 v = vertices[i];
    return {float4(v.xy/canvas*float2(2,-2)+float2(-1,1),0,1),rect.xy+rect.zw*v.zw/canvas};
}

float4 filtered(float2 uv, texture2d<float> frame) {
    // Filter after linearization and premultiplication, including at the
    // transparent border of the tight surface.
    constexpr sampler s(coord::pixel,filter::nearest,address::clamp_to_zero);
    float2 xy=uv*float2(frame.get_width(),frame.get_height())-0.5f;
    // Discard only sub-ULP interpolation noise near exact texel centres.
    // This also keeps transparent pixels black on an identity mesh.
    xy=select(xy,round(xy),abs(xy-round(xy)) < 0.0005f);
    float2 f=fract(xy), p=floor(xy)+0.5f;
    float4 a=premultiplied(frame.sample(s,p));
    float4 b=premultiplied(frame.sample(s,p+float2(1,0)));
    float4 c=premultiplied(frame.sample(s,p+float2(0,1)));
    float4 d=premultiplied(frame.sample(s,p+float2(1,1)));
    return mix(mix(a,b,f.x),mix(c,d,f.x),f.y);
}

fragment float4 presentStage(Quad in [[stage_in]],texture2d<float> frame [[texture(0)]]) {
    return filtered(in.uv,frame);
}

fragment float4 auditStage(Quad in [[stage_in]],texture2d<float> frame [[texture(0)]]) {
    float4 c = filtered(in.uv,frame);
    return c.a >= 0.5f/255.0f ? float4(encodedRGB(c.rgb/c.a),c.a) : float4(0);
}
