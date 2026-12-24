// Run with a locally prepared archive. Never reads a desktop or installs a pet.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"
#import <notify.h>
#include "Pointer.hpp"

static void invite(Motion &m) {
    double now = wall();
    check(m.accept(@{@"core_epoch":@"00000000000000000000000000000000",
                     @"presentation_generation":@1, @"sequence":@1,
                     @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                     @"expires_at":@(floor(now)+1900), @"style":NSNull.null, @"phase":@"idle",
                     @"invite":@{@"event_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}},now),"invite");
}

static void cancelInvitation(NSDictionary *index) {
    for (auto action : {Event::stroll, Event::read, Event::wave}) {
        Motion m{};
        m.stage.index = index;
        Pose initial;
        m.stage.act(initial,1,{Input::press,0,action},false,false);
        if (action==Event::stroll) m.stage.act(initial,1.6,{},false,false);
        invite(m);
        for (double t : {2.,2.04,2.7}) {
            Pose p;
            check(m.next(t,{},p) && p.wave>=0 && p.walk<0 && p.book<0,"wave in progress");
            m.publish(p,t);
        }
        int arm = m.stage.arm;
        check(m.invite<0 && arm>0,"arm outlives pulse clock");
        m.cancelPulse();
        Pose next;
        check(m.next(2.8,{},next),"resume due");
        if (action==Event::wave) {
            check(next.wave==arm+1,"manual wave survives cancellation");
        } else {
            check(m.stage.arm<0 && next.wave<0,"stop invitation arm");
            if (action==Event::stroll)
                check(initial.walk==0 && next.walk==1,"resume stride on cancellation");
            else
                check(next.book==0 && next.work==(action==Event::closeBook) &&
                      m.pending.pageEnd>2.8,"restart interrupted page clock");
        }
    }
}

static void workInvitation(NSDictionary *index) {
    for (int face : {8,9,10,-1}) {
        Motion m{};
        m.stage.index=index;
        if (face<0) {
            m.stage.act(m.shown,1,{Input::press,0,Event::closeBook},false,false);
            m.stage.act(m.shown,1.3,{},false,false);
            check(m.shown.work && m.shown.book==1,"reading WP02");
        } else {
            m.shown.face=m.stage.expression=face;
            m.stage.hold=1.99;
        }
        invite(m);
        Pose rejected;
        check(m.next(2,{},rejected) && m.waveRequested && m.stage.workReply<0,"defer response");
        for(double t : {2.05,2.3,2.7}) {
            Pose p;
            check(m.next(t,{},p) && p.face==(face<0?8:face) && p.work && p.wave<0 &&
                  p.book<0 && p.walk<0 && m.pending.arm<0,"work response");
            if (t==2.3) check(m.contribution>.25,"work pulse");
            m.publish(p,t);
            check(!m.waveRequested,"consume work response");
        }
        m.cancelPulse();
        check(!m.contribution && m.stage.workReply<0 && m.pending.workReply<0 && !m.waveRequested,"revoke both");
        Pose resume;
        check(m.next(2.8,{},resume) && !m.contribution && resume.wave<0,"revoke work");
        if(face<0) check(resume.book==1 && resume.work && m.pending.pageEnd>5,"resume WP02");
        else check(resume.face==face,"hold work expression");
    }
}

static void retryInvitation(NSDictionary *index) {
    Motion m{};
    m.stage.index = index;
    invite(m);
    Pose rejected, retry, held, advanced;
    check(m.next(1,{},rejected) && rejected.wave==0 && m.invite==1,"first candidate");
    // Failed valid(f): discard pending, as Window does before publish.
    m.changed = true;
    check(m.stage.arm<0 && m.next(1.05,{},retry) && retry.wave==0,"retry first key");
    m.publish(retry,1.05);
    check(m.next(1.06,{},held) && held.wave==0,"pulse due between wave keys");
    m.publish(held,1.06);
    check(m.next(1.09,{},advanced) && advanced.wave==1,"advance without retrigger");
    m.publish(advanced,1.09);
    check(!m.waveRequested,"published wave consumed");
    Motion cancelled{};
    cancelled.stage.index = index;
    invite(cancelled);
    Pose dropped, rest;
    check(cancelled.next(1,{},dropped) && dropped.wave==0,"unpublished wave");
    Pose late;
    check(cancelled.next(1.7,{},late) && late.wave==0 && cancelled.invite<0,"retry beyond pulse");
    cancelled.cancelPulse();
    check(cancelled.next(1.05,{},rest) && rest.wave<0,"cancel before retry");
}

static void taps(Renderer &r) {
    PointerView *view = [[PointerView alloc] initWithFrame:NSMakeRect(0,0,100,100)];
    view.image = view.bounds;
    view.queue = r.queue;
    auto desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                         width:1 height:1 mipmapped:NO];
    desc.storageMode=MTLStorageModeShared;
    view.published = [r.dev newTextureWithDescriptor:desc];
    auto probe = [&](double u, double v, int alpha, bool drag=false, double duration=.1) {
        uint8_t pixel[4]={0,0,0,uint8_t(alpha)};
        [view.published replaceRegion:MTLRegionMake2D(0,0,1,1) mipmapLevel:0 withBytes:pixel bytesPerRow:4];
        auto mouse = [&](NSEventType type,double dx,double t) {
            return [NSEvent mouseEventWithType:type location:NSMakePoint(u*100+dx,100-v*100)
                                  modifierFlags:0 timestamp:t windowNumber:0 context:nil
                                  eventNumber:1 clickCount:1 pressure:1];
        };
        [view mouseDown:mouse(NSEventTypeLeftMouseDown,0,1)];
        if (drag) {
            [view mouseDragged:mouse(NSEventTypeLeftMouseDragged,4,1.02)];
            [view mouseDragged:mouse(NSEventTypeLeftMouseDragged,0,1.04)];
        }
        [view mouseUp:mouse(NSEventTypeLeftMouseUp,0,1+duration)];
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:2];
        StageMotion stage;
        stage.index=r.pool.index;
        Pose result;
        while ([view hasPendingInput]) {
            check(deadline.timeIntervalSinceNow>0,"ink timeout");
            Event event=[view take];
            if (event.type==Input::none) {
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.002]];
                continue;
            }
            result={};
            stage.step(result,1,event,nil,false);
            if (event.type!=Input::release) check(!result.face && result.wave<0,"no action on down");
        }
        return result;
    };
    check(!probe(.5,.2,127).face && view.misses==1 && !view.hits,"alpha pass through");
    check(probe(.5,.2,128).face==3 && view.hits==1,"head blush");
    check(probe(.5,.44,255).face==4,"face puff");
    check(probe(.31,.72,255).wave==0 && probe(.69,.72,255).wave==0,"both hands");
    check(probe(.5,.63,255).face==1,"body cycle");
    check(probe(.31,.72,255,true).wave<0 && !probe(.5,.2,255,false,.4).face,"drag and hold cancel");
    TapZones custom;
    custom.head=CGRectZero;
    view.tapZones=custom;
    check(probe(.5,.2,255).face==1,"configurable hit area");
}

static void feedback(NSDictionary *index) {
    Motion m{};
    m.stage.index=index;
    m.caps={{-1,1},{-1,1},{-1,1}};
    NSMutableDictionary *row = [@{@"core_epoch":@"00000000000000000000000000000000",
                  @"presentation_generation":@1, @"sequence":@1,
                  @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                  @"expires_at":@(floor(wall())+1900), @"style":NSNull.null,
                  @"phase":@"idle", @"invite":NSNull.null} mutableCopy];
    row[@"memoryCommittedPulse"]=@1;
    check(!m.accept(row,wall()),"reject numeric feedback");
    row[@"memoryCommittedPulse"]=@YES;
    row[@"reason"]=@"private";
    check(!m.accept(row,wall()),"reject unknown field");
    [row removeObjectForKey:@"reason"];
    auto frame = [&](double t) {
        Pose p;
        check(m.next(t,{},p),"feedback due");
        m.publish(p,t);
        check(!m.contribution && m.invite<0 && !m.waveRequested,"no invitation receipt");
        return p;
    };
    check(m.accept([row copy],wall()),"accept pulse");
    frame(1);
    auto nod=frame(1.34);
    check(nod.face==1 && nod.b<m.baseline.b,"soft memory nod");
    check(!frame(1.7).face && m.stage.feedbackAt<0,"end pulse");
    [row removeObjectForKey:@"memoryCommittedPulse"];
    row[@"hasPendingReflection"]=@YES;
    row[@"sequence"]=@2;
    check(m.accept([row copy],wall()),"review pending");
    frame(2);
    check(frame(2.34).face==1,"review nod");
    row[@"sequence"]=@3;
    check(m.accept([row copy],wall()),"refresh pending");
    check(!frame(3).face && m.stage.feedbackAt<0,"no repeated nudges");
    row[@"sequence"]=@4;
    row[@"phase"]=@"thinking";
    row[@"expires_at"]=@(ceil(wall())+2001);
    check(!m.accept(row,wall()),"hard deadline");
    row[@"expires_at"]=@(floor(wall())+1900);
    check(m.accept(row,wall()),"accept thinking");
}

static void replyFaces(NSDictionary *index) {
    NSArray *labels = @[@"neutral",@"happy",@"surprised",@"shy",@"pout",@"warm_laugh",
                        @"serious",@"sad",@"annoyed",@"comfort",@42,@"unknown"];
    int daily[] = {0,1,2,3,4,5,6,7,4,7,1,1};
    int work[] = {8,9,10,9,10,9,10,10,10,10,9,9};
    for (bool working : {false,true}) for (NSUInteger i=0; i<labels.count; ++i) {
        Motion m{};
        m.stage.index=index;
        if (working) m.stage.act(m.shown,0,{Input::press,0,Event::closeBook},false,false);
        NSMutableDictionary *row = [@{@"core_epoch":@"00000000000000000000000000000000",
            @"presentation_generation":@1, @"sequence":@1,
            @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            @"expires_at":@(floor(wall())+1900), @"phase":@"idle", @"invite":NSNull.null,
            @"style":@{@"state":@"settled",@"intensity":@"moderate"},
            @"memoryCommittedPulse":@YES, @"turnExpression":labels[i]} mutableCopy];
        check(m.accept([row copy],wall()),"reply signal");
        Pose p;
        check(m.next(1,{},p,.35,true) && p.open==.35 && p.work==working &&
              p.face==(working?work:daily)[i] && m.pending.feedbackAt==1,"voice, face and nod");
        m.publish(p,1);
        if (!working && i==7) {
            Pose held, back, rest;
            check(m.next(1.3,{},held) && held.face==7 && !held.open && !held.faceBlend,"silent hold");
            m.publish(held,1.3);
            [row removeObjectForKey:@"turnExpression"];
            [row removeObjectForKey:@"memoryCommittedPulse"];
            row[@"sequence"]=@2;
            check(m.accept(row,wall()) && m.next(1.5,{},back) && back.face==1 &&
                  back.previousFace==7 && back.faceBlend==1,"return to settled");
            m.publish(back,1.5);
            check(m.next(1.8,{},rest) && !rest.faceBlend && rest.face==1,"release blend");
        }
    }
    puts("PASS reply faces, work variants, fallback, mouth, nod and return");
}

static void conversation(NSDictionary *index) {
    replyFaces(index);
    auto sample = [&](NSString *phase, NSString *mood, optional<double> aperture = nullopt, bool narrating = false) {
        Motion m{};
        m.stage.index = index;
        m.caps = {{-1,1},{-1,1},{-1,1}};
        m.packet = @{@"phase":phase, @"expires_at":@(wall()+1800),
                     @"style":mood ? @{@"state":mood} : NSNull.null};
        Pose p;
        check(m.next(1,{},p,aperture,narrating),"conversation frame");
        return p;
    };
    Pose focus = sample(@"listening",nil), thought = sample(@"thinking",nil);
    check(focus.face==6 && !thought.face && thought.g<0 && thought.dy<-.4 &&
          thought.h!=focus.h && thought.brows.x!=thought.brows.z,"independent thought");
    Pose settled = sample(@"idle",@"settled");
    check(settled.face==1 && settled.b!=sample(@"idle",nil).b,"soft idle");
    for (NSString *mood in @[@"engaged",@"settled",@"fading"]) {
        Pose talk = sample(@"speaking",mood,.37);
        check(talk.face==sample(@"idle",mood).face && talk.face && talk.open==.37,"talk in mood");
    }
    Pose narrated = sample(@"idle",@"settled",.42,true);
    check(narrated.open==.42 && narrated.face==settled.face &&
          !sample(@"idle",nil,0.,true).open,"post-commit speech and silence");
    check(!sample(@"idle",nil,.9).open && !sample(@"speaking",nil,-1).open &&
          sample(@"speaking",nil,2).open==1,"local sample bounds");
    StageMotion state;
    state.index=index;
    state.expression=9;
    state.hold=2;
    Pose p;
    state.step(p,1,{},@{@"phase":@"thinking"},false);
    state.step(p,3,{},@{@"phase":@"speaking"},false,.7);
    check(p.work && p.face==9 && p.open==.7,"hold work across turn");
    Pose quiet;
    state.step(quiet,3.1,{},@{@"phase":@"speaking"},false,0.);
    check(!quiet.open,"explicit silence");
    Pose fallback;
    state.step(fallback,3.2,{},@{@"phase":@"speaking"},false,NAN);
    check(fallback.open>0,"invalid sample fallback");
    StageMotion reading;
    reading.index=index;
    Pose page, reply, resumed;
    reading.step(page,1,{Input::press,0,Event::closeBook},nil,false);
    reading.step(reply,2,{},@{@"phase":@"speaking"},false,.3);
    reading.step(resumed,3,{},nil,false);
    check(page.book==0 && reply.book<0 && reply.work && reply.face==8 &&
          resumed.work && resumed.book==0,"work page resumes after speech");
}

int main(int argc, char **argv) {
    @autoreleasepool {
        check(argc == 3, "StageTests archive Audit.metal");
        Renderer r;
        r.dev = MTLCreateSystemDefaultDevice();
        r.load(@(argv[1]));
        check(r.pool.file && !r.pool.resident, "lazy");
        r.setup(@(argv[2]));
        taps(r);
        feedback(r.pool.index);
        conversation(r.pool.index);
        cancelInvitation(r.pool.index);
        retryInvitation(r.pool.index);
        workInvitation(r.pool.index);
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
                    p.face,int(p.blink*100),int(p.open*100),p.walk,p.book>=0 ? 100+100*p.work+p.book : p.wave];
                check([[NSData dataWithBytes:dst.contents length:dst.length] writeToFile:path atomically:YES],"frame");
            }
            auto status = (unsigned *)r.status.contents;
            check(cmd.status == MTLCommandBufferStatusCompleted && (fault ? status[0] != 0 :
                  !status[0] && status[1] == r.expectedMask), "stage status");
        };
        for (int i=0;i<11;i++) render(Pose{.face=i});
        render({},true);
        auto snapshot = [&](NSString *name,Pose p) {
            render(p);
            auto bytes=[r.dev newBufferWithLength:r.w*r.h*4 options:MTLResourceStorageModeShared];
            auto cmd=[r.queue commandBuffer];
            auto blit=[cmd blitCommandEncoder];
            [blit copyFromTexture:r.full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                sourceSize:MTLSizeMake(r.w,r.h,1) toBuffer:bytes destinationOffset:0
                destinationBytesPerRow:r.w*4 destinationBytesPerImage:r.w*r.h*4];
            [blit endEncoding];
            [cmd commit];
            [cmd waitUntilCompleted];
            check(cmd.status==MTLCommandBufferStatusCompleted,"snapshot");
            NSData *raw=[NSData dataWithBytes:bytes.contents length:bytes.length];
            if (getenv("STAGE_MATRIX")) {
                NSString *path=[NSString stringWithFormat:@"%s/%@.bgra",getenv("STAGE_MATRIX"),name];
                check([raw writeToFile:path atomically:YES],"matrix");
            }
            return raw;
        };
        @autoreleasepool {
            auto rest=snapshot(@"rest",{});
            auto different = [&](NSString *name,Pose p) {
                auto frame=snapshot(name,p);
                check(![rest isEqual:frame],"expected motion");
                auto a=(uint8_t *)rest.bytes, b=(uint8_t *)frame.bytes;
                for (size_t i=0;i<rest.length;i+=4) {
                    check(a[i+3]==b[i+3],"local alpha");
                    int x=(i/4)%r.w,y=(i/4)/r.w;
                    if (x<160 || x>415 || y<255 || y>365) check(!memcmp(a+i,b+i,4),"local edit");
                }
                return frame;
            };
            auto up=different(@"up",{.dy=-1});
            check(![up isEqual:different(@"down",{.dy=1})],"vertical gaze");
            different(@"diagonal",{.g=-1,.dy=1});
            auto right=different(@"right",{.brows={1,.75,0,0}});
            check(![right isEqual:different(@"left",{.brows={0,0,1,-.6}})],"independent brows");
            auto last=rest;
            for(int i=1;i<=10;i++) {
                auto frame=different([NSString stringWithFormat:@"lid%d",i],{.blink=i*.1});
                check(![last isEqual:frame],"continuous lids");
                last=frame;
            }
            check([last isEqual:snapshot(@"closed",{.g=1,.blink=1,.dy=-1})],"occluded iris");
            check(!r.pose({.dy=NAN},false) && !r.pose({.blink=1.01},false) &&
                  !r.pose({.brows={0,-2,0,0}},false),"optical bounds");
        }

        for (int face=1;face<11;face++) @autoreleasepool {
            auto rest=snapshot(@"stillFace",{.face=face});
            auto talk=snapshot(@"speakingFace",{.face=face,.open=.75,.smile=.6});
            check(![rest isEqual:talk],"mouth on expression");
            for (size_t i=0;i<rest.length;i+=4) {
                int x=(i/4)%r.w,y=(i/4)/r.w;
                auto a=(uint8_t *)rest.bytes+i, b=(uint8_t *)talk.bytes+i;
                check(a[3]==b[3],"mouth alpha");
                if (x<269 || x>=309 || y<371 || y>=391) check(!memcmp(a,b,4),"mouth region");
            }
        }
        StageMotion m;
        m.blinkAt = 3;
        for (int i=0;i<4;i++) {
            Pose p;
            m.step(p,3+.071*i,{},nil,false);
            check(i ? p.blink>0 && p.blink<1 : !p.blink,"continuous blink");
            render(p);
        }
        Pose p;
        m.step(p,5,{},@{@"phase":@"speaking"},false);
        m.step(p,5.1,{},@{@"phase":@"speaking"},false);
        check(p.open>.1,"aperture");
        render(p);
        for (int i=0;i<(int)[r.pool.index[@"wave"] count];i++) @autoreleasepool { render(Pose{.wave=i}); }
#ifdef NATIVE_DESKTOP
        check(r.pool.walk != nullptr,"walk scratch");
        for (int i=0;i<1000 && !r.pool.walk->ready.load();++i) usleep(10000);
        check(r.pool.walk->ready.load(),"walk scratch ready");
        auto before = r.pool.decodes;
#endif
        for (int i=0;i<(int)[r.pool.index[@"walk"] count];i++) @autoreleasepool { render(Pose{.walk=i}); }
#ifdef NATIVE_DESKTOP
        check(r.pool.decodes==before,"no synchronous walk PNG");
        auto cached = r.pool.walk->read("out0",[r.pool.images[@"out0"][3] unsignedIntegerValue]*
                                                 [r.pool.images[@"out0"][4] unsignedIntegerValue]*4);
        check([cached isEqual:StagePool::decode(r.pool.file,r.pool.start,r.pool.images[@"out0"])],"exact BGRA");
        check(!r.pool.walk->read("out0",1),"reject size mismatch");
#endif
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
            clicks.step(single,1+i*.02,{Input::release,0,Event::tapBody},nil,false);
            check(single.wave<0 && single.face==(i+1)%11,"delayed single clicks");
        }
        Pose twice;
        clicks.step(twice,3,{Input::press,0,Event::wave},nil,false);
        check(twice.wave==0,"double click");
        for (bool work : {false,true}) {
            StageMotion reader;
            reader.index = r.pool.index;
            double now = 1;
            for (int i=0;i<(work ? 16 : 32);i++) @autoreleasepool {
                Pose page;
                reader.act(page,now,i ? Event{} : Event{Input::press,0,work ? Event::closeBook : Event::read},false,false);
                check(page.book==i && page.work==work && reader.pageEnd>now,"book clock");
                render(page);
                now = reader.pageEnd;
            }
            StageMotion paused = reader;
            Pose resumed;
            if (work) {
                Pose reply;
                paused.act(reply,now-.001,{},false,true);
                check(reply.face==8 && reply.wave<0,"work greeting");
                paused.act(resumed,now+2,{},false,false);
            } else resumed = greet(paused,now-.001);
            check(resumed.book==(work ? 15 : 31) && resumed.work==work &&
                  paused.pageEnd>now,"resume page after invitation");
            Pose rest;
            reader.act(rest,now,{},false,false);
            check(rest.book<0 && rest.face==(work ? 8 : 0),"book end");
        }
        snapshot(@"wp02",{.book=1,.work=true});
        snapshot(@"hold",{.book=0,.work=true});
        auto sad=snapshot(@"sad",{.face=7});
        auto blend=snapshot(@"return",{.face=1,.previousFace=7,.faceBlend=.5});
        check(![blend isEqual:sad] && ![blend isEqual:snapshot(@"settled",{.face=1})],"mixed pixels");
        auto work=snapshot(@"work",{.face=8});
        check(![work isEqual:snapshot(@"reply",{.g=.7,.face=8,.dy=-.6})],"work gaze");
        StageSwing swing;
        swing.sample(0,0);
        simd_float4 driven={};
        for(int i=1;i<=12;i++) driven=swing.sample(i/120.,.9);
        // Reference from twelve Swing.step(.9) calls in sway.mjs.
        simd_float4 expected={-.0885908f,-.3606784f,-.4699706f,-.1969937f};
        check(simd_all(simd_abs(driven-expected)<.000001f),"sway parity");
        for(int i=13;i<250;i++) driven=swing.sample(i/120.,.9);
        check(simd_all(simd_abs(driven)<.0001f),"sway settles");
        check(simd_all(swing.sample(500,-1)==0),"reset after suspension");
        StageSwing heldSwing, regular;
        heldSwing.sample(0,0);
        regular.sample(0,0);
        regular.sample(.2,.3);
        heldSwing.heldUntil=.45;
        check(simd_length(heldSwing.sample(.4,.6)-regular.sample(.4,.6)) < 1e-6,
              "planned idle hold preserves fixed-step swing");
        check(simd_all(heldSwing.sample(.8,-1)==0),"unplanned stall still resets swing");
        for (int i=0;i<4;i++) {
            Pose a,b;
            a.sway[i]=1;
            b.sway[i]=-1;
            auto plus=snapshot([NSString stringWithFormat:@"plus%d",i],a);
            check(![plus isEqual:snapshot([NSString stringWithFormat:@"minus%d",i],b)],"sway group");
        }
        if ([r.pool.index[@"colors"] boolValue]) {
            StageMotion dress;
            dress.index=r.pool.index;
            for(int i=1;i<=3;i++) {
                Pose p;
                dress.step(p,i,{Input::press,0,Event::palette},nil,false);
                check(p.color==i%3 && !p.face,"palette cycle");
            }
            for (int i : {-1,34,131,151,173,174,247,264,289}) @autoreleasepool {
                NSData *last=nil;
                for (int c=0;c<3;c++) {
                    auto frame=snapshot([NSString stringWithFormat:@"view%d-%d",i,c],{.walk=i,.color=c});
                    bool hidden=i==173 || i==174 || i==247;
                    if (last) check([last isEqual:frame]==hidden,"view visibility");
                    last=frame;
                }
            }
            for (int c : {1,2}) {
                snapshot([NSString stringWithFormat:@"wp02-%d",c],{.book=1,.work=true,.color=c});
                for (int i=0;i<11;i++) render({.face=i,.color=c});
                for (int i=0;i<48;i++) @autoreleasepool {
                    render({.book=i%32,.work=i>=32,.color=c});
                }
#ifdef NATIVE_DESKTOP
                before = r.pool.decodes;
#endif
                for (int i=0;i<(int)[r.pool.index[@"walk"] count];i++) @autoreleasepool {
                    render({.walk=i,.color=c});
                }
#ifdef NATIVE_DESKTOP
                check(before==r.pool.decodes,"no synchronous palette walk PNG");
#endif
                render({.wave=30,.color=c});
            }
        }
#ifdef NATIVE_DESKTOP
        check(!ftruncate(fileno(r.pool.walk->scratch.get()),0),"discard walk scratch");
        r.pool.begin();
        r.pool.trim(0);
        before = r.pool.decodes;
        check(r.pool.get(r.dev,@"out0") && r.pool.decodes==before+1,"short scratch falls back to PNG");
#endif
        check(r.pool.peak<=StagePool::budget && r.pool.misses>=13,"cache");
        printf("peak=%zu misses=%zu maxMS=%.3f\n",r.pool.peak,r.pool.misses,r.pool.worstMS);
    }
}
