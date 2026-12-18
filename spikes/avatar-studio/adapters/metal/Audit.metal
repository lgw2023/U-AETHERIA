#include <metal_stdlib>
using namespace metal;
struct V {
    float2 pos, center, uv;
};
struct Raster {
    float4 position [[position]];
    float2 uv;
};
vertex Raster mesh(uint i [[vertex_id]], device const V *v [[buffer(0)]], constant float4 &box [[buffer(1)]],
                   constant uint &center [[buffer(2)]]) {
    float2 p = center ? v[i].center : v[i].pos;
    return {float4((p - box.xy) / box.zw * float2(2, -2) + float2(-1, 1), 0, 1), v[i].uv};
}
fragment float4 paint(Raster in [[stage_in]], texture2d<float> tex [[texture(0)]]) {
    constexpr sampler s(coord::normalized, address::clamp_to_edge, filter::linear);
    return tex.sample(s, in.uv);
}
inline float4 bytes(texture2d<float> t, uint2 p) { return round(t.read(p) * 255); }
inline bool interior(texture2d<float> t, uint2 p) {
    return min(min(t.read(p).a, t.read(p + uint2(1, 0)).a),
               min(t.read(p - uint2(1, 0)).a, min(t.read(p + uint2(0, 1)).a, t.read(p - uint2(0, 1)).a))) >=
           250. / 255.;
}
// Mask includes a halo. Each region must independently report an opaque interior.
kernel void cover(texture2d<float> base [[texture(0)]], texture2d<float> now [[texture(1)]],
                  device atomic_uint *status [[buffer(0)]], constant uint &bit [[buffer(1)]],
                  uint2 p [[thread_position_in_grid]]) {
    p += 1;
    if (interior(base, p)) {
        atomic_fetch_or_explicit(status + 1, bit, memory_order_relaxed);
        if (now.read(p).a < 128. / 255.)
            atomic_fetch_or_explicit(status, 1, memory_order_relaxed);
    }
}
// Read immutable source samples. Projection excludes every moving texel.
// Stationary coverage is diagnostic only in eyeCoverage and need not be drawn.
kernel void eyes(texture2d<float> full [[texture(0)]], texture2d<float> atlas [[texture(1)]],
                 texture2d<float> still [[texture(2)]], texture2d<float> centered [[texture(3)]],
                 texture2d<float> moving [[texture(4)]], texture2d<float> backing [[texture(5)]],
                 texture2d<float, access::write> dst [[texture(6)]], device atomic_uint *status [[buffer(0)]],
                 constant uint2 &offset [[buffer(1)]], constant float4 &basis [[buffer(2)]],
                 uint2 p [[thread_position_in_grid]]) {
    uint2 q = p + offset;
    float4 c = bytes(full, q), result = c;
    float a = c.a;
    bool inside = all(p > 0) && p.x + 1 < moving.get_width() && p.y + 1 < moving.get_height();
    if (interior(atlas, q)) {
        float m = bytes(moving, p).a, z = bytes(centered, p).a;
        if (a < 192) {
            float4 under = bytes(backing, p);
            if (under.a < 192 && m == 0 && z < 128) {
                float2 d = float2(q) + .5 - basis.xy;
                int2 at = int2(floor(basis.xy + float2(dot(d, basis.zw), dot(d, float2(-basis.w, basis.z)))));
                if (all(at >= 0) && all(at < int2(still.get_width(), still.get_height()))) {
                    float4 other = bytes(still, uint2(at));
                    if (other.a >= 250)
                        under = other;
                }
            }
            result = min(float4(255), floor(c + under * ((192 - a) / 192) + .5));
            if (result.a > a && max(m, z) > 0) {
                float light = 1;
                for (int y = -2; y <= 2; y++)
                    for (int x = -2; x <= 2; x++) {
                        int2 k = int2(p) + int2(x, y);
                        if (any(k < 0) || any(k >= int2(moving.get_width(), moving.get_height())))
                            continue;
                        float4 b = bytes(full, uint2(k) + offset);
                        if (b.a > 128)
                            light = min(light, 1 - min(1.f, (b.a - 128) / 64) *
                                                       (1 - dot(b.rgb, float3(.299, .587, .114)) / b.a));
                    }
                float3 detail = max(c.rgb, mix(result.rgb * light * light, c.rgb * result.a / max(a, 1.f),
                                               smoothstep(0.f, 160.f, a)));
                result.rgb =
                    min(float3(result.a), floor(mix(result.rgb, detail, min(1.f, max(m, z) / 192)) + .5));
            }
        }
    }
    if (inside && result.a < 128)
        atomic_fetch_or_explicit(status, 2, memory_order_relaxed);
    dst.write(result / 255, p);
}

// C03 coordinates are in the original artwork. All samples are premultiplied.
using Image = texture2d<float>;
constexpr sampler linearZero(coord::pixel, address::clamp_to_zero, filter::linear);
inline float4 over(float4 a,float4 b) { return a + (1-a.a)*b; }
inline float4 facePaint(float2 p, constant float4 *v, array<Image,16> tex) {
    float head = smoothstep(0.f,360.f,1120-p.y);
    float angle = .035*v[0].x*head;
    float c=cos(angle), s=sin(angle);
    float2 pivot(554,810);
    p = pivot+float2x2(c,-s,s,c)*(p-pivot);
    p.y += 4*v[0].z*smoothstep(0.f,520.f,1330-p.y);
    float4 color = tex[0].sample(linearZero,p*.5);
    if (v[1].z != 0) return color;
    float2 q = p-float2(300,532);
    if (all(q>=0) && all(q<float2(504,160))) {
        float row = v[0].w ? v[0].w+8 : clamp(4+4*v[0].y,0.f,8.f);
        float4 eye = mix(tex[1].sample(linearZero,q+float2(0,160*floor(row))),
                         tex[1].sample(linearZero,q+float2(0,160*ceil(row))),fract(row));
        color = over(eye,color);
    }
    q = p-float2(514,704);
    if (v[1].x>0 && all(q>=.5) && all(q<float2(79.5,39.5))) {
        float u = 16*v[1].x;
        float2 a=q+float2(80*floor(u),0), b=q+float2(80*ceil(u),0), d(0,40);
        float4 calm=mix(tex[2].sample(linearZero,a),tex[2].sample(linearZero,b),fract(u));
        float4 smile=mix(tex[2].sample(linearZero,a+d),tex[2].sample(linearZero,b+d),fract(u));
        color = over(mix(calm,smile,v[1].y),color);
    }
    return color;
}
inline float4 rightPaint(float2 local, constant float4 *v, array<Image,16> tex) {
    const float scale=1241.f/620;
    float2 p=float2(635,1322)+local*scale;
    float drive=v[3].w;
    float4 color=tex[0].sample(linearZero,(p+float2(drive*5*smoothstep(1040.f,1200.f,p.y),0))*.5);
    for(int i=0;i<2;i++) {
        float2 delta=v[3+i].xy*scale;
        float w=saturate((p.y-1088)/(102+delta.y));
        float2 q=p-w*delta;
        q.x-=20*v[3+i].z/15*w*(1-w);
        color=over(tex[i+1].sample(linearZero,q*.5),color);
    }
    float sway=drive*(4.5*smoothstep(0.f,630.f,835-p.y)+5*smoothstep(0.f,220.f,500-p.x)*
        smoothstep(510.f,690.f,p.y)*smoothstep(0.f,65.f,878-p.y));
    float2 coat=p+float2(sway,-1.7*drive*smoothstep(0.f,650.f,830-p.y));
    color=over(tex[3].sample(linearZero,coat*.5),color);
    float a=-.139*drive*smoothstep(915.f,964.f,p.y), c=cos(a),s=sin(a);
    float2 pivot(557,915), q=pivot+float2x2(c,-s,s,c)*(p-pivot);
    return over(tex[4].sample(linearZero,q*.5),color);
}
inline float ramp(float y,float a,float b) {return saturate((y-a)/(b-a));}
inline float2 joint(float2 p,float2 pivot,float a) {
    float c=cos(a),s=sin(a);
    return pivot+float2x2(c,-s,s,c)*(p-pivot);
}
inline float4 leftPaint(float2 p,constant float4 *v,array<Image,16> tex) {
    float4 m=v[5], gains=v[9];
    float head=1-smoothstep(760.f,910.f,p.y);
    float attention=1-smoothstep(640.f,766.f,p.y);
    for (int i=10;i<=11;i++) {
        float2 gap=max(max(v[i].xy-p,p-v[i].zw),float2(0));
        attention*=smoothstep(0.f,140.f,length(gap));
    }
    float2 q=joint(p,v[7].xy,m.w*head+.016*v[0].x*attention)-
        float2(mix(m.y,m.z,head),1.1*m.x)*(1-smoothstep(930.f,1030.f,p.y));
    q.x+=7*v[0].z*attention;
    float4 rest=tex[0].sample(linearZero,q*.5);
    bool zone=(m.x || m.y) && p.x>348 && p.x<697 && p.y>864 && p.y<1145;
    float2 cloth(280,800), origin(280,940);
    float4 arm=0, torso=0, trim=0;
    if(zone) {
        float2 a=joint(q,v[7].zw,gains.x*m.x*smoothstep(916.f,956.f,q.y));
        a=joint(a,v[8].xy,(gains.y*m.x+gains.z)*m.x*smoothstep(980.f,1028.f,a.y));
        a=joint(a,v[8].zw,gains.w*m.x*smoothstep(1043.f,1080.f,a.y));
        arm=tex[13].sample(linearZero,a-cloth);
        torso=tex[12].sample(linearZero,q-cloth);
        trim=tex[14].sample(linearZero,q-cloth);
        if(p.y<980) return over(arm,over(torso,trim));
    }
    float2 L=2*v[3].xy,R=2*v[4].xy;
    if(p.y<980 || p.y>1360 || p.x<340 || p.x>690 || (!zone && length(L)+length(R)==0)) return rest;
    float a=1109+.07*L.y,b=1120+.28*L.y,c=1148+.7*L.y;
    float2 l=L*(.07*ramp(p.y,1099,a)+.21*ramp(p.y,a,b)+.42*ramp(p.y,b,c)+.3*ramp(p.y,c,1185+L.y));
    a=1075+.09*R.y;b=1100+.25*R.y;c=1130+.58*R.y;
    float2 r=R*(.09*ramp(p.y,1052,a)+.16*ramp(p.y,a,b)+.33*ramp(p.y,b,c)+.42*ramp(p.y,c,1182+R.y));
    float2 uv=p-origin;
    float4 coat=zone?over(arm,torso):tex[11].sample(linearZero,uv);
    float4 back=tex[1].sample(linearZero,uv), captured=tex[6].sample(linearZero,uv-R);
    float4 leg=over(tex[9].sample(linearZero,uv-l),tex[10].sample(linearZero,uv-L));
    if(zone) leg=over(tex[15].sample(linearZero,p-l-cloth),leg);
    float4 front=over(coat,leg);
    float loss=smoothstep(192.f,240.f,rest.a*255)*smoothstep(16.f,160.f,(rest.a-over(front,over(captured,back)).a)*255);
    float4 boot=tex[4].sample(linearZero,uv-R)*max(loss,smoothstep(0.f,3.f,length(L-R)));
    captured*=1-tex[7].sample(linearZero,uv-R).r*saturate((255*boot.a-150)/105);
    float mask=max(loss,smoothstep(0.f,3.f,length(l)));
    float4 hidden=tex[8].sample(linearZero,uv-l)*mask;
    float4 thigh=tex[5].sample(linearZero,uv-r)*max(loss,smoothstep(0.f,3.f,length(l-r)));
    float4 lining=over(tex[3].sample(linearZero,uv),tex[2].sample(linearZero,uv))*mask;
    return over(over(front,over(hidden,over(captured,thigh))),over(boot,over(over(trim,lining),back)));
}
inline float2 bone(float2 p,constant float4 *v) {
    float a=v[0].x,b=v[0].y,c=v[1].x,d=v[1].y;
    return float2x2(d,-c,-b,a)*(p-float2(v[0].z,v[1].z))/(a*d-b*c);
}
inline float4 gesturePaint(float2 p,constant float4 *v,array<Image,16> tex) {
    float4 color=facePaint(p,v,tex);
    if (v[2].x==6) {
        float open=v[3].y;
        color=over(tex[3].sample(linearZero,bone(p,v+4)-v[12].xy),color);
        color=over(tex[8].sample(linearZero,p-v[14].zw),color);
        float2 fore=bone(p,v+6);
        color=over(tex[4].sample(linearZero,fore-v[12].zw),color);
        color=over(tex[5].sample(linearZero,bone(p,v+8)-v[13].xy)*(1-smoothstep(.29f,.56f,open)),color);
        color=over(tex[6].sample(linearZero,bone(p,v+10)-v[13].zw)*smoothstep(.16f,.38f,open),color);
        return over(tex[7].sample(linearZero,fore-v[14].xy),color);
    }
    for(int i=0;i<2;i++) {
        float2 foot=v[3+i].xy*2;
        float2 knee=float2(.6*foot.x+(i?-1:1)*6*v[3+i].z/21,.59*foot.y);
        float2 q=p-knee*ramp(p.y,1096,1162+knee.y)-(foot-knee)*ramp(p.y,1162+knee.y,1190+foot.y);
        color=over(tex[3+i].sample(linearZero,q-(i?v[7].zw:v[7].xy)),color);
    }
    return over(tex[5].sample(linearZero,p-v[8].xy),color);
}
kernel void stagePaint(array<Image,16> tex [[texture(0)]], texture2d<float,access::write> dst [[texture(16)]],
                       device atomic_uint *status [[buffer(0)]], constant float4 *v [[buffer(1)]],
                       uint2 xy [[thread_position_in_grid]]) {
    float2 local = float2(xy)+.5-float2(288,680);
    int view=int(v[2].x);
    local.y -= v[2].w;
    float2 front=local*2+float2(551.5,1322);
    float4 color;
    if(view==1 || view==2) color=tex[0].sample(linearZero,local+float2(282,680));
    else if(view==3) color=leftPaint(local*2+float2(470,1322),v,tex);
    else if(view==4) color=rightPaint(local,v,tex);
    else if(view==7) color=tex[0].sample(linearZero,front*.5);
    else if(view>=5) color=gesturePaint(front,v,tex);
    else color=facePaint(front,v,tex);
    // Reject non-premultiplied samples, clipped edges and empty body regions.
    if (!all(isfinite(color)) || any(color.rgb > color.a+.006) || v[1].w ||
        (color.a>.5 && (any(xy==0) || xy.x+1==dst.get_width() || xy.y+1==dst.get_height())))
        atomic_fetch_or_explicit(status,1,memory_order_relaxed);
    if (color.a>.95 && any(color.rgb>.1) && xy.x%8==0 && xy.y%8==0) {
        uint bit = xy.y<380 ? 1 : xy.y<560 ? 2 : 4;
        atomic_fetch_or_explicit(status+1,bit,memory_order_relaxed);
    }
    dst.write(color,xy);
}
