#pragma once
#include <deque>
#include <memory>

// Queue edges in arrival order, even if release precedes the one-pixel GPU reply.
struct PointerSample {
    Event event;
    bool dragging, pending = false, ink = false;
};
@interface PointerView : NSView
@property(nonatomic,strong) id<MTLTexture> published;
@property(nonatomic,strong) id<MTLCommandQueue> queue;
@property(nonatomic) CGRect image;
@property(nonatomic) NSInteger hits, misses;
- (Event)take;
- (void)cancel;
@end

@implementation PointerView {
    deque<shared_ptr<PointerSample>> _events;
    BOOL _captured, _hover;
}
- (BOOL)acceptsFirstMouse:(NSEvent *)e { return YES; }
- (void)cancel {
    _events.clear();
    _captured = _hover = NO;
    _events.push_back(make_shared<PointerSample>(PointerSample{{Input::cancel},false}));
}
- (void)send:(NSEvent *)e type:(Input)type drag:(bool)drag {
    if (!_published) return;
    NSPoint p = [self convertPoint:e.locationInWindow fromView:nil];
    double u = (p.x - CGRectGetMinX(_image)) / CGRectGetWidth(_image);
    double v = (CGRectGetMaxY(_image) - p.y) / CGRectGetHeight(_image);
    if (type == Input::press && (u < 0 || v < 0 || u >= 1 || v >= 1)) {
        _misses++;
        return;
    }
    if (type == Input::move && !_events.empty() && _events.back()->event.type == type &&
        _events.back()->dragging == drag) _events.pop_back();
    if (_events.size() >= 128) { [self cancel]; return; }
    auto sample = make_shared<PointerSample>(PointerSample{{type,clamp(2*u-1,-1.,1.)},drag});
    _events.push_back(sample);
    if (type != Input::press) return;
    // The previous safe composite is swapped out of the audit target. The same
    // command queue orders this copy before any reuse of that texture.
    sample->pending = true;
    Buffer pixel = [_published.device newBufferWithLength:4 options:MTLResourceStorageModeShared];
    Command cmd = [_queue commandBuffer];
    auto blit = [cmd blitCommandEncoder];
    if (!pixel || !blit) { sample->pending = false; return; }
    [blit copyFromTexture:_published sourceSlice:0 sourceLevel:0
             sourceOrigin:MTLOriginMake(floor(u*_published.width),floor(v*_published.height),0)
               sourceSize:MTLSizeMake(1,1,1) toBuffer:pixel destinationOffset:0
   destinationBytesPerRow:4 destinationBytesPerImage:4];
    [blit endEncoding];
    [cmd addCompletedHandler:^(Command done) {
        bool ink = done.status == MTLCommandBufferStatusCompleted && ((uint8_t *)pixel.contents)[3] >= 128;
        dispatch_async(dispatch_get_main_queue(), ^{
            sample->ink = ink;
            sample->pending = false;
        });
    }];
    [cmd commit];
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
            _hover = NO;
        } else if (e.type == Input::release) {
            if (!_captured) continue;
            _captured = NO;
        } else if (e.type == Input::move) {
            if (sample->dragging != !!_captured) continue;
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
