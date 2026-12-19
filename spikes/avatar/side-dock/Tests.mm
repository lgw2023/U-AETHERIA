#import "PerchGeometry.h"
#import "PerchAvatarLayer.h"
#import "PerchView.h"
#import "PerchPanel.h"
#include <cassert>

namespace {
void testGeometry() {
    using namespace perch;
    for (CGFloat amount : {0., 4., lift}) {
        CGPathRef path = contour(amount, true);
        CGRect bounds = CGPathGetPathBoundingBox(path);
        assert(CGRectEqualToRect(bounds, CGRectMake(80 - amount, 0, 52 + amount, 260)));
        assert(inGlass(path, CGPointMake(81 - amount, 130)));
        assert(!inGlass(path, CGPointMake(79 - amount, 130)));
        assert(!inGlass(path, CGPointMake(122, 10)));
        assert(!inGlass(path, CGPointMake(122, 250)));
        assert(!inGlass(path, CGPointMake(133, 130)));
        assert(inGlass(path, CGPointMake(112, 69)));
        CGPathRelease(path);
    }
    CGRect visible = CGRectMake(-1600, -40, 1520, 850);
    assert(CGPointEqualToPoint(origin(visible, -500), CGPointMake(-212, -40)));
    assert(CGPointEqualToPoint(origin(visible, 385), CGPointMake(-212, 255)));
    assert(CGPointEqualToPoint(origin(visible, 900), CGPointMake(-212, 550)));
    assert(origin(CGRectMake(0, 20, 500, 240), 0).y == 20);
}

// A padded 3x3 glyph with an asymmetric bottom row and transparent center.
void testAlpha() {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:5 pixelsHigh:5 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:20 bitsPerPixel:32];
    memset(rep.bitmapData, 0, 100);
    for (int i : {6, 7, 8, 11, 13, 18}) rep.bitmapData[i * 4 + 3] = 255;
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    assert([png writeToFile:path atomically:YES]);
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:path];
    [NSFileManager.defaultManager removeItemAtPath:path error:nil];
    assert(avatar && avatar.bounds.size.width == 108 && avatar.bounds.size.height == 108);
    assert([avatar coversPointInParent:NSMakePoint(31, 178)]);
    assert(![avatar coversPointInParent:NSMakePoint(31, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(67, 142)]);
    assert([avatar coversPointInParent:NSMakePoint(103, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(5, 178)]);
}

void mouse(PerchPanel *p, NSEventType type, NSPoint point) {
    [p sendEvent:[NSEvent mouseEventWithType:type location:point modifierFlags:0 timestamp:0
        windowNumber:p.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1]];
}

// Query AppKit's actual mouse-down target without injecting a click into the desktop.
void expectTarget(PerchPanel *p, NSPoint local, NSWindow *target) {
    NSPoint point = [p convertPointToScreen:local];
    [p updatePointer:point];
    assert(p.ignoresMouseEvents == (target != p));
    [CATransaction flush];
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:0.5];
    while ([NSWindow windowNumberAtPoint:point belowWindowWithWindowNumber:0] != target.windowNumber) {
        assert(deadline.timeIntervalSinceNow > 0);
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
}

void testPanel() {
    PerchAvatarLayer *badge = [[PerchAvatarLayer alloc] initWithPNG:nil];
    PerchView *view = [[PerchView alloc] initWithAvatar:badge];
    assert([view coversPoint:NSMakePoint(55, 142)]);
    assert(![view coversPoint:NSMakePoint(36, 108)]);
    assert(![view coversPoint:NSMakePoint(76, 97)]);
    assert(![view coversPoint:NSMakePoint(77, 110)]);
    [view displayExtension:8];
    assert([view coversPoint:NSMakePoint(77, 110)]);
    assert(![view coversPoint:NSMakePoint(70, 110)]);
    [view displayExtension:0];
    NSVisualEffectView *effect = (NSVisualEffectView *)view.subviews.firstObject;
    assert(effect.maskImage && effect.material == NSVisualEffectMaterialHUDWindow);
    assert(effect.blendingMode == NSVisualEffectBlendingModeBehindWindow);
    assert(effect.state == NSVisualEffectStateActive);
    NSBitmapImageRep *mask = [NSBitmapImageRep imageRepWithData:effect.maskImage.TIFFRepresentation];
    assert([mask colorAtX:mask.pixelsWide / 4 y:mask.pixelsHigh / 2].alphaComponent == 0);
    assert([mask colorAtX:mask.pixelsWide * 3 / 4 y:mask.pixelsHigh / 2].alphaComponent == 1);
    view.lightMaterial = YES;
    assert(effect.material == NSVisualEffectMaterialPopover);
    PerchPanel *p = [[PerchPanel alloc] initWithPerch:view];
    [p present];
    assert(!p.canBecomeKeyWindow && !p.canBecomeMainWindow && !p.hasShadow && !p.opaque);
    assert(!p.keyWindow && p.level == NSFloatingWindowLevel);
    assert(p.styleMask & NSWindowStyleMaskNonactivatingPanel);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorCanJoinAllSpaces);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorFullScreenAuxiliary);
    NSRect visible = p.screen.visibleFrame;
    NSRect start = p.frame;
    assert(NSMaxX(start) == NSMaxX(visible));
    NSPanel *under = [[NSPanel alloc] initWithContentRect:start
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    under.releasedWhenClosed = NO;
    under.level = p.level;
    [under orderFrontRegardless];
    [p orderWindow:NSWindowAbove relativeTo:under.windowNumber];
    [under display];
    [p display];
    [CATransaction flush];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.08]];
    expectTarget(p, NSMakePoint(10, 10), under);
    expectTarget(p, NSMakePoint(112, 69), p);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert([view coversPoint:NSMakePoint(77, 110)]);
    expectTarget(p, NSMakePoint(41, 142), under); // Soft shadow outside the disc.
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert(![view coversPoint:NSMakePoint(77, 110)]);
    expectTarget(p, NSMakePoint(55, 142), p);
    [under close];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(55, 142));
    [p updatePointer:NSMakePoint(-900, -900)];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(-900, 9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMaxY(p.frame) == NSMaxY(visible));
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(300, -9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMinY(p.frame) == NSMinY(visible));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(300, -9999));
    [p resetPosition:nil];
    assert(NSEqualRects(start, p.frame));
    [p setFrameOrigin:NSMakePoint(NSMinX(start) - 50, NSMinY(start))];
    [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidChangeScreenParametersNotification
                                                     object:NSApp];
    assert(NSEqualRects(start, p.frame));
    [p close];
}
}

int main() {
    @autoreleasepool {
        testGeometry();
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        testAlpha();
        testPanel();
        puts("PASS geometry, alpha, materials, mouse gate, drag, reset, screen notification");
    }
}
