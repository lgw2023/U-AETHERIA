// Only in-memory fault injection against locally registered package bytes.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"

static void coverage(StagePool &pool) {
    auto read=[&](NSString *key) {
        return StagePool::decode(pool.file,pool.start,pool.images[key]);
    };
    if (pool.floating) {
        if (!pool.floating[@"portrait"]) return;
        NSData *src=read(pool.floating[@"portrait"]);
        check(!Coverage::portrait(src),"portrait reference");
        auto reject=[&](int tile,int x,int y,int w,int h,uint8_t a,const char *why) {
            @autoreleasepool {
                NSMutableData *copy=[src mutableCopy];
                auto bytes=static_cast<uint8_t *>(copy.mutableBytes);
                for (int j=0;j<h;j++) for (int i=0;i<w;i++)
                    bytes[4*((tile/3*192+y+j)*1152+tile%3*384+x+i)+3]=a;
                auto issue=Coverage::portrait(copy);
                check(issue && !strcmp(issue,why),"unexpected portrait diagnosis");
            }
        };
        reject(0,0,0,192,192,0,"uncovered aperture");
        reject(1,192,0,192,192,0,"uncovered aperture");
        reject(2,0,0,192,192,0,"aperture order");
        reject(9,192,0,192,192,0,"missing eye stroke");
        reject(14,0,0,1,1,1,"aperture order");
        reject(16,0,0,1,1,255,"lid registration");
        reject(17,46,32,1,1,0,"lip backing");
        for (int k=1;k<=7;k++) reject(17,k%4*96,k/4*64,96,64,0,"missing mouth shape");
    } else {
        NSData *eyes=read(@"eyes"), *mouth=read(@"mouth");
        check(!Coverage::stage(pool.index,eyes,mouth),"layered reference");
        NSMutableData *copy=[eyes mutableCopy];
        memset(copy.mutableBytes,0,416*150*4);
        check(Coverage::stage(pool.index,copy,mouth),"missing gates");
        copy=[eyes mutableCopy];
        memset(static_cast<uint8_t *>(copy.mutableBytes)+416*300*4,0,416*150*4);
        check(Coverage::stage(pool.index,copy,mouth),"missing skin");
        copy=[mouth mutableCopy];
        static_cast<uint8_t *>(copy.mutableBytes)[3]=0;
        check(Coverage::stage(pool.index,eyes,copy),"mouth leak");
        NSMutableDictionary *bad=[pool.index mutableCopy];
        NSMutableArray *optics=[bad[@"optics"] mutableCopy];
        optics[26]=@209;
        bad[@"optics"]=optics;
        check(Coverage::stage(bad,eyes,mouth),"oversized lane");
    }
}

int main(int argc,char **argv) {
    @autoreleasepool {
        check(argc==4,"FaceTests stage portrait donor");
        for (int i=1;i<=3;i++) @autoreleasepool {
            Renderer r;
            r.dev=MTLCreateSystemDefaultDevice();
            r.load(@(argv[i]));
            auto &pool=r.pool;
            check(pool.file && !pool.resident,"lazy pool");
            coverage(pool);
            using F=FaceBinding;
            auto bind=[&](Pose p){ return F::bind(pool.index,p); };
            F base=bind({});
            if (i==1) {
                check(base.eyes==F::layered && base.mouth==F::envelope,"layered");
                check(bind({.face=8}).eyes==F::pupils && bind({.face=4}).eyes==F::fixed,"pupil gate");
                check(bind({.book=1}).mouth==F::baked,"page owns face");
                check(!r.pose({.walk=999},false) && !r.pose({.wave=0,.book=1},false) &&
                      !r.pose({.previousFace=9,.faceBlend=.2},false),"invalid stage channel");
            } else {
                check(base.eyes==(i==2 ? F::aperture : F::donor),"plate eye");
                check(base.mouth==(i==2 ? F::shapes : F::patch),"plate lips");
                auto speech=bind({.face=2,.articulating=true});
                check(speech.eyes==F::fixed && speech.mouth==(i==2 ? F::shapes : F::baked),"expression");
                check(bind({.frameKey=pool.floating[@"tracks"][@"primary"][0][0]}).mouth==F::baked,
                      "clip owns face");
            }
        }
        puts("PASS three bindings, 18 coverage faults and invalid channel combinations");
    }
}
