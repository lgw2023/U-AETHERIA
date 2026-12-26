// Separate local executable. Drive the actual validator, callback and Metal queue.
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <libproc.h>
#import "../../avatar/native/Audio.mm"
#include "../../avatar-studio/adapters/metal/Renderer.hpp"
static double mono() { return clock_gettime_nsec_np(CLOCK_MONOTONIC)/1e9; }
#include "OptionalSkin.h"

int main() {
    @autoreleasepool {
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyProhibited];
        NSMenu *menu = [NSMenu new];
        [menu addItemWithTitle:@"test" action:nil keyEquivalent:@""];
        OptionalSkin *slot = [OptionalSkin new];
        __block int swaps = 0;
        slot.reload = ^{ ++swaps; };
        [slot install:menu];
        auto wait = [&] {
            double deadline = mono()+15;
            while (!slot.stage && mono()<deadline)
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.02]];
            check(slot.stage != nil,"optional load");
        };
        wait();
#ifdef AETHERIA_H_SCENES
        BOOL expectScene = [NSProcessInfo.processInfo.environment[@"EXPECT_SCENE"] boolValue];
        check(slot.stage.fullScene == expectScene,"scene selection");
#endif
#ifdef AETHERIA_H_SCENES
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        if (env[@"EXPECT_WORK"])
            check(slot.stage.hasWork == [env[@"EXPECT_WORK"] boolValue],"optional H9 selection");
        NSMenu *actions = [menu itemWithTitle:@"栖光场景"].submenu;
        [actions update];
        for (int tag : {77,78,79}) {
            NSMenuItem *item = [actions itemWithTag:tag];
            check(item && item.enabled == slot.stage.hasWork,"work action availability");
        }
#endif
        Renderer r{};
        prepareSkin(slot.stage,r);
        Motion motion;
        motion.caps = r.caps;
        motion.binding = @{@"core_epoch":@"1234567890abcdef1234567890abcdef", @"presentation_generation":@1};
        int seq = 0;
        auto accept = [&](NSString *phase, bool invite = false) {
            NSMutableDictionary *p = [motion.binding mutableCopy];
            ++seq;
            [p addEntriesFromDictionary:@{@"command_id":[NSString stringWithFormat:@"%064d",seq],
                @"sequence":@(seq),@"expires_at":@(floor(wall())+1900),@"phase":phase,
                @"style":NSNull.null,@"hasPendingReflection":@NO,@"memoryCommittedPulse":@NO,
                @"invite":invite ? @{@"event_id":[NSString stringWithFormat:@"%032d",seq]} : NSNull.null}];
            check(motion.accept(p,wall()) && !motion.accept(p,wall()),"packet freshness");

        };
        double start = mono(), t = start;
        optional<double> energy;
        unsigned viseme = 0;
        double interval = 1./60;
        auto frame = [&](NSString *expected, Event e = {}) {
            Pose pose;
            t += interval;
            motion.changed = true;
            check(motion.next(t-start,e,pose,energy,energy.has_value(),viseme),"motion");
            Command cmd = encodeSkin(slot.stage,r,motion,e,t,energy,viseme);
            [cmd commit];
            [cmd waitUntilCompleted];
            if (![slot.stage.intent isEqual:expected]) fprintf(stderr,"expected=%s actual=%s seq=%d\n",expected.UTF8String,slot.stage.intent.UTF8String,seq);
            check(cmd.status == MTLCommandBufferStatusCompleted && [slot.stage.intent isEqual:expected],"state");
            motion.publish(pose,t-start);
        };
        for (NSString *p in @[@"idle",@"listening",@"thinking"]) {
            accept(p);
            frame(p);
        }
        accept(@"speaking");
        // Feed the native R-P9.3 render clock, never a speaker or microphone.
        Clock clock;
        clock.permissionUntil = UINT64_MAX;
        clock.volume = 1;
        auto fmt = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
        auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:fmt frameCapacity:240];
        pcm.frameLength = 240;
        float samples[240];
        unsigned index = 0;
        auto render = [&](float level) {
            std::fill_n(pcm.floatChannelData[0],240,level);
            check(clock.push(pcm),"PCM queue");
            clock.render(samples,240,uint64_t(++index*clock.ticksPerSecond*.01));
            Clock::Pose sample;
            check(clock.latest(UINT64_MAX,sample),"audio sample");
            energy = sample.open;
            return sample.open;
        };
        double opening = render(.25);
        frame(@"speaking");
        check(opening > 0 && slot.stage.speechEnergy == opening,"playback");
#ifdef AETHERIA_H_SCENES
        if (expectScene) {
            check(slot.stage.sceneVoice == std::min(6,1+int(opening*6)),"energy fallback");
            for (viseme=1;viseme<=6;++viseme) {
                frame(@"speaking");
                check(slot.stage.sceneVoice == viseme && slot.stage.mouth > 0,"atlas slot");
            }
        }
#endif
        viseme = 0;
        energy.reset();
        for (int i=0;i<3;++i) {
            frame(@"speaking");
            check(slot.stage.mouth == 0 && slot.stage.speechEnergy == 0,"stop with live lease");
#ifdef AETHERIA_H_SCENES
            check(slot.stage.sceneVoice == 0,"closed atlas");
#endif
        }
        puts("PASS interruption and no rebound under speaking lease");
        render(0);
        frame(@"speaking");
        check(slot.stage.speechEnergy == 0 && slot.stage.mouth == 0,"explicit silence");
        accept(@"idle");
        energy = 1;
        frame(@"speaking",{Input::release,0,Event::tapFace});
        check(slot.stage.speechEnergy == 1 && slot.stage.mouth > 0,"speech and contact");
        check([motion.packet[@"phase"] isEqual:@"idle"],"local narration mutated Core phase");
        clock.render(samples,240,0);
        Clock::Pose silence;
        check(clock.latest(UINT64_MAX,silence),"starvation sample");
        energy = silence.open;
        frame(@"speaking");
        check(slot.stage.speechEnergy == 0 && slot.stage.mouth == 0,"starvation");
        energy.reset();
        [slot.stage reset];
        frame(@"idle");
        check(slot.stage.speechEnergy == 0 && slot.stage.mouth == 0,"reading ended");
        motion.attention = {};
        accept(@"idle",true);
        for (int i=0;i<12;i++) frame(@"invite");
        check(motion.contribution>.25 && motion.contribution==slot.stage.pulse,"H pulse");
        frame(@"touch",{Input::release,0,Event::tapBody});
        check(motion.contribution == 0,"cancelled invitation");
        [slot.stage reset];
        accept(@"thinking");
        NSMutableDictionary *stale = [motion.packet mutableCopy];
        stale[@"expires_at"] = @1;
        motion.packet = stale;
        frame(@"idle");
#ifdef AETHERIA_H_SCENES
        if (expectScene) {
            auto run = [&](int count) {
                for (int i=0;i<count;i++) @autoreleasepool {
                    if (i%20 == 0) accept(@"idle");
                    frame(@"idle");
                    check(slot.stage.scenePeak <= 39*1024*1024/2 && r.pool.peak <= (24u<<20),"scene budget");
                }
            };
            accept(@"idle");
            auto signal = [&](NSString *face,BOOL memory) {
                NSMutableDictionary *p = [motion.packet mutableCopy];
                p[@"sequence"] = @(++seq);
                p[@"turnExpression"] = face;
                p[@"memoryCommittedPulse"] = @(memory);
                check(motion.acceptBound(p,wall()),"face command");
                frame(@"idle");
            };
            signal(@"happy",NO);
            check(slot.stage.sceneFace==2,"turn expression");
            for (int i=0;i<30;i++) frame(@"idle");
            motion.attention = {};
            accept(@"idle",true);
            frame(@"invite");
            check(motion.contribution<.1,"prior face cannot witness invite");
            for (int i=0;i<12;i++) frame(@"invite");
            check(motion.contribution>.25,"fresh invite");
            accept(@"idle");
            signal(nil,YES);
            check(slot.stage.sceneFace==4,"memory pulse");
            run(72);
            check(slot.stage.sceneFace==1,"pulse expiry");
            [slot.stage selectScene:13];
            run(600);
            check(slot.stage.scenePose==3 && !slot.stage.sceneEdge,"reading");
            [slot.stage selectScene:15];
            run(100);
            check(slot.stage.scenePage>0,"page turn");
            [slot.stage selectScene:16];
            run(220);
            check(slot.stage.scenePage==0,"undo");
            [actions update];
            check([actions itemWithTag:17].enabled && [actions itemWithTag:21].enabled &&
                  ![actions itemWithTag:18].enabled,"reading menu gating");
            [slot.stage selectScene:21];
            run(2);
            [actions update];
            check(slot.stage.closingAfterPage && [actions itemWithTag:21].state == NSControlStateValueOn,
                  "closeAfterPage armed");
            [slot.stage selectScene:21];
            run(2);
            [actions update];
            check(!slot.stage.closingAfterPage && [actions itemWithTag:21].state == NSControlStateValueOff,
                  "closeAfterPage disarmed");
            [slot.stage selectScene:15];
            run(60);
            check(slot.stage.scenePage > 0,"mid-turn before call");
            [slot.stage selectScene:17];
            for (int i = 0; i < 640 && !slot.stage.canReopenBook; ++i) run(1);
            [actions update];
            check(slot.stage.scenePose == 2 && !slot.stage.sceneEdge && slot.stage.hasReadingBookmark &&
                  slot.stage.canReopenBook && [actions itemWithTag:18].enabled &&
                  ![actions itemWithTag:17].enabled,"parked reading bookmark");
            [slot.stage selectScene:18];
            for (int i = 0; i < 640 && slot.stage.readingRestores < 1; ++i) run(1);
            check(slot.stage.scenePose == 3 && !slot.stage.sceneEdge && !slot.stage.hasReadingBookmark &&
                  slot.stage.readingRestores == 1,"bookmark restored after reopen");
            [slot.stage selectScene:10];
            run(640);
            check(!slot.stage.scenePose && !slot.stage.sceneEdge,"standing");
            for (int tag : {71,72}) {
                [slot.stage selectScene:tag];
                run(260);
                check(slot.stage.sceneEdge >= (tag==71 ? 10 : 14) && slot.stage.sceneEdge <= (tag==71 ? 12 : 16),"gait");
                [slot.stage selectScene:74];
                run(550);
                check(!slot.stage.sceneEdge && !slot.stage.scenePose,"gait exit");
            }
            [slot.stage selectScene:70];
            run(40);
            check(slot.stage.sceneEdge==8,"stretch");
            run(640);
            check(!slot.stage.sceneEdge,"stretch exit");
            if (slot.stage.hasWork) {
                interval = 1./24; // issue a fenced GPU command for every bridge frame
                auto bridge = [&](int tag, int edge, BOOL work) {
                    [actions performActionForItemAtIndex:[actions indexOfItemWithTag:tag]];
                    int shown = 0;
                    for (int i=0; i<260; ++i) {
                        run(1);
                        if (!slot.stage.sceneEdge && shown) break;
                        if (slot.stage.sceneEdge) {
                            check(slot.stage.sceneEdge == edge,"unexpected wardrobe route");
                            ++shown;
                        }
                    }
                    check(shown >= 60 && !slot.stage.sceneEdge && !slot.stage.scenePose &&
                          slot.stage.wearingWork == work,"wardrobe landing");
                };
                int trips = [env[@"WORK_STRESS"] boolValue] ? 60 : 1;
                for (int i=0; i<trips; ++i) {
                    bridge(77,18,YES);
                    bridge(79,20,YES);
                    bridge(78,19,NO);
                }
                printf("PASS H9 V18/V20/V19 round trips=%d\n",trips);
            }
            rusage_info_v4 usage{};
            check(proc_pid_rusage(getpid(),RUSAGE_INFO_V4,(rusage_info_t *)&usage)==0 &&
                  usage.ri_lifetime_max_phys_footprint <= (500ull<<20),"scene process footprint");
            printf("PASS scene lifetime physical peak %.2f MiB\n", usage.ri_lifetime_max_phys_footprint/1048576.);
            printf("PASS scene expression, memory, read, page, undo, both gaits, stretch, peak=%ld pool=%zu\n",
                (long)slot.stage.scenePeak,(size_t)r.pool.peak);
        }
#endif
        [menu performActionForItemAtIndex:1];
        check(!slot.stage && swaps==2,"detach");
        [menu performActionForItemAtIndex:1];
        wait();
        check(swaps==3 && slot.stage.speechEnergy==0,"fresh attachment");
        [slot detach];
        puts("PASS signed Metal host: six intents, expiry, sequence, AudioPose, silence, starvation, touch, pulse and menu");
    }
}
