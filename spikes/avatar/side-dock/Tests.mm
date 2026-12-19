#import "DockMockChatService.h"
#import "PerchGeometry.h"
#import "PerchAvatarLayer.h"
#import "PerchView.h"
#import "PerchPanel.h"
#include <cassert>

@interface CountingView : PerchView
@property(nonatomic) NSUInteger probes;
@end
@implementation CountingView
- (BOOL)coversPoint:(NSPoint)p {
    ++_probes;
    return [super coversPoint:p];
}
- (BOOL)needsBreathingCheck:(NSPoint)p {
    ++_probes;
    return [super needsBreathingCheck:p];
}
- (BOOL)retainsHoverAt:(NSPoint)p {
    ++_probes;
    return [super retainsHoverAt:p];
}
@end

@interface PerchPanel (Tests)
- (void)observeMovement:(NSPoint)point;
- (void)sampleProximity:(NSPoint)point at:(CFTimeInterval)time;
- (void)selectSide:(NSMenuItem *)item;
- (void)selectAppearance:(NSMenuItem *)item;
@end

namespace {
void spin(double seconds) {
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
}

void testService() {
    id<DockChatService> service = [DockMockChatService new];
    NSArray<DockMessage *> *seed = service.initialMessages;
    assert(seed.count == 4 && seed[0].fromUser && [seed[1].memory.title isEqual:@"晚舟"]);
    assert(!seed[3].memory && !seed[3].fromUser);
    __block NSUInteger count = 0;
    __block DockMessage *last = nil;
    __block BOOL done = NO;
    void (^receive)(DockMessage *, BOOL) = ^(DockMessage *message, BOOL final) {
        assert(!done && (!last || [message.text hasPrefix:last.text]));
        assert(final || !message.memory);
        last = message;
        done = final;
        count++;
    };
    id<DockTurnStream> stream = [service replyTo:@"继续" update:receive];
    spin(.5);
    assert(count > 0 && !done);
    [stream cancel];
    NSUInteger stopped = count;
    spin(.32);
    assert(count == stopped && !done);
    last = nil;
    stream = [service replyTo:@"晚舟" update:receive];
    spin(2);
    assert(done && [last.text isEqual:seed[1].text] && last.memory.detail.route.length);
    [stream cancel];
}

void testGeometry() {
    using namespace perch;
    assert(lift == 12 && depth == 57);
    for (CGFloat amount : {0., 6., lift}) {
        CGPathRef path = contour(amount, true);
        CGRect bounds = CGPathGetPathBoundingBox(path);
        assert(CGRectEqualToRect(bounds, CGRectMake(75 - amount, 0, 57 + amount, 260)));
        assert(inGlass(path, CGPointMake(76 - amount, 130)));
        assert(!inGlass(path, CGPointMake(74 - amount, 130)));
        assert(!inGlass(path, CGPointMake(122, 10)));
        assert(!inGlass(path, CGPointMake(122, 250)));
        assert(!inGlass(path, CGPointMake(133, 130)));
        assert(inGlass(path, CGPointMake(112, 69)));
        CGPathRef left = contour(amount, true, PerchLeft);
        assert(CGRectEqualToRect(CGPathGetPathBoundingBox(left), CGRectMake(0, 0, 57 + amount, 260)));
        assert(peak(amount, PerchLeft).x == 57 + amount);
        for (int y = 0; y < height; y += 3) {
            for (int x = 0; x < width; x += 3) {
                assert(inGlass(path, {x + .5, y + .5}) == inGlass(left, {width - x - .5, y + .5}));
            }
        }
        CGPathRelease(left);
        CGPathRelease(path);
    }
    CGRect visible = CGRectMake(-1600, -40, 1520, 850);
    assert(CGPointEqualToPoint(origin(visible, -500), CGPointMake(-212, -40)));
    assert(CGPointEqualToPoint(origin(visible, 385), CGPointMake(-212, 255)));
    assert(CGPointEqualToPoint(origin(visible, 900), CGPointMake(-212, 550)));
    assert(origin(CGRectMake(0, 20, 500, 240), 0).y == 20);
    CGRect safe = safeFrame(CGRectMake(-1600, -60, 1600, 900), visible, NSEdgeInsetsMake(50, 32, 0, 0));
    assert(CGRectEqualToRect(safe, CGRectMake(-1568, -40, 1488, 830)));
    assert(CGPointEqualToPoint(origin(safe, -900, PerchLeft), CGPointMake(-1568, -40)));
    assert(CGPointEqualToPoint(origin(safe, 9999, PerchLeft), CGPointMake(-1568, 530)));
    assert(CGPointEqualToPoint(origin(safe, 9999, PerchRight), CGPointMake(-212, 530)));
    assert(ratio(visible, centerY(visible, .75) - height / 2) == .75);
    assert(ratio(visible, -4000) == 0 && ratio(visible, 4000) == 1);
    assert(!crossedThreshold({0, 0}, {4.999, 0}));
    assert(crossedThreshold({0, 0}, {-3, 4}));
    assert(nearWindow(visible, {-1605, 5}) && !nearWindow(visible, {-1607, 5}));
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
    PerchAvatarLayer *front = [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:YES];
    PerchAvatarLayer *back = [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:YES];
    [NSFileManager.defaultManager removeItemAtPath:path error:nil];
    assert(![front coversPointInParent:NSMakePoint(31, 178)]); // registration padding
    PerchView *pair = [[PerchView alloc] initWithAvatar:front back:back];
    CALayer *root = pair.subviews.lastObject.layer;
    CALayer *inside = root.sublayers.firstObject;
    assert(inside.mask && [inside.name isEqual:@"interior"]);
    NSArray *names = [inside.sublayers valueForKey:@"name"];
    assert([names indexOfObject:@"back"] < [names indexOfObject:@"mist"]);
    assert([names indexOfObject:@"mist"] < [names indexOfObject:@"contact"]);
    assert([root.sublayers indexOfObject:inside] < [[root.sublayers valueForKey:@"name"] indexOfObject:@"rim"]);
    assert(root.sublayers.lastObject == front && !front.mask);
    pair.motionPaused = NO;
    assert(front.position.x == 67);
    [pair displayExtension:perch::lift];
    CALayer *plate = inside.sublayers.firstObject;
    assert(CGPointEqualToPoint(front.position, plate.position) && front.position.x == 59);
    assert(fabs(atan2(front.affineTransform.b, front.affineTransform.a) - M_PI / 60) < 1e-6);
    assert([front animationForKey:@"breath"] && [plate animationForKey:@"breath"]);
    assert(fabs(hypot(front.affineTransform.a, front.affineTransform.b) - 1.03) < 1e-6);
    assert(CGRectContainsRect(pair.bounds, front.frame));
    pair.dockSide = PerchLeft;
    assert(front.position.x == 73 && front.affineTransform.a < 0 && front.affineTransform.c > 0);
    assert(CGPointEqualToPoint(front.position, plate.position));
    assert(CGAffineTransformEqualToTransform(front.affineTransform, plate.affineTransform));
    assert(CGRectContainsRect(pair.bounds, front.frame));
    pair.motionPaused = YES;
    [pair displayExtension:perch::lift];
    assert(front.position.x == 65 && front.affineTransform.a == -1);
    CALayer *beacon = root.sublayers[root.sublayers.count - 2];
    assert([beacon.name isEqual:@"beacon"] && beacon.contents && ![beacon animationForKey:@"breath"]);
    assert(beacon.position.x == 20);
    [pair pulse];
    assert(![inside.sublayers.lastObject animationForKey:@"tap"]);
    assert(![front animationForKey:@"breath"] && ![plate animationForKey:@"breath"]);
    assert(avatar.position.x == 73);
    assert(avatar && avatar.bounds.size.width == 108 && avatar.bounds.size.height == 108);
    assert([avatar coversPointInParent:NSMakePoint(31, 178)]);
    assert(![avatar coversPointInParent:NSMakePoint(31, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(73, 142)]);
    assert([avatar coversPointInParent:NSMakePoint(103, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(5, 178)]);
    assert(![avatar breathingCrossesPoint:NSMakePoint(73, 142)]);
    assert(![avatar breathingCrossesPoint:NSMakePoint(31, 178)]);
    assert([avatar breathingCrossesPoint:NSMakePoint(73, 160.5)]);
    PerchView *single = [[PerchView alloc] initWithAvatar:avatar];
    single.motionPaused = NO;
    [single displayExtension:perch::lift + 1];
    assert(avatar.position.x == 65 && CGRectContainsRect(single.bounds, avatar.frame));
    single.dockSide = PerchLeft;
    assert(avatar.position.x == 67 && CGRectContainsRect(single.bounds, avatar.frame));
    assert([avatar coversPointInParent:NSMakePoint(103, 178)]);
    assert(![avatar coversPointInParent:NSMakePoint(103, 106)]);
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
    CountingView *view = [[CountingView alloc] initWithAvatar:badge];
    CALayer *root = view.subviews.lastObject.layer;
    CALayer *interior = root.sublayers.firstObject;
    assert(root.sublayers.lastObject == badge);
    assert([interior.sublayers.firstObject.name isEqual:@"mist"]);
    assert([view coversPoint:NSMakePoint(55, 142)]);
    assert(![view coversPoint:NSMakePoint(36, 108)]);
    assert(![view coversPoint:NSMakePoint(76, 97)]);
    assert(![view coversPoint:NSMakePoint(73, 109)]);
    [view displayExtension:perch::lift];
    assert([view coversPoint:NSMakePoint(73, 109)]);
    assert(![view coversPoint:NSMakePoint(62, 109)]);
    [view displayExtension:0];
    NSVisualEffectView *effect = (NSVisualEffectView *)view.subviews.firstObject;
    assert(effect.maskImage && effect.material == NSVisualEffectMaterialHUDWindow);
    assert(effect.blendingMode == NSVisualEffectBlendingModeBehindWindow);
    assert(effect.state == NSVisualEffectStateActive);
    NSBitmapImageRep *mask = [NSBitmapImageRep imageRepWithData:effect.maskImage.TIFFRepresentation];
    assert([mask colorAtX:mask.pixelsWide / 4 y:mask.pixelsHigh / 2].alphaComponent == 0);
    assert([mask colorAtX:mask.pixelsWide * 3 / 4 y:mask.pixelsHigh / 2].alphaComponent == 1);
    view.materialMode = PerchLight;
    assert(effect.material == NSVisualEffectMaterialPopover);
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchPanel *p = [[PerchPanel alloc] initWithPerch:view preferences:prefs];
    __block int taps = 0;
    __block PerchDockAnchor received;
    p.onExpandRequested = ^(PerchDockAnchor anchor) { received = anchor; ++taps; };
    [p present];
    assert(!p.canBecomeKeyWindow && !p.canBecomeMainWindow && !p.hasShadow && !p.opaque);
    assert(!p.keyWindow && p.level == NSFloatingWindowLevel);
    assert(p.styleMask & NSWindowStyleMaskNonactivatingPanel);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorCanJoinAllSpaces);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorFullScreenAuxiliary);
    NSRect visible = p.dockAnchor.safeFrame;
    assert(p.dockAnchor.side == PerchRight && p.dockAnchor.appearance == PerchDark);
    assert(NSContainsRect(p.screen.visibleFrame, visible));
    NSRect start = p.frame;
    assert(NSMaxX(start) == NSMaxX(visible));
    [p updatePointer:NSMakePoint(-50000, -50000)];
    view.probes = 0;
    for (int i = 0; i < 10000; ++i) [p updatePointer:NSMakePoint(-50000 - i, -50000)];
    assert(view.probes == 0);
    NSPoint far = NSMakePoint(-50000, -50000);
    NSPoint glass = [p convertPointToScreen:NSMakePoint(110, 130)];
    [p observeMovement:far];
    [p observeMovement:far];
    [p sampleProximity:NSMakePoint(far.x + 1, far.y) at:CACurrentMediaTime()];
    assert(view.probes == 0);
    [p sampleProximity:glass at:CACurrentMediaTime()];
    assert(p.hovering && !p.ignoresMouseEvents);
    [p observeMovement:far];
    [p observeMovement:far];
    [p sampleProximity:far at:CACurrentMediaTime() + 1];
    [p sampleProximity:glass at:CACurrentMediaTime() + 2];
    assert(!p.hovering && p.ignoresMouseEvents); // settled far away, timer retired
    [p observeMovement:glass];
    assert(p.hovering && !p.ignoresMouseEvents);
    [p updatePointer:far];
    NSPanel *under = [[NSPanel alloc] initWithContentRect:start
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    under.releasedWhenClosed = NO;
    // Crop a full-sized synthetic editor to the panel's footprint. This exercises
    // native scrollbar geometry without bringing a real editor to the foreground.
    NSScrollView *editor = [NSScrollView new];
    editor.scrollerStyle = NSScrollerStyleLegacy;
    editor.hasVerticalScroller = YES;
    editor.documentView = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 100, 20000)];
    under.contentView.clipsToBounds = YES;
    [under.contentView addSubview:editor];
    under.level = p.level;
    [under orderFrontRegardless];
    [p orderWindow:NSWindowAbove relativeTo:under.windowNumber];
    [under display];
    [p display];
    [CATransaction flush];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.08]];
    expectTarget(p, NSMakePoint(10, 10), under);
    // The same scrollbar sits under the clear tips and under the solid waist.
    for (NSRect viewport : {visible, p.screen.frame}) {
        editor.frame = NSMakeRect(NSWidth(start) - NSWidth(viewport), NSMinY(viewport) - NSMinY(start),
                                  NSWidth(viewport), NSHeight(viewport));
        [editor tile];
        NSRect bar = [editor.verticalScroller convertRect:editor.verticalScroller.bounds toView:under.contentView];
        CGFloat trackX = NSMidX(bar);
        assert(trackX > 115 && trackX < 132);
        for (CGFloat y : {4., 8., 252., 256.}) {
            assert(NSPointInRect(NSMakePoint(trackX, y), bar));
            expectTarget(p, NSMakePoint(trackX, y), under);
        }
        expectTarget(p, NSMakePoint(trackX, 130), p);
    }
    expectTarget(p, NSMakePoint(112, 69), p);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert([view coversPoint:NSMakePoint(73, 109)]);
    assert(NSEqualPoints(p.dockAnchor.peakCenter, [p convertPointToScreen:NSMakePoint(63, 130)]));
    // A point beside the expanded arc stays visually active but lets clicks through.
    NSPoint outside = NSMakePoint(0, 69);
    for (int x = 112; x > 0; --x) {
        if (![view coversPoint:NSMakePoint(x, 69)]) { outside.x = x - 2; break; }
    }
    expectTarget(p, outside, under);
    assert(p.hovering);
    expectTarget(p, NSMakePoint(outside.x - 10, 69), under);
    assert(!p.hovering);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert(![view coversPoint:NSMakePoint(73, 109)]);
    expectTarget(p, outside, under);
    assert(!p.hovering);
    expectTarget(p, NSMakePoint(55, 142), p);
    [under close];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidChangeScreenParametersNotification
                                                     object:NSApp];
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(114.5, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(114.5, 130));
    assert(taps == 1 && NSEqualRects(start, p.frame));
    assert(received.side == PerchRight && received.appearance == PerchDark);
    assert(NSEqualRects(received.safeFrame, visible) && NSEqualPoints(received.peakCenter, p.dockAnchor.peakCenter));
    if (!view.motionPaused) assert([interior.sublayers.lastObject animationForKey:@"tap"]);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(115, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(110, 130)); // A drag never becomes a tap again.
    assert(taps == 1 && NSEqualRects(start, p.frame));
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(110, 135)); // no intervening drag event
    assert(taps == 1 && NSMinY(p.frame) == NSMinY(start) + 5);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(55, 142));
    [p updatePointer:NSMakePoint(-900, -900)];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(-900, 9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMaxY(p.frame) == NSMaxY(visible));
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(300, -9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMinY(p.frame) == NSMinY(visible));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(300, -9999));
    assert(taps == 1 && [prefs doubleForKey:@"yRatio"] == 0);
    NSMenuItem *item = [NSMenuItem new];
    item.tag = PerchFollowSystem;
    [p selectAppearance:item];
    assert(view.materialMode == PerchFollowSystem && [prefs integerForKey:@"appearance"] == PerchFollowSystem);
    item.tag = PerchLight;
    [p selectAppearance:item];
    item.tag = PerchLeft;
    [p selectSide:item];
    assert(NSMinX(p.frame) == NSMinX(visible) && NSMinY(p.frame) == NSMinY(visible));
    assert([prefs integerForKey:@"dockSide"] == PerchLeft);
    assert([view coversPoint:NSMakePoint(20, 69)] && ![view coversPoint:NSMakePoint(112, 69)]);
    [p updatePointer:[p convertPointToScreen:NSMakePoint(20, 69)]];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(20, 69));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(20, 69));
    assert(taps == 2 && received.side == PerchLeft && received.appearance == PerchLight);
    assert(NSEqualPoints(received.peakCenter, NSMakePoint(NSMinX(visible) + 69, NSMinY(visible) + 130)));
    assert(NSEqualRects(received.safeFrame, visible));
    [p updatePointer:[p convertPointToScreen:NSMakePoint(112, 69)]];
    assert(p.ignoresMouseEvents);
    [p close];
    PerchView *restored = [[PerchView alloc] initWithAvatar:[[PerchAvatarLayer alloc] initWithPNG:nil]];
    p = [[PerchPanel alloc] initWithPerch:restored preferences:[[NSUserDefaults alloc] initWithSuiteName:domain]];
    [p present];
    assert(restored.materialMode == PerchLight && NSMinY(p.frame) == NSMinY(visible));
    assert(restored.dockSide == PerchLeft && NSMinX(p.frame) == NSMinX(visible));
    item.tag = PerchRight;
    [p selectSide:item];
    NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
    [center postNotificationName:NSWorkspaceScreensDidSleepNotification object:nil];
    assert(restored.motionPaused && p.ignoresMouseEvents);
    [center postNotificationName:NSWorkspaceScreensDidWakeNotification object:nil];
    assert(restored.motionPaused == NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion);
    [p resetPosition:nil];
    assert([prefs doubleForKey:@"yRatio"] == .5);
    assert(NSEqualRects(start, p.frame));
    [p setFrameOrigin:NSMakePoint(NSMinX(start) - 50, NSMinY(start))];
    [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidChangeScreenParametersNotification
                                                     object:NSApp];
    assert(NSEqualRects(start, p.frame));
    [p close];
    [prefs removePersistentDomainForName:domain];
}
}

int main() {
    @autoreleasepool {
        testGeometry();
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        testService();
        testAlpha();
        testPanel();
        puts("PASS mirror, safe area, dock anchor, geometry, alpha, stack, motion, early return, scrollbar, hysteresis, tap/drag, restore, sleep/wake");
    }
}
