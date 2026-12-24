#import <QuartzCore/QuartzCore.h>
#import "DockExpression.h"

@interface PerchAvatarLayer : CALayer
- (instancetype)initWithPNG:(NSString *)path;
- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve;
- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve fittedPose:(BOOL)pose;
- (CGFloat)registrationEdgeVertical:(BOOL)vertical;
// Normalized spans along the cut, measured before the side grip is fitted.
- (NSArray<NSValue *> *)contactSpansVertical:(BOOL)vertical;
- (void)fitGripAndHem;
- (BOOL)loadSlots:(NSString *)directory pose:(NSString *)pose back:(CALayer *)back fit:(BOOL)fit scale:(CGFloat)scale;
- (BOOL)usingSlot;
- (NSUInteger)slotCount;
- (BOOL)hasSlot:(DockExpressionState)state;
- (BOOL)hasBlink;
- (void)showSlot:(DockExpressionState)state contact:(CALayer *)contact back:(CALayer *)back
        duration:(CGFloat)duration;
- (BOOL)breathingCrossesPoint:(CGPoint)point;
- (BOOL)coversPointInParent:(CGPoint)point;
- (BOOL)nearPointInParent:(CGPoint)point radius:(CGFloat)radius;
- (CALayer *)frostedBackdrop;
@end
