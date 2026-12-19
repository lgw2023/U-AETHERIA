#import "PerchAvatarLayer.h"
#import <ImageIO/ImageIO.h>
#include <algorithm>
#include <vector>

namespace {
// Decode at bounded preview resolution. Keep the same pixels for drawing and picking.
CGImageRef readPNG(NSString *path) CF_RETURNS_RETAINED {
    NSURL *url = [NSURL fileURLWithPath:path.stringByExpandingTildeInPath];
    CGImageSourceRef source = CGImageSourceCreateWithURL((__bridge CFURLRef)url, nullptr);
    if (!source) return nullptr;
    CGImageRef image = nullptr;
    if (CGImageSourceGetType(source) && CFEqual(CGImageSourceGetType(source), CFSTR("public.png"))) {
        NSDictionary *options = @{(id)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
                                  (id)kCGImageSourceCreateThumbnailWithTransform: @YES,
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
    size_t _w, _h, _stride, _left, _top;
}

- (instancetype)initWithPNG:(NSString *)path {
    if (!(self = [super init])) return nil;
    CGImageRef image = path ? readPNG(path) : badge();
    if (!image) return nil;
    _w = CGImageGetWidth(image);
    _h = CGImageGetHeight(image);
    _stride = _w;
    _alpha.resize(_w * _h);
    CGContextRef mask = CGBitmapContextCreate(_alpha.data(), _w, _h, 8, _w, nullptr, kCGImageAlphaOnly);
    CGContextDrawImage(mask, CGRectMake(0, 0, _w, _h), image);
    CGContextRelease(mask);
    if (path) {
        // Fit the visible art, even when the source uses a padded registration canvas.
        size_t right = 0, bottom = 0;
        _left = _w;
        _top = _h;
        for (size_t y = 0; y < _h; ++y) {
            for (size_t x = 0; x < _w; ++x) {
                if (!_alpha[y * _stride + x]) continue;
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
    self.position = CGPointMake(path ? 67 : 73, 142);
    self.contents = (__bridge id)image;
    CGImageRelease(image);
    return self;
}

- (BOOL)coversPointInParent:(CGPoint)point {
    CGRect frame = self.frame;
    if (!CGRectContainsPoint(frame, point)) return NO;
    size_t x = (point.x - frame.origin.x) * _w / frame.size.width;
    size_t y = (point.y - frame.origin.y) * _h / frame.size.height;
    // Bitmap rows start at the top. The panel's layer tree is unflipped.
    return x < _w && y < _h && _alpha[(_top + _h - 1 - y) * _stride + _left + x] != 0;
}
@end
