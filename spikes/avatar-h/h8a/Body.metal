#include <metal_stdlib>
using namespace metal;

struct Params { float4 screen, motion; };
struct Vertex { float4 position [[position]]; float2 point; int layer [[flat]]; };

vertex Vertex tileVertex(uint id [[vertex_id]], uint instance [[instance_id]],
                         constant Params &u [[buffer(0)]], device const int4 *meta [[buffer(1)]]) {
    bool full = u.screen.w != 0;
    float2 canvas = full ? float2(800,2080) : float2(576,768);
    int j = int(instance)-1;
    float4 rect = float4(0,0,canvas.x,full ? 440 : 768);
    if (j>=0) rect = float4(meta[j*12])+float4(-12,-12,24,24);
    float2 p = rect.xy+float2(id&1,id>>1)*rect.zw;
    float2 clip = (p-canvas*.5f)*u.screen.z/u.screen.xy*float2(2,-2);
    return {float4(clip,0,1),p,j};
}

struct Tiles {
    device const int4 *levels;
    device const ushort *map;
    device const uchar4 *colors;
    float4 texel(int4 d,int2 p) const {
        if(any(p<0)||any(p>=d.yz))return 0;
        int k = map[d.x+(p.y>>4)*d.w+(p.x>>4)];
        if(!k)return 0;
        float4 v = float4(colors[(k-1)*256+(p.y&15)*16+(p.x&15)])/255.f;
        return float4(v.rgb*v.rgb,v.a);
    }
    float4 bilinear(int lod,float2 uv) const {
        int4 d=levels[lod];
        float2 p=uv*float2(d.yz)-.5f;
        int2 i=int2(floor(p));
        float2 f=fract(p);
        return mix(mix(texel(d,i),texel(d,i+int2(1,0)),f.x),
                   mix(texel(d,i+int2(0,1)),texel(d,i+1),f.x),f.y);
    }
    float4 sample(float2 p,float scale) const {
        float4 r=float4(levels[-1]);
        float2 uv=(p-r.xy)/r.zw;
        float lod=clamp(-log2(scale),0.f,9.f);
        int k=int(lod);
        return mix(bilinear(k,uv),bilinear(k+1,uv),fract(lod));
    }
};

fragment float4 tileFragment(Vertex v [[stage_in]],constant Params &u [[buffer(0)]],
    device const int4 *meta [[buffer(1)]],texture2d<float> rig [[texture(0)]],sampler s [[sampler(0)]]) {
    float2 p=v.point;
    int j=v.layer;
    if(u.screen.w==0)return rig.sample(s,p/float2(576,768));
    float4 m=u.motion;
    float2 q=p-float2(m.x,-2.25f*m.y);
    // Invert one rigid registration after H6D has resolved occlusion.
    // Clockwise positive in image space. H01 pivot (405,412.5) -> (417,418).
    constexpr float baselineRoll = -6.4f * M_PI_F / 180.f;
    constexpr float scale = 1.02f;
    float2 delta=(q-float2(417,418))/scale;
    float2 axis=float2(cos(baselineRoll),sin(baselineRoll));
    float2 neutral=float2(405,412.5f)+float2(dot(delta,axis),dot(delta,float2(-axis.y,axis.x)));
    float2 headUV=(neutral-float2(208,32))/float2(384,460.8f);
    float side=smoothstep(30.f,64.f,abs(q.x-417.f));
    // One primitive owns the entire transition, even at maximum inhalation.
    if(j<0 && q.y<364.f) return rig.sample(s,headUV,level(log2(1.25f/(scale*u.screen.z))));
    if(j==10 && p.y<440.f)return 0;
    int part=j<0 ? 10 : j;
    Tiles a={meta+part*12+1,(device const ushort *)(meta+168),
             (device const uchar4 *)(meta+2048)};
    if(j<0) {
        float4 head=rig.sample(s,headUV,level(log2(1.25f/(scale*u.screen.z))));
        float backing=(1-smoothstep(68.f,88.f,abs(q.x-417.f)))*smoothstep(364.f,382.f,q.y);
        float4 lining=a.sample(float2(clamp(q.x,354.f,481.f),max(q.y,420.f)),u.screen.z);
        head+=lining*(1-head.a)*backing;
        float start=mix(400.f,416.f,side);
        return mix(head,a.sample(q,u.screen.z),smoothstep(start,start+14.f,q.y));
    }
    // Stop each leg before its own boot cuff, including the mip footprint.
    float cuff = (j==3 ? 1580.f : 1640.f);
    float weight=1-smoothstep(890.f,cuff,p.y);
    float2 shift=float2(weight*m.x,-2.25f*m.y*(1-smoothstep(500.f,850.f,p.y)));
    if(j<2)shift.x+=(j==0?m.z:m.w)*smoothstep(945.f,1495.f,p.y);
    if(j>=12)shift.x+=(j==12?-1.f:1.f)*m.y*2.2f*smoothstep(596.f,944.f,p.y);
    if(j==4||j==5)shift=0;
    return a.sample(p-shift,u.screen.z);
}
