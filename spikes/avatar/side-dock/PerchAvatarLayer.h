#import <QuartzCore/QuartzCore.h>

@interface PerchAvatarLayer : CALayer
- (instancetype)initWithPNG:(NSString *)path;
- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve;
- (BOOL)breathingCrossesPoint:(CGPoint)point;
- (BOOL)coversPointInParent:(CGPoint)point;
- (BOOL)nearPointInParent:(CGPoint)point radius:(CGFloat)radius;
- (CALayer *)frostedBackdrop;
@end
