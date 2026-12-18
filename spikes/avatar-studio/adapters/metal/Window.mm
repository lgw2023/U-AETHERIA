#import <QuartzCore/CATransaction.h>
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
#import <libproc.h>
#import <mach/mach_time.h>
#include "Renderer.hpp"
#import <notify.h>
#include "Pointer.hpp"
#ifdef STAGE_AUDIT
#include "StageAudit.hpp"
#endif
static bool protocol = false;

static double mono() { return clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1e9; }
static void record(NSString *event, NSDictionary *fields = @{}) {
    if (protocol && ![event isEqual:@"state"]) return;
    struct proc_taskinfo t = {};
    mach_timebase_info_data_t scale;
    mach_timebase_info(&scale);
    check(proc_pidinfo(getpid(), PROC_PIDTASKINFO, 0, &t, sizeof t) == sizeof t, "pid");
    NSMutableDictionary *d = [fields mutableCopy];
    d[@"name"] = event;
    d[@"pid"] = @(getpid());
    d[@"t"] = @(mono());
    d[@"wall"] = @(wall());
    d[@"rss"] = @(t.pti_resident_size);
    d[@"cpu"] = @((t.pti_total_user + t.pti_total_system) * double(scale.numer) / scale.denom / 1e9);
    NSData *s = [NSJSONSerialization dataWithJSONObject:d options:0 error:nil];
    fwrite(s.bytes, 1, s.length, stdout);
    puts("");
    fflush(stdout);
}
struct Ticket {
    NSString *session;
    NSInteger windowId, epoch, generation, sequence;
    double deadline;
    CAMetalLayer *surface;
};
@interface Preview : NSObject <NSApplicationDelegate, NSWindowDelegate>
@end
@implementation Preview {
    NSWindow *_window;
    NSString *_desktop;
    int _closeToken;
    double _nextHeartbeat, _fractionX;
    PointerView *_pointer;
    NSInteger _displayed, _modulated, _pulses;
    NSString *_pulse, *_phase, *_style;
    BOOL _pulsing;
    Event _event;
    Attention _previous;
    CAMetalLayer *_surface;
    NSTimer *_timer;
    shared_ptr<Renderer> _engine;
    Motion _motion;
    NSString *_session, *_mode, *_file;
    NSInteger _epoch, _generation, _seq, _issued, _completed, _callbacks, _presented, _retired, _taps,
        _returns;
    BOOL _busy, _paused, _stopped, _tap, _started, _done;
    Buffer _sample;
#ifdef STAGE_AUDIT
    StageAudit _audit;
#endif
    double _origin, _begin, _duration, _wake, _next, _poseMS, _encodeMS, _gpuMS, _auditMS;
}
- (BOOL)visible {
    return _window.visible && !_window.miniaturized && !NSApp.hidden && _window.onActiveSpace &&
           (_window.occlusionState & NSWindowOcclusionStateVisible);
}
- (void)log:(NSString *)name {
    record(name, @{
        @"visible" : @([self visible]),
        @"issued" : @(_issued),
        @"safe" : @(_seq),
        @"completed" : @(_completed),
        @"callbacks" : @(_callbacks),
        @"presented" : @(_presented),
        @"retired" : @(_retired),
        @"taps" : @(_taps),
        @"returns" : @(_returns),
        @"poseMS" : @(_poseMS),
        @"encodeMS" : @(_encodeMS),
        @"auditMS" : @(_auditMS),
        @"gpuMS" : @(_gpuMS)
    });
}
// Adapted from pt01-studio ff8382e MetalOutput.inc. An epoch owns exactly one surface.
- (BOOL)valid:(Ticket)f {
    return !_stopped && !_paused && [self visible] && [f.session isEqual:_session] &&
           f.windowId == _window.windowNumber && f.epoch == _epoch && f.generation == _generation &&
           f.sequence > _seq && mono() < f.deadline && f.surface == _surface &&
           _surface.superlayer == _window.contentView.layer;
}
- (void)releaseStage {
    [_timer invalidate];
    _timer = nil;
    _epoch++;
    _pointer.published = nil;
    _pointer.queue = nil;
    [_surface removeFromSuperlayer];
    _surface = nil;
    _engine.reset();
    _busy = NO;
}
- (void)open {
    _engine = make_shared<Renderer>();
    auto &r = *_engine;
    r.dev = MTLCreateSystemDefaultDevice();
    check(r.dev != nil, "device");
    record(@"load");
    @autoreleasepool {
        r.load(_file);
    }
    record(@"textures", @{@"vertices":@(r.rest.size()), @"pairs":@(r.coincident.size()),
                           @"covers":@(r.regions.size()), @"eyes":@(r.hasEyes)});
    NSString *dir = NSProcessInfo.processInfo.arguments[0].stringByDeletingLastPathComponent;
#ifdef STAGE_AUDIT
    if (r.pool.file && _desktop && !_audit.output) _audit.begin(dir);
#endif
    r.setup([dir stringByAppendingPathComponent:@"Audit.metal"]);
    _surface = [CAMetalLayer layer];
    _surface.opaque = NO;
    _surface.device = r.dev;
    _surface.framebufferOnly = NO;
    _surface.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _surface.drawableSize = CGSizeMake(r.w, r.h);
    if (_desktop) {
        NSRect area = NSScreen.mainScreen.visibleFrame;
        double ratio = min(min(280., area.size.height * .6) / r.h, area.size.width * .5 / r.w);
        NSSize size = NSMakeSize(ceil(r.w * ratio), ceil(r.h * ratio));
        [_window setFrame:NSMakeRect(NSMaxX(area) - size.width - 32, NSMinY(area) + 28,
                                     size.width, size.height) display:NO];
    }
    NSSize bounds = _window.contentView.bounds.size;
    double scale = min(bounds.width / r.w, bounds.height / r.h);
    double width = r.w * scale, height = r.h * scale;
    _surface.frame = CGRectMake((bounds.width - width) / 2, (bounds.height - height) / 2, width, height);
    _pointer.image = _surface.frame;
    _pointer.queue = r.queue;
    [_window.contentView.layer addSublayer:_surface];
    [CATransaction flush];
    record(@"ready");
    _origin = mono();
    _motion.caps = r.caps;
    _motion.stage = {};
    _motion.stage.index = r.pool.index;
    _motion.last = -1;
    _motion.attention = {};
    _motion.shown = {};
    _motion.changed = true;
    _timer = [NSTimer scheduledTimerWithTimeInterval:1. / 60
                                             repeats:YES
                                               block:^(NSTimer *t) {
                                                 [self tick];
                                               }];
}
- (void)reply:(BOOL)accepted {
    // No invitation receipt or conversation data crosses this window-only channel.
    if (_desktop && _callbacks && !_stopped && mono() >= _nextHeartbeat) {
        _nextHeartbeat = mono() + 1;
        notify_post([_desktop stringByAppendingString:@".alive"].UTF8String);
    }
    record(@"state", @{
        @"desktop": @(_desktop && !_window.opaque && !_window.hasShadow &&
                      _window.backgroundColor.alphaComponent == 0 && !_surface.opaque &&
                      !(_window.styleMask & NSWindowStyleMaskTitled) && _window.level == NSFloatingWindowLevel),
        @"ready": @(_seq > 0), @"accepted": @(accepted), @"visible": @([self visible]),
        @"displayed": @(_displayed), @"modulated": @(_modulated), @"pulses": @(_pulses),
        @"pulsing": @(_pulsing), @"phase": _phase ?: @"idle", @"style": _style ?: NSNull.null,
        @"gesture": @(_motion.attention.name()), @"frames": @(_seq), @"completed": @(_completed),
        @"callbacks": @(_callbacks), @"presented": @(_presented), @"retired": @(_retired)
    });
}
- (void)windowDidResignKey:(NSNotification *)note { [_pointer cancel]; }
- (BOOL)windowShouldClose:(NSWindow *)window { [self finish:0]; return NO; }
- (void)finish:(int)code {
    if (_desktop) notify_cancel(_closeToken);
    [self log:@"exit"];
    [self releaseStage];
    _window.delegate = nil;
    [_window close];
    exit(code);
}
- (void)fail:(unsigned)bits {
    _stopped = YES;
    [_timer invalidate];
    _busy = NO;
    record(
        @"fallback",
        @{@"bits" : @(bits), @"safe" : @(_seq), @"callbacks" : @(_callbacks), @"presented" : @(_presented)});
    // No drawable was requested for a failed audit. Keep the previous surface in place.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 2), dispatch_get_main_queue(), ^{
      [self finish:8];
    });
}
- (void)publish:(Ticket)f row:(Pose)p time:(double)t renderer:(shared_ptr<Renderer>)r {
    if (![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    id<CAMetalDrawable> drawable = [_surface nextDrawable];
    if (!drawable || drawable.layer != _surface || ![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    const NSUInteger token = drawable.drawableID;
    Command cmd = [r->queue commandBuffer];
    auto b = [cmd blitCommandEncoder];
    check(b != nil, "publish");
    [b copyFromTexture:r->full toTexture:drawable.texture];
    [b endEncoding];
    [drawable addPresentedHandler:^(id<MTLDrawable> d) {
      bool success = d.drawableID == token;
      double timestamp = d.presentedTime;

      dispatch_async(dispatch_get_main_queue(), ^{
        if (success && f.epoch == self->_epoch && f.surface == self->_surface) {
            self->_callbacks++;
            if (timestamp > 0)
                self->_presented++;
            if (self->_callbacks == 1 || self->_wake > 0) {
                [self log:self->_wake > 0 ? @"wakeCallback" : @"firstCallback"];
                self->_wake = 0;
                if (!self->_started)
                    [self warm];
            }
        } else
            self->_retired++;
      });
    }];
    [cmd addCompletedHandler:^(Command done) {
      dispatch_async(dispatch_get_main_queue(), ^{
        if (f.epoch != self->_epoch)
            return;
        if (done.status != MTLCommandBufferStatusCompleted) {
            [self fail:16];
            return;
        }
        self->_completed++;
      });
    }];
    if (![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    [cmd presentDrawable:drawable];
    [cmd commit];
    if (_desktop && p.travel) {
        NSRect bounds = (_window.screen ?: NSScreen.mainScreen).visibleFrame;
        NSRect frame = _window.frame;
        double x = frame.origin.x + _fractionX + p.travel * _surface.frame.size.width / r->w;
        [_window setFrameOrigin:NSMakePoint(
            clamp(x, NSMinX(bounds), max(NSMinX(bounds), NSMaxX(bounds)-frame.size.width)),
            clamp(frame.origin.y, NSMinY(bounds), max(NSMinY(bounds), NSMaxY(bounds)-frame.size.height)))];
        double delta = x-_window.frame.origin.x;
        _fractionX = abs(delta)<1 ? delta : 0;
    }
    _seq = f.sequence;
    _event = {};
    if (_pointer) {
        Texture next = _pointer.published ?: r->texture(r->w,r->h,true);
        _pointer.published = r->full;
        r->full = next;
        if ([_mode isEqual:@"probe"])
            record(@"pointer", @{@"hits":@(_pointer.hits), @"misses":@(_pointer.misses),
                                 @"phase":@(_motion.attention.name()), @"h":@(p.h), @"g":@(p.g), @"b":@(p.b)});
    }
    if (protocol) {
        NSDictionary *packet = _motion.packet;
        _displayed = _motion.active ? [packet[@"sequence"] integerValue] : 0;
        _phase = _displayed ? packet[@"phase"] : @"idle";
        _style = _displayed && packet[@"style"] != NSNull.null ? packet[@"style"][@"state"] : nil;
        _pulsing = _motion.invite >= 0;
        if (_displayed && !p.touch && (abs(p.h-_motion.baseline.h)>1e-6 || abs(p.g-_motion.baseline.g)>1e-6 ||
                                        abs(p.b-_motion.baseline.b)>1e-6)) {
            _modulated++;
            if (_pulsing && ![_pulse isEqual:packet[@"invite"][@"event_id"]]) {
                _pulse = packet[@"invite"][@"event_id"];
                _pulses++;
            }
        }
    }
    r->prior = r->world;
    bool start = p.touch && !_motion.shown.touch, end = !p.touch && _motion.shown.touch;
#ifdef STAGE_AUDIT
    if (_audit.output && _sample) {
        _audit.recordFrame(_sample,*r,_window,p,_seq,_phase,_pointer.hits,_pointer.misses,
                           @(_motion.attention.name()),mono());
        if (_seq==1) [self stageInputs];
    }
#endif
    _motion.stage = _motion.pending;
    _motion.shown = p;
    _motion.last = t;
    _busy = NO;
    if (start) {
        _taps++;
        [self log:@"touch"];
    }
    if (end) {
        _returns++;
        [self log:@"idle"];
    }
    if (_seq == 1) {
        [self log:@"firstSafe"];
        if (protocol) { [self reply:NO]; [self listen]; }
        if ([_mode isEqual:@"probe"]) [self exercise];
    }
    if ([_mode isEqual:@"static"])
        [_timer invalidate];
    if ([_mode isEqual:@"signal"])
        record(@"pose", @{@"h" : @(p.h), @"g" : @(p.g), @"b": @(p.b), @"active" : @(_motion.active)});
}
- (void)tick {
    if (_done && ![_mode isEqual:@"background"])
        return;
    if (_desktop && !_paused && !_stopped) [_pointer updatePassThrough];
    if (_busy || _paused || _stopped || (_seq && [_mode isEqual:@"static"]))
        return;
    if (![self visible]) {
        if (_engine && _engine->pool.file) _engine->pool.trim(0);
        return;
    }
    auto r = _engine;
    double now = mono();
    bool first = r->prior.empty();
    bool tap = _tap;
    if (_begin > 0 && !_done && [_mode isEqual:@"recovery"] && _taps < 36 && now >= _next) {
        tap = true;
        _next += 5;
    }
    _tap = NO;
    double t = first ? 0 : now - _origin;
    Pose p;
    Ticket f = {_session, _window.windowNumber, _epoch, _generation, _seq + 1, now + .5, _surface};
    bool compare = [_mode isEqual:@"compare"];
    if (compare) {
        if (_seq == 4) {
            if (_completed == 4 && _callbacks == 4)
                [self finish:0];
            return;
        }
        t = double(_seq);
    }
    if (tap) _event = {Input::touch};
    if (_pointer && !first && _event.type == Input::none) _event = [_pointer take];
    _previous = _motion.attention;
    if (!_motion.next(t, _event, p) && !compare)
        return;
    if (![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        return;
    }
    if ([_mode isEqual:@"stale"] && _issued == 1)
        f.deadline = now;
    if (_motion.active)
        f.deadline = min(f.deadline, mono() + (_motion.expiry() - wall()) / 1000);
    if (first) p = {}; // Always establish the protected reference at rest.
    if (!r->pose(p, _motion.attention.interrupt)) {
        [self fail:4];
        return;
    }
    _busy = YES;
    _issued++;
    double posed = mono();
    _poseMS += (posed - now) * 1000;
    auto cmd = r->encode(first, [_mode isEqual:@"fault"] && _seq == 4);
    bool readback = compare;
#ifdef STAGE_AUDIT
    _audit.started = now;
    _sample = nil;
    if (_audit.output) {
        auto &prev = _motion.shown;
        readback |= first || p.touch || prev.touch || p.walk>=0 || p.wave>=0 || p.book>=0 ||
                    p.blink || prev.blink || p.open || prev.open || p.face!=prev.face ||
                    (_seq%20==0);
    }
#endif
    if (readback) {
        _sample = [r->dev newBufferWithLength:4 * r->w * r->h options:MTLResourceStorageModeShared];
        auto blit = [cmd blitCommandEncoder];
        [blit copyFromTexture:r->full
                         sourceSlice:0
                         sourceLevel:0
                        sourceOrigin:MTLOriginMake(0, 0, 0)
                          sourceSize:MTLSizeMake(r->w, r->h, 1)
                            toBuffer:_sample
                   destinationOffset:0
              destinationBytesPerRow:4 * r->w
            destinationBytesPerImage:4 * r->w * r->h];
        [blit endEncoding];
    }
    double encoded = mono();
    _encodeMS += (encoded - posed) * 1000;
    [cmd addCompletedHandler:^(Command done) {
      dispatch_async(dispatch_get_main_queue(), ^{
        if (f.epoch != self->_epoch)
            return;
        self->_auditMS += (mono() - encoded) * 1000;
        self->_gpuMS += (done.GPUEndTime - done.GPUStartTime) * 1000;
        unsigned *status = (unsigned *)r->status.contents;
        if (done.status != MTLCommandBufferStatusCompleted || status[0] || status[1] != r->expectedMask) {
            [self fail:status[0] ?: 8];
            return;
        }
        if (compare) {
            NSData *bytes = [NSData dataWithBytes:self->_sample.contents length:self->_sample.length];
            check([bytes writeToFile:[NSString stringWithFormat:@"%ld.bgra", long(self->_seq)]
                             options:NSDataWritingWithoutOverwriting
                               error:nil],
                  "sample");
        }
        [self publish:f row:p time:t renderer:r];
      });
    }];
    [cmd commit];
}
- (void)warm {
    _started = YES;
    if (protocol) return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
      if ([self->_mode isEqual:@"background"]) {
          [self log:@"beforeHide"];
          self->_paused = YES;
          [self->_window orderOut:nil];
          [self releaseStage];
          [CATransaction flush];
          dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            [self begin];
          });
      } else
          [self begin];
    });
}
- (void)begin {
    _begin = mono();
    _next = _begin;
    [self log:@"begin"];
    [NSTimer scheduledTimerWithTimeInterval:1
                                    repeats:YES
                                      block:^(NSTimer *timer) {
                                        if (mono() - self->_begin < self->_duration) {
                                            [self log:@"sample"];
                                            return;
                                        }
                                        [timer invalidate];
                                        self->_done = YES;
                                        [self log:@"end"];
                                        if (self->_paused) {
                                            self->_wake = mono();
                                            [self log:@"wake"];
                                            self->_paused = NO;
                                            [self->_window orderFrontRegardless];
                                            [self open];
                                        }
                                        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC),
                                                       dispatch_get_main_queue(), ^{
                                                         [self finish:0];
                                                       });
                                      }];
}
// Deliver only window-local synthetic events. Probe windows ignore system input.
- (void)exercise {
    void (^send)(double,NSEventType,double,double) = ^(double seconds, NSEventType type, double u, double v) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            PointerView *view = self->_pointer;
            CGRect r = view.image;
            NSPoint p = NSMakePoint(r.origin.x + r.size.width*u, r.origin.y + r.size.height*v);
            NSEvent *event = [NSEvent mouseEventWithType:type location:p modifierFlags:0
                timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:self->_window.windowNumber
                context:nil eventNumber:1 clickCount:1 pressure:1];
            if (type == NSEventTypeMouseMoved) [view mouseMoved:event];
            else [self->_window sendEvent:event];
        });
    };
    send(.05,NSEventTypeLeftMouseDown,.01,.99);
    send(.06,NSEventTypeLeftMouseUp,.01,.99);
    send(.12,NSEventTypeMouseMoved,.15,.5);
    send(.24,NSEventTypeMouseMoved,.8,.5);
    send(.45,NSEventTypeLeftMouseDown,.5,.5);
    send(.55,NSEventTypeLeftMouseDragged,.95,.5);
    send(.85,NSEventTypeLeftMouseUp,.95,.5);
    for (double t : {1.15,1.32}) {
        send(t,NSEventTypeLeftMouseDown,.5,.5);
        send(t+.005,NSEventTypeLeftMouseUp,.5,.5);
    }
}
#ifdef STAGE_AUDIT
- (void)stageInputs {
    // Events are delivered directly to this PointerView. No global cursor changes.
    auto send = ^(double t, NSEventType type, double x, double y, NSEventModifierFlags flags) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,t*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            PointerView *v = self->_pointer;
            CGRect r = v.image;
            NSPoint pt = NSMakePoint(r.origin.x+r.size.width*x,r.origin.y+r.size.height*y);
            NSEvent *e = [NSEvent mouseEventWithType:type location:pt modifierFlags:flags
                timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:self->_window.windowNumber
                context:nil eventNumber:1 clickCount:(t==48.22 ? 2 : 1) pressure:1];
            if (type==NSEventTypeLeftMouseDown) [v mouseDown:e];
            if (type==NSEventTypeLeftMouseUp) [v mouseUp:e];
            if (type==NSEventTypeLeftMouseDragged) [v mouseDragged:e];
            if (type==NSEventTypeMouseMoved) [v mouseMoved:e];
        });
    };
    auto click = [&](double t,NSEventModifierFlags flags) {
        send(t,NSEventTypeLeftMouseDown,.5,.54,flags);
        send(t+.08,NSEventTypeLeftMouseUp,.5,.54,flags);
    };
    send(3,NSEventTypeLeftMouseDown,.01,.99,0);
    send(3.05,NSEventTypeLeftMouseUp,.01,.99,0);
    for (int i=0;i<11;i++) click(5+i*.58,0);
    click(17,0); // interrupt the first walk and resume its pending track
    click(48,0);
    click(48.22,0);
    click(54,NSEventModifierFlagOption);
    click(65,NSEventModifierFlagShift);
    send(95,NSEventTypeMouseMoved,.32,.53,0);
    send(96,NSEventTypeLeftMouseDown,.5,.54,0);
    send(96.2,NSEventTypeLeftMouseDragged,.36,.54,0);
    send(96.6,NSEventTypeLeftMouseUp,.36,.54,0);
}
#endif
- (void)listen {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
      char line[2048];
      while (fgets(line, sizeof line, stdin)) {
          if (!strchr(line, '\n')) break;
          @autoreleasepool {
              NSData *raw = [NSData dataWithBytes:line length:strlen(line)];
              NSDictionary *packet = [NSJSONSerialization JSONObjectWithData:raw options:NSJSONReadingFragmentsAllowed error:nil];
              dispatch_sync(dispatch_get_main_queue(), ^{
                BOOL accepted = !self->_paused && !self->_stopped && self->_motion.accept(packet, wall());
                if (accepted) self->_generation++;
                if (protocol) [self reply:accepted];
                else record(@"signal", @{@"accepted" : @(accepted)});
              });
          }
      }
      if (protocol) dispatch_async(dispatch_get_main_queue(), ^{
          if (!self->_stopped) [self finish:0];
      });
    });
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSArray *args = NSProcessInfo.processInfo.arguments;
    if (protocol) args = @[args[0],args[1],@"preview",@"1",args[2]];
    check(args.count == 5, "arguments");
    _file = args[1];
    _mode = args[2];
    _duration = [args[3] doubleValue];
    check([@[ @"static", @"idle", @"recovery", @"background", @"fault", @"compare", @"signal", @"stale", @"preview", @"probe" ]
              containsObject:_mode] &&
              _duration > 0,
          "mode");
    _motion.binding = [NSJSONSerialization JSONObjectWithData:[args[4] dataUsingEncoding:NSUTF8StringEncoding]
                                                      options:0
                                                        error:nil];
    check(exact(_motion.binding, @[ @"core_epoch", @"presentation_generation" ]) &&
              hexID(_motion.binding[@"core_epoch"], 32) &&
              positive(_motion.binding[@"presentation_generation"]),
          "binding");
    _generation = [_motion.binding[@"presentation_generation"] integerValue];
    _session = NSUUID.UUID.UUIDString;
    NSString *token = NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
    if (protocol && hexID(token, 32)) {
        _desktop = [@"org.uaetheria.dev." stringByAppendingString:token];
        int status = notify_register_dispatch([_desktop stringByAppendingString:@".close"].UTF8String,
                                              &_closeToken, dispatch_get_main_queue(), ^(int unused) {
            if (!self->_stopped) [self finish:0];
        });
        check(status == NOTIFY_STATUS_OK, "desktop");
    }
    NSWindowStyleMask mask = _desktop ? NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        : NSWindowStyleMaskTitled | (protocol ? NSWindowStyleMaskClosable : 0);
    _window = [[(_desktop ? NSPanel.class : NSWindow.class) alloc] initWithContentRect:NSMakeRect(0, 0, 880, 620)
                                          styleMask:mask
                                            backing:NSBackingStoreBuffered
                                              defer:NO];
    _window.level = NSFloatingWindowLevel;
    _window.ignoresMouseEvents = !protocol || _desktop != nil;
    if (_desktop) {
        _window.opaque = NO;
        _window.backgroundColor = NSColor.clearColor;
        _window.hasShadow = NO;
        _window.hidesOnDeactivate = NO;
        _window.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                     NSWindowCollectionBehaviorFullScreenAuxiliary;
    }
    if (protocol || [_mode isEqual:@"probe"]) {
        _pointer = [[PointerView alloc] initWithFrame:_window.contentView.bounds];
        _window.contentView = _pointer;
    }
    // ignoresMouseEvents alone does not suppress active tracking areas.
    // The unattended probe receives only the local events in exercise.
    if (protocol) {
        if (_desktop) _pointer.menuName = [_desktop stringByAppendingString:@".menu"];
        _window.delegate = self;
        _window.acceptsMouseMovedEvents = YES;
        [_pointer addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect
                  options:NSTrackingActiveAlways | NSTrackingInVisibleRect | NSTrackingMouseMoved |
                          NSTrackingMouseEnteredAndExited owner:_pointer userInfo:nil]];
    }
    _window.releasedWhenClosed = NO;
    _window.title = @"Avatar Studio · Metal";
    _window.contentView.wantsLayer = YES;
    if ([_mode isEqual:@"signal"])
        [self listen];
    if (!_desktop) {
        [_window center];
        [_window orderFrontRegardless];
    }
    [self open];
    if (_desktop) [_window orderFrontRegardless];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
      if (!self->_started)
          [self finish:9];
    });
}
@end
// Offline regression only. Same model, shaders and audit, no drawable.
static void verify(NSString *file, NSString *dir) {
    Renderer r;
    r.dev = MTLCreateSystemDefaultDevice();
    r.load(file);
    r.setup([dir stringByAppendingPathComponent:@"Audit.metal"]);
    Motion motion;
    motion.caps = r.caps;
    bool first = true;
    double t, x, b;
    int event;
    for (int k = 0; scanf("%lf%d%lf%lf", &t, &event, &x, &b) == 4; k++)
        @autoreleasepool {
            Pose p;
            if (t < 0)
                p = {x, 0, false, b};
            else {
                check(event >= 0 && event <= int(Input::cancel) && abs(x) <= 1, "event");
                if (!motion.next(t, {Input(event), x}, p))
                    continue;
            }
            check(!first || (!p.h && !p.g && !p.b), "neutral reference");
            check(r.pose(p, motion.attention.interrupt), "unsafe pose");
            auto cmd = r.encode(first, false);
            [cmd commit];
            [cmd waitUntilCompleted];
            auto status = (unsigned *)r.status.contents;
            check(cmd.status == MTLCommandBufferStatusCompleted && !status[0] && status[1] == r.expectedMask,
                  "audit");
            r.prior = r.world;
            first = false;
            motion.shown = p;
            motion.last = t;
            printf("%d %.15f %.15f %.15f %s %d\n", k, p.h, p.g, p.b, motion.attention.name(),
                   motion.attention.interrupt);
        }
    check(!first && feof(stdin), "track");
}
int main(int argc, char **argv) {
    protocol = argc == 3;
    @autoreleasepool {
        if (argc == 3 && !strcmp(argv[1], "--verify")) {
            verify(@(argv[2]), NSProcessInfo.processInfo.arguments[0].stringByDeletingLastPathComponent);
            return 0;
        }
        record(@"launch");
        auto app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Preview *delegate = [Preview new];
        app.delegate = delegate;
        [app run];
    }
}
