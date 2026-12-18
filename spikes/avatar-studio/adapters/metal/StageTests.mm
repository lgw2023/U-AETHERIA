// Run with a locally prepared archive. Never reads a desktop or installs a pet.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"

int main(int argc, char **argv) {
    @autoreleasepool {
        check(argc == 3, "StageTests archive Audit.metal");
        Renderer r;
        r.dev = MTLCreateSystemDefaultDevice();
        r.load(@(argv[1]));
        check(r.pool.file && !r.pool.resident, "lazy");
        r.setup(@(argv[2]));
        auto render = [&](Pose p, bool fault=false) {
            check(r.pose(p,false), "pose");
            auto cmd = r.encode(false,fault);
            Buffer dst = nil;
            if (getenv("STAGE_FRAMES")) {
                dst = [r.dev newBufferWithLength:r.w*r.h*4 options:MTLResourceStorageModeShared];
                auto blit = [cmd blitCommandEncoder];
                [blit copyFromTexture:r.full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                    sourceSize:MTLSizeMake(r.w,r.h,1) toBuffer:dst destinationOffset:0
                    destinationBytesPerRow:r.w*4 destinationBytesPerImage:r.w*r.h*4];
                [blit endEncoding];
            }
            [cmd commit];
            [cmd waitUntilCompleted];
            if (dst && !fault) {
                NSString *path = [NSString stringWithFormat:@"%s/%d-%d-%d-%d-%d.bgra",getenv("STAGE_FRAMES"),
                    p.face,p.blink,int(p.open*100),p.walk,p.book>=0 ? 100+100*p.work+p.book : p.wave];
                check([[NSData dataWithBytes:dst.contents length:dst.length] writeToFile:path atomically:YES],"frame");
            }
            auto status = (unsigned *)r.status.contents;
            check(cmd.status == MTLCommandBufferStatusCompleted && (fault ? status[0] != 0 :
                  !status[0] && status[1] == r.expectedMask), "stage status");
        };
        for (int i=0;i<11;i++) render(Pose{.face=i});
        render({},true);
        StageMotion m;
        m.blinkAt = 3;
        for (int i=0;i<4;i++) {
            Pose p;
            m.step(p,3+.071*i,{},nil,false);
            check(p.blink == (i==1 || i==2 ? 2 : 1), "blink");
            render(p);
        }
        Pose p;
        m.step(p,5,{},@{@"phase":@"speaking"},false);
        m.step(p,5.1,{},@{@"phase":@"speaking"},false);
        check(p.open>.1,"aperture");
        render(p);
        for (int i=0;i<(int)[r.pool.index[@"wave"] count];i++) @autoreleasepool { render(Pose{.wave=i}); }
        for (int i=0;i<(int)[r.pool.index[@"walk"] count];i++) @autoreleasepool { render(Pose{.walk=i}); }
        m.index = r.pool.index;
        m.nextWalk = 6;
        m.act(p,6,{},false,false);
        check(p.walk==0,"start walk");
        Pose held;
        m.act(held,6.05,{Input::touch},false,false);
        check(held.walk<0,"pause");
        m.act(held,7,{},false,false);
        check(held.walk==1,"resume");
        auto greet = [](StageMotion &state, double now) {
            int count = int([state.index[@"wave"] count]);
            for (int i=0;i<=count;i++) {
                Pose frame;
                state.act(frame,now,{},false,i==0);
                check(frame.book<0 && frame.walk<0 && !frame.travel &&
                      frame.wave==(i<count ? i : -1),"visible greeting");
                now += .04;
            }
            Pose next;
            state.act(next,now,{},false,false);
            return next;
        };
        check(greet(m,7.1).walk==2,"resume after invitation");
        StageMotion clicks;
        clicks.index = r.pool.index;
        for (int i=0;i<11;i++) {
            Pose single;
            clicks.step(single,1+i*.02,{Input::press},nil,false);
            check(single.wave<0 && single.face==(i+1)%11,"delayed single clicks");
        }
        Pose twice;
        clicks.step(twice,3,{Input::press,0,Event::wave},nil,false);
        check(twice.wave==0,"double click");
        for (bool work : {false,true}) {
            StageMotion reader;
            reader.index = r.pool.index;
            double now = 1;
            for (int i=0;i<(work ? 14 : 32);i++) @autoreleasepool {
                Pose page;
                reader.act(page,now,i ? Event{} : Event{Input::press,0,work ? Event::closeBook : Event::read},false,false);
                check(page.book==i && page.work==work && reader.pageEnd>now,"book clock");
                render(page);
                now = reader.pageEnd;
            }
            StageMotion paused = reader;
            Pose resumed = greet(paused,now-.001);
            check(resumed.book==(work ? 13 : 31) && resumed.work==work &&
                  paused.pageEnd>now,"resume page after invitation");
            Pose rest;
            reader.act(rest,now,{},false,false);
            check(rest.book<0 && rest.face==(work ? 8 : 0),"book end");
        }
        check(r.pool.peak<=StagePool::budget && r.pool.misses>=13,"cache");
        printf("peak=%zu misses=%zu maxMS=%.3f\n",r.pool.peak,r.pool.misses,r.pool.worstMS);
    }
}
