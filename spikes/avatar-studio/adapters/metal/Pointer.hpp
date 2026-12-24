#pragma once
#include <deque>
#include <memory>
#ifdef NATIVE_DESKTOP
#import "../../../avatar/native/DesktopGeometry.h"
#import "../../../avatar/native/Desktop.h"
#endif

// Top-left normalized coordinates on the published image, after letterboxing.
// The view can replace the C03 defaults as a unit. Empty rectangles disable a zone.
struct TapZones {
    CGRect head = {{.16,.04},{.68,.31}};
    CGRect face = {{.26,.35},{.48,.19}};
    CGRect leftHand = {{.245,.67},{.115,.09}};
    CGRect rightHand = {{.64,.67},{.115,.09}};
    CGRect body = {{0,0},{1,1}};
    Event::Action hit(double u, double v) const {
        CGPoint point = CGPointMake(u,v);
        if (CGRectContainsPoint(head,point)) return Event::tapHead;
        if (CGRectContainsPoint(face,point)) return Event::tapFace;
        if (CGRectContainsPoint(leftHand,point) || CGRectContainsPoint(rightHand,point)) return Event::tapHand;
        return CGRectContainsPoint(body,point) ? Event::tapBody : Event::cancelTap;
    }
};

// Queue edges in arrival order, even if release precedes the one-pixel GPU reply.
struct PointerSample {
    Event event;
    bool dragging, pending = false, ink = false;
    NSPoint screen = {};
};
@interface PointerView : NSView
#ifdef NATIVE_DESKTOP
@property(nonatomic,weak) Desktop *controls;
- (void)invalidateGeometry;
#endif
@property(nonatomic,strong) id<MTLTexture> published;
@property(nonatomic,strong) id<MTLCommandQueue> queue;
@property(nonatomic) CGRect image;
@property(nonatomic) TapZones tapZones;
@property(nonatomic,copy) NSString *menuName;
- (void)updatePassThrough;
@property(nonatomic) NSInteger hits, misses;
- (Event)take;
- (BOOL)hasPendingInput;
- (void)cancel;
@end

@implementation PointerView {
    deque<shared_ptr<PointerSample>> _events;
    BOOL _captured, _hover, _probing, _moving;
    NSPoint _anchor, _down, _lastPoint;
    double _nextCheck, _pressTime;
    NSPoint _pressPoint;
    Event::Action _tap;
    NSUInteger _geometry;
#ifdef NATIVE_DESKTOP
    double _scroll, _lastScroll;
#endif
}
#ifdef NATIVE_DESKTOP
- (void)invalidateGeometry {
    ++_geometry;
    [self cancel];
    _nextCheck = 0;
    self.window.ignoresMouseEvents = YES;
}
- (void)highlightDrop:(BOOL)show {
    self.layer.borderColor = NSColor.controlAccentColor.CGColor;
    self.layer.cornerRadius = 14;
    self.layer.borderWidth = show ? 2 : 0;
}
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    BOOL ok = !_controls.passThrough && (sender.draggingSourceOperationMask & NSDragOperationCopy) &&
              [_controls acceptDrop:sender.draggingPasteboard perform:NO];
    [self highlightDrop:ok];
    return ok ? NSDragOperationCopy : NSDragOperationNone;
}
- (void)draggingExited:(id<NSDraggingInfo>)sender { [self highlightDrop:NO]; }
- (void)draggingEnded:(id<NSDraggingInfo>)sender { [self highlightDrop:NO]; }
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    [self highlightDrop:NO];
    return !_controls.passThrough && [_controls acceptDrop:sender.draggingPasteboard perform:YES];
}
- (void)scrollWheel:(NSEvent *)event {
    if (_captured || event.momentumPhase || self.window.ignoresMouseEvents) return;
    double delta = event.scrollingDeltaY;
    if (!delta) return;
    if (event.timestamp-_lastScroll > .3 || delta*_scroll < 0) _scroll = 0;
    _lastScroll = event.timestamp;
    _scroll += delta;
    if (event.hasPreciseScrollingDeltas && abs(_scroll) < 36) return;
    _scroll = 0;
    [_controls stepZoom:delta > 0 ? 1 : -1];
}
#endif
- (BOOL)hasPendingInput { return !_events.empty(); }
- (BOOL)acceptsFirstMouse:(NSEvent *)e { return YES; }
- (void)cancel {
    _events.clear();
    _tap = Event::cancelTap;
    _captured = _hover = NO;
    _events.push_back(make_shared<PointerSample>(PointerSample{{Input::cancel},false}));
}
- (void)send:(NSEvent *)e type:(Input)type drag:(bool)drag {
#ifdef NATIVE_DESKTOP
    if (_controls.passThrough) return;
#endif
    if (!_published) return;
    NSPoint p = [self convertPoint:e.locationInWindow fromView:nil];
    double u = (p.x - CGRectGetMinX(_image)) / CGRectGetWidth(_image);
    double v = (CGRectGetMaxY(_image) - p.y) / CGRectGetHeight(_image);
    if (type == Input::press) _tap = Event::cancelTap;
    if (type == Input::press && (u < 0 || v < 0 || u >= 1 || v >= 1)) {
        _misses++;
        return;
    }
    if (type == Input::move && !_events.empty() && _events.back()->event.type == type &&
        _events.back()->dragging == drag) _events.pop_back();
    if (_events.size() >= 128) { [self cancel]; return; }
    auto sample = make_shared<PointerSample>(PointerSample{{type,clamp(2*u-1,-1.,1.)},drag});
    sample->event.y = clamp((v-.42)*3.4,-1.,1.);
    if (type == Input::press) {
        unsigned long palette=NSEventModifierFlagCommand | NSEventModifierFlagOption;
        if ((e.modifierFlags & palette)==palette) sample->event.action=Event::palette;
        else if (e.modifierFlags & NSEventModifierFlagOption) sample->event.action = Event::read;
        else if (e.modifierFlags & NSEventModifierFlagShift) sample->event.action = Event::closeBook;
        else if (e.modifierFlags & NSEventModifierFlagCommand) sample->event.action = Event::stroll;
        else {
            _pressTime = e.timestamp;
            _pressPoint = e.locationInWindow;
            _tap = e.clickCount >= 2 ? Event::tapHand : _tapZones.hit(u,v);
        }
    } else if (drag || type == Input::release) {
        // Observe every physical move, even if two samples coalesce while
        // the GPU is probing. Returning to the origin cannot restore a tap.
        if (hypot(e.locationInWindow.x-_pressPoint.x,e.locationInWindow.y-_pressPoint.y) >= 4 ||
            e.timestamp-_pressTime >= .3) _tap = Event::cancelTap;
        if (type == Input::release) {
            sample->event.action = _tap;
            _tap = Event::cancelTap;
        }
    }
    if (_menuName) sample->screen = [self.window convertPointToScreen:e.locationInWindow];
    _events.push_back(sample);
    if (type != Input::press) return;
    // The previous safe composite is swapped out of the audit target. The same
    // command queue orders this copy before any reuse of that texture.
    sample->pending = true;
    [self readInk:u y:v reply:^(BOOL ink) {
        sample->ink = ink;
        sample->pending = false;
    }];
}
- (void)readInk:(double)u y:(double)v reply:(void (^)(BOOL))reply {
    Buffer pixel = [_published.device newBufferWithLength:4 options:MTLResourceStorageModeShared];
    Command cmd = [_queue commandBuffer];
    auto blit = [cmd blitCommandEncoder];
    if (!pixel || !blit) { reply(NO); return; }
    [blit copyFromTexture:_published sourceSlice:0 sourceLevel:0
             sourceOrigin:MTLOriginMake(floor(u*_published.width),floor(v*_published.height),0)
               sourceSize:MTLSizeMake(1,1,1) toBuffer:pixel destinationOffset:0
   destinationBytesPerRow:4 destinationBytesPerImage:4];
    [blit endEncoding];
    [cmd addCompletedHandler:^(Command done) {
        bool ink = done.status == MTLCommandBufferStatusCompleted && ((uint8_t *)pixel.contents)[3] >= 128;
        dispatch_async(dispatch_get_main_queue(), ^{
            reply(ink);
        });
    }];
    [cmd commit];
}
// Sample only our last audited character texture, never the desktop.
- (void)updatePassThrough {
#ifdef NATIVE_DESKTOP
    if (_controls.passThrough) return;
#endif
    if (_captured || !_events.empty() || _probing || !_published) return;
    NSPoint p = [self convertPoint:self.window.mouseLocationOutsideOfEventStream fromView:nil];
    double u = (p.x - CGRectGetMinX(_image)) / CGRectGetWidth(_image);
    double v = (CGRectGetMaxY(_image) - p.y) / CGRectGetHeight(_image);
    if (u < 0 || v < 0 || u >= 1 || v >= 1) {
        if (!self.window.ignoresMouseEvents) self.window.ignoresMouseEvents = YES;
        _nextCheck = 0;
        return;
    }
    double now = CACurrentMediaTime();
    if (NSEqualPoints(p, _lastPoint) && now < _nextCheck) return;
    _lastPoint = p;
    _nextCheck = now + .12;
    _probing = YES;
    NSUInteger geometry = _geometry;
    [self readInk:u y:v reply:^(BOOL ink) {
        self->_probing = NO;
        if (geometry != self->_geometry) return;
#ifdef NATIVE_DESKTOP
        if (self.controls.passThrough) return;
#endif
        if (!self->_captured && self->_events.empty() && self.window.ignoresMouseEvents == ink)
            self.window.ignoresMouseEvents = !ink;
    }];
}
- (void)rightMouseDown:(NSEvent *)e {
    if (self.menu && !self.window.ignoresMouseEvents)
        [NSMenu popUpContextMenu:self.menu withEvent:e forView:self];
    else if (_menuName && !self.window.ignoresMouseEvents) notify_post(_menuName.UTF8String);
    else [super rightMouseDown:e];
}
- (void)movePanel:(NSPoint)point {
    double dx = point.x - _down.x, dy = point.y - _down.y;
    if (!_moving && hypot(dx,dy) < 4) return;
    _moving = YES;
    NSScreen *target = self.window.screen ?: NSScreen.mainScreen;
    for (NSScreen *screen in NSScreen.screens)
        if (NSPointInRect(point, screen.frame)) { target = screen; break; }
    NSRect area = target.visibleFrame;
    NSSize size = self.window.frame.size;
#ifdef NATIVE_DESKTOP
    [self.window setFrameOrigin:desktopOrigin(area,size,NSMakePoint(_anchor.x+dx,_anchor.y+dy),YES)];
#else
    [self.window setFrameOrigin:NSMakePoint(
        clamp(_anchor.x + dx, NSMinX(area), max(NSMinX(area), NSMaxX(area) - size.width)),
        clamp(_anchor.y + dy, NSMinY(area), max(NSMinY(area), NSMaxY(area) - size.height)))];
#endif
}
- (Event)take {
    while (!_events.empty()) {
        auto sample = _events.front();
        if (sample->pending) break;
        _events.pop_front();
        auto e = sample->event;
        if (e.type == Input::press) {
            if (!sample->ink) { _misses++; continue; }
            _hits++;
            _captured = YES;
            if (_menuName) {
                _moving = NO;
                _anchor = self.window.frame.origin;
                _down = sample->screen;
            }
            _hover = NO;
        } else if (e.type == Input::release) {
            if (!_captured) continue;
            _captured = NO;
#ifdef NATIVE_DESKTOP
            if (_moving && !_controls.positionLocked) [_controls petMoved];
            _moving = NO;
#endif
        } else if (e.type == Input::move) {
            if (sample->dragging != !!_captured) continue;
            if (_menuName && _captured) {
#ifdef NATIVE_DESKTOP
                if (_controls.positionLocked) { _moving = NO; continue; }
#endif
                [self movePanel:sample->screen];
                if (!_moving) continue;
                e.x = clamp(2*(sample->screen.x - _anchor.x - CGRectGetMinX(_image)) / CGRectGetWidth(_image)-1, -1., 1.);
            }
            _hover = !_captured;
        } else if (e.type == Input::cancel) _hover = NO;
        return e;
    }
    return {};
}
- (void)mouseDown:(NSEvent *)e { [self send:e type:Input::press drag:false]; }
- (void)mouseDragged:(NSEvent *)e { [self send:e type:Input::move drag:true]; }
- (void)mouseUp:(NSEvent *)e { [self send:e type:Input::release drag:false]; }
- (void)mouseMoved:(NSEvent *)e { [self send:e type:Input::move drag:false]; }
- (void)mouseExited:(NSEvent *)e {
    if (_hover || (!_events.empty() && _events.back()->event.type == Input::move && !_events.back()->dragging))
        [self send:e type:Input::cancel drag:false];
}
@end
