// The shared H6 frame remains immutable below the neck. On reading frames
// replace the lower garment including transparent exterior before compositing.
struct BookVertex { float4 pos [[position]]; float2 canvas; };
vertex BookVertex bookVertex(uint i [[vertex_id]]) {
    float2 p=float2(i%2,i/2);
    return {float4(p*float2(2,-2)+float2(-1,1),0,1),p*float2(1152,1536)};
}
float4 readingSample(array<texture2d<float>,10> pages, constant int4 *bounds, int2 p) {
    float4 c=0;
    // Disjoint contact masks partition one material. Sum before filtering,
    // otherwise independently filtered touching fingers leave a hairline.
    for (uint i=3;i<10;i++) {
        int2 q=p-bounds[i].xy;
        if (all(q>=0) && all(q<bounds[i].zw)) c+=pages[i].read(uint2(q+2));
    }
    return premultiplied(c);
}
fragment float4 bookFragment(BookVertex v [[stage_in]], float4 under [[color(0)]],
        array<texture2d<float>,10> pages [[texture(0)]], constant int4 *bounds [[buffer(0)]],
        constant float4 &control [[buffer(1)]]) {
    bool proof=control.z>0;
    int2 p=int2(v.canvas);
    // The central hem belongs to the original mesh. Keep its filtered
    // sample at every viewport size, including through an A/B cut.
    bool hem=p.y>=1524 && p.x>=375 && p.x<780;
    float4 body=proof?premultiplied(under):under;
    if (p.y>=1280 && !hem) {
        uint tile=min(2u,uint(p.x)/384);
        body=premultiplied(pages[tile].read(uint2(p-bounds[tile].xy+2)));
    }
    float2 q=v.canvas-0.5f-control.xy*(1-smoothstep(1420.f,1535.f,v.canvas.y));
    int2 a=int2(floor(q));
    float2 f=fract(q);
    float4 fg=mix(mix(readingSample(pages,bounds,a),readingSample(pages,bounds,a+int2(1,0)),f.x),
                  mix(readingSample(pages,bounds,a+int2(0,1)),readingSample(pages,bounds,a+1),f.x),f.y);
    if (hem && fg.a==0 && control.w==0) return under;
    float4 c=control.w>0?fg:fg+body*(1-fg.a);
    if (!proof) return c;
    return c.a>=0.5f/255 ? float4(encodedRGB(c.rgb/c.a),c.a):float4(0);
}
