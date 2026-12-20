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
// Source-space evaluation of eyelid.mjs and brows.mjs. Each eye occupies a
// separate 208-pixel lane. Never interpolate across a material or lane edge.
struct EyeData {
    float4 columns[416*3*2];
    uchar stroke[416*150];
};
inline float4 eyeColor(float2 p, int side, constant float4 *v, Image atlas, device const EyeData &data) {
    constant float4 *reg=v+15+6*side;
    float2 pos=p-reg[0].xy;
    if(any(pos<0) || any(pos>=reg[0].zw)) return 0;
    float2 q=pos+float2(208*side,0);
    float2 mask=atlas.read(uint2(q)).rg;
    if(!mask.r) return 0;
    float2 lo=float2(208*side,0)+.5, hi=lo+reg[0].zw-1;
    float2 uv=q+.5;
    float2 offset=float2(6*v[0].y,4*v[28].x)*reg[1].xy;
    float4 iris=atlas.sample(linearZero,clamp(uv-offset,lo,hi)+float2(0,600));
    float3 white=atlas.read(uint2(q)+uint2(0,450)).rgb;
    float3 ball=iris.rgb+(1-iris.a)*white;
    float4 still=atlas.read(uint2(q)+uint2(0,600));
    float4 low=atlas.read(uint2(q)+uint2(0,750));
    float4 upper=atlas.read(uint2(q)+uint2(0,900));
    float3 move=mask.g*(ball-still.rgb-(1-still.a)*white)*(1-upper.a)*(1-low.a);
    float close=v[0].w;
    float3 rest=atlas.read(uint2(q)+uint2(0,150)).rgb;
    if(close==0) return float4(rest+move,1);
    int segment=close<.5 ? 0 : 1;
    float t=2*close-segment;
    device const float4 *start=data.columns+2*(side*624+int(pos.x));
    device const float4 *key=start+416*segment;
    float4 a=key[0], b=key[416], k=mix(a,b,t);
    float y=pos.y, s=(y-k.x)/max(.01f,k.y-k.x);
    float aperture=mask.g*saturate(min(k.w,y+.5)-max(k.z,y-.5));
    float3 skin=atlas.read(uint2(q)+uint2(0,300)).rgb;
    float3 paint=mix(skin,ball,aperture);
    float2 span=mix(reg[1].zw,reg[2].xy,close);
    float phase=sin(M_PI_F*saturate((pos.x-span.x)/max(1.f,span.y-span.x)));
    float fold=mix(key[1].x,key[417].x,t);
    float d=(y-fold)/(.55+.85*phase);
    float crease=.42*saturate(2*close)*pow(max(phase,0.f),.85f)*exp(-.5*d*d);
    paint=mix(paint,float3(reg[2].zw,reg[3].x)/255,crease);
    low=atlas.sample(linearZero,clamp(uv-float2(0,k.w-start[0].w),lo,hi)+float2(0,750));
    paint+=(low.rgb-paint*low.a)*saturate(2-2*close);
    float2 rows=clamp(round(mix(float2(a.x,b.x),float2(a.y,b.y),s)),0.f,reg[0].w-1);
    int base=1050+segment*150;
    float3 pigment=mix(atlas.read(uint2(q.x,base+rows.x)).rgb,
                       atlas.read(uint2(q.x,base+150+rows.y)).rgb,t);
    float ink=data.stroke[int(pos.y)*416+int(q.x)]/255.f;
    float3 lid=mix(paint,pigment,ink);
    float blend=saturate(close/.055);
    if(blend<1) {
        float src=mix(start[0].x,start[0].y,s);
        upper=atlas.sample(linearZero,float2(uv.x,900+clamp(src+.5f,lo.y,hi.y)));
        lid=mix(upper.rgb+paint*(1-upper.a),lid,blend);
    }
    return float4(mix(rest+move,lid,blend),1);
}
inline float3 browDelta(float2 p, int side, constant float4 *v, Image atlas) {
    constant float4 *reg=v+15+6*side;
    float2 q=p-reg[4].xy;
    float2 span=reg[5].xy;
    if(q.x<span.x || q.x>span.y || q.y<0 || q.y>=reg[4].w) return 0;
    float t=(q.x-span.x)/(span.y-span.x), inner=side ? 1-t : t;
    float2 control=side ? v[27].zw : v[27].xy;
    float dy=-6*control.x-control.y*(4.6*sin(t*M_PI_F)+4*(inner-.5));
    q.x+=208*side;
    float3 mask=atlas.read(uint2(q)+uint2(0,1660)).rgb;
    if(!mask.b || !dy) return 0;
    float3 rest=atlas.read(uint2(q)+uint2(0,1500)).rgb;
    float3 clean=mask.r ? atlas.read(uint2(q)+uint2(0,1580)).rgb : rest;
    float src=q.y-dy;
    float moved=src<0 || src>=reg[4].w ? 0 : atlas.sample(linearZero,float2(q.x+.5,1660.5+src)).r;
    float3 ink=(reg[3].yzw/255-clean)*(1-mask.g);
    return (moved-mask.r)*ink+saturate(abs(dy)*.5)*(clean+mask.r*ink-rest);
}
inline float4 costume(float2 uv,constant float4 *v,array<Image,18> tex) {
    float2 q=uv-v[30].xy;
    if(v[28].y && all(q>=.5) && all(q<=v[30].zw-.5)) {
        q.y+=(v[28].y-1)*v[30].w;
        return tex[16].sample(linearZero,q);
    }
    return tex[0].sample(linearZero,uv);
}
inline float2 hairUV(float2 p,float4 sway,Image hair) {
    if(p.y>=950 || all(sway==0)) return p;
    float3 weights=hair.sample(linearZero,p*.5).rgb;
    float front=smoothstep(250.f,560.f,p.y)+smoothstep(0.f,160.f,220-p.y);
    float fall=smoothstep(290.f,840.f,p.y);
    float shift=dot(weights*sway.xyz,float3(6*front,10*fall,12*fall));
    // The charm pivots below the star. Feather into the surrounding hair,
    // leaving the eye, the fastener and the root of the ribbon stationary.
    float2 anchor(780,417), local=p-anchor;
    float reach=1-smoothstep(30.f,60.f,abs(local.x-.25*local.y));
    float pendant=reach*smoothstep(0.f,118.f,local.y)*(1-smoothstep(124.f,162.f,local.y));
    p.xy-=float2(shift,0)+float2(12,-3)*sway.w*pendant;
    return p;
}
// Sample pixel centers inside one tile, never the adjacent key. The matte
// covers the old arm even where the new silhouette exposes transparency.
inline float4 motionInset(Image page,float4 base,float2 uv,float key,float4 rect,float2 guard) {
    float2 q=uv-rect.xy;
    float2 edge=min(q,rect.zw-q);
    if (min(edge.x,edge.y)<=0) return base;
    int i=(int(key)-1)%8;
    float2 local=clamp(q,float2(.5),rect.zw-.5);
    float4 patch=page.sample(linearZero,local+float2(i%4,i/4)*rect.zw);
    float weight=smoothstep(0.f,7.f,min(edge.x,edge.y));
    // Keep the original eye and mouth region, including during a face fade.
    weight*=smoothstep(-3.f,3.f,max(guard.x-uv.x,uv.y-guard.y));
    return mix(base,patch,weight);
}
inline float4 facePaint(float2 p, constant float4 *v, array<Image,18> tex, device const EyeData &data) {
    float head = smoothstep(0.f,360.f,1120-p.y);
    float angle = .035*v[0].x*head;
    float c=cos(angle), s=sin(angle);
    float2 pivot(554,810);
    p = pivot+float2x2(c,-s,s,c)*(p-pivot);
    p.y += 4*v[0].z*smoothstep(0.f,520.f,1330-p.y);
    p=hairUV(p,v[29],tex[17]);
    // Open-eyed E01 and W01 share centers, but not E02 ink. Move only
    // their pupil interiors, feathering to zero before either lid.
    if(v[31].x) {
        float2 center=float2(p.x<550 ? 442 : 665,622);
        float gate=1-smoothstep(.35f,1.f,length((p-center)/float2(44,34)));
        p-=gate*float2(2.2*v[0].y,1.7*v[28].x);
    }
    float4 color = costume(p*.5,v,tex);
    if (v[1].z == 0 && p.x>300 && p.x<800 && p.y>475 && p.y<690) {
        int side=p.x>=550;
        float4 eye=0;
        float3 arch=0;
        // R01 area reconstruction. Intersect the two-pixel footprint with
        // source texels before reduction. Preserve the original surface alpha.
        float2 origin=floor(p-1);
        for(int y=0;y<3;y++) for(int x=0;x<3;x++) {
            float2 h=origin+float2(x,y);
            float2 hit=saturate(min(h+1,p+1)-max(h,p-1));
            float weight=.25*hit.x*hit.y;
            eye+=weight*eyeColor(h,side,v,tex[1],data);
            arch+=weight*browDelta(h,side,v,tex[1]);
        }
        float motion=max(v[0].w/.055f,max(abs(v[0].y)*6,abs(v[28].x)*4));
        color.rgb+=smoothstep(0.f,1.f,motion)*(eye.rgb*color.a-eye.a*color.rgb);
        color.rgb=clamp(color.rgb+arch*color.a,0.f,color.a);
    }
    if (v[28].z > 0 && v[2].x == 0) {
        float2 uv = p*.5, patch = uv-v[30].xy;
        float4 prior = tex[3].sample(linearZero,uv);
        if (v[28].y && all(patch>=.5) && all(patch<=v[30].zw-.5))
            prior = tex[4].sample(linearZero,patch+float2(0,(v[28].y-1)*v[30].w));
        color = mix(color,prior,v[28].z);
    }
    float2 q = p-float2(514,704);
    if (v[1].x>0 && all(q>=.5) && all(q<float2(79.5,39.5))) {
        float u = 16*v[1].x;
        float2 a=q+float2(80*floor(u),0), b=q+float2(80*ceil(u),0), d(0,40);
        float4 calm=mix(tex[2].sample(linearZero,a),tex[2].sample(linearZero,b),fract(u));
        float4 smile=mix(tex[2].sample(linearZero,a+d),tex[2].sample(linearZero,b+d),fract(u));
        float4 lips = mix(calm,smile,v[1].y);
        if (v[1].z == 0) color = over(lips,color);
        else color.rgb = lips.rgb*color.a + (1-lips.a)*color.rgb;
    }
    if(v[31].y) color=motionInset(tex[15],color,p*.5,v[31].y,float4(62,290,200,284),float2(188,393));
    return color;
}
inline float4 rightPaint(float2 local, constant float4 *v, array<Image,18> tex) {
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
    sway+=5*v[29].z*smoothstep(520.f,810.f,p.y)*(1-smoothstep(810.f,910.f,p.y))*(1-smoothstep(400.f,630.f,p.x));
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
inline float4 leftPaint(float2 p,constant float4 *v,array<Image,18> tex) {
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
    q.x-=5*v[29].z*smoothstep(520.f,820.f,q.y)*(1-smoothstep(820.f,910.f,q.y))*smoothstep(520.f,720.f,q.x);
    float4 rest=costume(q*.5,v,tex);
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
inline float4 gesturePaint(float2 p,constant float4 *v,array<Image,18> tex, device const EyeData &data) {
    float4 color=facePaint(p,v,tex,data);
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
kernel void stagePaint(device const EyeData &data [[buffer(2)]], array<Image,18> tex [[texture(0)]], texture2d<float,access::write> dst [[texture(18)]],
                       device atomic_uint *status [[buffer(0)]], constant float4 *v [[buffer(1)]],
                       uint2 xy [[thread_position_in_grid]]) {
    float2 local = float2(xy)+.5-float2(288,680);
    int view=int(v[2].x);
    local.y -= v[2].w;
    float2 front=local*2+float2(551.5,1322);
    float4 color;
    if(view==1 || view==2) color=costume(local+float2(282,680),v,tex);
    else if(view==3) color=leftPaint(local*2+float2(470,1322),v,tex);
    else if(view==4) color=rightPaint(local,v,tex);
    else if(view==7) color=costume(front*.5,v,tex);
    else if(view>=5) color=gesturePaint(front,v,tex,data);
    else color=facePaint(front,v,tex,data);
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

// Portrait v1 is an optional, fixed layout. All offsets below are in source
// pixels. Clamp before adding the tile offset, never into the next material.
inline float4 tileSample(Image atlas,int n,float2 q) {
    return atlas.sample(linearZero,float2(n%3*384,n/3*192)+clamp(q,float2(.5),float2(383.5,191.5)));
}
inline float2 lidCenters(Image atlas,int n,float x) {
    return 255*float2(tileSample(atlas,16,float2(x,2*n+.5)).a,
                      tileSample(atlas,16,float2(x,2*n+1.5)).a);
}
inline float4 eyelids(Image atlas, int n, float2 p, float2 center, float2 target, float4 eye) {
    int k=3+3*n;
    float2 y=p.y+center-target;
    float4 upper=tileSample(atlas,k,float2(p.x,y.x));
    float4 lower=tileSample(atlas,k+1,float2(p.x,y.y));
    float height=max(1.f,target.y-target.x);
    float sy=center.x+(p.y-target.x)*max(1.f,center.y-center.x)/height;
    float mask=tileSample(atlas,k+2,float2(p.x,sy)).a;
    return over(upper,over(lower,eye*mask));
}
inline float4 portraitEyes(Image atlas,float2 p,float blink,float2 gaze) {
    float4 under=tileSample(atlas,0,p);
    float4 eye=over(tileSample(atlas,2,p-gaze*float2(7,4)),tileSample(atlas,1,p));
    int n=min(2,int(blink*3));
    float t=blink*3-n;
    float2 a=lidCenters(atlas,n,p.x), b=lidCenters(atlas,n+1,p.x);
    float2 target=mix(a,b,t);
    // Align each upper and lower stroke before dissolving. The iris is
    // translated independently, but the moving aperture clips all highlights.
    float4 lids=mix(eyelids(atlas,n,p,a,target,eye),eyelids(atlas,n+1,p,b,target,eye),t);
    return over(tileSample(atlas,15,p),over(lids,under));
}
inline float4 mouthTile(Image atlas,int n,float2 p) {
    float2 origin=float2(768+(n%4)*96,960+(n/4)*64);
    return atlas.sample(linearZero,origin+clamp(p,float2(.5),float2(95.5,63.5)));
}
inline float4 portraitLips(Image atlas,float2 p,constant float4 *v) {
    // Source lip bounds, not the nominal rectangle center. Rebase every
    // vowel onto the original closed stroke, including the half-pixel phase.
    constexpr float2 span[7]={{47,15},{47,16},{42,28},{52,8},{12,16},{46,16},{22,24}};
    float2 size=0;
    for (int i=0;i<7;i++) size+=span[i]*v[8+i/4][i%4];
    float4 lips=0;
    for (int i=0;i<7;i++) {
        float w=v[8+i/4][i%4];
        if (w<=0) continue;
        float2 center=i==0 ? float2(47.5,32.5) : i==1 ? float2(47.5,33) : float2(42,30);
        lips+=w*mouthTile(atlas,i+1,center+(p-float2(47.5,32.5))*span[i]/size);
    }
    return over(lips,mouthTile(atlas,0,p));
}
inline float4 portraitPaint(Image atlas,float2 uv,float4 base,constant float4 *v,
                            float blink,bool eyes,bool mouth,
                            device atomic_uint *status) {
    float2 eye=uv*2-float2(348,384), lip=uv*2-float2(498,564);
    float4 detail=0;
    if (eyes && all(eye>=0) && all(eye<float2(384,192)))
        // The portrait is sampled at ~0.44x. Integrate narrow lashes
        // over the output footprint instead of aliasing single-pixel ink.
        for (float y=-.55; y<1; y+=1.1)
            for (float x=-.55; x<1; x+=1.1)
                detail+=.25*portraitEyes(atlas,eye+float2(x,y),blink,v[6].xy);
    if (mouth && all(lip>=0) && all(lip<float2(96,64))) {
        float2 edge=min(lip,float2(96,64)-lip);
        float blend=smoothstep(0.f,9.f,min(edge.x,edge.y));
        detail=0;
        for (float y=-.55; y<1; y+=1.1)
            for (float x=-.55; x<1; x+=1.1)
                detail+=.25*blend*portraitLips(atlas,lip+float2(x,y),v);
        if (blend>.99 && detail.a<.94) atomic_fetch_or_explicit(status,2,memory_order_relaxed);
    }
    // Source-atop preserves every published silhouette and hit-test alpha.
    return float4(detail.rgb*base.a+base.rgb*(1-detail.a),base.a);
}

// A single inverse map preserves shared coverage at every internal seam.
// The vertical displacement has |d/dy| <= 18*1.5/135 = .2, so there is no fold.
kernel void floatPaint(Image base [[texture(0)]], Image lid [[texture(1)]], Image vowel [[texture(2)]],
                       Image prior [[texture(4)]], Image atlas [[texture(5)]], Image oldEyes [[texture(6)]],
                       Image arm [[texture(7)]], Image fin [[texture(8)]],
                       texture2d<float,access::write> dst [[texture(3)]],
                       device atomic_uint *status [[buffer(0)]], constant float4 *v [[buffer(1)]],
                       uint2 xy [[thread_position_in_grid]]) {
    float2 q=float2(xy)+.5-float2(288,384+v[0].x);
    float angle=v[0].y*M_PI_F/180;
    float c=cos(angle), s=sin(angle);
    float2 uv=float2(c*q.x+s*q.y,c*q.y-s*q.x)/(.88*v[0].z);
    if (v[1].z) uv.x=-uv.x;
    uv+=float2(271.5,362);
    float2 root=v[2].xy, tip=v[2].zw;
    float weight=smoothstep(0.f,2.f,(uv.x-root.x)/(tip.x-root.x)) *
                 (1-smoothstep(80.f,215.f,abs(uv.y-tip.y)));
    if (!v[10].y) uv.y+=18*v[0].w*weight;
    float2 priorUV=uv;
    float4 color;
    if (v[6].w) {
        color=portraitPaint(atlas,uv,base.sample(linearZero,uv),v,v[1].x,v[7].x!=0,v[7].y!=0,status);
    } else {
        // Restrict following to the interior of each registered iris. The
        // displacement vanishes before the lash and the feathered patch border.
        for (int i=0;i<2;i++) {
            float4 box=v[3+i];
            float2 d=(uv-box.xy)/box.zw-float2(.5,.59);
            uv-=float2(1.8,1.3)*v[6].xy*(1-smoothstep(.045f,.22f,length(d)));
        }
        color=base.sample(linearZero,uv);
        for (int i=0;i<3;i++) {
            bool lip=i==2;
            if (lip ? v[1].y<.14 : !v[1].x) continue;
            float4 box=v[3+i];
            float2 d=uv-box.xy;
            float2 edge=min(d,box.zw-d);
            if (min(edge.x,edge.y)<=0) continue;
            float2 samplePoint=uv;
            if (lip) samplePoint.y+=(d.y-box.w*.5)*(.75-.75*v[1].y);
            float4 detail=lip ? vowel.sample(linearZero,samplePoint) : lid.sample(linearZero,uv);
            if (min(color.a,detail.a)<250./255.) atomic_fetch_or_explicit(status,2,memory_order_relaxed);
            color=mix(color,detail,smoothstep(0.f,lip?4.f:7.f,min(edge.x,edge.y)));
        }
    }
    if (v[6].z>0) {
        float4 old=prior.sample(linearZero,priorUV);
        if (v[7].z) old=portraitPaint(oldEyes,priorUV,old,v,v[7].w,true,v[7].z==2,status);
        color=mix(color,old,v[6].z);
    }
    if(v[10].x) color=motionInset(arm,color,uv,v[10].x,float4(60,230,260,320),float2(182,321));
    if(v[10].y) color=motionInset(fin,color,uv,v[10].y,float4(342,376,200,228),float2(600,0));
    if (v[1].w || !all(isfinite(color)) || any(color.rgb>color.a+.006) ||
        (color.a>0 && (any(xy<2) || xy.x>=574 || xy.y>=766)))
        atomic_fetch_or_explicit(status,1,memory_order_relaxed);
    if (color.a>.95 && any(color.rgb>.1) && xy.x%8==0 && xy.y%8==0)
        atomic_fetch_or_explicit(status+1,xy.y<380?1u:xy.y<560?2u:4u,memory_order_relaxed);
    dst.write(color,xy);
}
