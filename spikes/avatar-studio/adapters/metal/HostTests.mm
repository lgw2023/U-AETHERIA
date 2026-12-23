// Foundation only. Exercise the same receiver as the native window.
#import <Foundation/Foundation.h>
#include "Motion.hpp"

#ifdef AETHERIA_SIDE_DOCK
static void speechSlots() {
    Motion m{};
    m.floating.rig = @{@"portrait":@YES, @"period":@4, @"states":@{}};
    for (unsigned slot = 1; slot <= 6; ++slot) {
        Pose p;
        double t = slot/60.;
        check(m.next(t,{},p,.9,true,slot,1) && p.viseme == slot && p.open > 0,"R speech slot");
        m.publish(p,t);
    }
    Pose silent;
    check(m.next(.12,{},silent,nullopt,false,0,2) && !silent.viseme && !silent.open &&
          silent.lips == std::array<float,7>{1},"R immediate stop");
    puts("PASS R speech slots 1..6 and first silent frame");
}

static void focusTracks(bool floating) {
    Motion m{};
    if (floating) {
        m.floating.rig = @{@"tracks":@{@"secondary":@[@[@"frame",@500,@NO,@0]]},
                           @"period":@4, @"states":@{@"idle":@[@0,@0,@0,@1]}};
        m.floating.hasInsets = true;
    } else {
        m.stage.index = @{@"work":@[@[@"frame",@500]], @"wave":@[@[@0]]};
    }
    Pose first, retry, middle, end, wave;
    m.dockAction = Event::closeBook;
    check(m.next(0,{},first) && m.next(.01,{},retry),"retry rejected frame");
    check(floating ? [retry.frameKey isEqual:@"frame"] : retry.book==0 && retry.work,"read");
    m.publish(retry,.01);
    check(m.dockBook && m.dockAction==Event::normal && m.attention.phase==Attention::idle,"no pointer capture");
    m.dockClosing = true;
    m.next(.1,{},middle);
    check(floating ? middle.frameKey!=nil : middle.book==0,"hold until boundary");
    check(m.next(.52,{},end) && !end.frameKey && end.book<0,"release at boundary");
    m.publish(end,.52);
    check(!m.dockClosing && !m.dockBook,"no stale book");
    m.dockAction = Event::wave;
    check(m.next(1,{},wave) && (floating ? wave.salute==0 : wave.wave==0),"celebrate");
    m.publish(wave,1);
    check(!m.waveRequested && m.invite==-1 && m.contribution==0,"no invitation claim");
}
#endif

int main() {
    @autoreleasepool {
#ifdef AETHERIA_SIDE_DOCK
        speechSlots();
        focusTracks(false);
        focusTracks(true);
        puts("PASS C03 and FLOAT focus publication, boundary and wave");
#endif
        Motion m{};
        double now=floor(wall());
        NSDictionary *binding=@{@"core_epoch":@"0123456789abcdef0123456789abcdef",
                                @"presentation_generation":@1};
        NSMutableDictionary *row=[binding mutableCopy];
        [row addEntriesFromDictionary:@{@"command_id":[NSString stringWithFormat:@"%064d",1],
            @"sequence":@1, @"phase":@"idle", @"expires_at":@(now+2000),
            @"style":NSNull.null, @"invite":NSNull.null}];
        for (id bad in @[@{},NSNull.null,@{@"core_epoch":binding[@"core_epoch"]},
                        @{@"core_epoch":binding[@"core_epoch"],@"presentation_generation":@YES},
                        @{@"core_epoch":@"x",@"presentation_generation":@1}]) {
            m.binding=bad;
            check(!m.acceptBound(row,now),"unbound");
        }
        m.binding=binding;
        for (NSDictionary *patch in @[@{@"sequence":@YES}, @{@"presentation_generation":@2},
                @{@"expires_at":@(now+2001)}, @{@"expires_at":@(now)},
                @{@"phase":@"unknown"}, @{@"style":@{@"state":@"engaged",@"intensity":@"low"}},
                @{@"invite":@{@"event_id":@"x"}}, @{@"hasPendingReflection":@1},
                @{@"memoryCommittedPulse":NSNull.null}, @{@"mouthOpen":@1}, @{@"wave":@YES},
                @{@"blink":@1}, @{@"gaze":@1}, @{@"passThrough":@YES}]) {
            NSMutableDictionary *bad=[row mutableCopy];
            [bad addEntriesFromDictionary:patch];
            check(!m.acceptBound(bad,now) && !m.packet,"invalid input side effect");
        }
        row[@"memoryCommittedPulse"]=@YES;
        row[@"hasPendingReflection"]=@YES;
        row[@"turnExpression"]=@42;
        check(m.acceptBound([row copy],now) && !m.packet[@"turnExpression"],"expression fallback");
        check(!m.acceptBound(row,now),"sequence replay");
        m.seedFeedback();
        check(m.stage.feedbackSequence==1 && m.floating.seen==1 &&
              m.stage.reviewPending && m.floating.reviewing,"replacement feedback edges");
        int slot=0;
        for (NSString *name in @[@"neutral",@"happy",@"surprised",@"shy",@"pout",@"warm_laugh",
                                  @"serious",@"sad",@"annoyed",@"comfort"]) {
            row[@"sequence"]=@(++slot+1);
            row[@"turnExpression"]=name;
            check(m.acceptBound([row copy],now) &&
                  turnFace(m.packet)==(slot==9 ? 4 : slot==10 ? 7 : slot-1),"expression");
        }
        row[@"invite"]=@{@"event_id":binding[@"core_epoch"]};
        row[@"sequence"]=@12;
        row[@"phase"]=@"speaking";
        check(!m.acceptBound(row,now),"busy invitation");
        row[@"phase"]=@"idle";
        check(m.acceptBound([row copy],now) && m.invite==-2 && !m.packet[@"turnExpression"],"invitation");
        m.cancelPulse();
        row[@"sequence"]=@13;
        check(m.acceptBound([row copy],now) && m.invite==-1,"cancelled event replay");
        row[@"sequence"]=@14;
        NSString *old=row[@"command_id"];
        row[@"command_id"]=[NSString stringWithFormat:@"%064d",2];
        check(m.acceptBound([row copy],now),"replacement");
        row[@"sequence"]=@15;
        row[@"command_id"]=old;
        check(!m.acceptBound(row,now),"retired command");
        puts("PASS bound receiver, flags, face slots, feedback, invite cancellation and replay");
    }
}
