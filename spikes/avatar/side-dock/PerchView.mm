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
    CALayer *_beacon, *_back, *_contact;
    CAShapeLayer *_ripple;
    CGPoint _anchor;
    CGPathRef _exitBand;
}

- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar {
    return [self initWithAvatar:avatar back:nil];
}

- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar back:(PerchAvatarLayer *)back {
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
    CALayer *interior = [CALayer layer];
    interior.name = @"interior";
    interior.frame = self.bounds;
    [root addSublayer:interior];
    _fill = [CAShapeLayer layer];
    _fill.frame = self.bounds;
    interior.mask = _fill;
    if (back) {
        _back = [back frostedBackdrop];
        _back.name = @"back";
        if (_back) [interior addSublayer:_back];
    }
    _mist = [CAGradientLayer layer];
    _mist.name = @"mist";
    _mist.frame = self.bounds;
    _mist.startPoint = CGPointMake(0.9, 1);
    _mist.endPoint = CGPointMake(0.6, 0);
    [interior addSublayer:_mist];

    // The portrait covers its duplicate. Only the silhouette's soft contact
    // shadow spills onto the glass, never into the transparent margin.
    _contact = [CALayer layer];
    _contact.name = @"contact";
    _contact.contents = avatar.contents;
    _contact.bounds = avatar.bounds;
    _contact.shadowColor = (__bridge CGColorRef)color(0x0c092a, 1);
    _contact.shadowOffset = CGSizeMake(3, -4);
    _contact.shadowRadius = 6;
    _contact.shadowOpacity = .48;
    [interior addSublayer:_contact];

    _ripple = [CAShapeLayer layer];
    _ripple.name = @"ripple";
    _ripple.bounds = CGRectMake(0, 0, 44, 44);
    _ripple.position = CGPointMake(112, 69);
    CGPathRef circle = CGPathCreateWithEllipseInRect(_ripple.bounds, nullptr);
    _ripple.path = circle;
    CGPathRelease(circle);
    _ripple.fillColor = (__bridge CGColorRef)color(0xc8beff, .16);
    _ripple.strokeColor = (__bridge CGColorRef)color(0xe7ddff, .9);
    _ripple.opacity = 0;
    [interior addSublayer:_ripple];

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
    _rim.name = @"rim";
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
    avatar.name = @"front";
    avatar.shadowOpacity = .36;
    avatar.shadowColor = (__bridge CGColorRef)color(0xa097ff, 1);
    avatar.shadowOffset = CGSizeMake(-1, 1);
    avatar.shadowRadius = 2.8;
    _avatar = avatar;
    _anchor = avatar.position;
    [root addSublayer:avatar];
    self.materialMode = PerchDark;
    self.motionPaused = NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
    [self displayExtension:0];
    return self;
}

- (void)viewDidChangeBackingProperties {
    [super viewDidChangeBackingProperties];
    CGFloat scale = self.window.backingScaleFactor ?: 1;
    for (CALayer *layer in @[_fill, _line, _halo, _refraction]) layer.contentsScale = scale;
}

- (void)dealloc {
    if (_exitBand) CGPathRelease(_exitBand);
}

- (void)viewDidChangeEffectiveAppearance {
    [super viewDidChangeEffectiveAppearance];
    if (_glass && _materialMode == PerchFollowSystem) self.materialMode = PerchFollowSystem;
}

- (void)setMaterialMode:(PerchAppearance)mode {
    _materialMode = mode;
    BOOL light = mode == PerchLight;
    if (mode == PerchFollowSystem) {
        NSString *match = [self.effectiveAppearance bestMatchFromAppearancesWithNames:
                           @[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]];
        light = [match isEqualToString:NSAppearanceNameAqua];
    }
    _ripple.strokeColor = (__bridge CGColorRef)color(light ? 0x8673db : 0xe7ddff, .9);
    _glass.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    _glass.material = light ? NSVisualEffectMaterialPopover : NSVisualEffectMaterialHUDWindow;
    _mist.colors = light ? @[color(0xedefff, .18), color(0xaaa5e7, .25)]
                         : @[color(0x121426, .28), color(0x373264, .17), color(0x1e1b3a, .38)];
    unsigned violet = light ? 0x8173d9 : 0xa79bff;
    _rim.colors = @[color(violet, 0), color(violet, .72), color(0xf6f5ff, 1),
                    color(violet, .6), color(0xedeaff, .96), color(violet, 0)];
    _beacon.backgroundColor = (__bridge CGColorRef)color(light ? 0x8673db : 0xf6edff, 1);
}

- (void)setMotionPaused:(BOOL)paused {
    _motionPaused = paused;
    if (paused) {
        for (CALayer *layer in @[_avatar, _contact, _beacon]) [layer removeAnimationForKey:@"breath"];
        [_back removeAnimationForKey:@"breath"];
        [_ripple removeAllAnimations];
        return;
    }
    CABasicAnimation *floatY = [CABasicAnimation animationWithKeyPath:@"position.y"];
    floatY.additive = YES;
    floatY.fromValue = @0;
    floatY.toValue = @(breath);
    floatY.duration = 3.15;
    floatY.autoreverses = YES;
    floatY.repeatCount = HUGE_VALF;
    floatY.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
    [_avatar addAnimation:floatY forKey:@"breath"];
    [_contact addAnimation:floatY forKey:@"breath"];
    [_back addAnimation:floatY forKey:@"breath"];
    CABasicAnimation *pulse = [CABasicAnimation animationWithKeyPath:@"opacity"];
    pulse.fromValue = @1;
    pulse.toValue = @0.42;
    pulse.duration = 2.4;
    pulse.autoreverses = YES;
    pulse.repeatCount = HUGE_VALF;
    pulse.timingFunction = floatY.timingFunction;
    [_beacon addAnimation:pulse forKey:@"breath"];
}

- (void)pulse {
    if (_motionPaused) return;
    CABasicAnimation *spread = [CABasicAnimation animationWithKeyPath:@"transform.scale"];
    spread.fromValue = @0.1;
    spread.toValue = @1.4;
    CAKeyframeAnimation *fade = [CAKeyframeAnimation animationWithKeyPath:@"opacity"];
    fade.values = @[@0, @0.85, @0.32, @0];
    fade.keyTimes = @[@0, @0.12, @0.5, @1];
    CAAnimationGroup *wave = [CAAnimationGroup animation];
    spread.duration = fade.duration = wave.duration = .74;
    wave.animations = @[spread, fade];
    wave.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseOut];
    [_ripple addAnimation:wave forKey:@"tap"];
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
    if (_exitBand) CGPathRelease(_exitBand);
    _exitBand = CGPathCreateCopyByStrokingPath(curve, nullptr, 2 * hysteresis,
                                               kCGLineCapRound, kCGLineJoinRound, 1);
    CGPathRelease(curve);
    CGFloat lean = _motionPaused ? 0 : amount / lift;
    CGPoint position = CGPointMake(_anchor.x - 5.25 * lean, _anchor.y);
    CGAffineTransform tilt = CGAffineTransformMakeRotation(lean * M_PI / 120);
    _avatar.position = _contact.position = _back.position = position;
    _avatar.affineTransform = _contact.affineTransform = _back.affineTransform = tilt;
    _rim.opacity = .78 + .22 * amount / lift;
    _halo.opacity = .60 + .40 * amount / lift;
    [CATransaction commit];
}

- (BOOL)coversPoint:(NSPoint)point {
    return inGlass(_fill.path, point) || [_avatar coversPointInParent:point];
}

- (BOOL)needsBreathingCheck:(NSPoint)point {
    return CGRectContainsPoint(CGRectInset(_avatar.frame, 0, -breath), point)
        && !inGlass(_fill.path, point) && [_avatar breathingCrossesPoint:point];
}

- (BOOL)retainsHoverAt:(NSPoint)point {
    return CGPathContainsPoint(_exitBand, nullptr, point, false)
        || [_avatar nearPointInParent:point radius:hysteresis];
}
@end
