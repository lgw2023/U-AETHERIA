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
            [cmd commit];
            [cmd waitUntilCompleted];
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
        check(r.pool.peak<=StagePool::budget && r.pool.misses>=13,"cache");
        printf("peak=%zu misses=%zu maxMS=%.3f\n",r.pool.peak,r.pool.misses,r.pool.worstMS);
    }
}
