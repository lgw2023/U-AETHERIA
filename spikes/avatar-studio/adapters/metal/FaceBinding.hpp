#pragma once
// Both archive formats use the same daily expression slots. Motion plates
// own their face unless their adapter explicitly registers a front surface.
struct FaceBinding {
    enum Eyes { fixed, pupils, layered, donor, aperture };
    enum Mouth { baked, envelope, patch, shapes };
    Eyes eyes = fixed;
    Mouth mouth = baked;

    static NSString *atlas(NSDictionary *rig, int slot) {
        return slot ? rig[@"eyeAtlases"][rig[@"faces"][slot]] : rig[@"portrait"];
    }
    static bool closed(NSDictionary *rig, int slot) {
        return rig[@"eyeAtlases"] && slot==[rig[@"lid"] intValue];
    }
    static FaceBinding bind(NSDictionary *index, const Pose &p) {
        NSDictionary *rig=index[@"rig"];
        if ([index[@"adapter"] isEqual:@"float-v1"]) {
            if (!rig || p.frameKey) return {};
            if (rig[@"portrait"]) {
                bool speak=!p.face || p.articulating || p.lips[0]<1;
                return {atlas(rig,p.face) ? aperture : fixed, speak ? shapes : baked};
            }
            return p.face ? FaceBinding{} : FaceBinding{donor,patch};
        }
        if (![index[@"adapter"] isEqual:@"c03-stage-v1"] || p.book>=0) return {};
        if (p.walk>=0 && [index[@"walk"][p.walk][0] intValue]!=5) return {};
        bool track=p.face==1 || p.face==8 || p.face==9;
        return {!p.face ? layered : track ? pupils : fixed, envelope};
    }
};

// Check decoded, premultiplied BGRA before a package can be selected. The
// alpha of the final silhouette cannot reveal missing ink behind a lid.
namespace Coverage {
inline const char *stage(NSDictionary *index, NSData *eyes, NSData *mouth) {
    if (eyes.length!=416*1740*4 || mouth.length!=1360*80*4) return "stage plane";
    auto e=static_cast<const uint8_t *>(eyes.bytes);
    auto m=static_cast<const uint8_t *>(mouth.bytes);
    NSArray *o=index[@"optics"], *columns=index[@"columns"];
    for (int side=0;side<2;side++) {
        auto value=[&](int i) { return [o[24*side+i] doubleValue]; };
        for (int i:{2,3,18,19}) {
            double n=value(i);
            int limit=i==19 ? 80 : i==3 ? 150 : 208;
            if (!(n>=1 && n<=limit && floor(n)==n)) return "optical extent";
        }
        int w=value(2), h=value(3), brow=value(18);
        if (!(value(20)>=0 && value(20)<value(21) && value(21)<brow)) return "brow span";
        bool gate=false, iris=false, upper=false, lower=false;
        for (int x=0;x<w;x++) {
            for (int k=0;k<3;k++) {
                int j=((side*3+k)*208+x)*8;
                if (!([columns[j+1] doubleValue]>[columns[j] doubleValue])) return "inverted lid";
            }
            for (int y=0;y<h;y++) {
                auto q=e+4*(y*416+208*side+x);
                constexpr int tile=4*416*150;
                if (q[1]) {
                    if (!(q[2] && q[tile*2+3]==255 && q[tile*3+3]==255)) return "uncovered eye";
                    gate=true;
                    iris|=q[tile*4+3]>0;
                }
                lower|=q[tile*5+3]>0;
                upper|=q[tile*6+3]>0;
            }
        }
        if (!(gate && iris && upper && lower)) return "incomplete eye";
    }
    // Original lip cells include 253/254 alpha. Use the same 94% floor
    // as the portrait shader, without rewriting any source pixels.
    for (int i=0;i<1360*80;i++) if (m[4*i+3]<240) return "mouth coverage";
    return nullptr;
}

inline const char *portrait(NSData *pixels) {
    if (pixels.length!=1152*1152*4) return "portrait plane";
    auto a=static_cast<const uint8_t *>(pixels.bytes);
    auto alpha=[&](int n,int x,int y) {
        return a[4*((n/3*192+y)*1152+n%3*384+x)+3];
    };
    for (int side=0;side<2;side++) {
        int mass[4]={};
        bool iris=false;
        for (int x=side*192;x<(side+1)*192;x++) {
            for (int k=0;k<4;k++) {
                int top=alpha(16,x,2*k), bottom=alpha(16,x,2*k+1);
                if (!(top<=bottom && bottom<192 && (k<3 || top==bottom))) return "lid registration";
            }
            for (int y=0;y<192;y++) {
                for (int k=0;k<4;k++) {
                    int v=alpha(5+k*3,x,y);
                    mass[k]+=v;
                    if (v>=128) {
                        if (!(alpha(0,x,y)>=128 && alpha(1,x,y)>=128)) return "uncovered aperture";
                        iris|=k==0 && alpha(2,x,y)>0;
                    }
                }
            }
        }
        if (!(iris && mass[0]>mass[1] && mass[1]>mass[2] && mass[2]>0 && !mass[3])) return "aperture order";
        for (int n:{3,4,6,7,9,10,12,13,15}) {
            bool ink=false;
            for (int y=0;y<192 && !ink;y++) for (int x=side*192;x<(side+1)*192;x++)
                ink|=alpha(n,x,y)>0;
            if (!ink) return "missing eye stroke";
        }
    }
    for (int y=9;y<55;y++) for (int x=9;x<87;x++)
        if (alpha(17,x,y)<240) return "lip backing";
    for (int i=1;i<=7;i++) {
        bool ink=false;
        for (int y=0;y<64 && !ink;y++) for (int x=0;x<96;x++)
            ink|=alpha(17,i%4*96+x,i/4*64+y)>0;
        if (!ink) return "missing mouth shape";
    }
    return nullptr;
}
}
