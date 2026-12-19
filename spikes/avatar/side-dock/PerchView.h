#import <AppKit/AppKit.h>
@class PerchAvatarLayer;

@interface PerchView : NSView
- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar;
- (BOOL)coversPoint:(NSPoint)point;
- (void)displayExtension:(CGFloat)amount;
@property(nonatomic) BOOL lightMaterial;
@end
