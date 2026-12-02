#import "../pet/NaturalIdleClock.h"
#import <QuartzCore/QuartzCore.h>

static NSDictionary *frame(NSString *code) {
    NSNumber *now = @(CACurrentMediaTime() * 1000.);
    return @{@"code":code, @"at_ms":now, @"draw_ms":now};
}

// Exercise the production one-shot clock. Native drawing is covered separately.
int main() {
    @autoreleasepool {
        for (NSUInteger phase = 0; phase <= 3; ++phase) {
            NaturalIdleClock *clock = [NaturalIdleClock new];
            __block NSDictionary *scope = @{@"period_ms":@(1000./60.)};
            __block NSDictionary *end = nil;
            NSMutableArray *writes = [NSMutableArray new];
            clock.currentScope = ^NSDictionary *{ return scope; };
            clock.assign = ^NSDictionary *(NSString *code) { [writes addObject:code]; return frame(code); };
            clock.releaseFrame = ^NSDictionary *{ [writes addObject:@"E02"]; return frame(@"E02"); };
            clock.didEnd = ^(NSDictionary *record) { end = record; };
            __weak NaturalIdleClock *weak = clock;
            [clock atPhase:phase once:^(dispatch_block_t retired) {
                scope = nil;
                [weak reconcile];
                NSUInteger count = writes.count;
                retired();
                assert(count == writes.count);
            }];
            [clock reconcile];
            assert(clock.pendingTimers == 1);
            NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:12];
            while (!end && deadline.timeIntervalSinceNow > 0) {
                [clock reconcile]; // Identical projections preserve the original deadline.
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.02]];
            }
            assert([end[@"result"] isEqual:@"scope"] && [end[@"phases"] count] == phase);
            assert([end[@"wait_ms"] doubleValue] >= 4000 && [end[@"wait_ms"] doubleValue] <= 9000);
            assert(clock.pendingTimers == 0 && writes.count == (phase ? phase + 1 : 0));
            if (phase) assert([writes.lastObject isEqual:@"E02"]);
        }
    }
    return 0;
}

