#pragma once
#include <array>
#include <cmath>
#include <optional>
#include <simd/simd.h>
#include <algorithm>
using namespace std;
static inline void check(bool ok, const char *why) {
    if (!ok) {
        fprintf(stderr, "rejected %s\n", why);
        exit(8);
    }
}
static bool exact(id d, NSArray *keys) {
    if (![d isKindOfClass:NSDictionary.class] || [d count] != keys.count)
        return false;
    for (NSString *k in keys)
        if (!d[k])
            return false;
    return true;
}
static bool hexID(id s, int n) {
    return [s isKindOfClass:NSString.class] && [s length] == n &&
           [s rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"]
                                          .invertedSet]
                   .location == NSNotFound;
}
static bool positive(id n) {
    return [n isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)n) != CFBooleanGetTypeID() &&
           [n doubleValue] > 0 && [n doubleValue] <= 9007199254740991. &&
           [n doubleValue] == [n longLongValue];
}
static double wall() { return NSDate.date.timeIntervalSince1970 * 1000; }
struct Pose {
    double h = 0, g = 0;
    bool touch = false;
    double b = 0;
    int face = 0, previousFace = 0;
    double faceBlend = 0;
    double blink = 0, dy = 0;
    simd_float4 brows = {};
    double open = 0, smile = 0;
    int walk = -1, wave = -1;
    double travel = 0;
    int book = -1;
    bool work = false;
    int color = 0;
    simd_float4 sway = {};
    simd_float4 floating = {0,0,1,0};
    NSString *frameKey = nil;
    bool mirror = false;
    double focus = 0;
    bool articulating = false;
    unsigned viseme = 0;
    std::array<float,7> lips{1};
    int salute = -1, fin = -1;
};

// Only committed candidates consume a step. Approach and return are sampled
// from the same keys. Invitations use one sweep within the existing lease.
struct Salute {
    int tick=-1;
    double due=0;
    bool automatic=false;
    void cancel() { if (automatic) *this={}; }
    void step(Pose &p,double t,bool manual,bool invite) {
        if (tick<0 && (manual || invite)) {
            automatic=!manual;
            tick=0;
            due=t+1./60;
        } else if (tick>=0 && t+1e-6>=due) {
            ++tick;
            due=max(t,due+1./60);
        }
        int lower=automatic ? 68 : 104;
        if (tick>=lower+32) *this={};
        if (tick<0) return;
        p.salute=tick<32 ? tick : tick>=lower ? lower+31-tick :
            32+int(round(7.5+7.5*sin((tick-32)*M_PI/18)));
    }
};
struct Range {
    double low = 0, high = 0;
    bool contains(double x) const { return low <= x && x <= high; }
    double map(double x) const { return x * (x < 0 ? -low : high); }
};
struct Caps {
    Range head, gaze, breath;
    Pose map(Pose p) const { return {head.map(p.h), gaze.map(p.g), p.touch, breath.map(p.b)}; }
};
static double smooth(double x) {
    x = clamp(x, 0., 1.);
    return x * x * (3 - 2 * x);
}
static double ease(double x) {
    x = clamp(x, 0., 1.);
    return x < .5 ? 2 * x * x : 1 - 2 * (1 - x) * (1 - x);
}
#include "Attention.hpp"
// Stored with each adapter's candidate, so a discarded frame cannot
// advance the vertical filter. Each rig retains its own idle target/rate.
struct VerticalLook {
    double aim=0, value=0;
    void input(Event e) {
        if (e.type==Input::move || e.type==Input::press ||
            e.type==Input::touch || e.type==Input::redirect)
            aim=clamp(e.y,-1.,1.);
    }
    double sample(double idle,double focus,double mix) {
        double target=idle+(aim-idle)*focus;
        value+=(target-value)*mix;
        return value;
    }
};
#include "StageMotion.hpp"
#include "FloatMotion.hpp"
struct Motion {
    StageMotion stage, pending;
    FloatMotion floating, nextFloat;
    Caps caps{{0, 1}, {-1, 1}, {}};
    Attention attention;
    Pose baseline;
    NSDictionary *binding, *packet = nil;
    NSMutableSet *seen = [NSMutableSet set], *retired = [NSMutableSet set];
    double invite = -1, last = -1, contribution = 0;
    Pose shown;
    bool changed = true;
    bool waveRequested = false;
#ifdef AETHERIA_SIDE_DOCK
    // Local actions target the animation tracks only, never the pointer,
    // invitation state or receipt. Consume only on a published candidate.
    Event::Action dockAction = Event::normal;
    Event::Action dockCandidate = Event::normal;
    bool dockBook = false, dockClosing = false;
#endif
    void cancelPulse() {
        invite = -1;
        waveRequested = false;
        contribution = 0;
        floating.salute.cancel();
        nextFloat.salute.cancel();
        stage.cancelInvitation();
        pending.cancelInvitation();
        changed = true;
    }
    NSString *voicedCommand=nil, *candidateVoice=nil;
    void publish(Pose p, double t) {
        voicedCommand=candidateVoice;
#ifdef AETHERIA_SIDE_DOCK
        if (dockCandidate == Event::closeBook) dockBook = true;
        if (dockCandidate == dockAction) dockAction = Event::normal;
        if (!(pending.working && pending.page >= 0) && ![nextFloat.clip isEqual:@"secondary"])
            dockBook = dockClosing = false;
#endif
        stage = pending;
        floating = nextFloat;
        if (p.wave >= 0 || stage.workReply>=0 || p.salute>=0) waveRequested = false;
        shown = p;
        last = t;
    }
    static bool validBinding(id scope) {
        return exact(scope,@[@"core_epoch",@"presentation_generation"]) &&
               hexID(scope[@"core_epoch"],32) && positive(scope[@"presentation_generation"]);
    }
    // The offline motion fixtures have no peer. A live peer must always
    // present both keys, even immediately after a null binding.
    bool acceptBound(NSDictionary *p, double now) {
        return validBinding(binding) && accept(p,now);
    }
    void seedFeedback() {
        stage.feedbackSequence=floating.seen=[packet[@"sequence"] longLongValue];
        stage.reviewPending=floating.reviewing=[packet[@"hasPendingReflection"] boolValue];
    }
    bool accept(NSDictionary *p, double now) {
        if (![p isKindOfClass:NSDictionary.class]) return false;
        NSMutableArray *keys = [@[@"core_epoch", @"presentation_generation", @"sequence",
                                  @"command_id", @"expires_at", @"style", @"phase", @"invite"] mutableCopy];
        for (NSString *flag in @[@"hasPendingReflection",@"memoryCommittedPulse"]) {
            if (!p[flag]) continue;
            if (CFGetTypeID((__bridge CFTypeRef)p[flag]) != CFBooleanGetTypeID()) return false;
            [keys addObject:flag];
        }
        if (p[@"turnExpression"]) [keys addObject:@"turnExpression"];
        if (!exact(p,keys)) return false;
        for (NSString *k in binding)
            if (![binding[k] isEqual:p[k]])
                return false;
        id seq = p[@"sequence"], cmd = p[@"command_id"], expiry = p[@"expires_at"], style = p[@"style"],
           phase = p[@"phase"], inv = p[@"invite"];
        if (!positive(p[@"presentation_generation"]) || !positive(seq) ||
            [seq longLongValue] <= [packet[@"sequence"] longLongValue] || !hexID(cmd, 64) ||
            [retired containsObject:cmd] || !positive(expiry) || [expiry doubleValue] <= now ||
            [expiry doubleValue] > now + 2000 ||
            ![@[ @"idle", @"listening", @"thinking", @"speaking" ] containsObject:phase])
            return false;
        if (style != NSNull.null &&
            (!exact(style, @[ @"state", @"intensity" ]) ||
             ![(@{@"engaged" : @"moderate", @"settled" : @"moderate", @"fading" : @"low"})[style[@"state"]]
                 isEqual:style[@"intensity"]]))
            return false;
        if (inv != NSNull.null &&
            (![phase isEqual:@"idle"] || !exact(inv, @[ @"event_id" ]) || !hexID(inv[@"event_id"], 32)))
            return false;
        if (p[@"turnExpression"] && (inv != NSNull.null || turnFace(p) < 0)) {
            NSMutableDictionary *fallback = [p mutableCopy];
            [fallback removeObjectForKey:@"turnExpression"];
            p = fallback;
        }
        bool replaced = packet && ![cmd isEqual:packet[@"command_id"]];
        if (replaced)
            [retired addObject:packet[@"command_id"]];
        if (replaced || inv == NSNull.null || ![packet[@"invite"] isEqual:inv])
            cancelPulse();
        if (inv != NSNull.null && ![seen containsObject:inv[@"event_id"]]) {
            [seen addObject:inv[@"event_id"]];
            invite = -2;
        }
        packet = p;
        changed = true;
        return true;
    }
    double expiry() { return [packet[@"expires_at"] doubleValue]; }
    bool active = false;
    // R-P9.3 can supply one local playback sample per frame. Silence (0)
    // overrides the fallback too. Never latch a sample across deliveries.
    bool next(double t, Event event, Pose &p, optional<double> mouthOpen = nullopt, bool narrating = false,
              unsigned viseme = 0, uint64_t speechRevision = 0) {
        double u = fmod(t, 8.);
        auto pulse = [&](double a, double b, double c, double d) {
            return smooth((u - a) / b) - smooth((u - a - b - c) / d);
        };
        double h = .54 * pulse(.45, 1.2, .65, 1.1) - .42 * pulse(4.3, 1, .6, 1.35);
        double g = .55 * pulse(.25, .23, 1.8, .36) - .44 * pulse(4.1, .21, 1.44, .45);
        double breath = .65 * sin(M_PI * t / 2) - .09 * sin(M_PI * t);
        baseline = caps.map({h, g, false, breath});
        bool live = expiry() > wall(), speaking = false;
        if (live) {
            id style = packet[@"style"], s = style == NSNull.null ? nil : style[@"state"];
            if ([s isEqual:@"engaged"])
                g = g * 1.04 + .035;
            if ([s isEqual:@"settled"]) {
                h *= .85;
                g *= .9;
                if (stage.index) breath = .48*sin(t*1.12);
            }
            if ([s isEqual:@"fading"]) {
                h *= .8;
                g *= .8;
            }
            if ([packet[@"phase"] isEqual:@"listening"])
                g = .9 * g + .045;
            if ((stage.index || floating.rig) && [packet[@"phase"] isEqual:@"thinking"]) {
                h = .15 + .06*sin(t*2.1);
                g = -.38 + .09*cos(t*1.6);
            }
            speaking = [packet[@"phase"] isEqual:@"speaking"];
            if (speaking) {
                double b = sin(4 * M_PI * t);
                breath += .06 * b;
                g += .035 * b;
                h += .025 * (1 + b);
            }
        }
        if ((invite != -1 || waveRequested || stage.invitationArm || stage.workReply>=0 ||
             floating.salute.automatic || stage.salute.automatic) &&
            (!live || event.type != Input::none || attention.phase != Attention::idle))
            cancelPulse();
        if (invite == -2) {
            invite = t;
            // The short pulse clock can expire before a valid wave frame is published.
            waveRequested = stage.index != nil || floating.hasInsets;
        }
        contribution = 0;
        if (invite >= 0) {
            double r = (t - invite) / .6;
            if (r >= 1) {
                invite = -1;
                changed = true;
            } else {
                double c = pow(sin(M_PI * r), 2);
                Pose before = caps.map({h,g,false,breath});
                h += .08 * c;
                g += .05 * c;
                Pose after = caps.map({h,g,false,breath});
                if (abs(after.h-before.h)>1e-6 || abs(after.g-before.g)>1e-6) contribution = c;
            }
        }
        Attention candidate = attention;
        candidate.bilateral = caps.head.low < 0;
        candidate.sample(t, event, {h, g, false, breath});
        p = caps.map(candidate.pose);
        p.touch = candidate.phase != Attention::idle;
        p.focus = candidate.focus();
        // A packet lease can outlive local speech. Once local playback owns
        // this command, silence must not revive the legacy procedural mouth.
        NSString *command=live ? packet[@"command_id"] : nil;
        candidateVoice=(narrating || [command isEqual:voicedCommand]) ? command : nil;
        if (!narrating && candidateVoice && speaking && !mouthOpen && !floating.rig[@"portrait"])
            mouthOpen=0.;
        double eye = abs(p.g - shown.g);
        // PoseCadence compares fractions of the original [-1,1] parameter range.
        // The sampled envelope scales the pose, not the clock.
        double head = abs(p.h - shown.h);
        double air = abs(p.b - shown.b);
        double age = t * 1000 - last * 1000;
        bool due = event.type != Input::none || changed || active != live || speaking || invite >= 0 ||
                   shown.touch || p.touch || last < 0 || eye > .052 || head > .012 ||
                   ((eye > .002 || head > .001)
                        ? age >= 32
                        : ((eye || head || air) && (age >= 240 || air > .07 || (age >= 99 && air >= .058))));
#ifdef AETHERIA_SIDE_DOCK
        if (event.type != Input::none || candidate.phase != Attention::idle || narrating ||
            invite != -1 || waveRequested || (live && (packet[@"invite"] != NSNull.null ||
            ![packet[@"phase"] isEqual:@"idle"] || turnFace(packet) >= 0)))
            dockAction = Event::normal;
        if (event.type == Input::press || event.type == Input::touch)
            dockBook = dockClosing = false;
        dockCandidate = dockAction;
        if (dockAction != Event::normal) {
            event = {Input::press,0,dockAction};
            due = true;
        }
#endif
        if (floating.rig) {
            nextFloat = floating;
#ifdef AETHERIA_SIDE_DOCK
            if (dockClosing && t >= nextFloat.end) nextFloat.clip = nil;
#endif
            if (speechRevision!=floating.speechRevision) {
                // Replacement speech can arrive without a silent display tick.
                nextFloat.speechRevision=speechRevision;
                nextFloat.lips={1};
            }
            nextFloat.step(p,t,event,live ? packet : nil,contribution,mouthOpen,narrating,viseme,waveRequested);
            due |= p.fin!=shown.fin || p.salute!=shown.salute || p.salute>=0;
            due |= p.articulating!=shown.articulating || p.lips!=shown.lips || p.viseme!=shown.viseme;
            due |= age >= 1000./24 || p.blink!=shown.blink || p.open!=shown.open ||
                   p.frameKey!=shown.frameKey || p.travel || p.face!=shown.face || p.faceBlend!=shown.faceBlend;
        }
        if (stage.index) {
            pending = stage;
#ifdef AETHERIA_SIDE_DOCK
            if (dockClosing && t >= pending.pageEnd) {
                pending.page = -1;
                pending.working = false;
                pending.busyWork = -1;
            }
#endif
            // Pin the last visible outfit across an expiring expression hold.
            if (waveRequested && shown.face>=8 && shown.book<0 && shown.wave<0 && shown.walk<0) {
                pending.expression=shown.face;
                pending.hold=max(pending.hold,t+.25);
            }
            // Local narration starts after the reply commits. The Core can
            // already be idle. Keep its validated packet and lease untouched.
            NSDictionary *visual = live ? packet : nil;
            if (narrating && mouthOpen && !speaking) {
                NSMutableDictionary *local = visual ? [visual mutableCopy] : [NSMutableDictionary new];
                local[@"phase"] = @"speaking";
                visual = local;
            }
            pending.step(p,t,event,visual,waveRequested,mouthOpen);
            p.articulating=narrating && mouthOpen && isfinite(*mouthOpen);
            due |= p.articulating!=shown.articulating;
            // Crossfade only between stationary faces of the same outfit.
            // The candidate clock advances only when the frame is published.
            if (pending.turnFaceActive != stage.turnFaceActive && live &&
                shown.face != p.face && (shown.face >= 8) == (p.face >= 8) &&
                shown.book < 0 && shown.walk < 0 && shown.wave < 0) {
                pending.blendAt = t;
                pending.blendFrom = shown.face;
            }
            if (!live || p.book >= 0 || p.wave >= 0 || p.walk >= 0 ||
                (pending.blendFrom >= 8) != (p.face >= 8)) pending.blendAt = -1;
            if (pending.blendAt >= 0) {
                p.previousFace = pending.blendFrom;
                p.faceBlend = 1 - smooth((t-pending.blendAt)/.18);
                if (!p.faceBlend) pending.blendAt = -1;
                due = true;
            }
            due |= pending.feedbackAt >= 0 || stage.feedbackAt >= 0;
            if (pending.workReply>=0) {
                p.b=clamp(p.b+.10*contribution,-1.,1.);
                p.dy=clamp(p.dy-.35*contribution,-1.,1.);
            }
            bool channel = p.walk != shown.walk || p.wave != shown.wave || p.book != shown.book ||
                p.color != shown.color || p.work != shown.work || p.blink != shown.blink || p.face != shown.face || p.open != shown.open;
            if (p.walk>=0 || p.wave>=0 || p.book>=0)
                due = event.type != Input::none || active != live || last < 0 || p.touch != shown.touch ||
                      invite >= 0 || waveRequested;
            due |= channel || p.salute!=shown.salute || p.salute>=0;
        }
        if (due)
            attention = candidate;
        active = live;
        changed = false;
        return due;
    }
};
