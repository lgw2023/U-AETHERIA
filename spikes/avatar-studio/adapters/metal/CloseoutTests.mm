// Standalone M4 fixture. Real Preview, synthetic desktop peer. No host, sound or desktop capture.
#define METAL_RETIRE_TEST
static int retireBeforeCommit=0;
#include "Window.mm"
NSFileHandle *checkedStageInput() { return nil; }
@implementation Desktop
- (NSString *)prepare {
    NSArray *args=NSProcessInfo.processInfo.arguments;
    check(args.count==3 && ([args[2] isEqual:@"edges"] || [args[2] doubleValue]>=10),"package and seconds or edges");
    return args[1];
}
- (NSString *)token { return @"0123456789abcdef0123456789abcdef"; }
- (CGFloat)zoom { return 1; }
- (void)positionBadges {}
- (void)reply:(NSDictionary *)state {}
- (void)lost {}
- (void)finish {}
- (void)stepZoom:(NSInteger)d {}
- (BOOL)acceptDrop:(NSPasteboard *)b perform:(BOOL)p { return NO; }
- (void)start:(NSPanel *)panel {
    [NSTimer scheduledTimerWithTimeInterval:1 repeats:NO block:^(NSTimer *timer){
        [(Preview *)NSApp.delegate performSelector:@selector(stress)];
    }];
}
@end
@implementation Preview (Fixture)
- (void)edgeCases {
    // Only read our own last published Metal source. No screen recording.
    auto wait = [](double seconds) {
        NSDate *end=[NSDate dateWithTimeIntervalSinceNow:seconds];
        while (end.timeIntervalSinceNow>0)
            [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:end];
    };
    auto verify = [&](const char *name) {
        NSInteger frames=_seq, callbacks=_callbacks;
        for (int sample=0;sample<8;sample++) @autoreleasepool {
            for (int poll=0;poll<30 && (_seq==frames || _callbacks==callbacks);poll++) wait(.02);
            check(_seq>frames && _callbacks>callbacks && [self visible] && [self transparentDesktop],"resume");
            auto &r=*_engine;
            auto buffer=[r.dev newBufferWithLength:4*r.w*r.h options:MTLResourceStorageModeShared];
            auto cmd=[r.queue commandBuffer];
            auto blit=[cmd blitCommandEncoder];
            [blit copyFromTexture:_pointer.published sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                       sourceSize:MTLSizeMake(r.w,r.h,1) toBuffer:buffer destinationOffset:0
            destinationBytesPerRow:4*r.w destinationBytesPerImage:4*r.w*r.h];
            [blit endEncoding];
            [cmd commit];
            [cmd waitUntilCompleted];
            check(cmd.status==MTLCommandBufferStatusCompleted,"blit");
            auto pixels=(uint8_t *)buffer.contents;
            int clear=0, color=0, soft=0;
            for (int i=0;i<r.w*r.h;i++,pixels+=4) {
                clear+=pixels[3]==0;
                soft+=pixels[3]>0 && pixels[3]<255;
                // Accepted C03 ink is predominantly alpha 253/254.
                color+=pixels[3]>=240 && (pixels[0] || pixels[1] || pixels[2]);
            }
            fprintf(stderr,"EDGE %s frames=%ld clear=%d soft=%d color=%d resident=%zu peak=%zu\n",
                name,long(_seq-frames),clear,soft,color,r.pool.resident,r.pool.peak);
            check(clear>10000 && color>10000 && soft>100 && r.pool.peak<=(24u<<20),"pixels or budget");
            frames=_seq;
            callbacks=_callbacks;
        }
    };
    verify("initial");
    NSInteger retired=_retired;
    retireBeforeCommit=3;
    verify("late-retirement");
    check(!retireBeforeCommit && _retired==retired+3 && _completed<=_seq && _callbacks<=_seq,
          "retired callbacks must not reach the live window");
    NSWindow *cover=[[NSWindow alloc] initWithContentRect:NSInsetRect(_window.frame,-20,-20)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskResizable backing:NSBackingStoreBuffered defer:NO];
    cover.releasedWhenClosed=NO;
    cover.title=@"Metal recovery test";
    cover.level=NSFloatingWindowLevel+1;
    cover.backgroundColor=NSColor.darkGrayColor;
    cover.opaque=YES;
    [cover setFrame:NSInsetRect(_window.frame,-50,-50) display:YES];
    [cover orderFrontRegardless];
    wait(.6);
    fprintf(stderr,"COVER visible=%d\n",[self visible]);
    check(![self visible],"opaque cover");
    [cover orderOut:nil];
    verify("uncover");
    for (int scale:{2,1}) {
        _surface.contentsScale=scale;
        [self windowDidChangeBackingProperties:[NSNotification notificationWithName:NSWindowDidChangeBackingPropertiesNotification object:_window]];
        desktop.resizePet(scale==2 ? 1.25 : 1);
        verify(scale==2 ? "2x" : "1x");
    }
    fprintf(stderr,"SCREENS %lu\n",NSScreen.screens.count);
    for (NSScreen *screen in NSScreen.screens) {
        [_window setFrameOrigin:screen.visibleFrame.origin];
        [self screenChanged:nil];
        verify("boundary");
        check(NSContainsRect(screen.visibleFrame,_window.frame),"screen edge");
    }
    cover.level=NSNormalWindowLevel;
    cover.collectionBehavior=NSWindowCollectionBehaviorFullScreenPrimary;
    [cover makeKeyAndOrderFront:nil];
    [cover toggleFullScreen:nil];
    wait(2);
    check(cover.styleMask & NSWindowStyleMaskFullScreen,"fullscreen");
    [cover toggleFullScreen:nil];
    wait(2);
    check(!(cover.styleMask & NSWindowStyleMaskFullScreen),"exit fullscreen");
    [cover close];
    verify("fullscreen-return");
    for (int i=0;i<3;i++) @autoreleasepool {
        [_window orderOut:nil];
        wait(.3);
        check(![self visible] && _hiddenAt,"hidden");
        NSInteger frames=_seq;
        wait(.2);
        check(_seq==frames,"hidden frame");
        [_window orderFrontRegardless];
        verify("wake");
        weak_ptr<Renderer> old=_engine;
        __weak CAMetalLayer *layer=_surface;
        desktop.replaceStage(_file);
        verify("rebuild");
        check(old.expired() && !layer.superlayer,"old surface");
    }
    [self finish:0];
}
- (void)stress {
    if ([NSProcessInfo.processInfo.arguments[2] isEqual:@"edges"]) { [self edgeCases]; return; }
    check(_seq && [self visible],"visible");
    if (!_engine->pool.floating) {
        [_window setFrameOrigin:NSMakePoint(40,40)];
        _motion.stage.working=true;
        _motion.stage.expression=8;
        _motion.stage.hold=1000;
    }
    double start=mono(), duration=[NSProcessInfo.processInfo.arguments[2] doubleValue];
    __block int step=-1, resource=0, test=0;
    __block double next=0, last=0;
    NSDictionary *scope=@{@"core_epoch":desktop.token,@"presentation_generation":@1};
    [NSTimer scheduledTimerWithTimeInterval:.01 repeats:YES block:^(NSTimer *timer){
        double now=mono(), t=now-start;
        check([self visible] && _engine->pool.peak<=(24u<<20),"visibility or pool");
        if (t>=duration) {
            fprintf(stderr,"DONE %.4f %ld %ld %ld %ld %zu\n",t,long(_seq),long(_callbacks),long(_presented),long(_retired),_engine->pool.peak);
            [self finish:0];
        }
        if (t>=resource) {
            struct proc_taskinfo info={};
            check(proc_pidinfo(getpid(),PROC_PIDTASKINFO,0,&info,sizeof info)==sizeof info,"stats");
            mach_timebase_info_data_t scale; mach_timebase_info(&scale);
            fprintf(stderr,"RESOURCE %.6f %.6f %.3f %zu %d\n",t,
                (info.pti_total_user+info.pti_total_system)*double(scale.numer)/scale.denom/1e9,
                info.pti_resident_size/1048576.,_engine->pool.resident,[self visible]);
            resource=int(t)+1;
        }
        if (t>=next && !_busy) {
            ++step;
            NSMutableDictionary *packet=[scope mutableCopy];
            NSArray *faces=@[@"neutral",@"happy",@"surprised",@"shy",@"pout",@"warm_laugh",@"serious",@"sad"];
            [packet addEntriesFromDictionary:@{@"phase":@"idle", @"turnExpression":faces[step%8],
              @"sequence":@(step+1),@"command_id":[NSString stringWithFormat:@"%064x",step+1],
              @"expires_at":@(floor(wall())+1800),@"invite":NSNull.null,@"style":NSNull.null}];
            desktop.apply(scope,packet);
            if (_motion.shown.salute<0) _event={Input::release,0,Event::tapHand};
            check([_motion.packet[@"sequence"] intValue]==step+1,"packet");
            next=t+.25;
        }
        if (t>=2+test*4 && test<2) {
            double delay=test++ ? 2.13 : .363;
            NSInteger before=_seq;
            NSDate *end=[NSDate dateWithTimeIntervalSinceNow:delay];
            while (end.timeIntervalSinceNow>0)
                [NSRunLoop.mainRunLoop runMode:NSEventTrackingRunLoopMode beforeDate:end];
            fprintf(stderr,"TRACK %.4f %.4f %ld\n",now,mono(),long(_seq-before));
            check(_seq-before>=2,"tracking starved publication");
        }
        if (_motion.last!=last) {
            last=_motion.last;
            fprintf(stderr,"FRAME %.6f %ld %d %d %d %zu\n",mono(),long(_seq),_motion.shown.face,_motion.shown.salute,_motion.shown.fin,_engine->pool.misses);
        }
    }];
}
@end
