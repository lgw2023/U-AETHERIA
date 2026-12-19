#import "PerchDockAnchor.h"
@class PerchView;

@interface PerchPanel : NSPanel
- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences;
- (void)present;
- (void)updatePointer:(NSPoint)screenPoint;
- (void)resetPosition:(id)sender;
@property(nonatomic, readonly) PerchDockAnchor dockAnchor;
@property(nonatomic, copy) void (^onExpandRequested)(PerchDockAnchor anchor);
@property(nonatomic, readonly, getter=isHovering) BOOL hovering;
@end
