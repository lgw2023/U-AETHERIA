// Separate local executable. Drive the actual validator, callback and Metal queue.
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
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
                @"invite":invite ? @{@"event_id":@"abcdef1234567890abcdef1234567890"} : NSNull.null}];
            check(motion.accept(p,wall()) && !motion.accept(p,wall()),"packet freshness");

        };
        double start = mono(), t = start;
        optional<double> energy;
        auto frame = [&](NSString *expected, Event e = {}) {
            Pose pose;
            t += 1./60;
            motion.changed = true;
            check(motion.next(t-start,e,pose,energy,energy.has_value()),"motion");
            Command cmd = encodeSkin(slot.stage,r,motion,e,t,energy);
            [cmd commit];
            [cmd waitUntilCompleted];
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
        [menu performActionForItemAtIndex:1];
        check(!slot.stage && swaps==2,"detach");
        [menu performActionForItemAtIndex:1];
        wait();
        check(swaps==3 && slot.stage.speechEnergy==0,"fresh attachment");
        [slot detach];
        puts("PASS signed Metal host: six intents, expiry, sequence, AudioPose, silence, starvation, touch, pulse and menu");
    }
}
