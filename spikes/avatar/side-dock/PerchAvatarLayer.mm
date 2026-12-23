#import "PerchAvatarLayer.h"
#import "PerchGeometry.h"
#import <ImageIO/ImageIO.h>
#import <Accelerate/Accelerate.h>
#include <algorithm>
#include <vector>

namespace {
// Decode at bounded preview resolution. Keep the original canvas dimensions for slot validation.
CGImageRef readPNG(NSString *path, CGSize &canvas) CF_RETURNS_RETAINED {
    NSURL *url = [NSURL fileURLWithPath:path.stringByExpandingTildeInPath];
    CGImageSourceRef source = CGImageSourceCreateWithURL((__bridge CFURLRef)url,
        (__bridge CFDictionaryRef)@{(id)kCGImageSourceShouldCache:@NO});
    if (!source) return nullptr;
    CGImageRef image = nullptr;
    if (CGImageSourceGetType(source) && CFEqual(CGImageSourceGetType(source), CFSTR("public.png"))) {
        NSDictionary *props = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source,0,nullptr));
        canvas = CGSizeMake([props[(id)kCGImagePropertyPixelWidth] doubleValue],
                            [props[(id)kCGImagePropertyPixelHeight] doubleValue]);
        NSDictionary *options = @{(id)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
                                  (id)kCGImageSourceCreateThumbnailWithTransform: @YES,
                                  (id)kCGImageSourceShouldCacheImmediately: @YES,
                                  (id)kCGImageSourceThumbnailMaxPixelSize: @512};
        image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)options);
    }
    CFRelease(source);
    return image;
}

void star(CGContextRef c, CGFloat x, CGFloat y, CGFloat r) {
    CGContextSaveGState(c);
    CGContextTranslateCTM(c, x, y);
    CGContextScaleCTM(c, r * 0.82, r);
    CGContextMoveToPoint(c, 0, 1);
    for (int i = 0; i < 4; ++i) {
        CGContextAddCurveToPoint(c, 0.14, 0.23, 0.23, 0.14, 1, 0);
        CGContextRotateCTM(c, -M_PI_2);
    }
    CGContextFillPath(c);
    CGContextRestoreGState(c);
}

CGImageRef badge() CF_RETURNS_RETAINED {
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr, 240, 240, 8, 0, rgb, kCGImageAlphaPremultipliedLast);
    CGContextScaleCTM(c, 3, 3);
    CGRect disc = CGRectMake(12, 12, 56, 56);
    CGContextSaveGState(c);
    CGContextAddEllipseInRect(c, disc);
    CGContextClip(c);
    CGFloat colors[] = {0.65,0.62,1,1, 0.27,0.24,0.52,1, 0.09,0.09,0.2,1};
    CGGradientRef g = CGGradientCreateWithColorComponents(rgb, colors, nullptr, 3);
    CGContextDrawRadialGradient(c, g, {27,62}, 0, {27,62}, 55, kCGGradientDrawsAfterEndLocation);
    CGGradientRelease(g);
    CGContextRestoreGState(c);
    CGContextSetLineWidth(c, 0.85);
    CGContextSetRGBStrokeColor(c, 0.89, 0.87, 1, 0.85);
    CGContextStrokeEllipseInRect(c, disc);
    CGContextSetRGBStrokeColor(c, 0.87, 0.83, 1, 0.45);
    CGContextAddArc(c, 40, 40, 24, 3.45, 5.9, false);
    CGContextStrokePath(c);
    CGContextSetRGBFillColor(c, 1, 0.91, 0.69, 1);
    star(c, 39, 40, 18);
    star(c, 13, 64, 5);
    CGContextSetRGBFillColor(c, 1, 1, 1, 1);
    star(c, 39, 40, 11);
    star(c, 52, 51, 4);
    star(c, 6, 53, 2.3);
    CGImageRef result = CGBitmapContextCreateImage(c);
    CGContextRelease(c);
    CGColorSpaceRelease(rgb);
    return result;
}
}

@implementation PerchAvatarLayer {
    std::vector<uint8_t> _alpha;
    NSMutableDictionary<NSNumber *,PerchAvatarLayer *> *_slots;
    NSMutableDictionary<NSNumber *,id> *_backs;
    PerchAvatarLayer *_selected;
    id _baseImage, _baseBack;
    CGSize _canvas;
    size_t _w, _h, _stride, _left, _top;
}

- (instancetype)initWithPNG:(NSString *)path {
    return [self initWithPNG:path preserveCanvas:NO];
}

- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve {
    return [self initWithPNG:path preserveCanvas:preserve fittedPose:NO];
}

- (instancetype)initWithPNG:(NSString *)path preserveCanvas:(BOOL)preserve fittedPose:(BOOL)pose {
    if (!(self = [super init])) return nil;
    CGImageRef image = path ? readPNG(path,_canvas) : badge();
    if (!image) return nil;
    _w = CGImageGetWidth(image);
    _h = CGImageGetHeight(image);
    _stride = _w;
    _alpha.resize(_w * _h);
    CGContextRef mask = CGBitmapContextCreate(_alpha.data(), _w, _h, 8, _w, nullptr, kCGImageAlphaOnly);
    CGContextDrawImage(mask, CGRectMake(0, 0, _w, _h), image);
    CGContextRelease(mask);
    if (preserve && std::none_of(_alpha.begin(), _alpha.end(), [](uint8_t a) { return a; })) {
        CGImageRelease(image);
        return nil;
    }
    if (path && !preserve) {
        // Fit the visible art, even when the source uses a padded registration canvas.
        // Ignore near-invisible resampling debris when fitting a portrait.
        // Registered pairs never crop. Keep faint art if the whole PNG is faint.
        const uint8_t peak = *std::max_element(_alpha.begin(), _alpha.end());
        const uint8_t floor = pose && peak > 64 ? 64 : peak > 5 ? 5 : 0;
        size_t right = 0, bottom = 0;
        _left = _w;
        _top = _h;
        for (size_t y = 0; y < _h; ++y) {
            for (size_t x = 0; x < _w; ++x) {
                if (_alpha[y * _stride + x] <= floor) continue;
                _left = std::min(x, _left);
                _top = std::min(y, _top);
                right = std::max(x + 1, right);
                bottom = std::max(y + 1, bottom);
            }
        }
        if (!right) { CGImageRelease(image); return nil; }
        _w = right - _left;
        _h = bottom - _top;
        CGImageRef crop = CGImageCreateWithImageInRect(image, CGRectMake(_left, _top, _w, _h));
        CGImageRelease(image);
        if (!crop) return nil;
        image = crop;
    }
    CGFloat scale = path ? std::min(108.0 / _w, 124.0 / _h) : 1.0 / 3;
    self.bounds = CGRectMake(0, 0, _w * scale, _h * scale);
    // Keep registered pairs fixed. Bring a cropped portrait into the arc.
    CGFloat x = preserve ? 67 : 73;
    self.position = CGPointMake(x, 142);
    self.contents = (__bridge id)image;
    CGImageRelease(image);
    return self;
}

// Every variant uses the original decoded canvas and the base crop. Reject
// shifted hand silhouettes rather than moving the contact light or hit region.
- (PerchAvatarLayer *)registeredPNG:(NSString *)path {
    if (![NSFileManager.defaultManager fileExistsAtPath:path]) return nil;
    PerchAvatarLayer *slot = [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:YES];
    if (!slot || !CGSizeEqualToSize(_canvas,slot->_canvas) ||
        slot->_stride != _stride || slot->_alpha.size() != _alpha.size()) return nil;
    CGImageRef image = CGImageCreateWithImageInRect((__bridge CGImageRef)slot.contents,
        CGRectMake(_left,_top,_w,_h));
    if (!image) return nil;
    slot.contents = CFBridgingRelease(image);
    slot.bounds = self.bounds;
    slot->_left = _left;
    slot->_top = _top;
    slot->_w = _w;
    slot->_h = _h;
    return slot;
}

// Reject silhouette changes on the entire registration canvas, including
// the transparent padding outside the crop. The offline audit also checks RGB.
- (BOOL)matchesSilhouette:(PerchAvatarLayer *)slot {
    for (size_t i = 0; i < _alpha.size(); ++i) {
        int a = _alpha[i], b = slot->_alpha[i];
        if (abs(a-b)>8 || (a>=128)!=(b>=128)) return NO;
    }
    return YES;
}

// Preserve the 512 px registration grid for picking and contact measurements.
// The display copy owns only the visible target pixels, never a source-backed crop.
- (void)prepareDisplay:(CGFloat)scale {
    size_t w = std::min(_w,size_t(ceil(NSWidth(self.bounds)*scale)));
    size_t h = std::min(_h,size_t(ceil(NSHeight(self.bounds)*scale)));
    if (!w || !h) return;
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr,w,h,8,4*w,rgb,
        kCGBitmapByteOrder32Host | (uint32_t)kCGImageAlphaPremultipliedFirst);
    CGColorSpaceRelease(rgb);
    if (!c) return;
    CGContextSetInterpolationQuality(c,kCGInterpolationHigh);
    CGContextDrawImage(c,CGRectMake(0,0,w,h),(__bridge CGImageRef)self.contents);
    CGImageRef pixels = CGBitmapContextCreateImage(c);
    CGContextRelease(c);
    if (pixels) self.contents = CFBridgingRelease(pixels);
}

- (BOOL)loadSlots:(NSString *)directory pose:(NSString *)pose back:(CALayer *)back fit:(BOOL)fit scale:(CGFloat)scale {
    if (!directory.length) {
        [self prepareDisplay:scale];
        return NO;
    }
    _baseBack = back.contents;
    _slots = [NSMutableDictionary dictionary];
    _backs = [NSMutableDictionary dictionary];
    for (NSInteger i = DockExpressionNeutral; i <= DockExpressionBlink; ++i) @autoreleasepool {
        NSString *name = [NSString stringWithFormat:@"%@-%@",pose,DockExpressionName((DockExpressionState)i)];
        NSString *path = [directory stringByAppendingPathComponent:name];
        PerchAvatarLayer *slot = [self registeredPNG:[path stringByAppendingString:@".png"]];
        if (!slot) continue;
        if (fit) [slot fitGripAndHem];
        if (![self matchesSilhouette:slot]) continue;
        [slot prepareDisplay:scale];
        if (slot->_alpha == _alpha) std::vector<uint8_t>().swap(slot->_alpha);
        _slots[@(i)] = slot;
        PerchAvatarLayer *rear = [self registeredPNG:[path stringByAppendingString:@"-back.png"]];
        if (rear) _backs[@(i)] = rear.frostedBackdrop.contents;
    }
    // The common crop, hand fit and silhouette tests above all use the
    // original registration grid. Keep only the picking mask and display copy.
    [self prepareDisplay:scale];
    _baseImage = self.contents;
    return _backs.count > 0;
}

- (BOOL)usingSlot { return _selected != nil; }
- (NSUInteger)slotCount { return _slots.count; }
- (BOOL)hasSlot:(DockExpressionState)state { return _slots[@(state)] != nil; }
- (BOOL)hasBlink { return [self hasSlot:DockExpressionBlink]; }

- (const std::vector<uint8_t> &)pickingMask {
    return _selected && !_selected->_alpha.empty() ? _selected->_alpha : _alpha;
}

- (void)showSlot:(DockExpressionState)state contact:(CALayer *)contact back:(CALayer *)back
        duration:(CGFloat)duration {
    if (!_slots.count) return;
    _selected = _slots[@(state)];
    id image = _selected.contents ?: _baseImage;
    auto swap = ^(CALayer *layer, id pixels) {
        if (!layer) return;
        if (!duration) [layer removeAnimationForKey:kCATransition];
        if (layer.contents == pixels) return;
        if (duration) {
            CATransition *fade = [CATransition animation];
            fade.type = kCATransitionFade;
            fade.duration = duration;
            [layer addAnimation:fade forKey:kCATransition];
        }
        layer.contents = pixels;
    };
    swap(self,image);
    swap(contact,image);
    swap(back,_backs[@(state)] ?: _baseBack);
}

// Find the long cut, ignoring fingers that extend past it. Coordinates are
// fractions from the left (vertical grip) or bottom (horizontal rest).
- (CGFloat)registrationEdgeVertical:(BOOL)vertical {
    size_t extent = vertical ? _w : _h, lines = vertical ? _h : _w;
    std::vector<size_t> votes(extent);
    for (size_t i = 0; i < lines; ++i) {
        for (size_t j = extent; j > 0; --j) {
            size_t x = vertical ? j-1 : i, y = vertical ? i : j-1;
            if (_alpha[(_top+y)*_stride+_left+x] < 128) continue;
            ++votes[j-1];
            break;
        }
    }
    auto best = std::max_element(votes.begin(), votes.end());
    CGFloat fraction = *best >= lines * .10 ? (1 + (best-votes.begin())) / CGFloat(extent) : 1;
    return vertical ? fraction : 1-fraction;
}

// Probe just past the straight cut. Ignore isolated pixels and broad
// silhouettes. A pose without distinct overhangs keeps its ordinary shadow.
- (NSArray<NSValue *> *)contactSpansVertical:(BOOL)vertical {
    CGFloat edge = [self registrationEdgeVertical:vertical];
    size_t extent = vertical ? _w : _h, lines = vertical ? _h : _w;
    size_t cut = lround((vertical ? edge : 1-edge) * extent);
    if (cut >= extent || cut < extent * .85) return @[];
    size_t probe = cut + (extent-cut)/3;
    NSMutableArray *spans = [NSMutableArray array];
    size_t start = 0;
    for (size_t i = 0; i <= lines; ++i) {
        if (i < lines) {
            size_t x = vertical ? probe : i, y = vertical ? lines-1-i : probe;
            if (_alpha[(_top+y)*_stride+_left+x] >= 128) continue;
        }
        CGFloat width = (i-start)/CGFloat(lines);
        if (width >= .035 && width <= .28) {
            NSPoint span = NSMakePoint(start/CGFloat(lines), i/CGFloat(lines));
            [spans addObject:[NSValue valueWithPoint:span]];
        }
        start = i+1;
    }
    return spans.count <= 2 ? spans : @[];
}

// Feather a cut-off garment once, including the picking mask and contact copy.
- (void)fitGripAndHem {
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr,_w,_h,8,4*_w,rgb,kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(rgb);
    if (!c) return;
    CGContextDrawImage(c,CGRectMake(0,0,_w,_h),(__bridge CGImageRef)self.contents);
    auto *pixels = static_cast<uint8_t *>(CGBitmapContextGetData(c));
    // Bring only the protruding grips inside the cut. Taper the correction
    // above and below each hand, leaving the hair and straight edge intact.
    size_t cut = lround([self registrationEdgeVertical:YES] * _w);
    if (cut > 8 && cut < _w && cut >= .91*_w) {
        size_t lip = _w-cut, start = cut - 2*lip;
        std::vector<CGFloat> overhang(_h);
        for (size_t y = 0; y < _h; ++y) {
            auto *row = _alpha.data() + (_top+y)*_stride + _left;
            for (size_t x = _w; x > cut; --x) {
                if (row[x-1] < 128) continue;
                for (size_t i = y > lip ? y-lip : 0; i <= std::min(y+lip,_h-1); ++i) {
                    CGFloat d = fabs(CGFloat(i)-y)/lip;
                    overhang[i] = std::max(overhang[i],(x-cut)*(1-d*d));
                }
                break;
            }
        }
        for (size_t y = 0; y < _h; ++y) {
            if (!overhang[y]) continue;
            auto *row = _alpha.data() + (_top+y)*_stride + _left;
            auto *rgba = pixels + 4*y*_w;
            for (size_t x = start; x < cut; ++x) {
                CGFloat src = x + overhang[y]*(x-start)/(cut-start);
                size_t a = floor(src), b = std::min(a+1,_w-1);
                for (int k = 0; k < 4; ++k)
                    rgba[4*x+k] = perch::mix(rgba[4*a+k],rgba[4*b+k],src-a);
                row[x] = perch::mix(row[a],row[b],src-a);
            }
            memset(row+cut,0,lip);
            memset(rgba+4*cut,0,4*lip);
        }
    }
    for (size_t j = 0; j < _h * .20; ++j) {
        CGFloat u = std::clamp((j / CGFloat(_h) - .02) / .18, 0., 1.);
        CGFloat weight = u*u*(3-2*u);
        size_t y = _h-1-j;
        for (size_t x = 0; x < _w; ++x) {
            for (int k = 0; k < 4; ++k) pixels[4*(y*_w+x)+k] *= weight;
            _alpha[(_top+y)*_stride+_left+x] *= weight;
        }
    }
    self.contents = CFBridgingRelease(CGBitmapContextCreateImage(c));
    CGContextRelease(c);
}

// Blur premultiplied pixels once on the CPU. The window's behind-window
// material cannot blur layers from its own window.
- (CALayer *)frostedBackdrop {
    CGSize size = self.bounds.size;
    size_t w = ceil(size.width * 2), h = ceil(size.height * 2);
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef c = CGBitmapContextCreate(nullptr, w, h, 8, 4 * w, rgb, kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(rgb);
    if (!c) return nil;
    CGContextSetInterpolationQuality(c, kCGInterpolationHigh);
    CGContextDrawImage(c, CGRectMake(0, 0, w, h), (__bridge CGImageRef)self.contents);
    std::vector<uint8_t> pixels(4 * w * h);
    vImage_Buffer src = {CGBitmapContextGetData(c), h, w, 4 * w};
    vImage_Buffer dest = {pixels.data(), h, w, 4 * w};
    Pixel_8888 clear = {};
    if (vImageTentConvolve_ARGB8888(&src, &dest, nullptr, 0, 0, 27, 27, clear,
                                    kvImageBackgroundColorFill) == kvImageNoError) {
        memcpy(src.data, dest.data, pixels.size());
    }
    CGImageRef image = CGBitmapContextCreateImage(c);
    CGContextRelease(c);
    CALayer *plate = [CALayer layer];
    plate.contents = (__bridge id)image;
    CGImageRelease(image);
    plate.frame = self.frame;
    plate.opacity = .56;
    return plate;
}

- (BOOL)breathingCrossesPoint:(CGPoint)point {
    // Only a mixed strip of transparent and painted pixels needs resampling.
    const auto &alpha = [self pickingMask];
    CGFloat scale = _w / self.bounds.size.width;
    CGAffineTransform inv = CGAffineTransformInvert(self.affineTransform);
    CGPoint p = CGPointApplyAffineTransform(CGPointMake(point.x - self.position.x,
                                                        point.y - self.position.y), inv);
    CGFloat x = _w * self.anchorPoint.x + p.x * scale, y = _h * self.anchorPoint.y + p.y * scale;
    CGFloat travel = perch::breath * scale;
    int left = floor(std::min(x, x - inv.c * travel));
    int right = floor(std::max(x, x - inv.c * travel));
    bool opaque = false, clear = false;
    for (int j = floor(y - inv.d * travel); j <= y; ++j) {
        for (int i = left; i <= right; ++i) {
            if (i >= 0 && j >= 0 && i < (int)_w && j < (int)_h &&
                alpha[(_top + _h - 1 - j) * _stride + _left + i]) opaque = true;
            else clear = true;
        }
    }
    return opaque && clear;
}

- (BOOL)coversPointInParent:(CGPoint)point {
    return [self nearPointInParent:point radius:0];
}

- (BOOL)nearPointInParent:(CGPoint)point radius:(CGFloat)radius {
    // Use the animated position, then undo the tilt about the layer center.
    CALayer *visible = self.presentationLayer ?: self;
    CGPoint p = CGPointApplyAffineTransform(CGPointMake(point.x - visible.position.x,
                                                        point.y - visible.position.y),
                                            CGAffineTransformInvert(visible.affineTransform));
    CGSize size = self.bounds.size;
    p.x += size.width * self.anchorPoint.x;
    p.y += size.height * self.anchorPoint.y;
    if (!CGRectContainsPoint(CGRectInset(self.bounds, -radius, -radius), p)) return NO;
    const auto &alpha = [self pickingMask];
    CGFloat scale = _w / size.width;
    CGFloat x = p.x * scale, y = p.y * scale;
    CGFloat r = radius * scale / hypot(visible.affineTransform.a, visible.affineTransform.b);
    int x0 = std::max(0., floor(x - r)), x1 = std::min(double(_w - 1), floor(x + r));
    int y0 = std::max(0., floor(y - r)), y1 = std::min(double(_h - 1), floor(y + r));
    for (int j = y0; j <= y1; ++j) {
        for (int i = x0; i <= x1; ++i) {
            if (!alpha[(_top + _h - 1 - j) * _stride + _left + i]) continue;
            if (!radius || hypot(i + .5 - x, j + .5 - y) <= r) return YES;
        }
    }
    return NO;
}
@end
