#import "PerchPanel.h"
#import "PerchView.h"
#import "PerchGeometry.h"

@implementation PerchPanel {
    PerchView *_perch;
    id _globalMonitor, _localMonitor;
    BOOL _dragging, _hover;
    CGFloat _grabY, _extension;
    NSPoint _lastPointer;
    NSTimer *_motion;
    NSNumber *_screenID;
}

- (instancetype)initWithPerch:(PerchView *)view {
    if (!(self = [super initWithContentRect:view.bounds
                                 styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                                   backing:NSBackingStoreBuffered defer:NO])) return nil;
    self.opaque = NO;
    self.backgroundColor = NSColor.clearColor;
    self.hasShadow = NO;
    self.level = NSFloatingWindowLevel;
    self.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                              NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.hidesOnDeactivate = NO;
    self.movable = NO;
    self.releasedWhenClosed = NO;
    self.acceptsMouseMovedEvents = YES;
    self.ignoresMouseEvents = YES;
    self.contentView = _perch = view;
    return self;
}

- (BOOL)canBecomeKeyWindow { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }

- (NSScreen *)targetScreen {
    for (NSScreen *screen in NSScreen.screens) {
        if ([_screenID isEqual:screen.deviceDescription[@"NSScreenNumber"]]) return screen;
    }
    for (NSScreen *screen in NSScreen.screens) {
        if (NSPointInRect(NSEvent.mouseLocation, screen.frame)) return screen;
    }
    return NSScreen.mainScreen;
}

- (void)placeOn:(NSScreen *)screen centerY:(CGFloat)y {
    if (!screen) return;
    _screenID = screen.deviceDescription[@"NSScreenNumber"];
    [self setFrameOrigin:perch::origin(screen.visibleFrame, y)];
}

- (void)resetPosition:(id)sender {
    NSScreen *screen = self.targetScreen;
    [self placeOn:screen centerY:NSMidY(screen.visibleFrame)];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)screensChanged:(NSNotification *)note {
    _dragging = NO;
    [self placeOn:self.targetScreen centerY:NSMidY(self.frame)];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)present {
    [self resetPosition:nil];
    [self orderFrontRegardless];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(screensChanged:)
        name:NSApplicationDidChangeScreenParametersNotification object:nil];

    // hitTest:nil alone can't redirect an event to another process. Keep the
    // WindowServer gate in sync even while the panel itself is mouse-transparent.
    __weak PerchPanel *panel = self;
    NSEventMask motion = NSEventMaskMouseMoved | NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp;
    _globalMonitor = [NSEvent addGlobalMonitorForEventsMatchingMask:motion
        handler:^(NSEvent *) { [panel updatePointer:NSEvent.mouseLocation]; }];
    _localMonitor = [NSEvent addLocalMonitorForEventsMatchingMask:motion
        handler:^NSEvent *(NSEvent *event) {
            [panel updatePointer:NSEvent.mouseLocation];
            return event;
        }];
}

- (void)close {
    if (_globalMonitor) [NSEvent removeMonitor:_globalMonitor];
    if (_localMonitor) [NSEvent removeMonitor:_localMonitor];
    _globalMonitor = _localMonitor = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [_motion invalidate];
    _motion = nil;
    [super close];
}

- (void)updatePointer:(NSPoint)point {
    if (_dragging) return;
    _lastPointer = point;
    BOOL inside = NSPointInRect(point, self.frame) && [_perch coversPoint:[self convertPointFromScreen:point]];
    if (inside == _hover) return;
    self.ignoresMouseEvents = !inside;
    _hover = inside;
    [_motion invalidate];
    _motion = nil;
    CGFloat start = _extension, end = inside ? perch::lift : 0;
    if (NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) {
        [_perch displayExtension:(_extension = end)];
        return;
    }
    // Update material mask, rim and hit path together during a short damped spring.
    CFTimeInterval began = CACurrentMediaTime();
    __weak PerchPanel *panel = self;
    _motion = [NSTimer scheduledTimerWithTimeInterval:1.0/60 repeats:YES block:^(NSTimer *timer) {
        PerchPanel *owner = panel;
        if (!owner) { [timer invalidate]; return; }
        CGFloat t = (CACurrentMediaTime() - began) / .42;
        CGFloat progress = t >= 1 ? 1 : 1 - exp(-7*t) * (cos(9*t) + 7./9 * sin(9*t));
        owner->_extension = start + (end - start) * progress;
        [owner->_perch displayExtension:owner->_extension];
        if (t >= 1) {
            [timer invalidate];
            owner->_motion = nil;
        }
        [owner updatePointer:owner->_lastPointer];
    }];
}

- (void)toggleMaterial:(id)sender {
    _perch.lightMaterial = !_perch.lightMaterial;
}

- (void)showMenu:(NSEvent *)event {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    NSString *title = _perch.lightMaterial ? @"切换至深色材质" : @"切换至浅色材质";
    [menu addItemWithTitle:title action:@selector(toggleMaterial:) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"重置垂直位置" action:@selector(resetPosition:) keyEquivalent:@""].target = self;
    [menu addItem:NSMenuItem.separatorItem];
    [menu addItemWithTitle:@"退出" action:@selector(terminate:) keyEquivalent:@""].target = NSApp;
    [NSMenu popUpContextMenu:menu withEvent:event forView:_perch];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)sendEvent:(NSEvent *)event {
    switch (event.type) {
        case NSEventTypeLeftMouseDown:
        case NSEventTypeRightMouseDown:
            if (![_perch coversPoint:event.locationInWindow]) return;
            if (event.type == NSEventTypeRightMouseDown) {
                [self showMenu:event];
            } else {
                _grabY = event.locationInWindow.y;
                _dragging = YES;
            }
            return;
        case NSEventTypeLeftMouseDragged:
            if (_dragging) {
                NSPoint point = [self convertPointToScreen:event.locationInWindow];
                [self placeOn:self.targetScreen centerY:point.y - _grabY + perch::height / 2];
            }
            return;
        case NSEventTypeLeftMouseUp:
            _dragging = NO;
            [self updatePointer:NSEvent.mouseLocation];
            return;
        default:
            [super sendEvent:event];
    }
}
@end
