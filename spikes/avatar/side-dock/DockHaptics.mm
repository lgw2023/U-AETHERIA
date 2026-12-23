#import "DockHaptics.h"

@implementation DockHaptics
- (void)play:(NSHapticFeedbackPattern)pattern {
    if (!_enabled) return;
    if (_recorder) _recorder(pattern);
    else [NSHapticFeedbackManager.defaultPerformer performFeedbackPattern:pattern
        performanceTime:NSHapticFeedbackPerformanceTimeNow];
}
@end
