// Local only. Use the production Metal pipeline and the published BGRA format.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"

int main(int argc, char **argv) {
    @autoreleasepool {
        check(argc==4,"FloatTests package shader existing-directory");
        Renderer r;
        r.dev=MTLCreateSystemDefaultDevice();
        r.load(@(argv[1]));
        auto rig=r.pool.floating;
        check(rig && !r.pool.resident,"lazy float archive");
        r.setup(@(argv[2]));
        int count=0;
        auto draw=[&](Pose p, NSString *label=nil, bool fault=false) {
            @autoreleasepool {
                check(r.pose(p,false),"pose");
                auto cmd=r.encode(false,fault);
                Buffer buf=nil;
                if (label) {
                    buf=[r.dev newBufferWithLength:r.w*r.h*4 options:MTLResourceStorageModeShared];
                    auto b=[cmd blitCommandEncoder];
                    [b copyFromTexture:r.full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                        sourceSize:MTLSizeMake(r.w,r.h,1) toBuffer:buf destinationOffset:0
                        destinationBytesPerRow:r.w*4 destinationBytesPerImage:r.w*r.h*4];
                    [b endEncoding];
                }
                [cmd commit];
                [cmd waitUntilCompleted];
                unsigned *bits=(unsigned *)r.status.contents;
                check(cmd.status==MTLCommandBufferStatusCompleted && bits[1]==7 &&
                      bits[0]==unsigned(fault),"GPU audit");
                if (label) {
                    NSString *file=[NSString stringWithFormat:@"%s/%@.bgra",argv[3],label];
                    check([[NSData dataWithBytes:buf.contents length:buf.length] writeToFile:file atomically:YES],"BGRA");
                    printf("%s face=%d y=%.2f roll=%.2f scale=%.3f flex=%.2f blink=%.0f mouth=%.2f\n",
                        label.UTF8String,p.face,p.floating.x,p.floating.y,p.floating.z,p.floating.w,p.blink,p.open);
                }
                if (!fault) ++count;
            }
        };
        draw({},@"neutral");
        draw({},nil,true);
        check(!r.pose({.face=8},false) && !r.pose({.floating={0,6,1,0}},false),"reject range");
        for (int i=0;i<8;i++) {
            draw({.face=i},[NSString stringWithFormat:@"face%d",i]);
            for (float y : {-25.f,21.f}) for (float d : {-5.f,5.f})
                for (float z : {.97f,1.045f}) for (float a : {-1.f,1.f})
                    draw({.face=i,.floating={y,d,z,a}});
        }
        for (float open : {.14f,.4f,.8f,1.f}) draw({.blink=1,.open=open});
        for (float x : {-1.f,1.f}) for (float y : {-1.f,1.f})
            draw({.g=x,.dy=y});
        Motion idle;
        idle.floating.rig=rig;
        for (int i=0;i<=480;i++) {
            Pose p;
            double t=i/60.;
            idle.next(t,{},p);
            draw(p,i==300 ? @"blink" : i==65 ? @"rise" : i==195 ? @"sink" : nil);
            if (i==300) check(p.blink==1,"blink");
            idle.publish(p,t);
        }
        for (NSString *name in @[@"engaged",@"settled",@"fading",@"listening",@"thinking",@"speaking",@"tap",@"memory",@"invite"]) {
            Motion m;
            m.floating.rig=rig;
            bool mood=[@[@"engaged",@"settled",@"fading"] containsObject:name];
            id style=mood ? @{@"state":name,@"intensity":[name isEqual:@"fading"] ? @"low" : @"moderate"} : (id)NSNull.null;
            bool invite=[name isEqual:@"invite"], memory=[name isEqual:@"memory"], tap=[name isEqual:@"tap"];
            id event=invite ? @{@"event_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"} : (id)NSNull.null;
            double now=wall();
            check(m.accept(@{@"core_epoch":@"00000000000000000000000000000000",@"presentation_generation":@1,@"sequence":@1,
                @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                @"expires_at":@(floor(now)+1950),@"style":style,@"phase":mood||invite||memory||tap ? @"idle" : name,
                @"invite":event,@"memoryCommittedPulse":@(memory)},now),"signal");
            Pose p;
            m.next(0,tap ? Event{Input::release,0,Event::tapHead} : Event{},p);
            m.publish(p,0);
            m.next(tap?.13:[name isEqual:@"speaking"]?.16:.30,{},p);
            if (invite) check(m.contribution>.99 && p.face==5,"invitation");
            if (tap) check(p.face==3 && p.floating.z>1.02,"tap");
            if (memory) check(m.nextFloat.nod==0 && p.floating.x>3,"nod once");
            if ([name isEqual:@"speaking"]) check(p.open>.5,"speech");
            draw(p,name);
            if (memory) {
                m.publish(p,.3);
                m.next(.9,{},p);
                check(m.nextFloat.nod<0,"no repeat on the same commit");
            }
            if (invite) {
                m.cancelPulse();
                m.next(.4,{},p);
                check(!m.contribution && !p.face,"cancel invitation");
            }
        }
        Motion manual;
        manual.floating.rig=rig;
        for (int i=1;i<=8;i++) {
            Pose p;
            manual.next(i,{Input::release,0,Event::tapBody},p);
            check(p.face==i%8,"manual face");
            manual.publish(p,i);
        }
        Motion narrator;
        narrator.floating.rig=rig;
        Pose voice;
        narrator.next(1,{},voice,.7,true);
        check(voice.open==.7,"local audio");
        narrator.publish(voice,1);
        narrator.next(1.05,{},voice,0.,true);
        check(!voice.open,"silence");
        for (auto action : {Event::read,Event::closeBook,Event::stroll}) {
            Motion m;
            m.floating.rig=rig;
            Pose p;
            m.next(0,{Input::press,0,action},p);
            auto clip=m.nextFloat.clip;
            double travel=0,t=0;
            for (NSArray *row in rig[@"tracks"][clip]) {
                check([p.frameKey isEqual:row[0]] && p.mirror==[row[2] boolValue],"step");
                draw(p,t==0 ? clip : nil);
                travel+=p.travel;
                m.publish(p,t);
                t=m.floating.end;
                m.next(t,{},p);
            }
            check(!p.frameKey && !travel,"clip return");
        }
        check(r.pool.peak<=StagePool::budget && r.pool.misses>=r.pool.images.count,"bounded pool");
        printf("PASS frames=%d peak=%zu misses=%zu fault=1\n",count,r.pool.peak,r.pool.misses);
    }
}
