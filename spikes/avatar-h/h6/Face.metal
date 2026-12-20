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
    // Match the two lash roots along the normal before blending. A closing
    // crescent also raises the lower rim; never dissolve two distant lashes.
    int id=a[2].w;
    if (a[2].y>0 && a[2].y<600 && a[2].z && gain<1 && ink.a>0 && id!=9) {
        bool left=q.x>586;
        float x=float(q.x-(left ? 676:493))*(left ? -1:1);
        float y=float(q.y);
        float t0=(left ? 546.f:549.f)+.005f*x*x+.22f*x;
        float delta=id==4 ? 16.f : id==12 ? 20.f : id==11 ? 7.f :
                    id==3 ? 5.f : id==10 ? 3.f : id==5 || id==8 || id==2 ? -2.f : 0.f;
        float dome=1-smoothstep(17.f,60.f,abs(x));
        float shift=delta*dome;
        float line=t0+gain*shift;
        float bottom=(left ? 602.f:605.f)-.004f*x*x;
        float contact=min(bottom-1,t0+shift+10);
        float lower=id==4 ? mix(bottom,contact,gain*dome) : bottom;
        // Monotone piecewise mapping. In particular the skin below the lower
        // rim must never sample the iris again as the aperture collapses.
        float root=line+5;
        float relative=saturate((y-root)/max(1.f,lower-root));
        float baseY=mix(t0+5,bottom,relative);
        float goalY=mix(t0+shift+5,id==4 ? mix(bottom,contact,dome) : bottom,relative);
        if (y<=root) {
            float follow=smoothstep(529.f,root-8,y);
            baseY=y-gain*shift*follow;
            goalY=y+(1-gain)*shift*follow;
        } else if (y>=lower) {
            baseY=min(618.f,bottom+y-lower);
            goalY=y-(id==4 ? (1-gain)*dome*(bottom-contact) : 0.f);
            if (id==4) goalY=mix(goalY,y,smoothstep(lower,lower+18,y));
        }
        if (id==4 && y>root) {
            float edge=1-smoothstep(lower-2,lower+3,y);
            w=ink.a*mix(gain,smoothstep(.72f,.98f,gain),edge);
        }
        constexpr sampler s(coord::pixel,filter::linear,address::clamp_to_edge);
        float2 src=float2(q.x,baseY)+.5f;
        float2 dstInk=clamp(float2(q.x,goalY)+.5f,float2(a[0].zw)+.5f,float2(a[1].xy)-.5f);
        float3 start=neutral.sample(s,src-float2(400,480)).rgb;
        float3 goal=atlas.sample(s,dstInk+float2(a[0].xy)).rgb;
        ink.rgb=mix(start,goal,w/max(ink.a,.001f));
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
