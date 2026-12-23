#import "DockMockProactiveService.h"

@implementation DockMockProactiveService {
    DockMemoryCard *_story;
    NSUInteger _index;
    NSTimer *_demo;
}
@synthesize revoked = _revoked, deliver = _deliver, suppressed = _suppressed, mutedUntil = _mutedUntil, demoEnabled = _demoEnabled;

- (instancetype)initWithChat:(id<DockChatService>)chat {
    if ((self = [super init])) _story = [chat memoriesMatching:@"晚舟"].firstObject.card;
    return self;
}

- (void)schedule {
    [_demo invalidate];
    _demo = nil;
    if (!_demoEnabled || _suppressed || !_deliver) return;
    __weak DockMockProactiveService *weak = self;
    _demo = [NSTimer scheduledTimerWithTimeInterval:MAX(90.,_mutedUntil.timeIntervalSinceNow + 1)
        repeats:NO block:^(NSTimer *) {
            [weak preview];
            [weak schedule];
        }];
    _demo.tolerance = 5;
}

- (void)setDemoEnabled:(BOOL)value { _demoEnabled = value; [self schedule]; }
- (void)setMutedUntil:(NSDate *)date { _mutedUntil = [date copy]; [self schedule]; }
- (void)setSuppressed:(BOOL)value {
    if (_suppressed == value) return;
    _suppressed = value;
    [self schedule];
}

- (void)preview {
    NSArray *lines = @[@"刚才想到「晚舟」的新段落了。", @"写了好久，要不要活动一下？",
                       @"要不要一起歇一会儿，听听窗外的声音？", @"我去倒杯水。你也喝一口？"];
    NSUInteger i = _index++ % lines.count;
    [self inject:[[DockWhisperItem alloc] initWithText:lines[i] memory:i ? nil : _story]];
}

- (void)inject:(DockWhisperItem *)item {
    if (_deliver && !_suppressed && _mutedUntil.timeIntervalSinceNow <= 0) _deliver(item);
}

- (void)acknowledge:(DockWhisperItem *)item receipt:(DockWhisperReceipt)receipt {
    _lastItem = item;
    _lastReceipt = receipt;
}

- (void)invalidate {
    self.demoEnabled = NO;
    self.deliver = nil;
    void (^notify)(void) = _revoked;
    _revoked = nil;
    if (notify) notify();
}
- (void)dealloc { [_demo invalidate]; }
@end
