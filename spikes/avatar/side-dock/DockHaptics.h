#import <AppKit/AppKit.h>

@interface DockHaptics : NSObject
@property(nonatomic) BOOL enabled;
@property(nonatomic, copy) void (^recorder)(NSHapticFeedbackPattern);
- (void)play:(NSHapticFeedbackPattern)pattern;
@end
