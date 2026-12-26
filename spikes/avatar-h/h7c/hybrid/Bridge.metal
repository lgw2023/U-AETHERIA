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
    if(all(u.flow==uchar4(0)))discard_fragment();
    if(u.bgra.a==0 && v.bgra.a==0)return 0;
    float2 f=(float2(u.flow.zw)-128)*.5;
    float2 r=(float2(v.flow.xy)-128)*.5;
    return mix(patch(a,q.p-t*f),patch(b,q.p-(1-t)*r),smoothstep(.24f,.76f,t));
}

// H10 shares the transient page/stool slot. Each bilinear tap resolves its
// own sparse block. Decode in linear light before spatial or mip filtering.
struct HoldTiles {
    device const int4 *meta;
    float4 tap(int4 d,int2 p) const {
        if(any(p<0)||any(p>=d.yz))return 0;
        device const ushort *map=(device const ushort*)(meta+53);
        int id=map[d.x+(p.y>>4)*d.w+(p.x>>4)];
        if(!id)return 0;
        device const uchar4 *bank=(device const uchar4*)(meta+512);
        float4 v=float4(bank[256*(id-1)+16*(p.y&15)+(p.x&15)])/255.f;
        return float4(min(v.rgb*v.rgb,v.aaa),v.a);
    }
    float4 linear(int4 d,float2 uv) const {
        float2 p=uv*float2(d.yz)-.5f;
        int2 i=int2(floor(p));
        float2 f=fract(p);
        return mix(mix(tap(d,i),tap(d,i+int2(1,0)),f.x),
                   mix(tap(d,i+int2(0,1)),tap(d,i+1),f.x),f.y);
    }
    float4 sample(int layer,float2 p,float lod) const {
        float4 rect=float4(meta[12*layer]);
        float2 uv=(p-rect.xy)/rect.zw;
        if(any(uv<0)||any(uv>1))return 0;
        int i=12*layer+1+int(lod);
        return mix(linear(meta[i],uv),linear(meta[i+1],uv),fract(lod));
    }
};

fragment float4 hold(Quad q [[stage_in]],device const int4 *meta [[buffer(0)]],
                     constant float4 &motion [[buffer(1)]]) {
    float2 p=float2(2*(q.p.x-100),2*q.p.y);
    if(p.y<704 || p.y>2080)return 0;
    p-=float2(motion.y,-2.2f*motion.z)*(1-smoothstep(590.f,840.f,p.y*.75f));
    float k=motion.x, lift=smoothstep(.06f,.78f,k);
    float transfer=smoothstep(.74f,.80f,k);
    float reach=smoothstep(.10f,.28f,k);
    float lod=clamp(-log2(motion.w),0.f,9.f);
    HoldTiles atlas={meta};
    float2 spine=float2(meta[48].xy)/16.f;
    float2 star=float2(meta[52].xy)/16.f;
    float2 offset=(float2(489,836)-star)*(1-lift);
    float2 book=p-offset;
    book.x=spine.x+(book.x-spine.x)/(1-.16f*(1-lift));
    float2 l=p-float2(-14,-51)*(1-lift)*(1-smoothstep(900.f,1040.f,p.y));
    float2 r=p-float2(71,-62)*(1-lift)*(1-smoothstep(424.f,506.f,p.x));
    float4 c=atlas.sample(0,p,lod)*reach;
    float4 cover=atlas.sample(1,book,lod)*transfer;
    c=cover+c*(1-cover.a);
    float4 left=atlas.sample(2,l,lod)*reach;
    c=left+c*(1-left.a);
    // Keep the cuff against its lower lining while the grip travels to the
    // bottom edge. Only the palm waits for the original fingertips to lift.
    float cuff=max(smoothstep(457.f,489.f,p.x),smoothstep(1018.f,1042.f,p.y));
    float4 right=atlas.sample(3,r,lod)*mix(smoothstep(.255f,.325f,k),reach,cuff);
    return right+c*(1-right.a);
}
