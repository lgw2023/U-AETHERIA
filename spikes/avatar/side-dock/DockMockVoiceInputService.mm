#import "DockVoiceInputService.h"

@implementation DockMockVoiceInputService {
    NSTimer *_timer;
}
- (void)start:(void (^)(NSString *))update {
    [self stop];
    NSArray *phrases = @[@"今晚",@"的雨",@"很轻，",@"我们",@"继续",@"写晚舟",@"的故事",@"吧。"];
    __block NSUInteger i = 0;
    NSMutableString *text = [NSMutableString string];
    _timer = [NSTimer scheduledTimerWithTimeInterval:.46 repeats:YES block:^(NSTimer *timer) {
        [text appendString:phrases[i++]];
        update([text copy]);
        if (i==phrases.count) [timer invalidate];
    }];
    [_timer fire];
}
- (void)stop {
    [_timer invalidate];
    _timer = nil;
}
- (void)dealloc { [_timer invalidate]; }
@end
