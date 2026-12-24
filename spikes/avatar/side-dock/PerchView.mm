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
static id glowImage(BOOL star, BOOL light, CGFloat scale) {
    CGFloat size = star ? 28 : 144;
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr, ceil(size*scale), ceil(size*scale), 8, 0, rgb,
                                            kCGImageAlphaPremultipliedLast);
    CGContextScaleCTM(c, scale, scale);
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

// A thin plate in local cut coordinates. X follows the fingers, Y travels
// into the glass. Bake the falloff once, leaving only opacity and placement
// to the compositor during hover. No artwork pixels go into the plate.
static CALayer *contactLight(NSArray<NSValue *> *spans, CGFloat length, BOOL vertical, CGFloat scale, CALayer *plate = nil) {
    if (!spans.count) return nil;
    CGFloat w = ceil(length) + 48, h = 16;
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr,ceil(scale*w),ceil(scale*h),8,0,rgb,kCGImageAlphaPremultipliedLast);
    if (!c) { CGColorSpaceRelease(rgb); return nil; }
    CGContextScaleCTM(c,scale,scale);
    auto pool = [=](CGFloat x, CGFloat y, CGFloat rx, CGFloat ry, unsigned tint, CGFloat alpha) {
        NSArray *colors = @[color(tint,alpha),color(tint,alpha*.44),color(tint,0)];
        CGGradientRef gradient = CGGradientCreateWithColors(rgb,(__bridge CFArrayRef)colors,nullptr);
        CGContextSaveGState(c);
        CGContextTranslateCTM(c,x,y);
        CGContextScaleCTM(c,rx,ry);
        CGContextDrawRadialGradient(c,gradient,CGPointZero,0,CGPointZero,1,0);
        CGContextRestoreGState(c);
        CGGradientRelease(gradient);
    };
    for (NSValue *value in spans) {
        NSPoint span = value.pointValue;
        CGFloat x = w/2 + ((span.x+span.y)/2-.5)*length;
        CGFloat r = MAX(3.,(span.y-span.x)*length/2);
        if (!vertical) {
            pool(x,2,r+18,13,0xb59aff,.52);
            pool(x,2,r+4,3.6,0x241738,.85);
            pool(x,4.6,r+3,2.4,0xffcd90,.32);
        }
        for (CGFloat side : {-1.,1.}) {
            CGFloat edge = x + side*(r+2);
            pool(edge,0,13,vertical ? 3 : 5,0xffd99a,.56);
            pool(edge,0,11,1.25,0xfff3cb,1);
        }
    }
    if (!plate) {
        plate = [CALayer layer];
        plate.bounds = CGRectMake(0,0,w,h);
        plate.anchorPoint = CGPointMake(.5,0);
        CALayer *tint = [CALayer layer];
        tint.mask = [CALayer layer];
        tint.frame = tint.mask.frame = plate.bounds;
        [plate addSublayer:tint];
    }
    CALayer *mask = plate.sublayers.firstObject.mask;
    plate.contentsScale = mask.contentsScale = scale;
    plate.contents = mask.contents = CFBridgingRelease(CGBitmapContextCreateImage(c));
    CGContextRelease(c);
    CGColorSpaceRelease(rgb);
    return plate;
}

@implementation PerchView {
    NSVisualEffectView *_glass;
    NSView *_surface;
    CALayer *_interior;
    CAGradientLayer *_reflection, *_aura;
    CAShapeLayer *_reception;
    CAShapeLayer *_arc;
    CALayer *_hud;
    CATextLayer *_clock, *_sound, *_count;
    CATextLayer *_hint;
    DockExpressionState _tone;
    PerchAvatarLayer *_avatar, *_rest;
    CALayer *_restBack, *_restContact, *_gripLight, *_palmLight;
    CAGradientLayer *_mist, *_rim, *_glint;
    CAShapeLayer *_glintMask, *_catchMask;
    CAGradientLayer *_catchLight;
    CAShapeLayer *_fill, *_line, *_halo, *_refraction;
    CALayer *_beacon, *_back, *_contact, *_bloom;
    BOOL _light, _registeredPair;
    NSTimer *_blink, *_releaseMood;
    DockExpressionState _mood;
    CGFloat _amount, _pixelScale;
    NSArray<NSValue *> *_grips, *_palms;
    CAShapeLayer *_ripple;
    CGPoint _anchor;
    CGPathRef _exitBand;
}

- (BOOL)dualPose { return _rest != nil; }
- (NSUInteger)slotCount { return _avatar.slotCount + _rest.slotCount; }
- (BOOL)hasSlot:(DockExpressionState)state resting:(BOOL)resting {
    return [(resting ? _rest : _avatar) hasSlot:state];
}

- (instancetype)initWithImages:(NSDictionary<NSString *,NSString *> *)images {
    // Offline previews and review sheets are rendered at 3x.
    return [self initWithImages:images displayScale:3];
}

- (instancetype)initWithImages:(NSDictionary<NSString *,NSString *> *)images displayScale:(CGFloat)scale {
    @autoreleasepool {
        return [self initWithPortraits:images displayScale:scale];
    }
}

- (instancetype)initWithPortraits:(NSDictionary<NSString *,NSString *> *)images displayScale:(CGFloat)scale {
    auto load = ^PerchAvatarLayer *(NSString *path, BOOL preserve, BOOL pose) {
        if (![path isKindOfClass:NSString.class] || !path.length) return nil;
        return [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:preserve fittedPose:pose];
    };
    PerchAvatarLayer *rear = load(images[@"expandedAvatarBackImage"],YES,NO);
    PerchAvatarLayer *rest = load(images[@"expandedAvatarImage"],rear != nil,YES);
    PerchAvatarLayer *back = load(images[@"avatarBackImage"],YES,NO);
    PerchAvatarLayer *front = load(images[@"avatarImage"],back != nil,rest != nil);
    // Measure both cuts before fitting the grip or resampling either pose.
    NSArray *grips = rest ? [front contactSpansVertical:YES] : nil;
    NSArray *palms = [rest contactSpansVertical:NO];
    if (!front) {
        back = nil;
        front = [[PerchAvatarLayer alloc] initWithPNG:nil];
    } else if (rest && !back) {
        [front fitGripAndHem];
    }
    if (!(self = [self initWithAvatar:front back:back])) return nil;
    NSString *directory = [images[@"expressionDir"] stringByExpandingTildeInPath];
    // Match placePoses: including the maximum lean and spring excursions.
    CGFloat peek = rest ? MIN(120./NSWidth(front.bounds),162./NSHeight(front.bounds))*1.08 : 1.19;
    if ([front loadSlots:directory pose:@"perch" back:_back fit:rest && !back scale:scale*peek] && !_back) {
        _back = [CALayer layer];
        _back.name = @"back";
        _back.bounds = front.bounds;
        _back.opacity = .56;
        [_interior insertSublayer:_back below:_mist];
        [self setMotionPaused:_motionPaused];
    }
    _contact.contents = front.contents;
    if (!rest) {
        [self showExpression:DockExpressionNeutral];
        [self displayExtension:0];
        return self;
    }

    _catchLight = [CAGradientLayer layer];
    _catchLight.name = @"catchLight";
    _catchLight.colors = @[color(0xb294ff,0),color(0xd8caff,.85),color(0xffda91,1),
                           color(0xfff3ce,1),color(0xcab6ff,0)];
    _catchLight.locations = @[@0,@.21,@.48,@.70,@1];
    _catchMask = [CAShapeLayer layer];
    _catchMask.fillColor = nil;
    _catchMask.strokeColor = NSColor.whiteColor.CGColor;
    _catchMask.lineWidth = 1.6;
    _catchLight.mask = _catchMask;
    [_surface.layer insertSublayer:_catchLight above:_rim];

    _grips = grips;
    _palms = palms;
    _gripLight = contactLight(_grips, NSHeight(front.bounds), YES, _pixelScale);
    if (_gripLight) {
        _gripLight.name = @"gripLight";
        // Inherit the exact grip transform and breath without a second animation.
        _gripLight.position = CGPointMake([front registrationEdgeVertical:YES]*NSWidth(front.bounds),
                                         NSMidY(front.bounds));
        _gripLight.affineTransform = CGAffineTransformMakeRotation(M_PI_2);
        [front addSublayer:_gripLight];
    }
    _palmLight = contactLight(_palms, NSWidth(rest.bounds), NO, _pixelScale);
    if (_palmLight) {
        _palmLight.name = @"palmLight";
        [_interior insertSublayer:_palmLight above:_contact];
    }
    _rest = rest;
    _rest.name = @"rest";
    _rest.shadowColor = _avatar.shadowColor;
    _rest.shadowOpacity = .38;
    _rest.shadowRadius = 3;
    _rest.shadowOffset = CGSizeMake(0,1);
    [_surface.layer addSublayer:_rest];
    if (rear) {
        _restBack = [rear frostedBackdrop];
        _restBack.name = @"restBack";
        if (_restBack) [_interior insertSublayer:_restBack below:_mist];
    }
    CGFloat expanded = MAX(1.,MIN(106./NSWidth(rest.bounds),103./NSHeight(rest.bounds))*1.045);
    if ([rest loadSlots:directory pose:@"rest" back:_restBack fit:NO scale:scale*expanded] && !_restBack) {
        _restBack = [CALayer layer];
        _restBack.name = @"restBack";
        _restBack.bounds = rest.bounds;
        [_interior insertSublayer:_restBack below:_mist];
    }
    _restContact = [CALayer layer];
    _restContact.name = @"restContact";
    _restContact.contents = rest.contents;
    _restContact.bounds = rest.bounds;
    _restContact.shadowColor = _contact.shadowColor;
    _restContact.shadowOffset = CGSizeMake(0,-2);
    _restContact.shadowRadius = _palmLight ? 1.65 : 3;
    _restContact.shadowOpacity = _palmLight ? .43 : .55;
    [_interior insertSublayer:_restContact above:_contact];
    _avatar.anchorPoint = _contact.anchorPoint = _back.anchorPoint =
        CGPointMake([front registrationEdgeVertical:YES], .5);
    _rest.anchorPoint = _restContact.anchorPoint = _restBack.anchorPoint =
        CGPointMake(.5, [rest registrationEdgeVertical:NO]);
    [self showExpression:DockExpressionNeutral];
    [self displayExtension:0];
    return self;
}

- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar {
    return [self initWithAvatar:avatar back:nil];
}

- (instancetype)initWithAvatar:(PerchAvatarLayer *)avatar back:(PerchAvatarLayer *)back {
    if (!(self = [super initWithFrame:NSMakeRect(0, 0, width, height)])) return nil;
    _pixelScale = 3; // Supersample stand-alone offline renders.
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
    _registeredPair = back != nil;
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
    _auraEnabled = YES;
    _aura = [CAGradientLayer layer];
    _aura.type = kCAGradientLayerRadial;
    _aura.startPoint = CGPointMake(.5,.5);
    _aura.endPoint = CGPointMake(1,1);
    [interior addSublayer:_aura];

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

    _glint = [CAGradientLayer layer];
    _glint.name = @"glint";
    _glint.opacity = 0;
    _glint.colors = @[color(0xc8b4ff,0),color(0xc8b4ff,.85),color(0xffedbc,1),color(0xffedbc,0)];
    _glintMask = [CAShapeLayer layer];
    _glintMask.fillColor = nil;
    _glintMask.strokeColor = NSColor.whiteColor.CGColor;
    _glintMask.lineWidth = 2.5;
    _glint.mask = _glintMask;
    [root addSublayer:_glint];

    _reception = [CAShapeLayer layer];
    _reception.fillColor = nil;
    _reception.lineWidth = 1.7;
    _reception.shadowOffset = CGSizeZero;
    _reception.shadowRadius = 5;
    _reception.shadowOpacity = .65;
    _reception.contentsScale = 3;
    [root addSublayer:_reception];
    _arc = [CAShapeLayer layer];
    _arc.lineWidth = 1.4;
    _arc.lineCap = kCALineCapRound;
    _arc.fillColor = nil;
    _arc.shadowOffset = CGSizeZero;
    _arc.shadowRadius = 3;
    _arc.shadowOpacity = .9;
    _arc.opacity = 0;
    [root addSublayer:_arc];
    _hud = [CALayer layer];
    _hud.zPosition = 2;
    [root addSublayer:_hud];
    _clock = [CATextLayer layer];
    _clock.alignmentMode = kCAAlignmentCenter;
    _clock.contentsScale = 3;
    _clock.cornerRadius = 11;
    _clock.zPosition = 2;
    _clock.opacity = 0;
    [_hud addSublayer:_clock];
    _sound = [CATextLayer layer];
    _sound.contentsScale = 3;
    _sound.alignmentMode = kCAAlignmentCenter;
    _sound.cornerRadius = 11;
    _sound.zPosition = 2;
    _sound.hidden = YES;
    [_hud addSublayer:_sound];
    _count = [CATextLayer layer];
    _count.alignmentMode = kCAAlignmentCenter;
    _count.zPosition = 2;
    _count.contentsScale = 3;
    _count.cornerRadius = 9;
    _count.hidden = YES;
    [_hud addSublayer:_count];
    _hint = [CATextLayer layer];
    _hint.alignmentMode = kCAAlignmentCenter;
    _hint.contentsScale = 3;
    _hint.cornerRadius = 11;
    _hint.zPosition = 2;
    [root addSublayer:_hint];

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

- (void)viewDidMoveToWindow {
    [super viewDidMoveToWindow];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center removeObserver:self name:NSWindowDidChangeBackingPropertiesNotification object:nil];
    if (!self.window) return;
    [center addObserver:self selector:@selector(backingChanged:)
        name:NSWindowDidChangeBackingPropertiesNotification object:self.window];
    [self backingChanged:nil];
}

- (void)backingChanged:(NSNotification *)notification {
    CGFloat scale = self.window.backingScaleFactor;
    if (scale<=0 || _pixelScale==scale) return;
    _pixelScale = scale;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    // The tint mask shares the plate's CGImage. Drop both owners in the
    // same disabled transaction before creating any new-scale raster.
    _glass.maskImage = nil;
    _beacon.contents = _bloom.contents = nil;
    _gripLight.contents = _gripLight.sublayers.firstObject.mask.contents = nil;
    _palmLight.contents = _palmLight.sublayers.firstObject.mask.contents = nil;
    _catchMask.contentsScale = scale;
    for (CALayer *layer in @[_fill,_line,_halo,_refraction,_glintMask,_arc,_reception,
                            _beacon,_bloom,_clock,_sound,_count,_hint]) layer.contentsScale = scale;
    _beacon.contents = glowImage(YES,_light,scale);
    _bloom.contents = glowImage(NO,_light,scale);
    if (_gripLight) contactLight(_grips,NSHeight(_avatar.bounds),YES,scale,_gripLight);
    if (_palmLight) contactLight(_palms,NSWidth(_rest.bounds),NO,scale,_palmLight);
    // Replace the resolution-dependent mask representation at the current morph.
    [self displayExtension:_amount];
    [CATransaction commit];
}

- (void)dealloc {
    [_blink invalidate];
    [_releaseMood invalidate];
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
    _rim.locations = @[@0, @0.19, @0.34, @0.54, @0.73, @1];
    _reception.strokeColor = _reception.shadowColor = (__bridge CGColorRef)color(light ? 0x298caa : 0x98f4f4,.88);
    _arc.strokeColor = _arc.shadowColor = (__bridge CGColorRef)color(light ? 0x5955d6 : 0x99dfff,1);
    _count.backgroundColor = _sound.backgroundColor = _clock.backgroundColor = _hint.backgroundColor = (__bridge CGColorRef)color(light ? 0xf3ffff : 0x202644,.94);
    _hint.string = [[NSAttributedString alloc] initWithString:@"✦ 递给栖光" attributes:@{
        NSFontAttributeName:[NSFont systemFontOfSize:11 weight:NSFontWeightSemibold],
        NSForegroundColorAttributeName:light ? [NSColor colorWithSRGBRed:.12 green:.26 blue:.39 alpha:1]
                                            : [NSColor colorWithSRGBRed:.75 green:.99 blue:1 alpha:1],
        NSBaselineOffsetAttributeName:@(-3)
    }];
    [self refreshAura];
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    _beacon.contents = glowImage(YES, light, _pixelScale);
    _bloom.contents = glowImage(NO, light, _pixelScale);
    [CATransaction commit];
    [self displayExtension:_amount];
}

// Blink swaps artwork only. Interpolate from the visible color when another
// mood interrupts a fade. The base mist and the text palette stay untouched.
- (void)refreshAura {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    DockExpressionState state = _auraEnabled ? _tone : DockExpressionNeutral;
    static const unsigned dark[] = {0xb397ff,0x96cbff,0x9485ff,0xffd598,0x80f2ee};
    static const unsigned pale[] = {0x695693,0x548ecd,0x5543bb,0xc18337,0x248f9e};
    unsigned tint = (_light ? pale : dark)[state];
    BOOL classic = state == DockExpressionNeutral;
    auto change = [&](CALayer *layer, NSString *key, id value) {
        if (!layer) return;
        id old = [layer valueForKey:key];
        if (_motionPaused) [layer removeAnimationForKey:key];
        if ([old isEqual:value]) return;
        if (!_motionPaused && old) {
            CABasicAnimation *a = [CABasicAnimation animationWithKeyPath:key];
            a.fromValue = [(layer.presentationLayer ?: layer) valueForKey:key];
            a.toValue = value;
            a.duration = .29;
            a.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
            [layer addAnimation:a forKey:key];
        }
        [layer setValue:value forKey:key];
    };
    change(_halo,@"shadowColor",color(tint,1));
    id accent = color(classic ? (_light ? 0xffffff : 0xd7ceff) : tint, _light ? 1 : .96);
    id white = color(0xffffff,1);
    id end = _light ? white : color(0xada1ff,0);
    _line.lineDashPattern = _chat.ephemeral ? @[@4,@4] : nil;
    _halo.lineDashPattern = _line.lineDashPattern;
    id silver = color(_light ? 0x717991 : 0xe8f1ff,.95);
    change(_rim,@"colors",_chat.ephemeral ? @[silver,white,silver,white,silver,white] : @[end,_light ? white : color(0xc7baff,.94),white,accent,classic ? white : accent,end]);
    change(_aura,@"colors",@[color(tint,classic ? 0 : (_light ? .14 : .21)),color(tint,0)]);
    id wash = color(tint,classic ? 0 : .65);
    change(_gripLight.sublayers.firstObject,@"backgroundColor",wash);
    change(_palmLight.sublayers.firstObject,@"backgroundColor",wash);
    [_reflection removeAnimationForKey:@"flow"];
    [_reception removeAnimationForKey:@"breathe"];
    if (!_motionPaused && state == DockExpressionThinking) {
        CABasicAnimation *flow = [CABasicAnimation animationWithKeyPath:@"locations"];
        flow.fromValue = @[@0,@.12,@.24,@.46,@1];
        flow.toValue = @[@0,@.56,@.74,@.90,@1];
        flow.duration = 3.6;
        flow.repeatCount = HUGE_VALF;
        flow.autoreverses = YES;
        flow.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
        [_reflection addAnimation:flow forKey:@"flow"];
    }
    if (!_motionPaused && _feeding) {
        CABasicAnimation *breath = [CABasicAnimation animationWithKeyPath:@"opacity"];
        breath.fromValue = @.64;
        breath.toValue = @1;
        breath.duration = 1.15;
        breath.autoreverses = YES;
        breath.repeatCount = HUGE_VALF;
        [_reception addAnimation:breath forKey:@"breathe"];
    }
    [CATransaction commit];
}

- (void)setAuraEnabled:(BOOL)enabled {
    _auraEnabled = enabled;
    [self refreshAura];
}

- (void)setFeeding:(BOOL)feeding {
    if (_feeding == feeding) return;
    _feeding = feeding;
    [self syncBlink];
    [self showExpression:feeding ? DockExpressionCurious : _mood];
    [self displayExtension:_amount];
}

- (NSView *)hitTest:(NSPoint)point {
    // Route the entire destination including NSTextView through the feed path.
    if (_feeding && NSPointInRect(point,self.frame)) return self;
    return [super hitTest:point];
}

- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender { return [self draggingUpdated:sender]; }
- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)sender {
    return _feedTarget ? [_feedTarget draggingUpdated:sender] : NSDragOperationNone;
}
- (BOOL)prepareForDragOperation:(id<NSDraggingInfo>)sender {
    return [self draggingUpdated:sender] != NSDragOperationNone;
}
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender { return [_feedTarget performDragOperation:sender]; }
- (void)draggingExited:(id<NSDraggingInfo>)sender { [_feedTarget draggingExited:sender]; }
- (void)draggingEnded:(id<NSDraggingInfo>)sender { [_feedTarget draggingEnded:sender]; }

- (void)showExpression:(DockExpressionState)state {
    CGFloat duration = _motionPaused ? 0 :
        (state == DockExpressionBlink || _expression == DockExpressionBlink ? .055 : .16);
    _expression = state;
    [_chat showStatus:state];
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    // The nine images are shared between two poses. Curiosity has no
    // resting plate, and listening/thinking have no perched plate.
    DockExpressionState perched = state, resting = state;
    if (_projectedMood && state != DockExpressionBlink) {
        if (![_avatar hasSlot:state] && state != DockExpressionNeutral) perched = DockExpressionCurious;
        if (state == DockExpressionCurious && ![_rest hasSlot:state]) resting = DockExpressionListening;
    }
    [_avatar showSlot:perched contact:_contact back:_back duration:duration];
    [_rest showSlot:resting contact:_restContact back:_restBack duration:duration];
    if (state != DockExpressionBlink) {
        _tone = state;
        [self refreshAura];
        unsigned tint = state == DockExpressionHappy ? 0xffc486 :
            state == DockExpressionCurious ? 0xffdbac :
            state == DockExpressionListening ? 0xc8acff :
            state == DockExpressionThinking ? 0x91caff : 0xa097ff;
        for (CALayer *layer in _rest ? @[_avatar,_rest] : @[_avatar]) {
            CGColorRef next = (__bridge CGColorRef)color(tint,1);
            if (duration && !CGColorEqualToColor(layer.shadowColor,next)) {
                CABasicAnimation *a = [CABasicAnimation animationWithKeyPath:@"shadowColor"];
                a.fromValue = (__bridge id)layer.shadowColor;
                a.toValue = (__bridge id)next;
                a.duration = duration;
                [layer addAnimation:a forKey:@"warmth"];
            } else if (!duration) [layer removeAnimationForKey:@"warmth"];
            layer.shadowColor = next;
        }
    }
    [CATransaction commit];
}

- (void)syncBlink {
    BOOL active = !_feeding && !_motionPaused && ((_expansion == 1 && (_rest ?: _avatar).hasBlink) ||
        (!_expansion && _hoveringPerch && _avatar.hasBlink));
    if (!active) {
        [_blink invalidate];
        _blink = nil;
        if (_expression == DockExpressionBlink) [self showExpression:_mood];
        return;
    }
    if (_blink) return;
    BOOL opening = _expression == DockExpressionBlink;
    NSTimeInterval delay = opening ? .12 : 4.2 + arc4random_uniform(3601)/1000.;
    __weak PerchView *weak = self;
    _blink = [NSTimer scheduledTimerWithTimeInterval:delay repeats:NO block:^(NSTimer *) {
        PerchView *view = weak;
        if (!view) return;
        view->_blink = nil;
        [view showExpression:opening ? view->_mood : DockExpressionBlink];
        [view syncBlink];
    }];
}

- (void)setHoveringPerch:(BOOL)hovering {
    if (_hoveringPerch == hovering) return;
    _hoveringPerch = hovering;
    [self syncBlink];
    [self refreshHUD];
}

- (void)setSoundName:(NSString *)soundName {
    _soundName = [soundName copy];
    _chat.soundName = soundName;
    [self refreshHUD];
}
- (void)refreshHUD {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    _count.hidden = !_hoveringPerch || !_chat.noteCount || _expansion>0 || _feeding;
    if (!_count.hidden) {
        _count.string = [[NSAttributedString alloc] initWithString:[NSString stringWithFormat:@"✦ %lu",_chat.noteCount]
            attributes:@{NSFontAttributeName:[NSFont systemFontOfSize:10 weight:NSFontWeightMedium],
                NSForegroundColorAttributeName:_light ? NSColor.systemIndigoColor : NSColor.whiteColor,
                NSBaselineOffsetAttributeName:@(0)}];
    }
    _sound.hidden = !_hoveringPerch || !_soundName || _expansion>0 || _feeding;
    if (!_sound.hidden) {
        _sound.string = [[NSAttributedString alloc] initWithString:
            [NSString stringWithFormat:@"✦ %@ · 点击静音",_soundName] attributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:10.5 weight:NSFontWeightMedium],
            NSForegroundColorAttributeName:_light ? NSColor.systemIndigoColor : NSColor.whiteColor,
            NSBaselineOffsetAttributeName:@(-1)}];
    }
    // The tallest fitted pose reaches y=58.54 at maximum hover lean.
    // Keep all three pills below y=56, including their two-point gutters.
    BOOL left = _dockSide == PerchLeft;
    CGFloat top = 56;
    _hud.frame = self.bounds;
    _hud.hidden = YES;
    for (CATextLayer *pill in @[_sound, _clock, _count]) {
        if (pill.hidden || !pill.opacity) continue;
        _hud.hidden = NO;
        CGFloat w = pill == _count ? 40 : pill == _sound ? 120 : 114;
        CGFloat h = pill == _count ? 14 : 17;
        pill.cornerRadius = h/2;
        pill.frame = CGRectMake(left ? 6 : NSWidth(self.bounds)-6-w,top-h,w,h);
        top -= h+2;
    }
    // Move the breathing marker atomically, never sweep it across text.
    CGPoint origin = self.dualPose ? glintPoint(_amount,_dockSide,_motionPaused)
                                  : CGPointMake(dockX(112,_dockSide),69);
    if (left) origin.x += NSWidth(self.bounds)-width;
    CGFloat scale = self.dualPose && !_motionPaused ? 1+.16*MIN(1.,_amount/lift) : 1;
    if (!_hud.hidden) {
        origin = CGPointMake(dockX(15,_dockSide),height-15);
        scale = .75;
    }
    _beacon.position = origin;
    _beacon.affineTransform = CGAffineTransformMakeScale(scale,scale);
    [CATransaction commit];
}
- (BOOL)muteAt:(NSPoint)point {
    return !_hud.hidden && !_sound.hidden && NSPointInRect(point,_sound.frame);
}

- (void)setProjectedMood:(NSNumber *)value {
    if (_projectedMood == value || [_projectedMood isEqual:value]) return;
    _projectedMood = [value copy];
    DockExpressionState prior = _expression;
    [self setMood:_chat.streaming ? DockExpressionThinking : DockExpressionNeutral hold:0];
    // A phase may match the local mood but use a different pose fallback.
    if (!_feeding && prior != DockExpressionBlink && prior == _expression) [self showExpression:_mood];
}

- (void)remembered {
    if (_chat.feedback) _chat.feedback(DockRemembered);
    else [self respond:DockRemembered];
}

- (void)setMood:(DockExpressionState)state hold:(NSTimeInterval)hold {
    if (_projectedMood) {
        state = (DockExpressionState)_projectedMood.integerValue;
        hold = 0;
    }
    [_releaseMood invalidate];
    _releaseMood = nil;
    _mood = state;
    if (!_feeding && _expression != DockExpressionBlink && state != _expression) [self showExpression:state];
    if (!hold) return;
    __weak PerchView *weak = self;
    _releaseMood = [NSTimer scheduledTimerWithTimeInterval:hold repeats:NO block:^(NSTimer *) {
        [weak setMood:weak.chat.streaming ? DockExpressionThinking : DockExpressionNeutral hold:0];
    }];
}

- (void)setWhispering:(BOOL)whispering {
    _whispering = whispering;
    [self setMood:whispering ? DockExpressionCurious : DockExpressionNeutral hold:0];
}

// The compositor holds the listening pose, then eases back on its own.
// The one-shot mood deadline separately restores the artwork and status.
- (void)respond:(DockFeedback)event {
    if (_chat.listening && event != DockRemembered) event = DockListening;
    switch (event) {
        case DockListening: [self setMood:DockExpressionListening hold:0]; break;
        case DockQuiet: [self setMood:_whispering ? DockExpressionCurious : DockExpressionNeutral hold:0]; break;
        case DockTyping: [self setMood:DockExpressionListening hold:1.8]; break;
        case DockThinking: [self setMood:DockExpressionThinking hold:0]; break;
        case DockRemembered:
        case DockReplied: [self setMood:DockExpressionHappy hold:1.8]; break;
    }
    CALayer *front = _rest ?: _avatar;
    CALayer *back = _rest ? _restBack : _back;
    CALayer *contact = _restContact ?: _contact;
    auto apply = ^(CAAnimation *animation, NSString *key) {
        for (CALayer *layer in @[front, contact]) {
            if (animation) [layer addAnimation:animation forKey:key];
            else [layer removeAnimationForKey:key];
        }
        if (animation) [back addAnimation:animation forKey:key];
        else [back removeAnimationForKey:key];
    };
    if (event == DockQuiet || _motionPaused || (!_expansion && event != DockRemembered)) {
        apply(nil,@"listen");
        apply(nil,@"nod");
        [front removeAnimationForKey:@"thinking"];
        [_bloom removeAnimationForKey:@"listen"];
        [_glint removeAllAnimations];
        return;
    }
    CAMediaTimingFunction *ease = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
    if (event == DockTyping) {
        auto listen = ^CAKeyframeAnimation *(CALayer *layer, NSString *key, CGFloat target) {
            CAKeyframeAnimation *a = [CAKeyframeAnimation animationWithKeyPath:key];
            a.duration = 1.8;
            a.keyTimes = @[@0,@.12,@(1.5/a.duration),@1];
            a.timingFunctions = @[ease,ease,ease];
            id current = [(layer.presentationLayer ?: layer) valueForKeyPath:key];
            a.values = @[current,@(target),@(target),[layer valueForKeyPath:key]];
            return a;
        };
        apply(listen(front,@"transform.rotation.z",-direction(_dockSide)*M_PI/120),@"listen");
        [_bloom addAnimation:listen(_bloom,@"opacity",_bloom.opacity+.19) forKey:@"listen"];
    } else if (event == DockThinking) {
        CABasicAnimation *pulse = [CABasicAnimation animationWithKeyPath:@"shadowOpacity"];
        pulse.fromValue = @(front.shadowOpacity);
        pulse.toValue = @.86;
        pulse.duration = .68;
        pulse.autoreverses = YES;
        pulse.repeatCount = HUGE_VALF;
        pulse.timingFunction = ease;
        [front addAnimation:pulse forKey:@"thinking"];
    } else {
        [front removeAnimationForKey:@"thinking"];
        CGFloat scale = hypot(front.affineTransform.a,front.affineTransform.b);
        CAKeyframeAnimation *nod = [CAKeyframeAnimation animationWithKeyPath:@"transform.scale"];
        nod.values = @[@(scale),@(scale*.992),@(scale*1.02),@(scale)];
        nod.timingFunctions = @[ease,ease,ease];
        nod.duration = .42;
        apply(nod,@"nod");
        if (event != DockRemembered) return;
        CABasicAnimation *sweep = [CABasicAnimation animationWithKeyPath:@"locations"];
        sweep.fromValue = @[@0,@.10,@.16,@.25];
        sweep.toValue = @[@.70,@.82,@.88,@1];
        CAKeyframeAnimation *fade = [CAKeyframeAnimation animationWithKeyPath:@"opacity"];
        fade.values = @[@0,@.96,@.85,@0];
        CAAnimationGroup *glint = [CAAnimationGroup animation];
        glint.duration = sweep.duration = fade.duration = .6;
        glint.animations = @[sweep,fade];
        [_glint addAnimation:glint forKey:@"memory"];
    }
}

- (void)setMotionPaused:(BOOL)paused {
    _motionPaused = paused;
    [self syncBlink];
    _chat.reducedMotion = paused;
    [self refreshAura];
    if (paused) {
        [self respond:_chat.streaming ? DockThinking : DockQuiet];
        [self showExpression:_feeding ? DockExpressionCurious : _mood];
        for (CALayer *layer in @[_avatar, _contact, _beacon]) [layer removeAnimationForKey:@"breath"];
        [_back removeAnimationForKey:@"breath"];
        [_palmLight removeAllAnimations];
        [_catchLight removeAllAnimations];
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

- (void)focusRemaining:(NSInteger)seconds total:(NSInteger)total hover:(BOOL)hover {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    CGFloat fraction = total ? (CGFloat)seconds/total : 0;
    if (seconds && _arc.opacity && !_motionPaused && fraction < _arc.strokeEnd) {
        CABasicAnimation *tick = [CABasicAnimation animationWithKeyPath:@"strokeEnd"];
        tick.fromValue = @(_arc.strokeEnd);
        tick.duration = .38;
        [_arc addAnimation:tick forKey:@"tick"];
    }
    _arc.strokeEnd = fraction;
    _arc.opacity = seconds ? 1 : 0;
    if (!seconds) [_arc removeAllAnimations];
    if (hover && seconds) {
        NSString *text = total < 60 ? [NSString stringWithFormat:@"✦ 专注中 · %ld 秒",seconds]
            : [NSString stringWithFormat:@"✦ 专注中 · %ld 分钟",(seconds+59)/60];
        _clock.string = [[NSAttributedString alloc] initWithString:text attributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:11 weight:NSFontWeightMedium],
            NSForegroundColorAttributeName:_light ? NSColor.systemIndigoColor : NSColor.whiteColor,
            NSBaselineOffsetAttributeName:@(-1)}];
    }
    float opacity = hover && seconds ? 1 : 0;
    if (_clock.opacity != opacity && !_motionPaused && seconds) {
        CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
        fade.fromValue = @(_clock.opacity);
        fade.duration = .18;
        [_clock addAnimation:fade forKey:@"hover"];
    }
    if (!opacity) [_clock removeAnimationForKey:@"hover"];
    _clock.opacity = opacity;
    [self refreshHUD];
    [CATransaction commit];
}

- (CAShapeLayer *)focusFlare {
    CAShapeLayer *flare = [CAShapeLayer layer];
    flare.frame = self.bounds;
    flare.path = _line.path;
    flare.fillColor = nil;
    flare.lineWidth = 2;
    flare.strokeColor = flare.shadowColor = (__bridge CGColorRef)color(0xffcf87,1);
    flare.shadowOpacity = 1;
    flare.shadowRadius = 7;
    flare.shadowOffset = CGSizeZero;
    return flare;
}

- (void)celebrateFocus {
    [self setMood:DockExpressionHappy hold:2.4];
    if (_motionPaused) return;
    CAShapeLayer *flare = [self focusFlare];
    [_surface.layer insertSublayer:flare above:_arc];
    [CATransaction begin];
    [CATransaction setCompletionBlock:^{ [flare removeFromSuperlayer]; }];
    CAKeyframeAnimation *flash = [CAKeyframeAnimation animationWithKeyPath:@"opacity"];
    flash.values = @[@0,@1,@.94,@0];
    flash.duration = 1.6;
    flare.opacity = 0;
    [flare addAnimation:flash forKey:@"finish"];
    [CATransaction commit];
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
    _chat.feedback = nil;
    _chat = chat;
    __weak PerchView *weak = self;
    chat.modeChanged = ^(BOOL) { [weak refreshAura]; };
    chat.feedback = ^(DockFeedback event) { [weak respond:event]; };
    chat.hidden = YES;
    chat.light = _light;
    chat.reducedMotion = _motionPaused;
    if (chat) [self addSubview:chat];
}

- (void)setExpansion:(CGFloat)value {
    [self displayExpansion:value extension:_amount];
}

- (void)displayExpansion:(CGFloat)value extension:(CGFloat)amount {
    if (value < 1 && _expansion == 1) {
        _hoveringRest = NO;
        [_palmLight removeAnimationForKey:@"touch"];
        [_catchLight removeAnimationForKey:@"touch"];
    }
    if (!value) {
        [self respond:DockQuiet];
        [_rest removeAllAnimations];
        [_restBack removeAllAnimations];
        [_restContact removeAllAnimations];
        [_ripple removeAllAnimations];
    }
    _expansion = value;
    [self syncBlink];
    [self displayExtension:amount];
}

- (CGFloat)palmIntensity {
    return _hoveringRest ? 1 : (_light ? .53 : .65);
}

- (void)setHoveringRest:(BOOL)hovering {
    hovering = hovering && _expansion == 1 && _palmLight;
    if (_hoveringRest == hovering) return;
    _hoveringRest = hovering;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    for (CALayer *layer in @[_palmLight,_catchLight]) {
        float start = (layer.presentationLayer ?: layer).opacity;
        layer.opacity = layer == _palmLight ? self.palmIntensity : (hovering ? .93 : .24);
        [layer removeAnimationForKey:@"touch"];
        if (!_motionPaused) {
            CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
            fade.fromValue = @(start);
            fade.toValue = @(layer.opacity);
            fade.duration = hovering ? .16 : .24;
            fade.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
            [layer addAnimation:fade forKey:@"touch"];
        }
    }
    [CATransaction commit];
}

// Keep both poses on a common trajectory through interrupted springs.
// The two anchors are the grip cut and the palm line, respectively.
- (void)placePoses:(CGFloat)t lean:(CGFloat)lean {
    CGFloat sign = direction(_dockSide), w = NSWidth(self.bounds), h = NSHeight(self.bounds);
    CGFloat grip = _avatar.anchorPoint.x * NSWidth(_avatar.bounds);
    CGFloat peekScale = MIN(120./NSWidth(_avatar.bounds), 162./NSHeight(_avatar.bounds));
    CGFloat restScale = MIN(106./NSWidth(_rest.bounds), 103./NSHeight(_rest.bounds));
    CGFloat u = std::clamp((t-.22)/.60,0.,1.);
    CGFloat fade = u*u*(3-2*u);
    CGFloat spring = _motionPaused ? 0 : sin(2*M_PI*t);
    peekScale *= 1 + .055*lean + .025*spring;
    restScale *= 1 - .045*spring;
    CGFloat start = grip * peekScale / 2;
    CGFloat end = MIN(restCenter,w/2);
    CGFloat x = mix(width-start,end,t);
    CGFloat y = h - mix(height/2-14,ledge - NSHeight(_rest.bounds)*restScale/2,t) + 22*t*(1-t);
    _avatar.position = _contact.position = _back.position =
        CGPointMake(sign > 0 ? x+start : w-x-start,y);
    _avatar.affineTransform = _contact.affineTransform = _back.affineTransform =
        CGAffineTransformMakeScale(sign*peekScale,peekScale);
    _avatar.opacity = _contact.opacity = 1-fade;
    _back.opacity = .56*(1-fade);
    _rest.position = _restContact.position = _restBack.position =
        CGPointMake(sign > 0 ? x : w-x, y-NSHeight(_rest.bounds)*restScale/2);
    _rest.affineTransform = _restContact.affineTransform = _restBack.affineTransform =
        CGAffineTransformMakeScale(restScale,restScale);
    _rest.opacity = _restContact.opacity = fade;
    _restBack.opacity = .56*fade;

    // Only show the caustics when their cut is actually touching glass.
    _gripLight.opacity = MAX(0.,1-10*t)*(.39+.48*MIN(1.,_amount/lift));
    _palmLight.position = _rest.position;
    _palmLight.affineTransform = CGAffineTransformMakeScale(restScale,-restScale);
    _palmLight.opacity = self.palmIntensity * MAX(0.,1-14*(1-t));
}

- (void)displayExtension:(CGFloat)amount {
    _amount = std::clamp(amount, 0., _feeding || _amount > lift ? pocket : lift);
    amount = _amount;
    PerchDockSide side = _dockSide;
    CGFloat sign = direction(side);
    CGFloat progress = MIN(1., amount / lift);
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
    BOOL dual = self.dualPose;
    CGPathRef fill = liquid(size, amount, t, true, side, dual);
    _fill.path = fill;
    CGPathRelease(fill);
    _glass.maskImage = [NSImage imageWithSize:self.bounds.size flipped:NO drawingHandler:^BOOL(NSRect) {
        CGContextRef ctx = NSGraphicsContext.currentContext.CGContext;
        CGPathRef shape = liquid(size, amount, t, true, side, dual);
        CGContextAddPath(ctx, shape);
        CGContextFillPath(ctx);
        CGPathRelease(shape);
        return YES;
    }];
    CGPathRef curve = liquid(size, amount, t, false, side, dual);
    _refraction.path = curve;
    _catchMask.path = curve;
    CGFloat band = MIN(132.,h);
    _glint.frame = CGRectMake(0,h-band,w,band);
    _glintMask.frame = CGRectMake(0,band-h,w,h);
    _glintMask.path = curve;
    _glint.startPoint = CGPointMake(side == PerchLeft ? 1 : 0,.5);
    _glint.endPoint = CGPointMake(side == PerchLeft ? 0 : 1,.5);
    // The light rim sits just inside the thin cool outer contour.
    _line.position = CGPointMake(w / 2 + (_light ? .55 * sign : 0), h / 2);
    _line.path = curve;
    _arc.frame = self.bounds;
    _arc.path = curve;
    _arc.hidden = _clock.hidden = t > 0 || _feeding;
    [self refreshHUD];
    _halo.path = curve;
    _reception.hidden = !_feeding;
    _reception.frame = self.bounds;
    if (_feeding && t == 1) {
        CGRect inset = CGRectMake(side == PerchLeft ? 6 : margin+6,39,w-margin-12,h-39-(dual ? ledge : 76)-7);
        CGPathRef frame = CGPathCreateWithRoundedRect(inset,28,28,nullptr);
        _reception.path = frame;
        CGPathRelease(frame);
    } else _reception.path = curve;
    _hint.hidden = !_feeding || t > 0;
    _hint.frame = CGRectMake(side == PerchLeft ? 9 : w-81,48,72,22);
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
    if (dual) {
        [self placePoses:t lean:lean * MAX(1.,amount/lift)];
    } else {
        CGFloat shoulder = margin + 17 + (_registeredPair ? 0 : (side == PerchLeft ? 12 : 10));
        CGPoint position = CGPointMake(mirror(mix(_anchor.x - 8 * lean, shoulder, t)),
            h - mix(height - _anchor.y, 77, t) + 32 * t * (1-t));
        CGFloat scale = 1 + .03 * lean + .16 * t;
        // Mirror the dock and lean only. Keep hair ornaments and registered layers intact.
        CGAffineTransform tilt = CGAffineTransformMakeScale(scale, scale);
        tilt = CGAffineTransformRotate(tilt, sign * lean * M_PI / 60);
        _contact.shadowOffset = CGSizeMake(3 * sign, -4);
        _avatar.position = _contact.position = _back.position = position;
        _avatar.affineTransform = _contact.affineTransform = _back.affineTransform = tilt;
    }
    _mist.startPoint = CGPointMake(side == PerchLeft ? .1 : .9, 1);
    _mist.endPoint = CGPointMake(side == PerchLeft ? .4 : .6, 0);
    _beacon.hidden = t > 0 || _feeding;
    CGPoint origin = dual ? glintPoint(amount, side, _motionPaused) : CGPointMake(dockX(112,side),69);
    if (side == PerchLeft) origin.x += w-width;
    _ripple.position = CGPointMake(mix(origin.x,mirror(margin+76),t),
                                   mix(origin.y,h-(dual ? ledge : 76)-13,t));
    if (dual) {
        // Clip a short reflection to the glass stroke. Its clear surroundings
        // never take part in picking, on either edge.
        BOOL atTop = t > .5;
        CGPoint center = atTop ? _rest.position : origin;
        CGRect strip = atTop ? CGRectMake(center.x-54,center.y-16,108,20)
                             : CGRectMake(center.x-40,center.y-30,80,60);
        _catchLight.frame = strip;
        _catchMask.frame = CGRectOffset(self.bounds,-strip.origin.x,-strip.origin.y);
        _catchLight.startPoint = atTop ? CGPointMake(0,.5) : CGPointMake(.5,0);
        _catchLight.endPoint = atTop ? CGPointMake(1,.5) : CGPointMake(.5,1);
        _catchLight.opacity = atTop ? (_hoveringRest ? .93 : .24)*MAX(0.,1-14*(1-t))
                                   : progress*.92*MAX(0.,1-10*t);
    }
    progress = mix(progress, .88, t);
    CGFloat lightX = _palmLight ? restCenter : margin + 43;
    CGFloat lightY = _palmLight ? ledge : 92 + (dual ? restInset : 0);
    _bloom.position = CGPointMake(mirror(mix(width-depth-amount+14, lightX, t)),mix(height/2,h-lightY,t));
    if (_palmLight) _bloom.bounds = CGRectMake(0,0,136+36*t,170-98*t);
    _aura.bounds = CGRectMake(0,0,160+224*t,184-44*t);
    _aura.position = CGPointMake(mirror(mix(width-depth-amount+18,margin+154,t)),mix(height/2,h-lightY,t));
    _bloom.opacity = (_light ? .19 : .39) * progress;
    _rim.opacity = _light ? .91 + .09 * progress : .64 + .36 * progress;
    _halo.shadowRadius = 3 + 4 * progress;
    _halo.shadowOpacity = _light ? .12 + .18 * progress : .26 + .66 * progress;
    if (_chat) {
        _chat.hidden = t < .92;
        if (!_chat.hidden) {
            _chat.mirrored = side == PerchLeft;
            _chat.frame = NSMakeRect(side == PerchLeft ? 20 : margin + 20, 50,
                                     w - margin - 40, h - 140 - (dual ? restInset : 0));
            _chat.alphaValue = std::clamp((t - .92) / .08, 0., 1.);
        }
    }
    [CATransaction commit];
}

- (BOOL)avatarAt:(NSPoint)point {
    return (_avatar.opacity > 0 && [_avatar coversPointInParent:point])
        || (_rest.opacity > 0 && [_rest coversPointInParent:point]);
}

- (BOOL)coversPoint:(NSPoint)point {
    return [self muteAt:point] || CGPathContainsPoint(_fill.path, nullptr, point, false) || [self avatarAt:point];
}

- (BOOL)needsBreathingCheck:(NSPoint)point {
    return _avatar.opacity > 0 && CGRectContainsPoint(CGRectInset(_avatar.frame, 0, -breath), point)
        && !CGPathContainsPoint(_fill.path, nullptr, point, false) && [_avatar breathingCrossesPoint:point];
}

- (BOOL)retainsHoverAt:(NSPoint)point {
    if (!_hud.hidden) {
        for (CALayer *pill in _hud.sublayers)
            if (!pill.hidden && pill.opacity && NSPointInRect(point,NSInsetRect(pill.frame,-5,-5))) return YES;
    }
    return CGPathContainsPoint(_exitBand, nullptr, point, false)
        || [_avatar nearPointInParent:point radius:hysteresis];
}
@end
