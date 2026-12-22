
// Compiled with the R3 tile sampler. One raster primitive owns the collar.
vertex Vertex workVertex(uint id [[vertex_id]], constant Params &u [[buffer(0)]]) {
    float2 p=float2(id&1,id>>1)*float2(800,2080);
    float2 clip=(p-float2(400,1040))*u.screen.z/u.screen.xy*float2(2,-2);
    return {float4(clip,0,1),p,0};
}
fragment float4 workFragment(Vertex v [[stage_in]], constant Params &u [[buffer(0)]],
    device const int4 *meta [[buffer(1)]],texture2d<float> rig [[texture(0)]],sampler s [[sampler(0)]]) {
    float2 p=v.point;
    float4 m=u.motion;
    float upper=1-smoothstep(590.f,1020.f,p.y);
    float planted=1-smoothstep(890.f,p.x<440 ? 1610.f : 1560.f,p.y);
    float sleeve=smoothstep(93.f,142.f,abs(p.x-405.f))*smoothstep(495.f,920.f,p.y)
                 *(1-smoothstep(1090.f,1130.f,p.y));
    float2 q=p-float2(planted*m.x+sleeve*(p.x<405 ? m.z : m.w),-2.25f*m.y*upper);
    Tiles atlas={meta+1,(device const ushort *)(meta+168),(device const uchar4 *)(meta+2048)};
    float4 cloth=atlas.sample(q,u.screen.z);
    if(q.y>430.f)return cloth;
    constexpr float r=-6.4f*M_PI_F/180.f;
    float2 d=(q-float2(426,416))/1.02f;
    float2 axis=float2(cos(r),sin(r));
    float2 uv=(float2(405,412.5f)+float2(dot(d,axis),dot(d,float2(-axis.y,axis.x)))
               -float2(208,32))/float2(384,460.8f);
    float4 face=rig.sample(s,uv,level(log2(1.25f/(1.02f*u.screen.z))));
    float side=smoothstep(28.f,53.f,abs(q.x-426));
    float start=mix(397.f,mix(401.f,383.f,smoothstep(28.f,76.f,q.x-426.f)),side);
    return mix(face,cloth,smoothstep(start,start+11.f,q.y));
}
