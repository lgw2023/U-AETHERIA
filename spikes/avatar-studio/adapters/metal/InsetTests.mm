// Offline, using two external archives. Does not require a desktop session.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"

static void timing(NSDictionary *chart,bool floating) {
    Motion m{};
    if (floating) {
        m.floating.rig=chart[@"rig"];
        m.floating.hasInsets=true;
    } else {
        m.stage.index=chart;
        m.stage.expression=8;
        m.stage.hold=10;
    }
    Event hand{Input::release,0,Event::tapHand};
    for (int attempt=0;attempt<2;attempt++) {
        Pose p;
        check(m.next(1,hand,p) && p.salute==0,"unpublished salute");
        if (attempt) m.publish(p,1);
    }
    int extrema=0;
    for (int i=1;i<=136;i++) {
        Pose p;
        double t=1+i/60.;
        check(m.next(t,{},p,.5,true,3),"animation cadence");
        check(i==136 ? p.salute<0 : p.salute>=0,"speech overlap and return");
        check(p.open==.5 && p.wave<0 && p.walk<0 && p.book<0,"speech channel");
        check(floating ? p.fin>=0 : p.face>=8 && p.work,"outfit");
        if (p.salute==32) extrema|=1;
        if (p.salute==47) extrema|=2;
        m.publish(p,t);
    }
    check(extrema==3,"both extremes");
    if (floating) {
        Pose walk;
        check(m.next(3.5,{Input::press,0,Event::stroll},walk) &&
              walk.frameKey && walk.fin<0 && walk.salute<0,"stroll owns the silhouette");
        m.publish(walk,3.5);
        Pose front;
        check(m.next(3.6,{Input::press},front) && !front.frameKey && front.fin==0,
              "resume the front loop");
        m.publish(front,3.6);
        m.next(3.7,{Input::release,0,Event::cancelTap},front);
        m.publish(front,3.7);
        m.next(5.99,{},front);
        m.publish(front,5.99);
    }
    m.waveRequested=true;
    // The packet is intentionally absent. Expiry cancels unstarted invitations.
    Pose p;
    m.next(6,{},p);
    check(p.salute<0,"expired invitation");
    double now=wall();
    check(m.accept(@{@"core_epoch":@"00000000000000000000000000000000",
                     @"presentation_generation":@1,@"sequence":@1,
                     @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                     @"expires_at":@(floor(now)+1900),@"style":NSNull.null,@"phase":@"idle",
                     @"invite":@{@"event_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}},now),"invite");
    check(m.next(6.1,{},p) && p.salute==0 && p.wave<0,"independent invitation");
    m.publish(p,6.1);
    m.cancelPulse();
    m.next(6.2,{},p);
    check(p.salute<0,"cancel owned arm");
}

static void exercise(NSString *package,NSString *shader,NSString *dir,bool floating) {
    Renderer r;
    r.dev=MTLCreateSystemDefaultDevice();
    r.load(package);
    check(r.pool.insets && bool(r.pool.floating)==floating,"inset package");
    timing(r.pool.index,floating);
    r.setup(shader);
    int faults=0;
    for (int page=0;page<r.pool.insets.count;page++) @autoreleasepool {
        NSArray *a=r.pool.insets[page];
        NSData *data=StagePool::decode(r.pool.file,r.pool.start,a);
        int w=[a[3] intValue]/4, h=[a[4] intValue]/2;
        for (int k=0;k<8;k++) @autoreleasepool {
            NSMutableData *bad=[data mutableCopy];
            int x=page>=6 ? 70 : floating ? 180 : 172;
            int y=page>=6 ? 170 : floating ? 200 : 140;
            int offset=((k/4*h+y)*w*4+k%4*w+x)*4;
            memset(static_cast<char *>(bad.mutableBytes)+offset,0,4);
            check(!Inset::covered(bad,page,floating),"occlusion fault");
            ++faults;
        }
    }
    auto pixels=[r.dev newBufferWithLength:576*768*4 options:MTLResourceStorageModeShared];
    auto draw=[&](Pose p) {
        check(r.pose(p,false),"inset pose");
        auto cmd=r.encode(false,false);
        auto blit=[cmd blitCommandEncoder];
        [blit copyFromTexture:r.full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
            sourceSize:MTLSizeMake(576,768,1) toBuffer:pixels destinationOffset:0
            destinationBytesPerRow:576*4 destinationBytesPerImage:576*768*4];
        [blit endEncoding]; [cmd commit]; [cmd waitUntilCompleted];
        auto status=static_cast<uint32_t *>(r.status.contents);
        check(cmd.status==MTLCommandBufferStatusCompleted && !status[0] && status[1]==7,"inset GPU");
        return [NSData dataWithBytes:pixels.contents length:pixels.length];
    };
    Pose invalid;
    invalid.salute=48;
    check(!r.pose(invalid,false),"arm limit");
    invalid.salute=0;
    if (floating) invalid.frameKey=r.pool.floating[@"faces"][0];
    check(!r.pose(invalid,false),"clip or daily arm");
    const int count=floating ? 80 : 48;
    NSMutableSet *seen=[NSMutableSet set];
    for (int i=0;i<count;i++) @autoreleasepool {
        Pose p;
        p.work=!floating;
        p.face=floating ? 0 : 8;
        if (i<48) p.salute=i;
        else p.fin=i-48;
        NSData *data=draw(p);
        NSString *file=[NSString stringWithFormat:@"%@/%@-%02d.bgra",dir,
                        floating ? i<48 ? @"arm" : @"fin" : @"work",i<48 ? i : i-48];
        check([data writeToFile:file atomically:YES],"capture");
        [seen addObject:data];
        if (i>=48) continue;
        p.face=floating ? i%8 : 8+i%3;
        p.previousFace=floating ? (i+3)%8 : 8+(i+1)%3;
        p.faceBlend=.45;
        if (floating) p.fin=i%32;
        p.blink=.4;
        p.open=.5;
        p.articulating=true;
        p.lips={0,0,0,1};
        NSData *both=draw(p);
        p.fin=p.salute=-1;
        NSData *plain=draw(p);
        check(![both isEqual:plain],"missing motion");
        // Exact same eye and lip bytes with or without the arm.
        for(int y=floating ? 250 : 286;y<(floating ? 336 : 400);y++) {
            int offset=(576*y+218)*4;
            check(!memcmp(static_cast<const char *>(both.bytes)+offset,
                          static_cast<const char *>(plain.bytes)+offset,140*4),"face interference");
        }
    }
    check(seen.count==count && r.pool.peak<=24<<20,"unique keys and budget");
    printf("PASS keys=%d occlusion=%d peak=%zu\n",count,faults,r.pool.peak);
}

int main(int argc,char **argv) {
    @autoreleasepool {
        if (argc==2) {
            Renderer r;
            r.load(@(argv[1]));
            return 0;
        }
        check(argc==5,"InsetTests float work shader directory");
        exercise(@(argv[1]),@(argv[3]),@(argv[4]),true);
        exercise(@(argv[2]),@(argv[3]),@(argv[4]),false);
    }
}
