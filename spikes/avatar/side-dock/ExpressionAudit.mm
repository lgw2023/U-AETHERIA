#import "ExpressionAudit.h"
#import <ImageIO/ImageIO.h>
#include <algorithm>
#include <vector>

namespace {
struct Pixel { uint8_t r,g,b,a; };
struct Raster {
    int width = 0, height = 0;
    int left = 0, top = 0, right = -1, bottom = -1;
    std::vector<Pixel> pixels;

    bool read(NSString *file) {
        NSURL *url = [NSURL fileURLWithPath:file];
        CGImageSourceRef source = CGImageSourceCreateWithURL((__bridge CFURLRef)url,nullptr);
        if (!source) return false;
        CFStringRef type = CGImageSourceGetType(source);
        bool png = type && CFEqual(type,CFSTR("public.png")) && CGImageSourceGetCount(source)==1;
        NSDictionary *info = png ? CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source,0,nullptr)) : nil;
        width = [info[(id)kCGImagePropertyPixelWidth] intValue];
        height = [info[(id)kCGImagePropertyPixelHeight] intValue];
        bool supported = width > 0 && height > 0 && width <= 4096 && height <= 4096 &&
            [info[(id)kCGImagePropertyOrientation] intValue] <= 1;
        CGImageRef image = supported ? CGImageSourceCreateImageAtIndex(source,0,nullptr) : nullptr;
        CFRelease(source);
        if (!image) return false;
        pixels.resize(width*height);
        CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        CGContextRef c = CGBitmapContextCreate(pixels.data(),width,height,8,width*4,rgb,kCGImageAlphaPremultipliedLast);
        CGColorSpaceRelease(rgb);
        if (c) CGContextDrawImage(c,CGRectMake(0,0,width,height),image);
        CGImageRelease(image);
        if (!c) return false;
        CGContextRelease(c);
        left = width;
        top = height;
        bool clear = false, solid = false;
        for (int y=0;y<height;++y) for (int x=0;x<width;++x) {
            int alpha = pixels[y*width+x].a;
            clear |= alpha == 0;
            solid |= alpha >= 128;
            if (alpha <= 64) continue; // Same fringe threshold as the fitted poses.
            left = std::min(left,x);
            top = std::min(top,y);
            right = std::max(right,x);
            bottom = std::max(bottom,y);
        }
        return clear && solid;
    }
};

// Normalized, top-left coordinates of the two registered Qiguang canvases.
// Only eyes/brows and mouth can change colour. Alpha is locked everywhere.
bool face(double x, double y, bool perch) {
    if (perch)
        return (x>.42 && x<.77 && y>.36 && y<.60 && y+.34*x>.61 && y+.34*x<.77) ||
               (x>.56 && x<.70 && y>.55 && y<.64);
    return (x>.29 && x<.71 && y>.42 && y<.62) || (x>.43 && x<.57 && y>.60 && y<.69);
}
}

BOOL auditExpression(NSString *base, NSString *candidate, BOOL perch) {
    Raster a,b;
    const char *name = candidate.lastPathComponent.UTF8String;
    if (!a.read(base) || !b.read(candidate)) {
        fprintf(stderr,"FAIL %s invalid PNG, canvas or alpha (need transparent and solid pixels)\n",name);
        return NO;
    }
    if (a.width != b.width || a.height != b.height) {
        fprintf(stderr,"FAIL %s canvas %dx%d expected %dx%d\n",name,b.width,b.height,a.width,a.height);
        return NO;
    }
    int outline = 0, hair = 0, contact = 0, other = 0;
    for (int y=0;y<a.height;++y) for (int x=0;x<a.width;++x) {
        const Pixel &p = a.pixels[y*a.width+x], &q = b.pixels[y*a.width+x];
        bool alpha = abs(p.a-q.a)>8 || (p.a>=128)!=(q.a>=128);
        if (alpha) ++outline;
        if (!alpha && std::max({abs(p.r-q.r),abs(p.g-q.g),abs(p.b-q.b)})<=12) continue;
        double u = x/double(a.width), v = y/double(a.height);
        if (!alpha && face(u,v,perch)) continue;
        if (perch ? (u>=.74 && v>=.50) : v>=.78) ++contact;
        else if (v<.36 || (u>.58 && v<.49)) ++hair;
        else ++other;
    }
    int dx = b.left-a.left, dy = b.top-a.top, dr = b.right-a.right, db = b.bottom-a.bottom;
    bool ok = !(dx || dy || dr || db || outline || hair || contact || other);
    fprintf(stderr,"%s %s %dx%d bbox_delta_px=(%d,%d,%d,%d) changed_px: alpha=%d hair=%d contact=%d other=%d\n",
        ok ? "PASS":"FAIL",name,a.width,a.height,dx,dy,dr,db,outline,hair,contact,other);
    return ok;
}
