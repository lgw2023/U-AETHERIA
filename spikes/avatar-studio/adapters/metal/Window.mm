#import <QuartzCore/CATransaction.h>
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
#import <libproc.h>
#import <mach/mach_time.h>
#include "Renderer.hpp"
#include <memory>

static double mono() { return clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1e9; }
static void record(NSString *event, NSDictionary *fields = @{}) {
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
@interface Preview : NSObject <NSApplicationDelegate>
@end
@implementation Preview {
    NSWindow *_window;
    CAMetalLayer *_surface;
    NSTimer *_timer;
    shared_ptr<Renderer> _engine;
    Motion _motion;
    NSString *_session, *_mode, *_file;
    NSInteger _epoch, _generation, _seq, _issued, _completed, _callbacks, _presented, _retired, _taps,
        _returns;
    BOOL _busy, _paused, _stopped, _tap, _started, _done;
    Buffer _sample;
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
    record(@"textures");
    NSString *dir = NSProcessInfo.processInfo.arguments[0].stringByDeletingLastPathComponent;
    r.setup([dir stringByAppendingPathComponent:@"Audit.metal"]);
    _surface = [CAMetalLayer layer];
    _surface.opaque = NO;
    _surface.device = r.dev;
    _surface.framebufferOnly = NO;
    _surface.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _surface.drawableSize = CGSizeMake(r.w, r.h);
    double width = 620. * r.w / r.h;
    _surface.frame = CGRectMake((880 - width) / 2, 0, width, 620);
    [_window.contentView.layer addSublayer:_surface];
    [CATransaction flush];
    record(@"ready");
    _origin = mono();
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
- (void)finish:(int)code {
    [self log:@"exit"];
    [self releaseStage];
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
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    id<CAMetalDrawable> drawable = [_surface nextDrawable];
    if (!drawable || drawable.layer != _surface || ![self valid:f]) {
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
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    [cmd presentDrawable:drawable];
    [cmd commit];
    _seq = f.sequence;
    r->prior = r->world;
    bool start = p.touch && !_motion.shown.touch, end = !p.touch && _motion.shown.touch;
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
    if (_seq == 1)
        [self log:@"firstSafe"];
    if ([_mode isEqual:@"static"])
        [_timer invalidate];
    if ([_mode isEqual:@"signal"])
        record(@"pose", @{@"h" : @(p.h), @"g" : @(p.g), @"active" : @(_motion.active)});
}
- (void)tick {
    if (_done && ![_mode isEqual:@"background"])
        return;
    if (_busy || _paused || _stopped || (_seq && [_mode isEqual:@"static"]))
        return;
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
    if (!_motion.next(t, {tap ? Input::touch : Input::none}, p) && !compare)
        return;
    if (![self valid:f]) {
        _motion.changed = true;
        return;
    }
    if ([_mode isEqual:@"stale"] && _issued == 1)
        f.deadline = now;
    if (_motion.active)
        f.deadline = min(f.deadline, mono() + (_motion.expiry() - wall()) / 1000);
    if (!r->pose(p, tap)) {
        [self fail:4];
        return;
    }
    _busy = YES;
    _issued++;
    double posed = mono();
    _poseMS += (posed - now) * 1000;
    auto cmd = r->encode(first, [_mode isEqual:@"fault"] && _seq == 4);
    if (compare) {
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
        if (done.status != MTLCommandBufferStatusCompleted || status[0] || !status[1]) {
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
- (void)listen {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
      char line[2048];
      while (fgets(line, sizeof line, stdin)) {
          if (!strchr(line, '\n'))
              return;
          @autoreleasepool {
              NSData *raw = [NSData dataWithBytes:line length:strlen(line)];
              NSDictionary *packet = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
              dispatch_sync(dispatch_get_main_queue(), ^{
                BOOL accepted = !self->_paused && !self->_stopped && self->_motion.accept(packet, wall());
                record(@"signal", @{@"accepted" : @(accepted)});
              });
          }
      }
    });
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSArray *args = NSProcessInfo.processInfo.arguments;
    check(args.count == 5, "arguments");
    _file = args[1];
    _mode = args[2];
    _duration = [args[3] doubleValue];
    check([@[ @"static", @"idle", @"recovery", @"background", @"fault", @"compare", @"signal", @"stale" ]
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
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 880, 620)
                                          styleMask:NSWindowStyleMaskTitled
                                            backing:NSBackingStoreBuffered
                                              defer:NO];
    _window.level = NSFloatingWindowLevel;
    _window.ignoresMouseEvents = YES;
    _window.releasedWhenClosed = NO;
    _window.title = @"Avatar Studio · Metal";
    _window.contentView.wantsLayer = YES;
    if ([_mode isEqual:@"signal"])
        [self listen];
    [_window center];
    [_window orderFrontRegardless];
    [self open];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
      if (!self->_started)
          [self finish:9];
    });
}
@end
int main() {
    @autoreleasepool {
        record(@"launch");
        auto app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Preview *delegate = [Preview new];
        app.delegate = delegate;
        [app run];
    }
}
