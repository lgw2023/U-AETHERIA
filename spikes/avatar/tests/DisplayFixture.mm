// Standalone WindowServer test instrument. The application never links these test-only classes.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/message.h>
#import <unistd.h>

@interface NSObject (FixtureMode)
- (id)initWithWidth:(unsigned)width height:(unsigned)height refreshRate:(double)refreshRate;
- (id)initWithDescriptor:(id)descriptor;
- (BOOL)applySettings:(id)settings;
- (CGDirectDisplayID)displayID;
@end

static id display;
static NSWindow *receiver;
static void emit(NSDictionary *row);
static unsigned clicks;
static CGDirectDisplayID physical;
static CGDisplayModeRef originalMode;
static void restorePhysical() {
    if (originalMode) {
        CGDisplaySetDisplayMode(physical, originalMode, NULL);
        CGDisplayModeRelease(originalMode);
        originalMode = NULL;
    }
}
static void singleRetina() {
    if (originalMode || display || NSScreen.screens.count != 1) {
        emit(@{@"kind" : @"single_unavailable"});
        return;
    }
    physical = CGMainDisplayID();
    originalMode = CGDisplayCopyDisplayMode(physical);
    NSArray *modes = CFBridgingRelease(CGDisplayCopyAllDisplayModes(
        physical, (__bridge CFDictionaryRef)
                      @{(__bridge NSString *)kCGDisplayShowDuplicateLowResolutionModes : @YES}));
    CGDisplayModeRef best = NULL;
    for (id obj in modes) {
        CGDisplayModeRef mode = (__bridge CGDisplayModeRef)obj;
        if (CGDisplayModeGetPixelWidth(mode) == 2 * CGDisplayModeGetWidth(mode) &&
            CGDisplayModeGetWidth(mode) >= 960 && CGDisplayModeIsUsableForDesktopGUI(mode) &&
            (!best || CGDisplayModeGetWidth(mode) > CGDisplayModeGetWidth(best)))
            best = mode;
    }
    CGError err = best ? CGDisplaySetDisplayMode(physical, best, NULL) : kCGErrorFailure;
    emit(@{@"kind" : @"single_mode", @"ok" : @(err == kCGErrorSuccess)});
    // Independent failsafe restores this exact original mode even if the controller disappears.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        restorePhysical();
    });
}
static void emit(NSDictionary *row) {
    NSData *json = [NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
    fwrite(json.bytes, 1, json.length, stdout);
    puts("");
    fflush(stdout);
}
@interface HitReceiver : NSView
@end
@implementation HitReceiver
- (BOOL)acceptsFirstMouse:(NSEvent *)e {
    return YES;
}
- (void)mouseDown:(NSEvent *)e {
    emit(@{@"kind" : @"underlying_click", @"count" : @(++clicks)});
}
@end
static NSScreen *fixtureScreen() {
    for (NSScreen *s in NSScreen.screens)
        if ([s.deviceDescription[@"NSScreenNumber"] unsignedIntValue] == [display displayID])
            return s;
    return nil;
}
static void mode(unsigned w, unsigned h, BOOL retina) {
    id settings = [NSClassFromString(@"CGVirtualDisplaySettings") new];
    id mode = [[NSClassFromString(@"CGVirtualDisplayMode") alloc] initWithWidth:w height:h refreshRate:60];
    [settings setValue:@[ mode ] forKey:@"modes"];
    [settings setValue:@(retina) forKey:@"hiDPI"];
    emit(@{@"kind" : @"mode_requested", @"ok" : @([display applySettings:settings])});
}
static void attach() {
    id d = [NSClassFromString(@"CGVirtualDisplayDescriptor") new];
    [d setValue:@"U-AETHERIA test display" forKey:@"name"];
    [d setValue:dispatch_get_global_queue(QOS_CLASS_USER_INTERACTIVE, 0) forKey:@"queue"];
    [d setValue:@(0xa317) forKey:@"vendorID"];
    [d setValue:@(0x21) forKey:@"productID"];
    [d setValue:@(0x221) forKey:@"serialNum"];
    [d setValue:@(3200) forKey:@"maxPixelsWide"];
    [d setValue:@(2000) forKey:@"maxPixelsHigh"];
    [d setValue:[NSValue valueWithSize:NSMakeSize(350, 220)] forKey:@"sizeInMillimeters"];
    display = [[NSClassFromString(@"CGVirtualDisplay") alloc] initWithDescriptor:d];
    if (!display) {
        emit(@{@"kind" : @"unavailable"});
        return;
    }
    mode(1440, 900, YES);
}
// Send only to this fixture surface on its dedicated virtual display.
static void pointer(NSString *cmd) {
    NSArray *parts = [cmd componentsSeparatedByString:@" "];
    if (parts.count != 4 || !receiver || !fixtureScreen())
        return;
    NSPoint p = NSMakePoint([parts[1] doubleValue], [parts[2] doubleValue]);
    NSInteger pet = [parts[3] integerValue];
    if (!NSPointInRect(p, fixtureScreen().visibleFrame))
        return;
    NSInteger hit = [NSWindow windowNumberAtPoint:p belowWindowWithWindowNumber:0];
    if (hit != pet && hit != receiver.windowNumber) {
        emit(@{
            @"kind" : @"input_obstructed",
            @"receiver_hit" : @(hit == receiver.windowNumber),
            @"point_inside_receiver" : @(NSPointInRect(p, receiver.frame)),
            @"receiver_on_fixture" : @(receiver.screen == fixtureScreen()),
            @"has_window" : @(hit > 0)
        });
        return;
    }
    CGEventRef initial = CGEventCreate(NULL);
    CGPoint original = CGEventGetLocation(initial);
    CFRelease(initial);
    auto mouse = [&](CGEventType type, NSPoint pt) {
        CGPoint q = CGPointMake(pt.x, NSMaxY(NSScreen.screens.firstObject.frame) - pt.y);
        CGEventRef event = CGEventCreateMouseEvent(NULL, type, q, kCGMouseButtonLeft);
        CGEventPost(kCGHIDEventTap, event);
        CFRelease(event);
    };
    mouse(kCGEventMouseMoved, p);
    mouse(kCGEventLeftMouseDown, p);
    if ([parts[0] isEqual:@"drag"]) {
        p.x += 24;
        p.y += 12;
        mouse(kCGEventLeftMouseDragged, p);
    }
    mouse(kCGEventLeftMouseUp, p);
    CGWarpMouseCursorPosition(original);
    emit(@{@"kind" : @"input_sent"});
}
static void run(NSString *cmd) {
    if ([cmd isEqual:@"single2x"])
        singleRetina();
    else if ([cmd isEqual:@"physical_restore"])
        restorePhysical();
    else if ([cmd hasPrefix:@"click "] || [cmd hasPrefix:@"drag "])
        pointer(cmd);
    else if ([cmd isEqual:@"attach"] && !display)
        attach();
    else if ([cmd isEqual:@"detach"]) {
        [receiver orderOut:nil];
        receiver = nil;
        display = nil;
    } else if ([cmd isEqual:@"2x"])
        mode(1440, 900, YES);
    else if ([cmd isEqual:@"rearrange"] && fixtureScreen()) {
        CGDisplayConfigRef plan = NULL;
        CGError err = CGBeginDisplayConfiguration(&plan);
        if (!err) {
            CGRect main = CGDisplayBounds(CGMainDisplayID()), current = CGDisplayBounds([display displayID]);
            int x = current.origin.x < 0 ? CGRectGetMaxX(main) : -current.size.width;
            err = CGConfigureDisplayOrigin(plan, [display displayID], x, 0);
            if (err)
                CGCancelDisplayConfiguration(plan);
            else
                err = CGCompleteDisplayConfiguration(plan, kCGConfigureForSession);
        }
        emit(@{@"kind" : @"arranged", @"ok" : @(err == kCGErrorSuccess)});
    } else if ([cmd isEqual:@"resize"])
        mode(1280, 800, YES);
    else if ([cmd isEqual:@"1x"])
        mode(1440, 900, NO);
    else if ([cmd isEqual:@"receiver"]) {
        NSScreen *s = fixtureScreen();
        if (!s) {
            emit(@{@"kind" : @"missing_screen"});
            return;
        }
        receiver = [[NSWindow alloc] initWithContentRect:s.visibleFrame
                                               styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskResizable
                                                 backing:NSBackingStoreBuffered
                                                   defer:NO];
        receiver.collectionBehavior = NSWindowCollectionBehaviorFullScreenPrimary;
        receiver.level = NSFloatingWindowLevel - 1;
        receiver.title = @"U-AETHERIA WindowServer fixture";
        receiver.contentView = [HitReceiver new];
        receiver.backgroundColor = NSColor.windowBackgroundColor;
        [receiver setFrame:s.visibleFrame display:YES];
        [receiver makeKeyAndOrderFront:nil];
        [NSApp activateIgnoringOtherApps:YES];
    } else if ([cmd isEqual:@"fullscreen"])
        [receiver toggleFullScreen:nil];
    else if ([cmd isEqual:@"status"]) {
        NSScreen *s = fixtureScreen() ?: NSScreen.screens.firstObject;
        emit(@{
            @"kind" : @"screen",
            @"count" : @(NSScreen.screens.count),
            @"scale" : @(s.backingScaleFactor),
            @"width" : @(s.frame.size.width),
            @"height" : @(s.frame.size.height),
            @"fullscreen" : @((receiver.styleMask & NSWindowStyleMaskFullScreen) != 0),
            @"receiver_visible" : @(receiver.visible),
            @"receiver_number" : @(receiver.windowNumber)
        });
    } else if ([cmd isEqual:@"quit"]) {
        restorePhysical();
        receiver = nil;
        display = nil;
        [NSApp terminate:nil];
    }
}
int main() {
    @autoreleasepool {
        atexit(restorePhysical);
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            char buf[96];
            while (fgets(buf, sizeof(buf), stdin)) {
                NSString *input = [[NSString stringWithUTF8String:buf]
                    stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
                dispatch_async(dispatch_get_main_queue(), ^{
                    run(input);
                });
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                run(@"quit");
            });
        });
        [app run];
    }
}
