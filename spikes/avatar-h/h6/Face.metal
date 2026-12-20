// Appended to the signed stage shader in the H6 target only.
// The input patch is a snapshot after the signed iris, lash and lip passes.
kernel void cacheEyes(texture2d<float,access::read> src [[texture(0)]],
                      texture2d<float,access::write> eyes [[texture(1)]],
                      constant uint2 &origin [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    eyes.write(src.read(p+origin),p);
}

kernel void shapeFace(texture2d<float,access::write> dst [[texture(0)]],
                      texture2d<float> patch [[texture(1)]],
                      texture2d<float,access::read> rightMask [[texture(2)]],
                      texture2d<float,access::read> leftMask [[texture(3)]],
                      texture2d<float,access::read> lipMask [[texture(4)]],
                      texture2d<float> fixedEyes [[texture(5)]],
                      constant float4 *u [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    float2 q = float2(p)+float2(400,480);
    float4 a = patch.read(p);
    if (a.a<0.97f) return;
    bool left = q.x>586;
    float2 orbital = q-(left ? float2(611,525) : float2(408,528));
    float2 brow = q-(left ? float2(677,509) : float2(490,509));
    float2 lip = q-float2(587,704);
    float2 cheek = (q-(left ? float2(670,638) : float2(505,641)))/float2(57,31);
    float dy=0, dx=0;
    bool useFixed=false;
    if (abs(brow.y)<20 && abs(brow.x)<52) {
        float side=left ? u[1].x : u[1].y;
        float inner=clamp(brow.x*(left ? -1.f : 1.f)/32.f,-1.f,1.f);
        float weight=(1-smoothstep(25.f,51.f,abs(brow.x)))*(1-smoothstep(5.f,20.f,abs(brow.y)));
        dy=weight*(5.2f*side+6.f*u[1].z*inner);
    }
    if (all(orbital>=0) && all(orbital<float2(160,104))) {
        float4 m=left ? leftMask.read(uint2(orbital)) : rightMask.read(uint2(orbital));
        useFixed=u[2].y>0 && m.r==0;
        float x=orbital.x-(left ? 66.f : 85.f);
        float dome=max(0.f,1-x*x/(58.f*58.f));
        float lower=orbital.y-m.b*103;
        float lift=5.5f*u[0].z*(1-smoothstep(4.f,21.f,abs(lower)));
        float arc=21.f*u[0].w*dome*smoothstep(9.f,37.f,orbital.y)
                  * (1-saturate((orbital.y-51.f)/41.f));
        dy+=m.a*dome*(lift+arc);
    }
    if (abs(lip.x)<55 && abs(lip.y)<26) {
        // Deform the continuous ink stroke, keeping the philtrum and corners joined.
        float w=lipMask.read(uint2(q-float2(530,677))).a;
        float k=u[1].w*w*(1-smoothstep(7.f,24.f,abs(lip.y)));
        dx=-0.19f*k*lip.x;
        dy=k*(7.f*smoothstep(5.f,37.f,abs(lip.x))-1.2f);
    }
    float blush=u[2].x*smoothstep(612.f,624.f,q.y)*pow(max(0.f,1-dot(cheek,cheek)),1.65f);
    if (dy==0 && dx==0 && blush==0) return;
    constexpr sampler s(coord::pixel,filter::linear,address::clamp_to_edge);
    float2 sampleAt=float2(p)+0.5f+float2(dx,dy);
    float3 c=useFixed ? fixedEyes.sample(s,sampleAt-float2(0,40)).rgb : patch.sample(s,sampleAt).rgb;
    // Warm only opaque skin, retaining local luminance variation and painted texture.
    float skin=smoothstep(0.72f,0.94f,c.r)*smoothstep(0.015f,0.095f,c.r-c.b);
    c+=blush*skin*float3((1-c.r)*0.6f,-0.112f*c.g,-0.060f*c.b);
    dst.write(float4(c,a.a),p+uint2(u[0].xy));
}

// An atlas address never extends to the adjacent cell. Coverage is additionally
// intersected with signed v1 support at the point of use.
kernel void paintFace(texture2d<float,access::read_write> dst [[texture(0)]],
                      texture2d<float> atlas [[texture(1)]],
                      texture2d<float> neutral [[texture(3)]],
                      texture2d<float,access::read> mask [[texture(2)]],
                      constant int4 *a [[buffer(0)]], constant float &gain [[buffer(1)]],
                      uint2 p [[thread_position_in_grid]]) {
    int2 q=int2(p)+a[0].zw;
    if (any(q>=a[1].xy)) return;
    uint2 d=uint2(q-int2(75,109));
    float4 base=dst.read(d);
    if (base.a<0.97f) return;
    float4 ink=atlas.read(uint2(q+a[0].xy));
    float w=gain*ink.a;
    // Follow the upper lash and sweep the lower rim over the iris. Sampling
    // the iris in canvas coordinates keeps its scale fixed during closure.
    int id=a[2].w;
    if (a[2].y>0 && a[2].y<600 && a[2].z && gain<1 && ink.a>0) {
        bool left=q.x>586;
        float x=float(q.x-(left ? 676:493))*(left ? -1:1);
        float y=float(q.y);
        float t0=(left ? 545.f:549.f)+.008f*x*x+.18f*x;
        float inner=max(0.f,x);
        float outer=1-smoothstep(43.f,58.f,abs(x));
        float shift=id==4 ? (left ? 563.f:564.f)+.002f*x*x+.012f*inner*inner-t0 :
                    id==12 ? (left ? 567.f:568.f)+.001f*x*x+.006f*inner*inner-t0 :
                    id==9 ? 7.f : id==11 ? 6.f : id==3 ? 5.f :
                    id==10 ? 3.f : id==5 || id==8 || id==2 ? -2.f : 0.f;
        shift*=outer;
        float line=t0+gain*shift;
        float root=line+10;
        float follow=smoothstep(529.f,line-3,y);
        float delta=shift*follow;
        constexpr sampler s(coord::pixel,filter::linear,address::clamp_to_edge);
        float2 lo=float2(a[0].zw)+.5f, hi=float2(a[1].xy)-.5f;
        float2 at=float2(q)+.5f;
        float2 src=at-float2(0,gain*delta);
        float2 goal=clamp(at+float2(0,(1-gain)*delta),lo,hi);
        float3 skin=neutral.sample(s,src-float2(400,480)).rgb;
        float4 tip=atlas.sample(s,goal+float2(a[0].xy));
        float blend=id==4 || id==12 ? smoothstep(.11f,.78f,gain) : gain;
        float3 upper=mix(skin,tip.rgb,blend*tip.a);
        float3 iris=base.rgb;
        float edge=smoothstep(root-2,root+1,y);
        float3 color;
        if (id==4) {
            float bottom=(left ? 601.f:604.f)-.006f*x*x;
            float lower=mix(bottom,root-1,smoothstep(0.f,.94f,gain));
            float cover=smoothstep(lower-2,lower+1,y);
            float2 rimAt=float2(at.x,bottom+(y-lower)+.5f)-float2(400,480);
            float3 rim=neutral.sample(s,rimAt).rgb;
            float fade=(1-smoothstep(.42f,.83f,gain))*(1-smoothstep(lower+4,lower+13,y));
            float3 under=mix(iris,mix(ink.rgb,rim,fade),cover);
            color=mix(upper,under,edge);
            color=mix(color,ink.rgb,smoothstep(.70f,.93f,gain));
        } else {
            float open=id==12 ? smoothstep(.54f,.96f,gain) : gain;
            float3 under=mix(iris,ink.rgb,open);
            color=mix(upper,under,edge);
        }
        ink.rgb=mix(mix(base.rgb,ink.rgb,gain),color,outer);
        w=ink.a;
    }
    if (a[2].z) w*=mask.read(uint2(q-a[2].xy)).a;
    if (w>0) dst.write(float4(mix(base.rgb,ink.rgb,w),base.a),d);
}

kernel void restoreFace(texture2d<float,access::write> dst [[texture(0)]],
                        texture2d<float,access::read> src [[texture(1)]],
                        constant uint2 &origin [[buffer(0)]], uint2 p [[thread_position_in_grid]]) {
    dst.write(src.read(p),p+origin);
}
