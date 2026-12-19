#import "PerchView.h"
#import "PerchAvatarLayer.h"
#import "PerchGeometry.h"

using namespace perch;

static id color(unsigned rgb, CGFloat alpha) {
    return (__bridge id)[NSColor colorWithSRGBRed:(rgb >> 16) / 255.
                                           green:((rgb >> 8) & 255) / 255.
                                            blue:(rgb & 255) / 255.
                                           alpha:alpha].CGColor;
}

@implementation PerchView {
    NSVisualEffectView *_glass;
    PerchAvatarLayer *_avatar;
    CAGradientLayer *_mist, *_rim;
    CAShapeLayer *_fill, *_line, *_halo, *_refraction;
    CALayer *_beacon;
}

- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar {
    if (!(self = [super initWithFrame:NSMakeRect(0, 0, width, height)])) return nil;
    self.wantsLayer = YES;
    _glass = [[NSVisualEffectView alloc] initWithFrame:self.bounds];
    _glass.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    _glass.state = NSVisualEffectStateActive;
    [self addSubview:_glass];

    // Separate sibling above the backdrop so its mask never cuts the portrait or glow.
    NSView *surface = [[NSView alloc] initWithFrame:self.bounds];
    surface.wantsLayer = YES;
    [self addSubview:surface];
    CALayer *root = surface.layer;
    _mist = [CAGradientLayer layer];
    _mist.frame = self.bounds;
    _mist.startPoint = CGPointMake(0.9, 1);
    _mist.endPoint = CGPointMake(0.6, 0);
    _fill = [CAShapeLayer layer];
    _fill.frame = self.bounds;
    _mist.mask = _fill;
    [root addSublayer:_mist];

    // Clip the wider reflection to the inside of the glass.
    CAGradientLayer *reflection = [CAGradientLayer layer];
    reflection.frame = self.bounds;
    reflection.colors = @[color(0xb4abff, 0), color(0xe4e2ff, .16), color(0x9991ff, .04),
                          color(0xeceaff, .12), color(0xb4abff, 0)];
    _refraction = [CAShapeLayer layer];
    _refraction.frame = self.bounds;
    _refraction.fillColor = nil;
    _refraction.strokeColor = NSColor.whiteColor.CGColor;
    _refraction.lineWidth = 5;
    reflection.mask = _refraction;
    [_mist addSublayer:reflection];

    _halo = [CAShapeLayer layer];
    _line = [CAShapeLayer layer];
    for (CAShapeLayer *stroke in @[_halo, _line]) {
        stroke.frame = self.bounds;
        stroke.fillColor = nil;
        stroke.lineWidth = 0.85;
        stroke.strokeColor = NSColor.whiteColor.CGColor;
    }
    _halo.strokeColor = (__bridge CGColorRef)color(0xb6a6ff, 0.16);
    _halo.shadowColor = (__bridge CGColorRef)color(0xb097ff, 1);
    _halo.shadowOffset = CGSizeZero;
    _halo.shadowRadius = 4.5;
    _halo.shadowOpacity = 0.48;
    [root addSublayer:_halo];

    _rim = [CAGradientLayer layer];
    _rim.frame = self.bounds;
    _rim.mask = _line;
    _rim.locations = @[@0, @0.19, @0.34, @0.54, @0.73, @1];
    [root addSublayer:_rim];

    _beacon = [CALayer layer];
    _beacon.frame = CGRectMake(110, 67, 4, 4);
    _beacon.cornerRadius = 2;
    _beacon.shadowOffset = CGSizeZero;
    _beacon.shadowColor = (__bridge CGColorRef)color(0xb89aff, 1);
    _beacon.shadowRadius = 4;
    _beacon.shadowOpacity = 1;
    [root addSublayer:_beacon];
    if (!NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) {
        CABasicAnimation *pulse = [CABasicAnimation animationWithKeyPath:@"opacity"];
        pulse.fromValue = @0.42;
        pulse.toValue = @1;
        pulse.duration = 2.4;
        pulse.autoreverses = YES;
        pulse.repeatCount = HUGE_VALF;
        pulse.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
        [_beacon addAnimation:pulse forKey:@"breath"];
    }
    avatar.shadowOpacity = .25;
    avatar.shadowColor = (__bridge CGColorRef)color(0x0c0a23, 1);
    avatar.shadowOffset = CGSizeMake(1, -2);
    avatar.shadowRadius = 3.5;
    _avatar = avatar;
    [root addSublayer:avatar];
    self.lightMaterial = NO;
    [self displayExtension:0];
    return self;
}

- (void)viewDidChangeBackingProperties {
    [super viewDidChangeBackingProperties];
    CGFloat scale = self.window.backingScaleFactor ?: 1;
    for (CALayer *layer in @[_fill, _line, _halo, _refraction]) layer.contentsScale = scale;
}

- (void)setLightMaterial:(BOOL)light {
    _lightMaterial = light;
    _glass.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    _glass.material = light ? NSVisualEffectMaterialPopover : NSVisualEffectMaterialHUDWindow;
    _mist.colors = light ? @[color(0xedefff, .18), color(0xaaa5e7, .25)]
                         : @[color(0x121426, .28), color(0x373264, .17), color(0x1e1b3a, .38)];
    unsigned violet = light ? 0x8173d9 : 0xa79bff;
    _rim.colors = @[color(violet, 0), color(violet, .72), color(0xf6f5ff, 1),
                    color(violet, .6), color(0xedeaff, .96), color(violet, 0)];
    _beacon.backgroundColor = (__bridge CGColorRef)color(light ? 0x8673db : 0xf6edff, 1);
}

- (void)displayExtension:(CGFloat)amount {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    CGPathRef fill = contour(amount, true);
    _fill.path = fill;
    CGPathRelease(fill);
    _glass.maskImage = [NSImage imageWithSize:self.bounds.size flipped:NO drawingHandler:^BOOL(NSRect) {
        CGContextRef ctx = NSGraphicsContext.currentContext.CGContext;
        CGPathRef shape = contour(amount, true);
        CGContextAddPath(ctx, shape);
        CGContextFillPath(ctx);
        CGPathRelease(shape);
        return YES;
    }];
    CGPathRef curve = contour(amount, false);
    _refraction.path = curve;
    _line.path = curve;
    _halo.path = curve;
    // A broader light source gives the rim a soft falloff without widening its hit area.
    CGPathRef glow = CGPathCreateCopyByStrokingPath(curve, nullptr, 5, kCGLineCapButt, kCGLineJoinRound, 1);
    _halo.shadowPath = glow;
    CGPathRelease(glow);
    CGPathRelease(curve);
    _rim.opacity = .78 + .22 * amount / lift;
    _halo.opacity = .60 + .40 * amount / lift;
    [CATransaction commit];
}

- (BOOL)coversPoint:(NSPoint)point {
    return inGlass(_fill.path, point) || [_avatar coversPointInParent:point];
}
@end
