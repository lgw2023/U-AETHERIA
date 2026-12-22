#include <metal_stdlib>
using namespace metal;

struct Quad { float4 position [[position]]; float2 p; };
vertex Quad canvas(uint id [[vertex_id]], constant float4 &rect [[buffer(0)]],
                   constant float2 &size [[buffer(1)]]) {
    float2 uv=float2(id&1,id>>1);
    float2 p=rect.xy+rect.zw*uv;
    float2 clip=(p-float2(300,520))*size.y/1040/size*float2(2,-2);
    return {float4(clip,0,1),uv*rect.zw};
}
float3 linearRGB(float3 c) {
    return select(pow((c+.055)/1.055,float3(2.4)),c/12.92,c<.04045);
}
fragment float4 video(Quad q [[stage_in]], texture2d<float> y [[texture(0)]],
                      texture2d<float> uv [[texture(1)]], texture2d<float> a [[texture(2)]]) {
    constexpr sampler s(filter::linear,address::clamp_to_edge);
    float2 p=q.p/float2(600,1040);
    if(y.get_width()==540)p=(q.p*.875+float2(7.5,25))/float2(540,960);
    float l=(y.sample(s,p).r*255-16)/219;
    float2 cbcr=(uv.sample(s,p).rg*255-128)/224;
    float3 rgb=l+float3(1.5748*cbcr.y,-.187324*cbcr.x-.468124*cbcr.y,1.8556*cbcr.x);
    // Chroma reconstruction can introduce isolated green texels on the keyed rim.
    rgb.g=min(rgb.g,max(rgb.r,rgb.b));
    float alpha=a.sample(s,p).r;
    return float4(linearRGB(saturate(rgb/max(.001f,alpha)))*alpha,alpha);
}
fragment float4 stool(Quad q [[stage_in]], device const uchar4 *data [[buffer(0)]]) {
    int2 i=clamp(int2(q.p),int2(0),int2(207,319));
    float4 c=float4(data[i.y*208+i.x].bgra)/255.f;
    return float4(linearRGB(c.rgb),c.a);
}
struct Texel { uchar4 bgra; uchar4 flow; };
Texel fetch(device const ushort *table,int2 p){
    if(any(p<0)||any(p>=int2(240,256)))return {};
    int k=table[(p.y>>4)*15+(p.x>>4)];
    if(k==0)return {};
    device const Texel *data=(device const Texel*)(table+256);
    return data[256*(k-1)+16*(p.y&15)+(p.x&15)];
}
float4 patch(device const ushort *table,float2 p) {
    float2 u=p-.5;
    int2 i=int2(floor(u));
    float2 f=fract(u);
    float4 v=mix(mix(float4(fetch(table,i).bgra),float4(fetch(table,i+int2(1,0)).bgra),f.x),
                 mix(float4(fetch(table,i+int2(0,1)).bgra),float4(fetch(table,i+1).bgra),f.x),f.y).bgra/255.f;
    return float4(linearRGB(saturate(v.rgb/max(.001f,v.a)))*v.a,v.a);
}
fragment float4 page(Quad q [[stage_in]],device const ushort *a [[buffer(0)]],
                     device const ushort *b [[buffer(1)]],constant float &t [[buffer(2)]]) {
    Texel u=fetch(a,int2(q.p)),v=fetch(b,int2(q.p));
    int2 tile=int2(q.p)>>4;
    if(a[tile.y*15+tile.x]==0)discard_fragment();
    if(u.bgra.a==0 && v.bgra.a==0)return 0;
    float2 f=(float2(u.flow.zw)-128)*.5;
    float2 r=(float2(v.flow.xy)-128)*.5;
    return mix(patch(a,q.p-t*f),patch(b,q.p-(1-t)*r),smoothstep(.24f,.76f,t));
}
