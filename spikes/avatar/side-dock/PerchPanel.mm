#import "PerchPanel.h"
#import "PerchView.h"
#import "PerchGeometry.h"

@implementation PerchPanel {
    PerchView *_perch;
    id _globalMonitor, _localMonitor;
    NSUserDefaults *_preferences;
    BOOL _pressed, _dragging, _sleeping, _accepting;
    NSPoint _pressPoint;
    NSRect _frameCache, _visibleCache;
    CGFloat _ratio;
    CGFloat _grabY, _extension;
    NSPoint _lastPointer;
    NSTimer *_motion, *_tracking, *_proximity;
    NSPoint _lastFarPoint;
    CFTimeInterval _lastFarMove;
    NSNumber *_screenID;
}

- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences {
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
    _preferences = preferences;
    NSNumber *saved = [preferences objectForKey:@"yRatio"];
    _ratio = [saved isKindOfClass:NSNumber.class] && std::isfinite(saved.doubleValue)
        ? std::clamp(saved.doubleValue, 0., 1.) : .5;
    NSInteger mode = [preferences objectForKey:@"appearance"] ? [preferences integerForKey:@"appearance"] : PerchDark;
    _perch.materialMode = mode >= PerchFollowSystem && mode <= PerchLight ? (PerchAppearance)mode : PerchDark;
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
    _visibleCache = screen.visibleFrame;
    NSPoint origin = perch::origin(_visibleCache, y);
    if (!NSEqualPoints(origin, self.frame.origin)) [self setFrameOrigin:origin];
    _frameCache = self.frame;
}

- (void)restorePosition {
    NSScreen *screen = self.targetScreen;
    [self placeOn:screen centerY:perch::centerY(screen.visibleFrame, _ratio)];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)resetPosition:(id)sender {
    _ratio = .5;
    [_preferences setDouble:_ratio forKey:@"yRatio"];
    [self restorePosition];
}

- (void)screensChanged:(NSNotification *)note {
    // AppKit also sends this for display changes that leave the usable bounds
    // untouched. Avoid moving the window or interrupting an in-flight gesture.
    NSScreen *screen = self.targetScreen;
    if ([_screenID isEqual:screen.deviceDescription[@"NSScreenNumber"]] &&
        NSEqualRects(screen.visibleFrame, _visibleCache) && NSEqualRects(self.frame, _frameCache)) return;
    _pressed = _dragging = NO;
    [self restorePosition];
}

- (void)motionChanged:(NSNotification *)note {
    if ([note.name isEqual:NSWorkspaceScreensDidSleepNotification]) _sleeping = YES;
    if ([note.name isEqual:NSWorkspaceScreensDidWakeNotification]) _sleeping = NO;
    BOOL pause = _sleeping || NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
    [_motion invalidate];
    _motion = nil;
    [_tracking invalidate];
    _tracking = nil;
    [_proximity invalidate];
    _proximity = nil;
    if (_sleeping && _globalMonitor) {
        [NSEvent removeMonitor:_globalMonitor];
        _globalMonitor = nil;
    }
    if (!_sleeping) [self monitorPointer];
    _perch.motionPaused = pause;
    if (_sleeping) {
        _pressed = _dragging = _hovering = _accepting = NO;
        self.ignoresMouseEvents = YES;
    }
    _extension = _hovering ? perch::lift : 0;
    [_perch displayExtension:_extension];
    if (!_sleeping) [self updatePointer:NSEvent.mouseLocation];
}

- (void)present {
    NSNotificationCenter *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    for (NSString *name in @[NSWorkspaceScreensDidSleepNotification, NSWorkspaceScreensDidWakeNotification,
                             NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification]) {
        [workspace addObserver:self selector:@selector(motionChanged:) name:name object:nil];
    }
    [self restorePosition];
    [self orderFrontRegardless];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(screensChanged:)
        name:NSApplicationDidChangeScreenParametersNotification object:nil];

    // hitTest:nil alone can't redirect an event to another process. Keep the
    // WindowServer gate in sync even while the panel itself is mouse-transparent.
    __weak PerchPanel *panel = self;
    NSEventMask motion = NSEventMaskMouseMoved | NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp;
    [self monitorPointer];
    _localMonitor = [NSEvent addLocalMonitorForEventsMatchingMask:motion
        handler:^NSEvent *(NSEvent *event) {
            [panel updatePointer:NSEvent.mouseLocation];
            return event;
        }];
}

- (void)monitorPointer {
    if (_globalMonitor || _sleeping) return;
    __weak PerchPanel *panel = self;
    _globalMonitor = [NSEvent addGlobalMonitorForEventsMatchingMask:
        NSEventMaskMouseMoved | NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp
        handler:^(NSEvent *event) {
            NSPoint point = event.window ? NSEvent.mouseLocation : event.locationInWindow;
            [panel observeMovement:point];
        }];
}

// Delivering every global mouse event costs CPU even when the hit test exits
// immediately. While moving far away, sample the pointer instead. Restore
// event delivery before reaching the panel, or when the pointer settles.
- (void)observeMovement:(NSPoint)point {
    [self updatePointer:point];
    if (_sleeping || _pressed || _proximity || !_globalMonitor ||
        perch::nearWindow(_frameCache, point, 320)) return;
    CFTimeInterval now = CACurrentMediaTime();
    BOOL continuous = _lastFarMove > 0 && now - _lastFarMove < .1;
    _lastFarMove = now;
    if (!continuous) return;
    [NSEvent removeMonitor:_globalMonitor];
    _globalMonitor = nil;
    _lastFarPoint = point;
    __weak PerchPanel *panel = self;
    _proximity = [NSTimer scheduledTimerWithTimeInterval:1./24 repeats:YES block:^(NSTimer *timer) {
        PerchPanel *owner = panel;
        if (!owner) { [timer invalidate]; return; }
        [owner sampleProximity:NSEvent.mouseLocation at:CACurrentMediaTime()];
    }];
}

- (void)sampleProximity:(NSPoint)current at:(CFTimeInterval)now {
    if (!_proximity) return;
    if (!NSEqualPoints(current, _lastFarPoint)) {
        _lastFarMove = now;
        _lastFarPoint = current;
    }
    if (now - _lastFarMove < .25 && !perch::nearWindow(_frameCache, current, 260)) return;
    [_proximity invalidate];
    _proximity = nil;
    [self monitorPointer];
    [self updatePointer:current];
}

- (void)close {
    [_proximity invalidate];
    _proximity = nil;
    if (_globalMonitor) [NSEvent removeMonitor:_globalMonitor];
    if (_localMonitor) [NSEvent removeMonitor:_localMonitor];
    _globalMonitor = _localMonitor = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [_tracking invalidate];
    _tracking = nil;
    _perch.motionPaused = YES;
    [_motion invalidate];
    _motion = nil;
    [super close];
}

- (void)updatePointer:(NSPoint)point {
    if (_pressed || _sleeping) return;
    BOOL near = perch::nearWindow(_frameCache, point);
    if (!near && !_hovering && !_tracking) {
        if (_motion) _lastPointer = point;
        return;
    }
    _lastPointer = point;
    NSPoint local = NSMakePoint(point.x - _frameCache.origin.x, point.y - _frameCache.origin.y);
    BOOL hit = near && NSPointInRect(point, _frameCache) && [_perch coversPoint:local];
    // Hysteresis affects visuals only. Even a one-pixel gap must pass clicks through.
    if (hit != _accepting) {
        _accepting = hit;
        self.ignoresMouseEvents = !hit;
    }
    BOOL inside = hit || (near && _hovering && [_perch retainsHoverAt:local]);

    // A stationary cursor can cross a moving silhouette. Resample only in the
    // portrait's vicinity, and only while the compositor is animating it.
    BOOL track = near && !_perch.motionPaused && [_perch needsBreathingCheck:local];
    if (track && !_tracking) {
        __weak PerchPanel *panel = self;
        _tracking = [NSTimer scheduledTimerWithTimeInterval:1./12 repeats:YES block:^(NSTimer *timer) {
            PerchPanel *owner = panel;
            if (!owner) { [timer invalidate]; return; }
            [owner updatePointer:owner->_lastPointer];
        }];
    } else if (!track && _tracking) {
        [_tracking invalidate];
        _tracking = nil;
    }
    if (inside == _hovering) return;
    _hovering = inside;
    [_motion invalidate];
    _motion = nil;
    CGFloat start = _extension, end = inside ? perch::lift : 0;
    if (_perch.motionPaused) {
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

- (void)selectAppearance:(NSMenuItem *)item {
    _perch.materialMode = (PerchAppearance)item.tag;
    [_preferences setInteger:item.tag forKey:@"appearance"];
}

- (void)showMenu:(NSEvent *)event {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    NSMenu *appearance = [[NSMenu alloc] initWithTitle:@"外观"];
    [menu addItemWithTitle:@"外观" action:NULL keyEquivalent:@""].submenu = appearance;
    for (NSString *title in @[@"跟随系统", @"深色星雾", @"浅色柔雾"]) {
        NSMenuItem *item = [appearance addItemWithTitle:title action:@selector(selectAppearance:) keyEquivalent:@""];
        item.target = self;
        item.tag = appearance.numberOfItems - 1;
        item.state = item.tag == _perch.materialMode ? NSControlStateValueOn : NSControlStateValueOff;
    }
    [menu addItemWithTitle:@"重置位置" action:@selector(resetPosition:) keyEquivalent:@""].target = self;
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
                _pressPoint = [self convertPointToScreen:event.locationInWindow];
                _grabY = event.locationInWindow.y;
                _pressed = YES;
                _dragging = NO;
            }
            return;
        case NSEventTypeLeftMouseDragged:
        case NSEventTypeLeftMouseUp: {
            if (!_pressed) return;
            NSPoint point = [self convertPointToScreen:event.locationInWindow];
            _dragging |= perch::crossedThreshold(_pressPoint, point);
            if (_dragging) {
                [self placeOn:self.targetScreen centerY:point.y - _grabY + perch::height / 2];
            }
            if (event.type == NSEventTypeLeftMouseUp) {
                _pressed = NO;
                if (_dragging) {
                    _ratio = perch::ratio(self.targetScreen.visibleFrame, NSMinY(self.frame));
                    [_preferences setDouble:_ratio forKey:@"yRatio"];
                } else {
                    [_perch pulse];
                    if (self.onExpandRequested) self.onExpandRequested();
                }
                _dragging = NO;
                [self updatePointer:point];
            }
            return;
        }
        default:
            [super sendEvent:event];
    }
}
@end
