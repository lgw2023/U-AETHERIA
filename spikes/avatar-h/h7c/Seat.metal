#include <metal_stdlib>
using namespace metal;

// Layout is in points on the registration gauge. Storage is 4/3 as large.
struct U { float4 screen, sway, pose, contact; };
struct V { float4 clip [[position]]; float2 p; int id [[flat]]; };
constant int order[] = {0,3,11,1,2,4,15,12,8,7,9,13,5,14,6,10};

vertex V actor(uint v [[vertex_id]],uint i [[instance_id]],constant U &u [[buffer(0)]],
               device const int4 *meta [[buffer(1)]]) {
    int j=order[i];
    float sit=u.pose.x, read=u.pose.y, rest=u.pose.z, t=u.pose.w;
    float fold=max(0.f,-u.contact.w);
    bool lift=sit<.78f;
    bool on=true;
    if(j==3||j==4)on=!lift;
    if(j==11||j==12||j==15)on=lift;
    if(j==8)on=!lift&&(read<.26f||fold>0)&&rest<.39f;
    if(j==7||j==5||j==6)on=read>=.26f||fold>0;
    if(j==9||j==10)on=rest>=.39f;
    if(j==14)on=read>=.26f && t>204 && t<960;
    if(u.contact.w>0)on=j<3;
    float2 uv=float2(float(v/2)/32.f,v&1);
    float4 rect=float4(-100,0,850,1560);
    if(j<13||j==15) {
        float pad=j==10 ? 260.f : j>=11 ? 270.f : j>=5 ? 155.f : 12.f;
        rect=float4(meta[12*min(j,13)])*.75f+float4(-pad,-pad,2*pad,2*pad);
    }
    float2 p=rect.xy+uv*rect.zw;
    if(j==14)p=float2(210,532)+uv*float2(210,86);
    if(!on)p=0;
    float2 pos=(p-float2(300,780))*(u.screen.z/.75f)*float2(2,-2)/u.screen.xy;
    return {float4(pos,0,1),p,j};
}

struct Sheet {
    device const int4 *info;
    device const ushort *map;
    texture2d<float,access::read> bank;
    float4 texel(int4 d,int2 p) const {
        if(any(p<0)||any(p>=d.yz))return 0;
        int k=map[d.x+(p.y>>4)*d.w+(p.x>>4)]-1;
        if(k<0)return 0;
        float4 c=bank.read(uint2(int2(k&63,k>>6)*16+(p&15)));
        return float4(min(c.rgb*c.rgb,c.aaa),c.a);
    }
    float4 linear(int n,float2 uv) const {
        int4 d=info[n];
        float2 p=uv*float2(d.yz)-.5f;
        int2 q=int2(floor(p));
        float2 f=fract(p);
        return mix(mix(texel(d,q),texel(d,q+int2(1,0)),f.x),
                   mix(texel(d,q+int2(0,1)),texel(d,q+1),f.x),f.y);
    }
    float4 sample(float2 p,float scale) const {
        float4 r=float4(info[-1]);
        float2 uv=(p/.75f-r.xy)/r.zw;
        if(any(uv<0)||any(uv>1))return 0;
        float lod=clamp(-log2(scale),0.f,9.f);
        int n=int(lod);
        return mix(linear(n,uv),linear(n+1,uv),fract(lod));
    }
};

// Tip, paper and returning grip all run on the reversible Reader clock.
float2 corner(float t) {
    float pull=smoothstep(204.f,709.f,t);
    float land=smoothstep(617.738f,958.f,t);
    return float2(388-64*pull-83*land,
                  580-24*sin(2.35f*pull)+15*land+5*land*land);
}

float4 paper(Sheet leaf,float2 q,float t,float scale) {
    float2 tip=corner(t);
    float roll=smoothstep(612.f,836.f,t);
    float lift=smoothstep(204.f,356.f,t)*(1-smoothstep(822.f,960.f,t));
    // The gutter stays seated. The leading edge bows before the corner
    // falls left. Inverse projection avoids subpixel slivers at both ends.
    float lip=601-.254f*abs(q.x-316);
    float bell=sin(M_PI_F*roll);
    float left=min(314.f,tip.x)-14*bell;
    float right=max(318.f,tip.x+3)+17*bell;
    float f=saturate((q.x-left)/(right-left));
    float arch=sin(M_PI_F*f);
    float edge=mix(598.f,tip.y,roll);
    float top=mix(edge,mix(tip.y,597.f,roll),f)-(7+5*bell)*arch;
    top+=5*sin(2*M_PI_F*f)*bell;
    top=max(top, mix(554.f,592.f,(1-smoothstep(297.f,320.f,q.x)))-
                 32*(1-smoothstep(254.f,293.f,q.x)));
    float v=saturate((q.y-top)/max(5.f,lip+2-top));
    float rim=min(q.x-left,right-q.x);
    float alpha=lift*smoothstep(-.3f,1.85f,rim-3*v*v)*smoothstep(-1.f,1.3f,q.y-top)
        *smoothstep(0.f,2.8f,lip+1-q.y);
    if(alpha<=0)return 0;
    float2 uv=float2(.04f+.92f*f,.095f+.78f*saturate(v));
    float4 c=leaf.sample(uv*120,scale*.45f);
    c.rgb*=mix(float3(.81f,.68f,.55f),float3(1),smoothstep(0.f,2.5f,q.y-top));
    c.rgb*=.97f+.09f*arch-.19f*v*v-.16f*bell*(1-f);
    return c*alpha;
}

fragment float4 paint(V v [[stage_in]],constant U &u [[buffer(0)]],
    device const int4 *meta [[buffer(1)]],texture2d<float> rig [[texture(0)]],
    texture2d<float,access::read> bank [[texture(1)]],sampler s [[sampler(0)]]) {
    int j=v.id;
    float2 p=v.p;
    float sit=u.pose.x, read=u.pose.y, rest=u.pose.z, t=u.pose.w;
    float fold=max(0.f,-u.contact.w);
    float scale=u.screen.z;
    float breath=-1.65f*u.sway.y;
    float2 sway=float2(u.sway.x*.75f*(1-u.contact.y),breath);
    float descent=smoothstep(.36f,1.f,sit);
    float2 root=mix(float2(-36,-34),float2(19,35),smoothstep(0.f,.45f,sit));
    root+=float2(-94,125)*descent;
    float2 seat=float2(0,-145*(1-descent));
    float2 lean=float2(-99,-164)*(1-rest)+float2(-10,-18)*(1-u.contact.x);
    if(j==13) {
        // The neck follows the gaze without switching the seated body pose.
        read*=1-smoothstep(0.f,1.f,fold);
        float2 neck=mix(float2(351,346)+root,float2(275,502)+seat,smoothstep(.65f,.87f,sit));
        neck+=float2(-4,4)*read+float2(99,164)*rest+float2(5,10)*u.contact.x-float2(10,18)*(1-u.contact.x)*rest;
        float roll=mix(-6.4f,-2.f,read)+17.f*rest;
        float a=roll*M_PI_F/180;
        float2 d=(p-neck-sway)/(.75f*1.02f);
        float2 q=float2(405,412.5f)+float2(dot(d,float2(cos(a),sin(a))),dot(d,float2(-sin(a),cos(a))));
        float2 uv=(q-float2(208,32))/float2(384,460.8f);
        float4 c=rig.sample(s,uv,level(log2(1.25f/(1.02f*scale))));
        float side=smoothstep(30.f,76.f,abs(q.x-405));
        float start=mix(399.f,416.f,side);
        float clipHair=1-smoothstep(66.f,98.f,abs(q.x-405))*smoothstep(383.f,406.f,q.y);
        return c*clipHair*(1-smoothstep(start,start+15,q.y));
    }
    device const ushort *map=(device const ushort*)(meta+19*12);
    if(j==14) {
        Sheet leaf={meta+18*12+1,map,bank};
        return paper(leaf,p-sway*(1-smoothstep(590.f,840.f,p.y)),t,scale);
    }
    Sheet atlas={meta+min(13,j)*12+1,map,bank};
    if(j==0||j==2)return atlas.sample(p,scale);
    if(j==1){
        float4 c=atlas.sample(p,scale);
        float load=smoothstep(.77f,.99f,sit);
        float2 r=(p-float2(250,1008))/float2(129,30);
        c.rgb*=1-load*(.36f+.035f*u.sway.y)*(1-smoothstep(.32f,1.f,length(r)));
        return c;
    }
    if(j==11||j==12||j==15) {
        float leg=smoothstep(705.f+root.y,1240.f,p.y);
        float2 hip=mix(root,float2(74,-18+162*descent),smoothstep(380.f,745.f,p.y-root.y));
        float2 foot=mix(float2(10,0),float2(97,0),smoothstep(.02f,.42f,sit));
        float2 shift=mix(hip,foot,leg);
        // Stagger the two unloaded feet before the support transfer.
        float far=j==15 ? 1.f : 0.f;
        float step=smoothstep(.02f+.19f*far,.21f+.19f*far,sit);
        shift+=smoothstep(964.f,1220.f,p.y)*float2(mix(10.f,97.f-3*far,step)-foot.x,-16*sin(M_PI_F*step));
        float bend=smoothstep(.48f,.8f,sit);
        float reach=smoothstep(380.f,610.f,p.x)*smoothstep(508.f,677.f,p.y)*(1-smoothstep(805.f,948.f,p.y));
        shift+=float2(-119,78)*reach*bend;
        if(j==11)shift.x+=u.sway.z*smoothstep(620.f,1080.f,p.y);
        return atlas.sample(p-shift-sway*(1-leg),scale);
    }
    if(j==3||j==4) {
        // The left sleeve tip of S2 is behind the lap at rest.
        if(rest>0 && p.y<915 && p.x<206 && j==4){
            float edge=mix(183.f,126.f,smoothstep(845.f,911.f,p.y));
            if(p.x<edge)return 0;
        }
        float2 q=p-seat*(1-smoothstep(850.f,1220.f,p.y));
        if(j==3)q.x-=u.sway.z*smoothstep(896.f,1250.f,p.y);
        return atlas.sample(q,scale);
    }
    float2 q=p-sway*(1-smoothstep(590.f,840.f,p.y));
    if(j==8) {
        q-=seat;
        if(fold>0 && q.y>=760.f)return 0;
        q-=float2(89,146)*rest*(1-smoothstep(566.f,897.f,p.y));
        float edge=smoothstep(38.f,69.f,abs(q.x-270.f));
        float opacity=fold>0?smoothstep(0.f,.13f,fold):1.f;
        return atlas.sample(q,scale)*smoothstep(490.f+edge*13,494.f+edge*13,q.y)*opacity;
    }
    if(j==9||j==10) {
        q=p-sway-lean*(1-smoothstep(670.f,922.f,p.y));
        if(j==10) {
            // Tip the wrist away with the first head lift, then lower the
            // elbow and foreshorten the forearm toward the lap.
            float drop=u.contact.z;
            float2 elbow=float2(413,882)-float2(62,130)*drop;
            float2 wrist=mix(float2(413,664),float2(432,878),drop);
            wrist.x+=64*sin(drop*M_PI_F);
            float2 axis=wrist-elbow;
            float len=length(axis);
            float2 up=axis/len;
            float2 d=p-sway-wrist;
            float along=dot(d,up);
            float2 arm=float2(dot(d,float2(-up.y,up.x)),-along);
            // Compress only the sleeve. Keep the palm rigid as the fingers relax.
            arm.y+=min(max(arm.y,0.f),len)*(218.f/len-1);
            float a=drop*(.82f-1.30f*smoothstep(.46f,.94f,drop))*smoothstep(0.f,40.f,along);
            q=float2(413,664)+float2(dot(arm,float2(cos(a),sin(a))),
                                      dot(arm,float2(-sin(a),cos(a))));
        }
        float4 painted=atlas.sample(q,scale);
        if(j==10 && u.contact.z>0) {
            painted*=1-smoothstep(894.f,903.f,q.y)*smoothstep(0.f,.12f,u.contact.z);
        }
        if(j==9 && q.y>630 && q.y<894 && q.x>345 && q.x<465) {
            // A concealed upper sleeve connects the shoulder to the supporting
            // elbow. The palm can now rotate away without exposing the cutout.
            float h=clamp((q.y-647.f)/240.f,0.f,1.f);
            float center=mix(396.f,415.f,h);
            float radius=mix(31.f,42.f,smoothstep(0.f,.45f,h));
            float mask=(1-smoothstep(radius-4,radius,abs(q.x-center)))*
                smoothstep(635.f,659.f,q.y)*(1-smoothstep(849.f,893.f,q.y));
            Sheet lining={meta+8*12+1,map,bank};
            float2 uv=float2(mix(373.f,384.f,h)+.56f*(q.x-center),mix(623.f,797.f,h));
            float4 arm=lining.sample(uv,scale);
            arm.rgb*=.79f;
            mask*=(1-smoothstep(.05f,.54f,u.contact.z))*
                   (1-smoothstep(850.f,890.f,q.y)*smoothstep(0.f,.2f,u.contact.z));
            painted+=arm*(mask*(1-painted.a));
        }
        if(j==9 && u.contact.z>0 && p.x>276 && p.x<462 && p.y>555 && p.y<923) {
            // The elbow moves off the original cutout. Carry the hidden
            // sleeve from the moving shoulder all the way to that pivot.
            float drop=u.contact.z;
            float2 shoulder=float2(394,675)+lean;
            float2 elbow=float2(413,882)-float2(62,130)*drop;
            float2 d=p-sway-shoulder;
            float h=saturate(dot(d,elbow-shoulder)/dot(elbow-shoulder,elbow-shoulder));
            float2 offset=d-(elbow-shoulder)*h;
            float radius=mix(33.f,37.f,h);
            float mask=(1-smoothstep(radius-4,radius,length(offset)))*
                smoothstep(.01f,.22f,drop)*(1-smoothstep(2.f,16.f,offset.y));
            Sheet lining={meta+8*12+1,map,bank};
            float2 uv=float2(mix(369.f,383.f,h)+.58f*offset.x,mix(650.f,773.f,h));
            float4 sleeve=lining.sample(uv,scale);
            sleeve.rgb*=.82f;
            painted+=sleeve*(mask*(1-painted.a));
        }
        return painted;
    }
    // The forearms carry the book, with the elbows as pivots.
    float hold=(1-read)*smoothstep(508.f,640.f,q.y)*(1-smoothstep(690.f,849.f,q.y));
    q.x=308.f+(q.x-308.f)*(1+.28f*hold);
    q.y-=52*hold;
    if(j==7) {
        if(fold>0) {
            float waist=smoothstep(698.f,740.f,q.y)*smoothstep(177.f,205.f,q.x);
            float torso=mix(1.f,waist,smoothstep(0.f,.13f,fold));
            return atlas.sample(q,scale)*torso*smoothstep(490.f,494.f,q.y);
        }
        // The supporting hand also touches the old bodice cut. Its filtered
        // fringe must not remain behind the lifted wrist.
        if(t>12 && t<966 && q.x>399 && q.y>625 && q.y<690)return 0;
        float edge=smoothstep(38.f,69.f,abs(q.x-270.f));
        return atlas.sample(q,scale)*smoothstep(490.f+edge*13,494.f+edge*13,q.y);
    }
    if(fold>0) {
        // Inverse hinge about the moving spine. Keep the elbows seated.
        float2 r=q/.75f;
        float k=smoothstep(.06f,.78f,fold);
        float handoff=smoothstep(.74f,.80f,fold);
        float grip=smoothstep(.255f,.325f,fold);
        if(j==6) {
            float2 release=float2(-57,70)*smoothstep(.16f,.39f,fold);
            return atlas.sample((r-release)*.75f,scale)*(1-grip);
        }
        float spine=mix(407.f,286.f,k);
        float side=r.x-spine;
        float width=side<0 ? mix(1.f,.045f,k) : mix(1.f,1.176f,k);
        float2 src=float2(407.f+side/width,836.f+(r.y-836.f-39.f*k)/(1+.26f*k));
        float4 moving=atlas.sample(src*.75f,scale);
        float replace=smoothstep(.12f,.26f,fold);
        // The clean board behind the original grip lives in Seat layer 15.
        if(src.x>462 && src.y>839 && src.y<929) {
            Sheet cover={meta+15*12+1,map,bank};
            moving=mix(moving,cover.sample(src*.75f,scale),replace);
        }
        float lower=950.f-.21f*abs(src.x-410);
        float right=550.f-.19f*(src.y-780);
        float border=min(min(src.x-290.f,right-src.x),lower-src.y);
        float board=smoothstep(-2.f,2.f,border);
        // Fill the hand cut only on the blank left board.
        if(src.x<355 && src.y>824 && src.y<920 && border>0) {
            float4 cloth=atlas.sample(float2(357+fract(src.x/16)*11,src.y)*.75f,scale);
            moving=mix(moving,cloth,replace*smoothstep(0.f,6.f,border));
        }
        float outer=1-smoothstep(.11f,.31f,fold);
        return moving*mix(outer,1-handoff,board);
    }
    if(t<=12 || t>=966)return atlas.sample(q,scale);
    float raised=smoothstep(12.f,204.f,t)*(1-smoothstep(736.f,966.f,t));
    float pose=smoothstep(32.f,59.f,t)*(1-smoothstep(915.f,939.f,t));
    if(j==5) {
        if(q.x<345 || q.y<628 || q.y>=711)return atlas.sample(q,scale);
        Sheet cover={meta+15*12+1,map,bank};
        float4 base=cover.sample(q,scale);
        // Continue the cover down to the gold bevel. Leave the outer
        // silhouette clear until it meets the rising cuff.
        float border=405.f-.16f*(q.y-628);
        float cuff=679+1.05f*(q.x-395);
        if(q.x>border-1 && q.y<cuff+3) {
            base*=1-smoothstep(border-1,border+1,q.x);
        }
        if(q.y>cuff-3 && q.x>395) {
            float4 sleeve=atlas.sample(float2(q.x, max(q.y,701.f)),scale);
            base=mix(base,sleeve,smoothstep(cuff-3,cuff+2,q.y));
        }
        if(q.x<375 && q.y>679) {
            float4 original=atlas.sample(q,scale);
            base=mix(base,original,smoothstep(680.f,686.f,q.y));
        }
        return base;
    }
    Sheet support={meta+14*12+1,map,bank};
    float4 grip=support.sample(q+float2(0,raised*51),scale);
    if(pose<=0)return grip;
    float release=smoothstep(617.738f,686.f,t);
    float2 tip=mix(float2(366,634),corner(min(t,617.738f)),raised);
    tip+=float2(17,-3)*release*raised;
    // Turn about the pinch point. Steer the lower forearm back into the cuff.
    float2 d=q-tip;
    float a=.735f-atan2(388.f-tip.x,78.f);
    float2 rotated=float2(dot(d,float2(cos(a),sin(a))),dot(d,float2(-sin(a),cos(a))));
    float2 wrist=tip+float2(56*cos(a)-61*sin(a),56*sin(a)+61*cos(a));
    float2 cuff=float2(56+q.x-mix(wrist.x,384.f,smoothstep(wrist.y,706.f,q.y)),
                       61+43*(q.y-wrist.y)/max(15.f,706.f-wrist.y));
    float2 local=mix(rotated,cuff,smoothstep(wrist.y-18,wrist.y+13,q.y))+float2(12,20);
    Sheet pinch={meta+16*12+1,map,bank};
    Sheet open={meta+17*12+1,map,bank};
    float4 hand=mix(pinch.sample(local,scale),open.sample(local,scale),release);
    float4 result=mix(grip,hand,pose);
    // Suppress the transparent edge noise of the filtered patch only.
    result*=smoothstep(.015f,.065f,result.a);
    return result*(1-smoothstep(691.f,709.f,q.y));
}
