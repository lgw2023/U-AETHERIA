#import "NaturalIdleClock.h"
#import <QuartzCore/QuartzCore.h>

static double clockMs() { return CACurrentMediaTime() * 1000.; }
@implementation NaturalIdleClock {
    NSDictionary *_scope;
    NSTimer *_timer;
    NSUInteger _generation, _phase;
    double _planned, _wait, _start;
    NSMutableArray *_frames;
#ifdef PET_INSTRUMENTATION
    NSUInteger _testPhase;
    void (^_testAction)(dispatch_block_t);
    dispatch_block_t _testReplay;
#endif
}
- (NSUInteger)pendingTimers { return _timer.valid ? 1 : 0; }
- (void)arm:(double)deadline {
    NSUInteger token = _generation;
    __weak NaturalIdleClock *weak = self;
    void (^deliver)(NSTimer *) = ^(NSTimer *timer) {
        NaturalIdleClock *s = weak;
        if (!s || s->_generation != token || timer != s->_timer) return;
        s->_timer = nil;
        [s fired:deadline];
    };
    _timer = [NSTimer timerWithTimeInterval:MAX(0., deadline-clockMs())/1000. repeats:NO block:deliver];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
#ifdef PET_INSTRUMENTATION
    NSTimer *current = _timer;
    _testReplay = ^{ deliver(current); };
    [self dispatchTestAction];
#endif
}
#ifdef PET_INSTRUMENTATION
- (double)testWaitDeadlineMs { return _scope && !_phase ? _planned + _wait : 0; }
- (void)dispatchTestAction {
    if (!_testAction || !_timer.valid || _testPhase != _phase) return;
    void (^action)(dispatch_block_t) = _testAction; _testAction = nil;
    dispatch_block_t replay = _testReplay;
    NSUInteger generation = _generation, phase = _phase;
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self->_generation == generation && self->_phase == phase) action(replay);
    });
}
- (void)atPhase:(NSUInteger)phase once:(void (^)(dispatch_block_t))action {
    _testPhase = phase; _testAction = [action copy]; [self dispatchTestAction];
}
#endif
- (void)reconcile {
    NSDictionary *scope = self.currentScope();
    if (_scope == scope || [_scope isEqual:scope]) return;
    [self retire:@"scope"];
    if (!scope) return;
    _scope = [scope copy];
    _planned = clockMs();
    _wait = 4000 + arc4random_uniform(5001);
    [self arm:_planned + _wait];
}
- (void)retire:(NSString *)reason {
    if (!_scope) return;
    NSUInteger token = _generation++;
    [_timer invalidate]; _timer = nil;
#ifdef PET_INSTRUMENTATION
    _testReplay = nil;
#endif
    NSDictionary *scope = _scope; _scope = nil;
    NSDictionary *restore = _phase ? self.releaseFrame() : nil;
    if ([reason isEqual:@"completed"] && ![restore[@"draw_ms"] doubleValue]) reason = @"restore_unavailable";
    NSDictionary *record = @{@"id":@(token), @"planned_ms":@(_planned), @"wait_ms":@(_wait),
        @"result":reason, @"phases":_frames ?: @[], @"restore":restore ?: @{},
        @"end_ms":@(clockMs()), @"period_ms":scope[@"period_ms"], @"pending_timers":@(self.pendingTimers)};
    _phase = 0; _frames = nil;
    if (self.didEnd) self.didEnd(record);
}
- (void)fired:(double)deadline {
    if (![_scope isEqual:self.currentScope()]) { [self retire:@"scope"]; return; }
    double now = clockMs();
    if (now < deadline) { [self arm:deadline]; return; }
    double cycle = [_scope[@"period_ms"] doubleValue];
    const double ends[] = {70,150,220};
    BOOL missedOpportunity = _phase > 0 && _phase < 3 && now + cycle > _start + ends[_phase];
    if (now-deadline > 2*cycle || missedOpportunity) {
        [self retire:@"late"]; [self reconcile]; return;
    }
    if (_phase == 3) { [self retire:@"completed"]; [self reconcile]; return; }
    NSString *code = _phase == 1 ? @"B02" : @"B01";
    NSDictionary *assigned = self.assign(code);
    if (!assigned) { [self retire:@"owner_changed"]; return; }
    if (!_phase) { _frames = [NSMutableArray new]; _start = [assigned[@"at_ms"] doubleValue]; }
    [_frames addObject:assigned];
    ++_phase;
    if (![assigned[@"draw_ms"] doubleValue]) { [self retire:@"draw_unavailable"]; return; }
    [self arm:_start + ends[_phase-1]];
}
@end
