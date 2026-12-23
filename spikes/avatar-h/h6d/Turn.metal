inline float radians(float degrees) { return degrees * (M_PI_F/180.f); }
// weldedPosition is the original signed skin function, compiled as an
// inline helper. Its local offsets are inherited once, before the book pass.
struct HeadUniforms { float4 pose, options; };
struct Surface { float4 pos [[position]]; float2 p; float2 q; };
vertex Surface turnVertex(uint i [[vertex_id]],constant float4 &rect [[buffer(0)]],
                          constant SkinInput &k [[buffer(1)]],constant float2 &canvas [[buffer(2)]],
                          device const short4 *mesh [[buffer(3)]],
                          constant HeadUniforms &h [[buffer(4)]]) {
    float2 p=float2(i%145,i/145)*8;
    Quad base=weldedPosition(i,rect,k,canvas);
    float2 shift=0;
    if(i<145*109) {
        float4 data=float4(mesh[i])/128.f;
        float yaw=radians(clamp(h.pose.x,-12.f,12.f)), pitch=radians(clamp(h.pose.y,-4.f,2.5f));
        float a=sin(yaw)/sin(radians(12.f)), t=abs(a);
        // Reconstruct depth from the common tangent. The quadratic term
        // carries each side's foreshortening residual without a cusp at 0.
        float x=p.x-586, y=p.y-575;
        float z=(data.y-data.x)*.5f/sin(radians(12.f));
        float rz=(data.x+data.y)*.5f-x*(cos(radians(12.f))-1);
        float2 delta=float2(x*(cos(yaw)-1)+(z+(cos(pitch)-1)*data.z+y*sin(pitch))*sin(yaw)+rz*t*t,
                            y*(cos(pitch)-1)-data.z*sin(pitch));
        float crown=1-smoothstep(190.f,300.f,p.y);
        delta.y=mix(delta.y,-47*sin(pitch),crown);
        delta.x-=y*sin(pitch)*sin(yaw)*crown;
        delta.x+=data.w*h.pose.w;
        shift=delta*(1-smoothstep(785.f,848.f,p.y));
    }
    base.pos.xy+=shift/canvas*float2(2,-2);
    return {base.pos,p,p+shift};
}
struct Atlas {
    device const ushort *map;
    device const uchar4 *tiles;
    float4 at(int j,int2 p) const {
        if(any(p<0)||p.x>=1152||p.y>=864)return 0;
        int id=map[j*3888+(p.y>>4)*72+(p.x>>4)];
        if(!id)return 0;
        return float4(tiles[(id-1)*256+(p.y&15)*16+(p.x&15)])/255.f;
    }
    float4 get(int j,float2 p) const {
        int2 q=int2(floor(p));float2 f=fract(p);
        float4 a=mix(at(j,q),at(j,q+int2(1,0)),f.x);
        float4 b=mix(at(j,q+int2(0,1)),at(j,q+1),f.x);
        float4 c=mix(a,b,f.y);
        return float4(linearRGB(c.rgb/max(0.001f,c.a))*c.a,c.a);
    }
};
float4 above(float4 a,float4 b){return a+b*(1-a.a);}
float4 original(texture2d<float> frame,float2 p) {
    return filtered((p+0.5f-float2(75,109))/float2(1000,1427),frame);
}
float4 bodyD(Atlas a,texture2d<float> frame,float2 q){
    if(q.y>=837 && (q.x<435||q.x>491||q.y>=840))return original(frame,q);
    if(q.x>=517 && q.x<658)return a.get(1,clamp(q,float2(517,726),float2(657,836)));
    if(q.y<789)return 0;
    if(q.x>=498 && q.x<676) {
        float x=q.x<517?240+min(q.x-498,18.f):272+min(q.x-658,17.f);
        return a.get(0,float2(x,min(q.y-789,47.f)));
    }
    if(q.x>=354&&q.x<498&&q.y>=809)return a.get(0,min(q-float2(354,809),float2(143,31)));
    if(q.x>=676&&q.x<772&&q.y>=811)return a.get(0,min(q-float2(532,811),float2(239,31)));
    return 0;
}
fragment float4 turnFragment(Surface in [[stage_in]],texture2d<float> frame [[texture(0)]],
                             device const ushort *table [[buffer(0)]],
                             device const uchar4 *colors [[buffer(1)]],
                             constant HeadUniforms &h [[buffer(2)]]) {
    Atlas a={table,colors};
    float2 p=in.p-.5f,q=in.q-.5f;
    float4 c=original(frame,p);
    if(p.y<855 && p.x>210 && p.x<947) {
        float t=abs(sin(radians(h.pose.x)))/sin(radians(12.f));
        bool right=h.pose.x>0;
        float amount=t*(right?h.options.x:1.f);
        if(p.y>=729) {
            float4 cloth=bodyD(a,frame,q);
            float4 hair=a.get(2,p);
            float4 moving=above(hair,cloth);
            // Neck skin is behind the jaw but in front of the back bob.
            float jaw=786-abs(p.x-588)*.55f;
            float edge=1-smoothstep(jaw-3,jaw+3,p.y);
            if(p.x>=517 && p.x<658 && p.y<=jaw+2) {
                float skin=smoothstep(.08f,.26f,c.r-c.b);
                float keep=max(edge,skin*(1-smoothstep(jaw,jaw+2,p.y)));
                hair=mix(hair,c,keep);
            }
            if(q.x>=517 && q.x<658 && q.y<837) {
                float under=smoothstep(jaw-1.f,jaw+1.f,p.y);
                moving=mix(above(hair,cloth),cloth,under);
            }
            float activate=smoothstep(0.f,.09f,t+abs(h.pose.y)*.2f+abs(h.pose.w)*.25f);
            if(q.y>786 && q.y<837 && ((q.x>=498 && q.x<517)||(q.x>=658 && q.x<676)) && cloth.a>.99f) moving=cloth;
            c=mix(c,moving,activate*smoothstep(729.f,745.f,p.y));
        }
        if(t>0 && p.y>=292 && p.y<=781 && p.x>300 && p.x<855) {
            float4 detail=a.get(right?4:3,p);
            float coverage=amount;
            if(p.y>510 && p.y<682 && (p.x<410||p.x>770))
                coverage=smoothstep(.05f,.95f,t);
            c=above(detail*coverage,c);
        }
        if(p.x>727 && p.x<842 && p.y>426 && p.y<558) {
            float4 rest=c;
            float4 beneath=above(a.get(8,p),c);
            float2 root=float2(783,442);
            float2 u=p-root;
            float angle=-h.pose.z;
            u+=turn7(angle,u);
            // Rotate about the ring. The two independent painted faces
            // use the same hanging axis and their own taper and parallax.
            float v=saturate(u.y/96);
            float scale=1+amount*(right?-.35f:.18f);
            u.x=(u.x-17*v-amount*(right?1.f:-5.f)*v)/scale+17*v;
            float4 tag=mix(a.get(5,u+root),a.get(right?7:6,u+root),amount);
            c=above(tag,beneath);
            {
                // Keep opacity intrinsic. Physical overlap follows the
                // faster near lock and does not follow the pendulum.
                float shift=(right?18.f:-4.f)*t*t+h.pose.w;
                float4 strand=a.get(9,p-float2(shift,0));
                if(p.y>429 && p.y<555)c=above(strand,c);
            }
            c=mix(rest,c,smoothstep(0.f,.13f,t+abs(h.pose.z)*10+abs(h.pose.w)*.2f));
        }
    }
    if(h.options.y==0)return c;
    return c.a>=.5f/255 ? float4(encodedRGB(c.rgb/c.a),c.a) : float4(0);
}
