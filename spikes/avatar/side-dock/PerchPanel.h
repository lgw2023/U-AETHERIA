#import <AppKit/AppKit.h>
@class PerchView;

@interface PerchPanel : NSPanel
- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences;
- (void)present;
- (void)updatePointer:(NSPoint)screenPoint;
- (void)resetPosition:(id)sender;
@property(nonatomic, copy) void (^onExpandRequested)(void);
@property(nonatomic, readonly, getter=isHovering) BOOL hovering;
@end
