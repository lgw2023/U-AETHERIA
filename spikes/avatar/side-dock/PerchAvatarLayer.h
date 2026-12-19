#import <QuartzCore/QuartzCore.h>

@interface PerchAvatarLayer : CALayer
- (instancetype)initWithPNG:(NSString *)path;
- (BOOL)coversPointInParent:(CGPoint)point;
@end
