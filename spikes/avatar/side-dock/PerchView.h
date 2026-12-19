#import "PerchDockAnchor.h"
@class PerchAvatarLayer;

@interface PerchView : NSView
- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar;
- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar back:(PerchAvatarLayer *)back;
- (BOOL)coversPoint:(NSPoint)point;
- (BOOL)needsBreathingCheck:(NSPoint)point;
- (BOOL)retainsHoverAt:(NSPoint)point;
- (void)displayExtension:(CGFloat)amount;
- (void)pulse;
@property(nonatomic) PerchAppearance materialMode;
@property(nonatomic) PerchDockSide dockSide;
@property(nonatomic) BOOL motionPaused;
@end
