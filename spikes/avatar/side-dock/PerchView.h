#import "PerchDockAnchor.h"
#import "DockExpression.h"
@class CAShapeLayer, PerchAvatarLayer, DockChatView;

@interface PerchView : NSView
- (instancetype)initWithImages:(NSDictionary<NSString *, NSString *> *)images;
- (instancetype)initWithImages:(NSDictionary<NSString *, NSString *> *)images displayScale:(CGFloat)scale;
@property(nonatomic, readonly) BOOL dualPose;
@property(nonatomic, readonly) NSUInteger slotCount;
- (BOOL)hasSlot:(DockExpressionState)state resting:(BOOL)resting;
- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar;
- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar back:(PerchAvatarLayer *)back;
- (BOOL)coversPoint:(NSPoint)point;
- (BOOL)needsBreathingCheck:(NSPoint)point;
- (BOOL)retainsHoverAt:(NSPoint)point;
- (void)displayExpansion:(CGFloat)value extension:(CGFloat)amount;
- (void)displayExtension:(CGFloat)amount;
- (void)pulse;
@property(nonatomic, copy) NSString *soundName;
- (BOOL)muteAt:(NSPoint)point;
- (void)focusRemaining:(NSInteger)seconds total:(NSInteger)total hover:(BOOL)hover;
- (CAShapeLayer *)focusFlare;
- (void)celebrateFocus;
- (BOOL)avatarAt:(NSPoint)point;
@property(nonatomic) DockChatView *chat;
@property(nonatomic) CGFloat expansion;
@property(nonatomic) PerchAppearance materialMode;
@property(nonatomic) PerchDockSide dockSide;
@property(nonatomic) BOOL motionPaused, feeding, auraEnabled;
@property(nonatomic, weak) id<NSDraggingDestination> feedTarget;
@property(nonatomic) BOOL hoveringRest, whispering, hoveringPerch;
@property(nonatomic, readonly) DockExpressionState expression;
// nil releases the Core projection back to local interaction feedback.
@property(nonatomic, copy) NSNumber *projectedMood;
- (void)remembered;
- (void)showExpression:(DockExpressionState)state;
@end
