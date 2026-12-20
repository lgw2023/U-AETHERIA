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
        auto inject=[&](NSString *key) {
            NSData *src=read(key);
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
        };
        inject(pool.floating[@"portrait"]);
        for (NSString *key in [pool.floating[@"eyeAtlases"] allValues]) @autoreleasepool {
            inject(key);
        }
        printf("PASS %lu portrait coverage faults\n",14*(1+[pool.floating[@"eyeAtlases"] count]));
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

// Exercise published and abandoned samples on the same clock for each rig.
static void interaction(StagePool &pool) {
    auto bind=[&](Motion &m) {
        if (pool.floating) m.floating.rig=pool.floating;
        else m.stage.index=pool.index;
    };
    Motion follow{};
    bind(follow);
    double previous=0;
    for (int i=0;i<=120;i++) {
        Pose p;
        double t=i/60.;
        Event event=i==0 ? Event{Input::move,.75,Event::normal,.9} : Event{};
        if (!follow.next(t,event,p)) continue;
        if (i==50) check(p.dy>.85 && p.g>.7 && p.focus==1,"pointer follow");
        if (i==86) check(p.focus>.4 && p.focus<.6 && p.dy<.89,"two-axis release");
        if (i>=65) check(abs(p.dy-previous)<.1,"vertical discontinuity");
        previous=p.dy;
        follow.publish(p,t);
    }
    check(follow.attention.phase==Attention::idle && !follow.shown.focus,"return to idle");
    for (auto action:{Event::read,Event::closeBook,Event::stroll}) {
        Motion motion{};
        bind(motion);
        Pose p;
        motion.next(0,{Input::press,0,action},p);
        motion.publish(p,0);
        motion.next(.05,{Input::release},p);
        motion.publish(p,.05);
        int page=p.book;
        for (int i=1;i<=6;i++) {
            double t=.05+.04*i;
            motion.next(t,{},p,.8,true,i);
            check(p.open==.8 && !p.frameKey && p.book<0 && p.walk<0 && !p.travel,"interrupt");
            motion.publish(p,t);
        }
        motion.next(.31,{},p,.6,true,2);
        check(motion.shown.open==.8,"unpublished sample");
        motion.next(.34,{},p);
        check(!p.open && !p.viseme && p.lips[0]==1 && !p.frameKey && !p.travel,"stop");
        if (!pool.floating && action!=Event::stroll)
            check(page>=0 && p.book==page && p.work==(action==Event::closeBook),"resume held page");
        motion.publish(p,.34);
        if (pool.floating) {
            motion.next(.6,{Input::press,0,action},p);
            check(p.frameKey && !motion.nextFloat.cursor,"explicit restart");
        }
    }
    Motion voice{};
    bind(voice);
    double now=wall();
    NSDictionary *packet=@{@"core_epoch":@"00000000000000000000000000000000",
        @"presentation_generation":@1,@"sequence":@1,@"expires_at":@(floor(now)+1900),
        @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        @"phase":@"speaking",@"style":NSNull.null,@"invite":NSNull.null};
    check(voice.accept(packet,now),"live command");
    Pose p;
    voice.next(0,{},p,.8,true,3);
    check(!voice.voicedCommand,"unpublished speech");
    voice.publish(p,0);
    for (int i=1;i<=10;i++) {
        voice.next(i*.025,{},p);
        check(!p.open && p.lips[0]==1,"stale procedural mouth");
        voice.publish(p,i*.025);
    }
    NSMutableDictionary *other=[packet mutableCopy];
    other[@"sequence"]=@2;
    other[@"command_id"]=@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    check(voice.accept(other,now),"replace speech");
    voice.next(.3,{},p,.65,true,4);
    check(p.open==.65,"fresh speech");
    if (pool.floating[@"portrait"]) {
        voice.publish(p,.3);
        voice.next(.4,{},p,.9,true,2,1);
        voice.publish(p,.4);
        voice.next(.41,{},p,.9,true,6,3);
        check(!p.lips[2] && p.lips[6]>0 && voice.floating.speechRevision==1,
              "no blend across replacement, no unpublished revision");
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
            interaction(pool);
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
                check(speech.eyes==(pool.floating[@"eyeAtlases"] ? F::aperture : F::fixed) && speech.mouth==(i==2 ? F::shapes : F::baked),"expression");
                check(bind({.frameKey=pool.floating[@"tracks"][@"primary"][0][0]}).mouth==F::baked,
                      "clip owns face");
            }
        }
        puts("PASS three bindings, coverage faults, gaze release, interrupt, resume and rebind");
    }
}
