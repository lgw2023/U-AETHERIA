#import "PetTouch.h"
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>

@interface SmileLoad : NSOperation
@property(copy) NSImage *(^prepare)(void);
@property(strong) NSImage *image;
@end

@implementation SmileLoad
- (void)main {
    if (!self.cancelled) self.image = self.prepare();
    self.prepare = nil;
}
@end

@implementation PetTouch {
    NSOperationQueue *_queue;
    SmileLoad *_operation;
    NSURL *_log;
    NSMutableArray *_events;
    NSDictionary *_request;
    PortraitView *_source, *_overlay;
    __weak NSImage *_original;
    NSTimer *_deadline;
    NSUInteger _serial, _loads, _assignments;
}
- (instancetype)initWithStage:(NSView *)stage log:(NSURL *)url {
    if ((self = [super init])) {
        _overlay = [[PortraitView alloc] initWithFrame:stage.bounds];
        _overlay.imageScaling = NSImageScaleProportionallyUpOrDown;
        _overlay.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        _overlay.accessibilityLabel = url ? @"轻触 · 自然微笑" : @"主动陪伴 · 自然微笑";
        _overlay.hidden = YES;
        [stage addSubview:_overlay];
        _log = url;
        _events = [NSMutableArray new];
        _queue = [NSOperationQueue new];
        _queue.maxConcurrentOperationCount = 1;
    }
    return self;
}
- (BOOL)active { return _request != nil; }
- (BOOL)loading { return _operation != nil; }
- (PortraitView *)visiblePortrait { return _overlay.hidden ? nil : _overlay; }
- (void)record:(NSString *)phase reason:(NSString *)reason at:(double)time {
    if (!_log) return;
    NSDictionary *event = @{@"phase":phase, @"reason":reason, @"ms":@(time), @"token":@(_serial),
        @"selection":_request[@"selection"] ?: @"", @"outfit":_request[@"outfit"] ?: @"",
        @"loads":@(_loads), @"assignments":@(_assignments), @"window":_request[@"window"] ?: @0, @"loading":@(self.loading),
        @"temporary":@(_overlay.image != nil), @"timer":@(_deadline.valid)};
    if (_events.count == 64) [_events removeObjectAtIndex:0];
    [_events addObject:event];
    [_events writeToURL:_log atomically:YES];
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue]) evidence(@{@"kind":@"pet_touch", @"event":event});
#endif
}
- (void)skip:(NSString *)reason { [self record:@"skipped" reason:reason at:nowMs()]; }
- (void)end:(NSString *)phase reason:(NSString *)reason {
    if (!_request) return;
    [_operation cancel];
    [_deadline invalidate];
    _deadline = nil;
    if (_overlay.image) {
        _overlay.hidden = YES;
        _overlay.image = nil;
        _source.alphaValue = 1;
        if ([phase isEqual:@"completed"] || [phase isEqual:@"failed"]) {
            [_source.window displayIfNeeded];
            [CATransaction flush];
        }
    }
    [self record:phase reason:reason at:nowMs()];
    _request = nil;
    _source = nil;
    _original = nil;
    if (self.didEnd) self.didEnd(phase, reason);
}
- (void)retire:(NSString *)reason { [self end:@"cancelled" reason:reason]; }
- (BOOL)valid:(NSUInteger)token {
    return token == _serial && _request && _source.image == _original && [_request isEqual:self.currentScope()];
}
- (void)display:(NSImage *)image token:(NSUInteger)token {
    if (!_request || token != _serial) return;
    if (![self valid:token]) { [self retire:@"scope"]; return; }
    if (!image) { [self end:@"failed" reason:@"resource"]; return; }
    [self record:@"ready" reason:@"" at:nowMs()];
    ++_assignments;
    _overlay.image = image;
    _overlay.hidden = NO;
    _source.alphaValue = 0;
#ifdef PET_INSTRUMENTATION
    _overlay.preventDraw = [self.drawFixture isEqual:@"fail"];
    if ([self.drawFixture isEqual:@"late"]) {
        __weak PetTouch *weak = self;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC),dispatch_get_main_queue(), ^{
            PetTouch *s = weak;
            if ([s valid:token]) [s->_overlay displayForReceipt];
        });
        _overlay.preventDraw = YES;
    }
    self.drawFixture = nil;
#endif
    [_overlay displayForReceipt];
    double visible = _overlay.lastVisibleDrawMs;
    if (!visible) { [self end:@"failed" reason:@"undrawn"]; return; }
    [CATransaction flush];
    __weak PetTouch *weak = self;
    _deadline = [NSTimer timerWithTimeInterval:MAX(0., (visible+1000-nowMs())/1000.) repeats:NO block:^(NSTimer *timer) {
        PetTouch *s = weak;
        if (!s || timer != s->_deadline || token != s->_serial) return;
        if ([s valid:token]) [s end:@"completed" reason:@""];
        else [s retire:@"scope"];
    }];
    [NSRunLoop.mainRunLoop addTimer:_deadline forMode:NSRunLoopCommonModes];
    [self record:@"visible" reason:@"" at:visible];
    if (self.didPresent) self.didPresent(image, visible);
}
- (void)request:(NSDictionary *)scope source:(PortraitView *)source load:(NSImage *(^)(void))load {
    if (_request || _operation) { [self skip:_request ? @"coalesced" : @"retiring_load"]; return; }
    _request = [scope copy];
    NSUInteger token = ++_serial;
    _source = source;
    _original = source.image;
    ++_loads;
    [self record:@"accepted" reason:@"" at:nowMs()];
    __weak PetTouch *weak = self;
    SmileLoad *operation = [SmileLoad new];
    operation.prepare = load;
    __weak SmileLoad *weakOp = operation;
    operation.completionBlock = ^{
        dispatch_async(dispatch_get_main_queue(), ^{
            PetTouch *s = weak;
            SmileLoad *finished = weakOp;
            if (!s || !finished || s->_operation != finished) return;
            s->_operation = nil;
            NSImage *image = finished.image;
            if (!image || !s.validateDraw || ![s valid:token]) {
                [s display:image token:token];
                return;
            }
            s.validateDraw(^(BOOL allowed) {
                PetTouch *owner = weak;
                if (allowed) [owner display:image token:token];
                else if ([owner valid:token]) [owner retire:@"validation"];
            });
        });
    };
    _operation = operation;
    [_queue addOperation:operation];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)metrics {
    return @{@"active":@(self.active), @"loading":@(self.loading), @"temporary":@(_overlay.image != nil),
             @"timer":@(_deadline.valid), @"callback":@(_operation != nil || _deadline != nil),
             @"loads":@(_loads), @"assignments":@(_assignments)};
}
#endif
- (void)finish {
    [self retire:@"exit"];
    [_queue waitUntilAllOperationsAreFinished];
    _operation = nil;
    [self record:@"cleanup" reason:@"" at:nowMs()];
}
@end
