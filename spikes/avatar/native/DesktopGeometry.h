#pragma once
#import <AppKit/AppKit.h>

// Screen coordinates are in points, including on displays with negative origins.
static inline CGFloat edgeDistance(CGFloat d) {
    if (d <= 6) return 0;
    if (d >= 18) return d;
    CGFloat t = (d-6)/12;
    return d*t*t*(3-2*t);
}

static inline NSPoint desktopOrigin(NSRect work, NSSize size, NSPoint proposed, BOOL snap) {
    CGFloat width = MAX(0,work.size.width-size.width);
    CGFloat height = MAX(0,work.size.height-size.height);
    CGFloat x = MAX(0,MIN(width,proposed.x-NSMinX(work)));
    CGFloat y = MAX(0,MIN(height,proposed.y-NSMinY(work)));
    if (snap) {
        if (width >= 36) x = x <= width/2 ? edgeDistance(x) : width-edgeDistance(width-x);
        y = edgeDistance(y);
    }
    return NSMakePoint(NSMinX(work)+x,NSMinY(work)+y);
}

static inline NSRect desktopFrame(NSRect work, NSSize pixels, CGFloat zoom, NSRect previous) {
    CGFloat ratio = MIN(MIN(280.,work.size.height*.6)/pixels.height,work.size.width*.5/pixels.width);
    NSSize size = NSMakeSize(ceil(pixels.width*ratio*zoom),ceil(pixels.height*ratio*zoom));
    NSPoint p = NSMakePoint(NSMaxX(work)-size.width-32, NSMinY(work)+28);
    if (!NSIsEmptyRect(previous)) {
        p = NSMakePoint(NSMidX(previous)-size.width/2,NSMinY(previous));
        if (NSMinX(previous) <= NSMinX(work)) p.x = NSMinX(work);
        if (NSMaxX(previous) >= NSMaxX(work)) p.x = NSMaxX(work)-size.width;
    }
    return {desktopOrigin(work,size,p,NO),size};
}

static inline NSPoint desktopAnchor(NSRect work, NSRect frame) {
    CGFloat dx = work.size.width-frame.size.width, dy = work.size.height-frame.size.height;
    NSPoint p = desktopOrigin(work,frame.size,frame.origin,NO);
    return NSMakePoint(dx > 0 ? (p.x-NSMinX(work))/dx : 0,
                       dy > 0 ? (p.y-NSMinY(work))/dy : 0);
}

static inline NSPoint desktopRestore(NSRect work, NSSize size, NSPoint anchor) {
    NSPoint p = NSMakePoint(NSMinX(work)+anchor.x*(work.size.width-size.width),
                            NSMinY(work)+anchor.y*(work.size.height-size.height));
    return desktopOrigin(work,size,p,NO);
}

// Keep NSScreen order. A missing display never falls back to an arbitrary index.
static inline NSNumber *desktopDisplay(NSArray<NSNumber *> *ids, NSNumber *main, NSNumber *current, BOOL next) {
    NSUInteger i = current ? [ids indexOfObject:current] : NSNotFound;
    if (i == NSNotFound) return main;
    return next ? ids[(i+1)%ids.count] : ids[i];
}
