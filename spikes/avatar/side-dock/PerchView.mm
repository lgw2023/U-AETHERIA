#import "DockChatView.h"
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

// Pre-render both radial falloffs. Only layer opacity changes while idle.
static id glowImage(BOOL star, BOOL light) {
    CGFloat size = star ? 28 : 144;
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr, size * 3, size * 3, 8, 0, rgb,
                                            kCGImageAlphaPremultipliedLast);
    CGContextScaleCTM(c, 3, 3);
    CGContextTranslateCTM(c, size / 2, size / 2);
    unsigned tint = light ? 0x7762ce : 0xb99aff;
    NSArray *colors = @[color(star ? tint : 0xefeaff, .9), color(tint, .45), color(tint, 0)];
    CGFloat stops[] = {0, star ? .23 : .42, 1};
    CGGradientRef g = CGGradientCreateWithColors(rgb, (__bridge CFArrayRef)colors, stops);
    CGContextDrawRadialGradient(c, g, CGPointZero, 0, CGPointZero, size / 2, 0);
    CGGradientRelease(g);
    if (star) {
        CGContextSetFillColorWithColor(c, (__bridge CGColorRef)color(light ? 0x7056ba : 0xfff5ea, 1));
        CGContextScaleCTM(c, .79, 1);
        CGContextMoveToPoint(c, 0, 8);
        for (int i = 0; i < 4; ++i) {
            CGContextAddCurveToPoint(c, .8, 1.2, 1.2, .8, 8, 0);
            CGContextRotateCTM(c, -M_PI_2);
        }
        CGContextFillPath(c);
        CGContextSetRGBFillColor(c, 1, 1, 1, .98);
        CGContextFillEllipseInRect(c, CGRectMake(-1.35, -1.35, 2.7, 2.7));
    }
    CGImageRef image = CGBitmapContextCreateImage(c);
    CGContextRelease(c);
    CGColorSpaceRelease(rgb);
    return CFBridgingRelease(image);
}

@implementation PerchView {
    NSVisualEffectView *_glass;
    NSView *_surface;
    CALayer *_interior;
    CAGradientLayer *_reflection;
    PerchAvatarLayer *_avatar;
    CAGradientLayer *_mist, *_rim;
    CAShapeLayer *_fill, *_line, *_halo, *_refraction;
    CALayer *_beacon, *_back, *_contact, *_bloom;
    BOOL _light;
    CGFloat _amount;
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
    NSView *surface = _surface = [[NSView alloc] initWithFrame:self.bounds];
    surface.wantsLayer = YES;
    [self addSubview:surface];
    CALayer *root = surface.layer;
    CALayer *interior = _interior = [CALayer layer];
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
    [interior addSublayer:_mist];
    _bloom = [CALayer layer];
    _bloom.name = @"bloom";
    _bloom.bounds = CGRectMake(0, 0, 136, 170);
    [interior addSublayer:_bloom];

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
    CGPathRef circle = CGPathCreateWithEllipseInRect(_ripple.bounds, nullptr);
    _ripple.path = circle;
    CGPathRelease(circle);
    _ripple.fillColor = (__bridge CGColorRef)color(0xc8beff, .16);
    _ripple.strokeColor = (__bridge CGColorRef)color(0xe7ddff, .9);
    _ripple.opacity = 0;
    [interior addSublayer:_ripple];

    // Clip the wider reflection to the inside of the glass.
    CAGradientLayer *reflection = _reflection = [CAGradientLayer layer];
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
    _halo.name = @"halo";
    _halo.shadowOffset = CGSizeZero;
    [root addSublayer:_halo];

    _rim = [CAGradientLayer layer];
    _rim.name = @"rim";
    _rim.frame = self.bounds;
    _rim.mask = _line;
    [root addSublayer:_rim];

    _beacon = [CALayer layer];
    _beacon.name = @"beacon";
    _beacon.bounds = CGRectMake(0, 0, 28, 28);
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
    _light = light;
    _chat.light = light;
    _ripple.strokeColor = (__bridge CGColorRef)color(light ? 0x8673db : 0xe7ddff, .9);
    _glass.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    _glass.material = light ? NSVisualEffectMaterialPopover : NSVisualEffectMaterialHUDWindow;
    _mist.colors = light ? @[color(0xedefff, .09), color(0xaaa5e7, .16)]
                         : @[color(0x121426, .28), color(0x373264, .17), color(0x1e1b3a, .38)];
    _line.lineWidth = 1;
    _halo.lineWidth = light ? 1.35 : 1;
    _halo.strokeColor = (__bridge CGColorRef)color(light ? 0x605580 : 0xb6a6ff, light ? .49 : .37);
    _halo.shadowColor = (__bridge CGColorRef)color(light ? 0x695693 : 0xb397ff, 1);
    _rim.locations = nil;
    _rim.colors = light ? @[color(0xffffff, 1), color(0xffffff, 1)]
        : @[color(0xada1ff, 0), color(0xc7baff, .94), color(0xffffff, 1),
            color(0xd7ceff, .96), color(0xffffff, 1), color(0xada1ff, 0)];
    if (!light) _rim.locations = @[@0, @0.19, @0.34, @0.54, @0.73, @1];
    _beacon.contents = glowImage(YES, light);
    _bloom.contents = glowImage(NO, light);
    [self displayExtension:_amount];
}

- (void)setMotionPaused:(BOOL)paused {
    _motionPaused = paused;
    _chat.reducedMotion = paused;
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

- (void)setDockSide:(PerchDockSide)side {
    if (_dockSide == side) return;
    _dockSide = side;
    [self displayExtension:_amount];
}

- (void)setChat:(DockChatView *)chat {
    [_chat removeFromSuperview];
    _chat = chat;
    chat.hidden = YES;
    chat.light = _light;
    chat.reducedMotion = _motionPaused;
    [self addSubview:chat];
}

- (void)setExpansion:(CGFloat)value {
    _expansion = value;
    [self displayExtension:_amount];
}

- (void)displayExtension:(CGFloat)amount {
    _amount = std::clamp(amount, 0., lift);
    amount = _amount;
    PerchDockSide side = _dockSide;
    CGFloat sign = direction(side);
    CGFloat progress = amount / lift;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    CGFloat t = _expansion;
    CGSize size = self.bounds.size;
    CGFloat w = size.width, h = size.height;
    if (!NSEqualRects(_surface.frame, self.bounds)) {
        _surface.frame = _glass.frame = self.bounds;
        for (CALayer *layer in @[_interior, _fill, _mist, _reflection, _refraction, _halo, _rim])
            layer.frame = self.bounds;
        _line.bounds = self.bounds;
    }
    CGPathRef fill = liquid(size, amount, t, true, side);
    _fill.path = fill;
    CGPathRelease(fill);
    _glass.maskImage = [NSImage imageWithSize:self.bounds.size flipped:NO drawingHandler:^BOOL(NSRect) {
        CGContextRef ctx = NSGraphicsContext.currentContext.CGContext;
        CGPathRef shape = liquid(size, amount, t, true, side);
        CGContextAddPath(ctx, shape);
        CGContextFillPath(ctx);
        CGPathRelease(shape);
        return YES;
    }];
    CGPathRef curve = liquid(size, amount, t, false, side);
    _refraction.path = curve;
    // The light rim sits just inside the thin cool outer contour.
    _line.position = CGPointMake(w / 2 + (_light ? .55 * sign : 0), h / 2);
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
    CGFloat lean = _motionPaused ? 0 : progress * (1 - t);
    auto mirror = [=](CGFloat x) { return side == PerchLeft ? w - x : x; };
    CGFloat shoulder = margin + 17 + (_back ? 0 : (side == PerchLeft ? 12 : 10));
    CGPoint position = CGPointMake(mirror(mix(_anchor.x - 8 * lean, shoulder, t)),
        h - mix(height - _anchor.y, 77, t) + 32 * t * (1-t));
    CGFloat scale = 1 + .03 * lean + .16 * t;
    // Mirror the dock and lean only. Keep hair ornaments and registered layers intact.
    CGAffineTransform tilt = CGAffineTransformMakeScale(scale, scale);
    tilt = CGAffineTransformRotate(tilt, sign * lean * M_PI / 60);
    _contact.shadowOffset = CGSizeMake(3 * sign, -4);
    _avatar.position = _contact.position = _back.position = position;
    _avatar.affineTransform = _contact.affineTransform = _back.affineTransform = tilt;
    _mist.startPoint = CGPointMake(side == PerchLeft ? .1 : .9, 1);
    _mist.endPoint = CGPointMake(side == PerchLeft ? .4 : .6, 0);
    _beacon.hidden = t > 0;
    _beacon.position = _ripple.position = CGPointMake(mirror(mix(112, margin + 76, t)),
        mix(69, h - 66, t));
    progress = mix(progress, .88, t);
    _bloom.position = CGPointMake(mirror(mix(width - depth - amount + 14, margin + 43, t)), mix(height / 2, h - 92, t));
    _bloom.opacity = (_light ? .19 : .39) * progress;
    _rim.opacity = _light ? .91 + .09 * progress : .64 + .36 * progress;
    _halo.shadowRadius = 3 + 4 * progress;
    _halo.shadowOpacity = _light ? .12 + .18 * progress : .26 + .66 * progress;
    if (_chat) {
        _chat.hidden = t < .92;
        if (!_chat.hidden) {
            _chat.mirrored = side == PerchLeft;
            _chat.frame = NSMakeRect(side == PerchLeft ? 20 : margin + 20, 50,
                                     w - margin - 40, h - 140);
            _chat.alphaValue = std::clamp((t - .92) / .08, 0., 1.);
        }
    }
    [CATransaction commit];
}

- (BOOL)avatarAt:(NSPoint)point { return [_avatar coversPointInParent:point]; }

- (BOOL)coversPoint:(NSPoint)point {
    return CGPathContainsPoint(_fill.path, nullptr, point, false) || [_avatar coversPointInParent:point];
}

- (BOOL)needsBreathingCheck:(NSPoint)point {
    return CGRectContainsPoint(CGRectInset(_avatar.frame, 0, -breath), point)
        && !CGPathContainsPoint(_fill.path, nullptr, point, false) && [_avatar breathingCrossesPoint:point];
}

- (BOOL)retainsHoverAt:(NSPoint)point {
    return CGPathContainsPoint(_exitBand, nullptr, point, false)
        || [_avatar nearPointInParent:point radius:hysteresis];
}
@end
