#import <QuartzCore/QuartzCore.h>

@interface PerchAvatarLayer : CALayer
- (instancetype)initWithPNG:(NSString *)path;
- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve;
- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve fittedPose:(BOOL)pose;
- (CGFloat)registrationEdgeVertical:(BOOL)vertical;
// Normalized spans along the cut, measured before the side grip is fitted.
- (NSArray<NSValue *> *)contactSpansVertical:(BOOL)vertical;
- (void)fitGripAndHem;
- (BOOL)breathingCrossesPoint:(CGPoint)point;
- (BOOL)coversPointInParent:(CGPoint)point;
- (BOOL)nearPointInParent:(CGPoint)point radius:(CGFloat)radius;
- (CALayer *)frostedBackdrop;
@end
