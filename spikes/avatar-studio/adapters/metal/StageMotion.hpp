#pragma once
#include "StageSwing.hpp"
static inline NSString *faceName(int n) {
    return (@[@"baseE02",@"baseE01",@"baseE03",@"baseE04",@"baseE05",@"baseE06",
              @"baseE07",@"baseE08",@"workW01",@"workE01",@"workE07"])[n];
}
static inline int turnFace(NSDictionary *packet) {
    id name = packet[@"turnExpression"];
    if (![name isKindOfClass:NSString.class] ||
        !([packet[@"phase"] isEqual:@"idle"] || [packet[@"phase"] isEqual:@"speaking"])) return -1;
    static NSDictionary *faces = @{@"neutral":@0, @"happy":@1, @"surprised":@2, @"shy":@3,
        @"pout":@4, @"annoyed":@4, @"warm_laugh":@5, @"serious":@6, @"sad":@7, @"comfort":@7};
    NSNumber *value = faces[name];
    return value ? value.intValue : -1;
}
// Copied with the candidate frame. Advance only on successful publication.
struct StageMotion {
    NSDictionary *index = nil;
    double blinkAt = 0, hold = -1, speechAt = -1;
    StageSwing swing;
    double feedbackAt = -1;
    long long feedbackSequence = 0;
    bool reviewPending = false;
    int expression = 0, color = 0, busyWork = -1;
    NSString *dismissed = nil;
    bool turnFaceActive = false;
    double blendAt = -1;
    int blendFrom = 0;
    VerticalLook vertical;
    double gazeAt = 0;
    int stride = -1, arm = -1;
    double nextWalk = 12, nextFrame = 0, resumeAt = 0;
    bool greet = false, invitationArm = false;
    double previousX = 0;
    int page = -1;
    bool working = false;
    double pageEnd = 0;
    Salute salute;
    int workReply = -1;
    double replyEnd = 0;
    void cancelInvitation() {
        salute.cancel();
        workReply = -1;
        if (invitationArm) arm = -1;
        invitationArm = false;
    }
    bool book(Pose &p, double t) {
        if (page < 0) return false;
        NSArray *steps = index[working ? @"work" : @"base"];
        if (pageEnd && t >= pageEnd) {
            if (++page == (int)steps.count) {
                page = -1;
                expression = working ? 8 : 0;
                hold = t+2;
                p.face = expression;
                return false;
            }
            pageEnd = 0;
        }
        if (!pageEnd) pageEnd = t + [steps[page][1] doubleValue]*.001;
        p.book = page;
        p.work = working;
        return true;
    }
    void act(Pose &p, double t, Event event, bool busy, bool greeting) {
        if (!index) return;
        bool press = (event.type == Input::press && event.action != Event::normal &&
                      event.action != Event::palette) || event.type == Input::touch ||
                     (event.type == Input::release && event.action >= Event::tapHead &&
                      event.action <= Event::tapBody && !busy);
        // An in-progress work salute owns only the arm. Speech, expression
        // and gaze continue on the work face, independently of the page clock.
        bool manual=(event.type==Input::release && event.action==Event::tapHand) ||
                    (event.type==Input::press && event.action==Event::wave);
        bool workSurface=(working && page>=0) || p.face>=8;
        if (index[@"insets"] && (salute.tick>=0 || ((manual || greeting) && workSurface))) {
            if (press && !manual) salute={};
            else {
                salute.step(p,t,manual,greeting);
                if (p.salute>=0) {
                    if (p.face<8) p.face=8;
                    p.work=true;
                    if (page>=0) pageEnd=0;
                    else { expression=p.face; hold=max(hold,t+.25); }
                    return;
                }
            }
        }
        if (press) {
            page = -1;
            if (event.action == Event::read || event.action == Event::closeBook) {
                working = event.action == Event::closeBook;
                page = 0;
                pageEnd = 0;
                arm = -1;
                invitationArm = false;
                greet = false;
            } else if (event.action == Event::stroll) {
                hold = -1;
                nextWalk = t;
            } else if ((event.action == Event::wave || event.action == Event::tapHand) && arm < 0) {
                greet = true;
                hold = -1;
            }
        }
        if (busy || press || p.touch) {
            resumeAt = t+.5;
            if (![index[@"resume"] boolValue]) stride = -1;
        }
        if (busy) {
            arm = -1;
            greet = invitationArm = false;
            // Suspend reading through the turn. Resume in the same outfit.
            if (page >= 0) pageEnd = 0;
            return;
        }
        // Legacy work packages have no arm. Keep their face and suspend the
        // page timer. Rejected candidates must not start or consume the reply.
        if (greeting && arm<0 && !greet && ((working && page>=0) || p.face>=8)) {
            workReply = page>=0 ? 8 : p.face;
            replyEnd = t+1.1;
        }
        if (workReply>=0) {
            if (t<replyEnd && !press) {
                p.face=workReply;
                p.work=true;
                if (page>=0) pageEnd=0;
                else hold=max(hold,replyEnd+.25);
                return;
            }
            workReply=-1;
        }
        // A greeting needs facePaint. Keep the current page and restart its
        // display duration when the arm returns, even if its deadline passed.
        if (arm < 0 && !greet && !greeting && book(p,t)) return;
        auto advance = [&](int &cursor, NSString *track) {
            if (cursor < 0) {
                cursor = 0;
                nextFrame = t + 1./30;
            } else if (t + 1.e-6 >= nextFrame) {
                // Never drop an unpresented key, even after occlusion or a slow decode.
                nextFrame = max(t, nextFrame+1./30);
                if (++cursor >= (int)[index[track] count]) cursor = -1;
            }
            return cursor;
        };
        if (arm >= 0 || greet || greeting) {
            if (page >= 0) pageEnd = 0;
            // An invitation arriving during a manual wave doesn't own that arm.
            if (arm < 0) invitationArm = greeting && !greet;
            greet = false;
            p.wave = advance(arm,@"wave");
            if (arm < 0) invitationArm = false;
            p.face = 0;
            return;
        }
        if (t < resumeAt || t < hold || p.touch) {
            // A passing pointer holds the exact contact. Explicit face or
            // conversation changes may temporarily take over the front view.
            if (stride >= 0 && t >= hold && !press) {
                p.face = 0;
                p.walk = stride;
            }
            nextFrame = t;
            return;
        }
        if (stride < 0 && t < nextWalk) return;
        if (stride < 0) previousX = 0;
        p.walk = advance(stride,@"walk");
        if (stride < 0) {
            nextWalk = t+45;
            return;
        }
        p.face = 0;
        NSArray *row = index[@"walk"][stride];
        double x = [row[2] doubleValue];
        p.travel = x-previousX;
        previousX = x;
    }
    void step(Pose &p, double t, Event event, NSDictionary *packet, bool greeting,
              optional<double> mouthOpen = nullopt) {
        bool speaking = [packet[@"phase"] isEqual:@"speaking"];
        bool listening = [packet[@"phase"] isEqual:@"listening"];
        bool thinking = [packet[@"phase"] isEqual:@"thinking"];
        id style = packet[@"style"];
        id mood = style == NSNull.null ? nil : style[@"state"];
        int face = turnFace(packet);
        // Explicit gestures can interrupt a silent reply. Keep audio-driven
        // speech and its mouth sample independent of the face selection.
        if (face >= 0 && !speaking && (event.type == Input::release || event.type == Input::press))
            dismissed = packet[@"command_id"];
        turnFaceActive = face >= 0 && ![dismissed isEqual:packet[@"command_id"]];
        bool busy = speaking || listening || thinking || turnFaceActive;
        if (!busy && event.type == Input::release) {
            if (event.action == Event::tapBody) {
                expression = (expression+1)%11;
                hold = t+4;
            } else if (event.action == Event::tapHead || event.action == Event::tapFace) {
                bool work = (working && page>=0) || (t<hold && expression>=8);
                bool shy = event.action == Event::tapHead;
                expression = work ? (shy ? 9 : 10) : (shy ? 3 : 4);
                hold = t + (shy ? .95 : .55);
            }
        }
        if (speaking && speechAt < 0) speechAt = t;
        if (!speaking) speechAt = -1;
        if (speaking) {
            double u = t-speechAt;
            p.open = mouthOpen && isfinite(*mouthOpen) ? clamp(*mouthOpen,0.,1.) :
                     (.5-.5*cos(u*2*M_PI*3.7))*(.64+.25*sin(11*u));
            p.smile = [mood isEqual:@"engaged"] ? .84 : [mood isEqual:@"settled"] ? .54 : .22;
        }
        bool warm = [mood isEqual:@"engaged"] || [mood isEqual:@"settled"];
        // E02 has the continuous pupil and brow rig. Use it to look away
        // in thought, keeping the focused E07 listener and manual holds.
        p.face = t < hold ? expression : listening ? 6 : thinking ? 0 :
                 warm ? 1 : [mood isEqual:@"fading"] ? 4 : 0;
        if (busy && working && page >= 0) p.face = speaking ? (warm ? 9 : 8) : 10;
        if (!busy || t < hold || page >= 0) busyWork = -1;
        if (busy && p.face >= 8) busyWork = p.face;
        if (busyWork >= 8) {
            p.face = busyWork;
            p.work = true;
        }
        if (turnFaceActive) {
            // Work has W01, E01 and E07 only. Never borrow a daily outfit.
            bool work = p.work || p.face >= 8 || (working && page >= 0);
            p.face = work ? (face == 0 ? 8 : (face == 1 || face == 3 || face == 5) ? 9 : 10) : face;
            p.work = work;
            if (work) busyWork = p.face;
        }
        if (event.type==Input::press && event.action==Event::palette && [index[@"colors"] boolValue])
            color=(color+1)%3;
        p.color=color;
        act(p,t,event,busy,greeting);
        // A rising inbox edge or one new commit can nod once. Keep this
        // independent of the attested invitation pulse and user gestures.
        if (packet && packet[@"invite"] == NSNull.null) {
            bool review = [packet[@"hasPendingReflection"] boolValue];
            auto sequence = [packet[@"sequence"] longLongValue];
            if ((review && !reviewPending) ||
                ([packet[@"memoryCommittedPulse"] boolValue] && feedbackSequence != sequence))
                feedbackAt = t;
            reviewPending = review;
            feedbackSequence = sequence;
        }
        if (!packet || packet[@"invite"] != NSNull.null || p.touch || event.type != Input::none ||
            p.walk>=0 || p.wave>=0 || p.book>=0 || t-feedbackAt >= .68) feedbackAt = -1;
        if (feedbackAt >= 0) {
            double nod = pow(sin(M_PI*(t-feedbackAt)/.68),2);
            p.h = clamp(p.h+.12*nod,-1.,1.);
            p.b = clamp(p.b-.28*nod,-1.,1.);
            if (!busy && !p.face && nod>.15) p.face = 1;
        }
        double drive=p.h+.16*p.g+.12*vertical.value;
        if (p.wave>=0) drive+=.32*[index[@"wave"][p.wave][0] doubleValue]*sin(.40*p.wave);
        if (p.walk>=0) {
            NSArray *row=index[@"walk"][p.walk];
            drive+=.045*p.travel+(row.count==20 ? .32*[row[7] doubleValue] : 0.);
        }
        p.sway=swing.sample(t,clamp(drive,-1.5,1.5));
        if (!blinkAt || t >= blinkAt+.22) blinkAt = t+4+arc4random_uniform(5001)*.001;
        vertical.input(event);
        double idle=thinking ? -.57+.09*cos(t*1.4) : .38*sin(t*1.5)-.16*cos(t*.8);
        p.dy=vertical.sample(idle,p.focus,1-exp(-clamp(t-gazeAt,0.,.5)*16));
        gazeAt=t;
        if (p.face || p.book>=0 || (p.walk>=0 && [index[@"walk"][p.walk][0] intValue]!=5)) return;
        if (t >= blinkAt) {
            double ms = (t-blinkAt)*1000;
            p.blink = smooth(ms/85)-smooth((ms-120)/100);
        }
        float lift=.28*p.open+.34*p.touch-.18*p.blink-.14*p.dy;
        float arch=.19*sin(t*1.9)+.28*p.touch;
        float tilt=.38*p.g+.10*sin(t*1.3);
        if (thinking && !p.touch) {
            lift -= .18;
            arch += .22;
            tilt += .36;
        }
        p.brows={lift-tilt,arch-tilt,lift+tilt,arch+tilt};
        p.brows=simd_clamp(p.brows,-1.f,1.f);
    }
};
