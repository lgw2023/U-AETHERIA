#import <QuartzCore/CATransaction.h>
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
#import <libproc.h>
#import <os/log.h>
#import <mach/mach_time.h>
#include "Renderer.hpp"
#import <notify.h>
#import <CommonCrypto/CommonDigest.h>
#include "Pointer.hpp"
#include "Visibility.hpp"
#ifdef STAGE_AUDIT
#include "StageAudit.hpp"
#endif
#ifdef NATIVE_DESKTOP
#import "../../../avatar/native/Desktop.h"
static Desktop *desktop;
#endif
static bool protocol = false;

static double mono() { return clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1e9; }
#ifdef AETHERIA_OPTIONAL_SKIN
#include "OptionalSkin.h"
#endif
static void record(NSString *event, NSDictionary *fields = @{}) {
    if (protocol && ![event isEqual:@"state"]) return;
#ifdef NATIVE_DESKTOP
    if (desktop) { [desktop reply:fields]; return; }
#endif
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
    NSUInteger speechRevision=0;
#ifdef METAL_PROFILE
    double start=0, posed=0, encoded=0, gpu=0, completed=0, resumed=0;
#endif
};
// The extra draw, if required, uses only our own audited BGRA composite.
// Do not sample the window server or infer presentation from a callback.
@interface PulseView : NSView
@property(strong) NSImage *image;
@property BOOL drawn;
@end
@implementation PulseView
- (NSView *)hitTest:(NSPoint)point { return nil; }
- (void)drawRect:(NSRect)dirty {
    if (!_image || !NSContainsRect(dirty, self.bounds) || !NSContainsRect(self.visibleRect, self.bounds)) return;
    [_image drawInRect:self.bounds fromRect:NSZeroRect operation:NSCompositingOperationCopy fraction:1];
    _drawn = NSGraphicsContext.currentContext.isDrawingToScreen;
}
@end

struct PulseFrame {
    Ticket ticket;
    NSString *event;
    NSInteger sequence;
    NSUInteger drawable;
    double pulse, presented = -1;
    Buffer pixels;
    bool completed = false;
};

@interface Preview : NSObject <NSApplicationDelegate, NSWindowDelegate>
@end
@implementation Preview {
#ifdef AETHERIA_OPTIONAL_SKIN
    OptionalSkin *_skins;
#endif
    NSWindow *_window;
    NSString *_desktop;
    int _closeToken, _abortToken;
    NSString *_invitation;
    NSDictionary *_proof;
    shared_ptr<PulseFrame> _sampleFrame;
    PulseView *_redraw;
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
#ifdef NATIVE_DESKTOP
    BOOL _qFrameDone;
    NSUInteger _qAttempts;
#endif
    Buffer _sample;
#ifdef STAGE_AUDIT
    StageAudit _audit;
#endif
    double _hiddenAt;
    double _origin, _begin, _duration, _wake, _next, _poseMS, _encodeMS, _gpuMS, _auditMS;
}
- (BOOL)visible {
    return metalVisible(_window.visible, _window.miniaturized, NSApp.hidden,
                        _window.onActiveSpace, _window.occlusionState);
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
#ifdef NATIVE_DESKTOP
    // The GPU may finish an old vowel after interruption or replacement.
    if (f.speechRevision!=desktop.audio.speechRevision) return NO;
#endif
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
    if (_engine && _engine->pool.file)
        os_log(OS_LOG_DEFAULT,"Stage texture pool peak %{public}zu bytes",_engine->pool.peak);
    _engine.reset();
    _busy = NO;
}
#ifdef NATIVE_DESKTOP
- (void)fitDesktop:(PetLayout)layout {
    if (!_surface || !_engine) return;
    auto &r = *_engine;
    NSRect rect = [desktop frameForPixels:NSMakeSize(r.w,r.h) layout:layout];
    if (NSIsEmptyRect(rect)) return;
    [self cancelPulse];
    ++_generation;
    _fractionX = 0;
    [_pointer invalidateGeometry];
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    BOOL animate = layout == PetReset && _window.visible && !NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
    [_window setFrame:rect display:NO animate:animate];
    NSSize bounds = _window.contentView.bounds.size;
    double scale = min(bounds.width / r.w, bounds.height / r.h);
    double width = r.w * scale, height = r.h * scale;
    _surface.frame = CGRectMake((bounds.width - width) / 2, (bounds.height - height) / 2, width, height);
    _pointer.image = _surface.frame;
    [CATransaction commit];
    [desktop positionBadges];
}
- (void)screenChanged:(NSNotification *)note { [self fitDesktop:PetRestore]; }
// The drawable uses fixed asset pixels. A backing-scale change during a drag
// must not invalidate the pending release or restore the previous screen.
#endif
- (void)open {
    _engine = make_shared<Renderer>();
    auto &r = *_engine;
    r.dev = MTLCreateSystemDefaultDevice();
    check(r.dev != nil, "device");
    record(@"load");
    @autoreleasepool {
#ifdef AETHERIA_OPTIONAL_SKIN
        if (_skins.stage) prepareSkin(_skins.stage,r);
        else
#endif
        {
#ifdef AETHERIA_H_CANDIDATE
            // C03 is a verified /dev/fd snapshot. Reopening it shares the offset.
            if ([_file hasPrefix:@"/dev/fd/"])
                [[NSFileHandle fileHandleForReadingAtPath:_file] seekToFileOffset:0];
#endif
            r.load(_file);
        }
    }
    record(@"textures", @{@"vertices":@(r.rest.size()), @"pairs":@(r.coincident.size()),
                           @"covers":@(r.regions.size()), @"eyes":@(r.hasEyes)});
    NSString *dir = NSProcessInfo.processInfo.arguments[0].stringByDeletingLastPathComponent;
#ifdef NATIVE_DESKTOP
    if ([NSBundle.mainBundle.bundlePath.pathExtension isEqual:@"app"]) dir = NSBundle.mainBundle.resourcePath;
#endif
#ifdef STAGE_AUDIT
    if (r.pool.file && _desktop && !_audit.output) _audit.begin(dir);
#endif
#ifdef AETHERIA_OPTIONAL_SKIN
    if (!_skins.stage)
#endif
    r.setup([dir stringByAppendingPathComponent:@"Audit.metal"]);
    _surface = [CAMetalLayer layer];
    _surface.opaque = NO;
    _surface.device = r.dev;
    _surface.framebufferOnly = NO;
    _surface.pixelFormat = MTLPixelFormatBGRA8Unorm;
    _surface.drawableSize = CGSizeMake(r.w, r.h);
#ifdef NATIVE_DESKTOP
    [self fitDesktop:_window.visible ? PetResize : PetRestore];
#else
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
#endif
    _pointer.queue = r.queue;
    [_window.contentView.layer addSublayer:_surface];
    [CATransaction flush];
    record(@"ready");
    _hiddenAt = 0;
    _origin = mono();
    _motion.caps = r.caps;
    _motion.stage = {};
    _motion.stage.index = r.pool.floating ? nil : r.pool.index;
    _motion.floating = {};
    _motion.floating.rig = r.pool.floating;
    _motion.floating.hasInsets = r.pool.floating && r.pool.insets;
    _motion.nextFloat = _motion.floating;
    TapZones zones;
    if (r.pool.floating) {
        auto rect = [&](int i) {
            NSArray *a=r.pool.floating[@"zones"][i];
            return CGRectMake([a[0] doubleValue],[a[1] doubleValue],[a[2] doubleValue],[a[3] doubleValue]);
        };
        zones.head=rect(0);
        zones.face=rect(1);
        zones.leftHand=rect(2);
        zones.rightHand=rect(3);
    }
    _pointer.tapZones=zones;
    _motion.last = -1;
    _motion.attention = {};
    _motion.shown = {};
    _motion.voicedCommand = _motion.candidateVoice = nil;
    _motion.changed = true;
    _timer = [NSTimer scheduledTimerWithTimeInterval:1. / 60
                                             repeats:YES
                                               block:^(NSTimer *t) {
                                                 [self tick];
                                               }];
#ifdef NATIVE_DESKTOP
    // Keep the same timer alive while AppKit tracks menus and drags.
    // The main-queue audit callback already runs in these modes.
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSEventTrackingRunLoopMode];
#endif
}
- (NSArray *)anchor {
    NSRect r = _window.frame;
    return @[@(r.origin.x), @(r.origin.y), @(r.size.width), @(r.size.height),
             _window.screen.deviceDescription[@"NSScreenNumber"] ?: @0];
}
- (void)removeRedraw {
    if (!_redraw) return;
    [_redraw removeFromSuperview];
    _redraw = nil;
    _surface.hidden = NO;
}
- (void)cancelPulse {
    if (!_invitation) return;
    _invitation = nil;
    _proof = nil;
    _sampleFrame.reset();
    [self removeRedraw];
    _motion.cancelPulse();
    _generation++;
#ifdef NATIVE_DESKTOP
    [desktop lost];
#else
    notify_post([_desktop stringByAppendingString:@".lost"].UTF8String);
#endif
}
- (void)windowDidMove:(NSNotification *)note {
    [self cancelPulse];
#ifdef NATIVE_DESKTOP
    [desktop positionBadges];
#endif
}
- (void)spaceChanged:(NSNotification *)note { [self cancelPulse]; }
- (void)windowDidChangeOcclusionState:(NSNotification *)note {
    if (![self visible]) [self cancelPulse];
}
- (BOOL)drawPixels:(NSData *)data {
    auto r = _engine;
    CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGImageRef image = CGImageCreate(r->w, r->h, 8, 32, 4*r->w, space,
        kCGBitmapByteOrder32Little | (CGBitmapInfo)kCGImageAlphaPremultipliedFirst,
        provider, nullptr, true, kCGRenderingIntentDefault);
    CGDataProviderRelease(provider);
    CGColorSpaceRelease(space);
    if (!image) return NO;
    _redraw = [[PulseView alloc] initWithFrame:_surface.frame];
    _redraw.image = [[NSImage alloc] initWithCGImage:image size:_surface.frame.size];
    CGImageRelease(image);
    _surface.hidden = YES;
    [_window.contentView addSubview:_redraw];
    [_redraw setNeedsDisplay:YES];
    [_window displayIfNeeded];
    [CATransaction flush];
    return _redraw.drawn && _redraw.window == _window && !_redraw.isHiddenOrHasHiddenAncestor;
}
- (void)joinPulse:(shared_ptr<PulseFrame>)sample {
    if (!sample || sample != _sampleFrame || !sample->completed || sample->presented < 0) return;
    auto f = sample->ticket;
    if (![self visible] || _stopped || f.epoch != _epoch || f.surface != _surface ||
        ![f.session isEqual:_session] || _surface.superlayer != _window.contentView.layer ||
        wall() >= _motion.expiry() ||
        f.windowId != _window.windowNumber || f.sequence != _seq || mono() >= f.deadline ||
        ![sample->event isEqual:_invitation] || _motion.attention.phase != Attention::idle ||
        !isfinite(sample->presented) || !sample->pixels) {
        [self cancelPulse];
        return;
    }
    NSData *data = [NSData dataWithBytesNoCopy:sample->pixels.contents length:sample->pixels.length freeWhenDone:NO];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *pixels = [NSMutableString string];
    for (unsigned char b : digest) [pixels appendFormat:@"%02x", b];
    BOOL redraw = sample->presented == 0;
    // CGImage can retain the provider after the Metal staging buffer is released.
    if (redraw && ![self drawPixels:[NSData dataWithBytes:data.bytes length:data.length]]) {
        [self cancelPulse];
        return;
    }
    if (![self visible] || sample != _sampleFrame || mono() >= f.deadline) { [self cancelPulse]; return; }
    _proof = @{@"event":sample->event, @"generation":_motion.binding[@"presentation_generation"],
               @"window":@(f.windowId), @"frame":@(f.sequence), @"sequence":@(sample->sequence),
               @"drawable":@(sample->drawable), @"pixels":pixels, @"pulse":@(sample->pulse),
               @"source":redraw ? @"redraw" : @"presented", @"drawn":@(redraw),
               @"presentedTime":@(sample->presented), @"wall":@(wall())};
    _sampleFrame.reset();
}
- (BOOL)transparentDesktop {
    return _desktop && !_window.opaque && !_window.hasShadow && _window.backgroundColor.alphaComponent == 0 &&
           !_surface.opaque && !(_window.styleMask & NSWindowStyleMaskTitled) && _window.level == NSFloatingWindowLevel;
}
- (void)reply:(BOOL)accepted {
    if (![self visible] || _stopped) [self cancelPulse];
#ifndef NATIVE_DESKTOP
    if (_desktop && _callbacks && !_stopped && mono() >= _nextHeartbeat) {
        _nextHeartbeat = mono() + 1;
        notify_post([_desktop stringByAppendingString:@".alive"].UTF8String);
    }
#endif
    record(@"state", @{
        @"poolPeak":@(_engine ? _engine->pool.peak : 0),
        @"desktop": @([self transparentDesktop]),
        @"window":@(_window.windowNumber), @"binding":_motion.binding,
        @"anchor":[self anchor], @"proof":_proof ?: NSNull.null,
        @"acceptedSequence":accepted ? _motion.packet[@"sequence"] : @0,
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
    [self cancelPulse];
#ifdef NATIVE_DESKTOP
    [desktop finish];
#else
    if (_desktop) { notify_cancel(_closeToken); notify_cancel(_abortToken); }
#endif
    [self log:@"exit"];
    [self releaseStage];
    _window.delegate = nil;
    [_window close];
    exit(code);
}
- (void)fail:(unsigned)bits {
    [self cancelPulse];
#ifdef AETHERIA_OPTIONAL_SKIN
    if (_skins.stage) { [_skins fallback]; return; }
#endif
    _stopped = YES;
    if (_desktop) [_window orderOut:nil];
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
- (void)publish:(Ticket)f row:(Pose)p time:(double)t renderer:(shared_ptr<Renderer>)r proof:(Buffer)pixels {
    if (![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
#ifdef METAL_PROFILE
    double acquire=mono();
#endif
    id<CAMetalDrawable> drawable = [_surface nextDrawable];
#ifdef METAL_PROFILE
    double acquired=mono();
#endif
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
#ifdef NATIVE_DESKTOP
    // Opt-in Q verification samples only this app's own texture, once, before warm-up.
    // Keep the ordinary presentation path free of readbacks and filesystem work.
    Buffer evidence = nil;
    auto capturedPose = p.floating;
    NSString *capture = nil;
    if (!_qFrameDone && _qAttempts < 24 && r->pool.floating && !p.face && !p.frameKey && !p.blink &&
        !p.faceBlend && !p.articulating && r->w == 576 && r->h == 768) {
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        if ([env[@"AETHERIA_Q_AUDIT"] isEqual:@"1"] && [env[@"AETHERIA_Q_FRAME"] isEqual:@"1"]) {
            ++_qAttempts;
            capture = [env[@"AETHERIA_STATE"] stringByAppendingPathComponent:@"presented.bgra"];
            evidence = [r->dev newBufferWithLength:4*r->w*r->h options:MTLResourceStorageModeShared];
            if (evidence)
                [b copyFromTexture:r->full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                        sourceSize:MTLSizeMake(r->w,r->h,1) toBuffer:evidence destinationOffset:0
                        destinationBytesPerRow:4*r->w destinationBytesPerImage:4*r->w*r->h];
        } else _qFrameDone = YES;
    }
#endif
    shared_ptr<PulseFrame> sample;
    if (pixels) {
        sample = make_shared<PulseFrame>();
        sample->ticket = f;
        sample->event = _invitation;
        sample->sequence = [_motion.packet[@"sequence"] integerValue];
        sample->pulse = _motion.contribution;
        sample->drawable = token;
        sample->pixels = pixels;
        [b copyFromTexture:r->full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                sourceSize:MTLSizeMake(r->w,r->h,1) toBuffer:sample->pixels destinationOffset:0
                destinationBytesPerRow:4*r->w destinationBytesPerImage:4*r->w*r->h];
    }
    [b endEncoding];
    // Releasing an uncommitted buffer or drawable can invoke its handlers.
    // A retired candidate may even share its sequence with the next attempt.
    auto submitted = make_shared<atomic_bool>(false);
    [drawable addPresentedHandler:^(id<MTLDrawable> d) {
      if (!submitted->load()) return;
      bool success = d.drawableID == token;
      double timestamp = d.presentedTime;
#ifdef METAL_PROFILE
      if (success && f.start)
          fprintf(stderr,"PRESENT %ld %.9f %.9f\n",long(f.sequence),mono(),timestamp);
#endif

      dispatch_async(dispatch_get_main_queue(), ^{
        if (success && f.epoch == self->_epoch && f.surface == self->_surface) {
            self->_callbacks++;
#ifdef NATIVE_DESKTOP
            if (evidence && capture && !self->_qFrameDone && [self visible] &&
                isfinite(timestamp) && timestamp >= 0 && (timestamp > 0 || self->_qAttempts >= 5)) {
                // A zero presentation time is not evidence. Like joinPulse, require
                // a synchronous, visible redraw of this same audited composite.
                NSData *data = [NSData dataWithBytes:evidence.contents length:evidence.length];
                bool shown = timestamp > 0 || (f.sequence == self->_seq && !sample &&
                              !self->_redraw && [self drawPixels:data]);
                if (shown && [data writeToFile:capture options:NSDataWritingWithoutOverwriting error:nil]) {
                    self->_qFrameDone = YES;
                    fprintf(stderr,"Q frame %lu %.9f %.6f %.6f %.6f %.6f %s\n",
                            (unsigned long)token,timestamp,capturedPose.x,capturedPose.y,capturedPose.z,capturedPose.w,
                            timestamp > 0 ? "presented" : "redraw");
                }
            }
#endif
            if (sample && sample->presented < 0) {
                sample->presented = timestamp;
                [self joinPulse:sample];
            }
            if (timestamp > 0)
                self->_presented++;
            if (self->_callbacks == 1 || self->_wake > 0) {
                [self log:self->_wake > 0 ? @"wakeCallback" : @"firstCallback"];
                self->_wake = 0;
                if (!self->_started)
                    [self warm];
            }
        } else {
            if (sample && sample == self->_sampleFrame) [self cancelPulse];
            self->_retired++;
        }
      });
    }];
    [cmd addCompletedHandler:^(Command done) {
      if (!submitted->load()) return;
      bool completed = done.status == MTLCommandBufferStatusCompleted;
      dispatch_async(dispatch_get_main_queue(), ^{
        if (f.epoch != self->_epoch)
            return;
        if (!completed) {
            [self fail:16];
            return;
        }
        self->_completed++;
        if (sample) { sample->completed = true; [self joinPulse:sample]; }
      });
    }];
#ifdef METAL_RETIRE_TEST
    if (retireBeforeCommit) {
        --retireBeforeCommit;
        f.deadline=0;
    }
#endif
    if (![self valid:f]) {
        _motion.attention = _previous;
        _motion.changed = true;
        _retired++;
        _busy = NO;
        return;
    }
    [self removeRedraw];
    _sampleFrame = sample;
#ifdef METAL_PROFILE
    double submit=mono();
#endif
    submitted->store(true);
    [cmd presentDrawable:drawable];
    [cmd commit];
#ifdef METAL_PROFILE
    if (f.start) {
        double committed=mono();
        auto c=r->pool.costs;
        fprintf(stderr,"PUBLISH %ld %.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f "
                       "%u %u %u %zu %d %d %d\n",
                long(f.sequence),f.start,f.posed,f.encoded,f.gpu,f.completed,f.resumed,
                acquire,acquired,submit,committed,c.decode,c.upload,c.misses,c.evictions,c.atlases,
                r->pool.resident,p.face,p.salute,p.fin);
    }
#endif
    if (_desktop && p.travel
#ifdef NATIVE_DESKTOP
        && !desktop.positionLocked
#endif
    ) {
        [self cancelPulse];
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
#ifdef NATIVE_DESKTOP
    if (_event.type == Input::release && _event.action >= Event::tapHead && _event.action <= Event::tapBody)
        [desktop.audio playCue:AudioCueTouch];
#endif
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
                           @(_motion.attention.name()),mono(),t);
        if (_seq==1) [self stageInputs];
    }
#endif
    _motion.publish(p,t);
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
#ifndef NATIVE_DESKTOP
        if (protocol) { [self reply:NO]; [self listen]; }
#endif
        if ([_mode isEqual:@"probe"]) [self exercise];
#ifdef METAL_INVITE_DRAG
        if (_desktop) {
            CGFloat right = NSMaxX(_window.screen.visibleFrame);
            [self exercise];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                check(self->_pointer.hits == 3 && NSMaxX(self->_window.frame) < right - 42, "drag");
            });
        }
#endif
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
    if (_invitation && (![self visible] || wall() >= _motion.expiry() ||
                        (_sampleFrame && mono() >= _sampleFrame->ticket.deadline))) [self cancelPulse];
    if (_sampleFrame) return;
    if (_busy || _paused || _stopped || (_seq && [_mode isEqual:@"static"]))
        return;
    auto r = _engine;
    if (!r) return;
    double now = mono();
    bool first = r->prior.empty();
#ifdef AETHERIA_OPTIONAL_SKIN
    if (_skins.stage) {
        first = _motion.last < 0;
        if (!first && !_tap && !desktop.audio.reading && !_skins.stage.mouth && !_motion.changed &&
            _event.type == Input::none && ![_pointer hasPendingInput] &&
            _skins.stage.reduced == NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion &&
            now < _skins.stage.nextFrame) {
            // Keep pointer hit testing responsive while the stage holds a frame.
            double wait = min(1./15, _skins.stage.nextFrame - now);
            if (wait > 1./60) _timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:wait];
            return;
        }
    }
#endif
    double t = first ? 0 : now - _origin;
#ifdef NATIVE_DESKTOP
    // Coalesce only neutral micro-motion submissions. Swing still uses
    // the elapsed time and its own fixed 120 Hz integration step.
    // A skipped tick neither publishes nor consumes input. Query the active
    // Space only on ticks that can actually advance the renderer.
    auto &stage = _motion.stage;
    bool poseOnly = !r->pool.file;
#ifdef AETHERIA_OPTIONAL_SKIN
    poseOnly = poseOnly && !_skins.stage;
#endif
    bool standing = stage.index && stage.stride < 0 && stage.arm < 0 && stage.page < 0 &&
        stage.workReply < 0 && stage.feedbackAt < 0 && stage.blendAt < 0 &&
        stage.salute.tick < 0 && t < stage.nextWalk;
    // Only coalesce a neutral float pose. The next input, speech sample,
    // clip, nod or blink must continue on the normal presentation clock.
    const auto &q = _motion.floating;
    bool floatRest = q.rig && !q.hasInsets && !q.clip && q.nod < 0 &&
        q.replyFace < 0 && q.blendAt < 0 && !_motion.shown.articulating &&
        !_motion.shown.blink && (!q.reaction || t >= q.tap + 4) &&
        t < q.blink - .116;
#ifdef AETHERIA_SIDE_DOCK
    floatRest = floatRest && _motion.dockAction == Event::normal && !_motion.dockClosing;
#endif
    if (!first && !_hiddenAt && (poseOnly || standing || floatRest) && !desktop.audio.reading &&
        !_tap && ![_pointer hasPendingInput] && !_invitation && !_motion.changed &&
        !_motion.waveRequested && _motion.invite == -1 && _event.type == Input::none &&
        _motion.attention.phase == Attention::idle && !_motion.shown.touch && !_motion.shown.face &&
        !_motion.shown.open && _motion.shown.walk < 0 && _motion.shown.book < 0 &&
        _motion.shown.wave < 0 && (!_motion.active || ([_motion.packet[@"phase"] isEqual:@"idle"] &&
                                                     _motion.expiry() > wall()))) {
        double due = _motion.last + (poseOnly ? .32 : .4);
        if (floatRest) due = min(due, q.blink - .116);
        if (standing) {
            // Wake for the start and end of the blink even across a long hold.
            double blink = stage.blinkAt;
            if (_motion.last >= blink) blink = min(blink + .22, _motion.last + 1./30);
            due = min({due, blink, stage.nextWalk});
        }
        if (t < due) {
            double wait = min(floatRest ? .08 : .05, due-t);
            if (standing) stage.swing.heldUntil = t + .1;
            if (!_motion.active && wait > 1./60)
                _timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:wait];
            return;
        }
    }
#endif
    if (![self visible]) {
        if (r->pool.file) {
            if (!_hiddenAt) _hiddenAt=now;
            r->pool.trim(0);
        }
        return;
    }
    if (_hiddenAt) {
        // Pause visual time only. Packet expiry, audio and input deadlines
        // remain on their original clocks. Never advance an invisible clip.
        _origin+=now-_hiddenAt;
        _hiddenAt=0;
        t=first ? 0 : now-_origin;
        _motion.changed=true;
    }
    bool tap = _tap;
    if (_begin > 0 && !_done && [_mode isEqual:@"recovery"] && _taps < 36 && now >= _next) {
        tap = true;
        _next += 5;
    }
    _tap = NO;
    Pose p;
    Ticket f = {_session, _window.windowNumber, _epoch, _generation, _seq + 1, now + .5, _surface};
#ifdef NATIVE_DESKTOP
    f.speechRevision=desktop.audio.speechRevision;
#endif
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
    if (_event.type != Input::none && _invitation) [self cancelPulse];
    _previous = _motion.attention;
#ifdef AETHERIA_OPTIONAL_SKIN
    if (_skins.stage) _motion.changed = true;
#endif
    optional<double> mouthOpen;
    bool narrating = false;
    unsigned viseme = 0;
#ifdef NATIVE_DESKTOP
    narrating = desktop.audio.reading;
    if (narrating) {
        mouthOpen = desktop.mouthOpen;
        viseme = desktop.audio.viseme;
    }
#endif
    if (!_motion.next(t, _event, p, mouthOpen, narrating, viseme, f.speechRevision) && !compare)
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
    if (first) {
        p = {}; // Always establish the protected reference at rest.
        _motion.pending = _motion.stage;
        _motion.nextFloat = _motion.floating;
        _motion.candidateVoice = nil;
    }
#ifdef AETHERIA_OPTIONAL_SKIN
    if (_skins.stage) {
        Command cmd = encodeSkin(_skins.stage,*r,_motion,_event,now,mouthOpen,viseme);
        if (!cmd) { [self fail:8]; return; }
        Buffer pixels = nil;
        if (_invitation && !_proof && !p.touch && _motion.contribution > .25) {
            pixels = [r->dev newBufferWithLength:4*r->w*r->h options:MTLResourceStorageModeShared];
            if (!pixels) { [self fail:32]; return; }
        }
        _busy = YES;
        _issued++;
        [cmd addCompletedHandler:^(Command done) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (f.epoch != self->_epoch) return;
                if (done.status != MTLCommandBufferStatusCompleted) { [self fail:8]; return; }
                [self publish:f row:p time:t renderer:r proof:pixels];
            });
        }];
        [cmd commit];
        return;
    }
#endif
    if (!r->pose(p, _motion.attention.interrupt)) {
        [self fail:4];
        return;
    }
    _busy = YES;
    _issued++;
    double posed = mono();
    _poseMS += (posed - now) * 1000;
    // Only the front and waving views are eligible for a stage pulse.
    bool outfitOK = !r->pool.file || p.face<8 ||
                    (p.work && p.wave<0 && (_motion.pending.workReply==p.face ||
                    (p.salute>=0 && _motion.pending.salute.automatic)));
    bool pulse = outfitOK && _invitation && !_proof && !p.touch && p.walk < 0 && p.book < 0 &&
                 _motion.contribution > .25;
    bool fault = [_mode isEqual:@"fault"] && _seq == 4;
#ifdef METAL_INVITE_AUDIT_FAULT
    fault |= pulse;
#endif
#ifdef METAL_PROFILE
    r->pool.costs={};
#endif
    auto cmd = r->encode(first, fault);
    bool readback = compare;
#ifdef STAGE_AUDIT
    _audit.started = now;
    _sample = nil;
    if (_audit.output) {
#ifdef PORTRAIT_AUDIT
        readback |= r->pool.floating[@"portrait"]!=nil;
#endif
        auto &prev = _motion.shown;
        readback |= first || p.touch || prev.touch || p.walk>=0 || p.wave>=0 || p.book>=0 ||
                    p.blink || prev.blink || p.open || prev.open || p.face!=prev.face ||
                    (_seq%20==0);
    }
#endif
    Buffer pixels = nil;
    if (pulse || readback) {
        auto allocate = [&]() {
            return [r->dev newBufferWithLength:4*r->w*r->h options:MTLResourceStorageModeShared];
        };
        // Audit runs before publish. Proof must be copied alongside the drawable.
        if (pulse) pixels = allocate();
        if (readback) _sample = allocate();
        if ((pulse && !pixels) || (readback && !_sample)) { [self fail:32]; return; }
    }
    if (readback) {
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
#ifdef METAL_PROFILE
    f.start=now;
    f.posed=posed;
    f.encoded=encoded;
#endif
    [cmd addCompletedHandler:^(Command done) {
#ifdef METAL_PROFILE
      double completed=mono();
#endif
      dispatch_async(dispatch_get_main_queue(), ^{
        if (f.epoch != self->_epoch)
            return;
#ifdef METAL_PROFILE
        Ticket measured=f;
        measured.completed=completed;
        measured.resumed=mono();
        measured.gpu=done.GPUEndTime-done.GPUStartTime;
#endif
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
#ifdef METAL_PROFILE
        [self publish:measured row:p time:t renderer:r proof:pixels];
#else
        [self publish:f row:p time:t renderer:r proof:pixels];
#endif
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
#ifdef METAL_INVITE_DRAG
    send(.55,NSEventTypeLeftMouseDragged,.15,.5);
#else
    send(.55,NSEventTypeLeftMouseDragged,.95,.5);
#endif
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
#if defined(PORTRAIT_AUDIT) && defined(NATIVE_DESKTOP)
#ifdef SHARED_INTERACTION_AUDIT
    if (_engine->pool.file) {
        // Test clock only. Keep the native blink curves, pointer hit tests,
        // PCM, leases and action policies. Never move the system pointer.
        _motion.pending.blinkAt=5;
        _motion.pending.nextWalk=30;
        send(.35,NSEventTypeMouseMoved,.2,.65,0);
        send(.95,NSEventTypeMouseMoved,.8,.28,0);
        send(1.6,NSEventTypeLeftMouseDown,.01,.99,0);
        send(1.66,NSEventTypeLeftMouseUp,.01,.99,0);
        auto startAction=^(double t) {
            send(t,NSEventTypeLeftMouseDown,.5,.50,NSEventModifierFlagOption);
            send(t+.07,NSEventTypeLeftMouseUp,.5,.50,NSEventModifierFlagOption);
        };
        startAction(3.1);
        auto speak=^(double t) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,t*NSEC_PER_SEC),dispatch_get_main_queue(),^{
                desktop.audio.readReplies=YES;
                desktop.audio.rate=.4;
                [desktop.audio readReply:@"妈妈，米，乌，鹅，波。你好，我们一起看看窗外的蓝天。"];
            });
        };
        speak(3.75);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,8*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [desktop.audio stop];
        });
        // Occlude this test panel only, then check the action clock.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,8.6*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [self->_window orderOut:nil];
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,9.35*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [self->_window orderFrontRegardless];
        });
        startAction(10);
        speak(10.65);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,13*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [desktop.audio stop];
        });
        return;
    }
#endif
    if (_engine->pool.floating[@"portrait"]) {
        // Drive the published window from real local AVSpeech PCM. In this
        // test binary only, the audio graph renders into the offline sink.
        send(.4,NSEventTypeMouseMoved,.2,.62,0);
        send(1.,NSEventTypeMouseMoved,.8,.34,0);
        send(1.8,NSEventTypeLeftMouseDown,.01,.99,0);
        send(1.86,NSEventTypeLeftMouseUp,.01,.99,0);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            desktop.audio.readReplies=YES;
            desktop.audio.rate=.4;
            [desktop.audio readReply:@"妈妈，米，乌，鹅，波。你好，我是蓝色大肥鱼。"];
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,12*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [desktop.audio readReply:@"欢迎你来到我的小小世界。"];
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,13*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            [desktop.audio stop];
        });
        return;
    }
#endif
    auto click = [&](double t,NSEventModifierFlags flags) {
        send(t,NSEventTypeLeftMouseDown,.5,.37,flags);
        send(t+.08,NSEventTypeLeftMouseUp,.5,.37,flags);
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
- (void)consume:(NSDictionary *)packet {
    NSString *prior = self->_motion.packet[@"command_id"];
    BOOL accepted = !self->_paused && !self->_stopped && self->_motion.acceptBound(packet, wall());
    if (self->_desktop) {
        id inv = accepted ? packet[@"invite"] : nil;
        NSString *event = inv == NSNull.null ? nil : inv[@"event_id"];
        if (self->_invitation && ![prior isEqual:self->_motion.packet[@"command_id"]])
            [self cancelPulse];
        if (![event isEqual:self->_invitation]) {
            [self cancelPulse];
            if (event && self->_motion.invite == -2) self->_invitation = event;
        }
    }
#ifdef NATIVE_DESKTOP
#ifdef AETHERIA_SIDE_DOCK
    if (accepted) [desktop projectDock:_motion.packet binding:_motion.binding];
#endif
    if (accepted && [packet[@"memoryCommittedPulse"] boolValue])
        [desktop.audio playCue:AudioCueRemembered];
#endif
    if (accepted) self->_generation++;
    if (protocol) [self reply:accepted];
    else record(@"signal", @{@"accepted" : @(accepted)});
}
- (void)listen {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
      char line[2048];
      while (fgets(line, sizeof line, stdin)) {
          if (!strchr(line, '\n')) break;
          @autoreleasepool {
              NSData *raw = [NSData dataWithBytes:line length:strlen(line)];
              NSDictionary *packet = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
              dispatch_sync(dispatch_get_main_queue(), ^{
                [self consume:packet];
              });
          }
      }
      if (protocol) dispatch_async(dispatch_get_main_queue(), ^{
          if (!self->_stopped) [self finish:0];
      });
    });
}
#ifdef NATIVE_DESKTOP
- (void)applicationWillTerminate:(NSNotification *)note {
    [self cancelPulse];
    [desktop finish];
    [self releaseStage];
}
#endif
- (void)applicationDidFinishLaunching:(NSNotification *)note {
#ifdef NATIVE_DESKTOP
    desktop = [Desktop new];
    _file = [desktop prepare];
    _mode = @"preview";
    _motion.binding = @{};
    NSString *token = desktop.token;
#else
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
    check(Motion::validBinding(_motion.binding), "binding");
    _generation = [_motion.binding[@"presentation_generation"] integerValue];
    NSString *token = NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
#endif
    _session = NSUUID.UUID.UUIDString;
    if (protocol && hexID(token, 32)) {
        _desktop = [@"org.uaetheria.dev." stringByAppendingString:token];
#ifndef NATIVE_DESKTOP
        int status = notify_register_dispatch([_desktop stringByAppendingString:@".close"].UTF8String,
                                              &_closeToken, dispatch_get_main_queue(), ^(int unused) {
            if (!self->_stopped) [self finish:0];
        });
        check(status == NOTIFY_STATUS_OK, "desktop");
        status = notify_register_dispatch([_desktop stringByAppendingString:@".abort"].UTF8String,
                                           &_abortToken, dispatch_get_main_queue(), ^(int unused) {
            [self cancelPulse];
        });
        check(status == NOTIFY_STATUS_OK, "abort");
#endif
        [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(spaceChanged:)
                  name:NSWorkspaceActiveSpaceDidChangeNotification object:nil];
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
#ifndef NATIVE_DESKTOP
        if ([NSProcessInfo.processInfo.environment[@"AVATAR_PROJECTION_ONLY"] isEqual:@"1"]) {
            _window.ignoresMouseEvents = YES;
        } else
#endif
        {
            _window.acceptsMouseMovedEvents = YES;
            [_pointer addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect
                      options:NSTrackingActiveAlways | NSTrackingInVisibleRect | NSTrackingMouseMoved |
                              NSTrackingMouseEnteredAndExited owner:_pointer userInfo:nil]];
        }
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
#ifdef NATIVE_DESKTOP
    desktop.health = ^NSDictionary *{
        return @{
#ifdef PET_INSTRUMENTATION
                 @"taps":@(self->_taps),
#endif
                 @"frames":@(self->_seq), @"poolPeak":@(self->_engine ? self->_engine->pool.peak : 0),
                 @"desktop":@([self transparentDesktop]), @"visible":@([self visible]),
                 @"pid":@(getpid()), @"updated":@(NSProcessInfo.processInfo.systemUptime * 1000)};
    };
    desktop.cancel = ^{ [self cancelPulse]; };
    desktop.idle = ^BOOL{
        return self->_seq && [self visible] && self->_motion.attention.phase == Attention::idle &&
               !self->_stopped && !self->_paused;
    };
#ifdef AETHERIA_SIDE_DOCK
#ifdef AETHERIA_COMPANION
    desktop.retireCompanion = ^{
        // waitUntilExit pumps the run loop. Invalidate the render timer before
        // detaching the H slot, including on a credential setup relaunch.
        self->_stopped = YES;
        [self->_timer invalidate];
        [self->_skins detach];
        [HNativeStage retireSnapshots];
    };
    desktop.companionStage = ^NSDictionary *{
        HNativeStage *stage = self->_skins.stage;
        return @{@"H01":@(stage != nil),@"scene":@(stage.fullScene),
                 @"H9":@(stage.hasWork),@"H10":@(stage.hasHold),@"peak":@(stage.scenePeak)};
    };
#endif
    desktop.dockStage = ^(DockStageAction action) {
        BOOL reduced = NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
#ifdef AETHERIA_OPTIONAL_SKIN
        if (self->_skins.stage) {
#ifdef AETHERIA_H_SCENES
            HNativeStage *stage = self->_skins.stage;
            if (!stage.fullScene) return;
            if (action == DockStageRead) stage.focusReading = YES;
            if (action == DockStageEnd || action == DockStageComplete) stage.focusReading = NO;
            switch (action) {
                case DockStageRead:
                    stage.autoPausedReading = NO;
                    [stage selectScene:13];
                    break;
                case DockStagePage:
                    if (stage.focusReading && !reduced && !desktop.audio.reading && !self->_invitation &&
                        !stage.sceneEdge && stage.scenePose == 3 && !stage.hasReadingBookmark)
                        [stage selectScene:15];
                    break;
                case DockStageEnd:
                    stage.autoPausedReading = NO;
                    [stage selectScene:10];
                    break;
                case DockStageComplete:
                    stage.autoPausedReading = NO;
                    [stage selectScene:reduced ? 10 : 70];
                    break;
                case DockStageConversation:
                    if (stage.sceneEdge >= 10 && stage.sceneEdge <= 16) [stage selectScene:74];
                    else if (stage.canCloseBook || stage.sceneEdge == 3 ||
                             (stage.autoPausedReading && stage.hasReadingBookmark)) {
                        stage.autoPausedReading = YES;
                        [stage selectScene:17];
                    }
                    break;
                case DockStageResumeReading:
                    if (stage.autoPausedReading) {
                        stage.autoPausedReading = NO;
                        if (stage.canReopenBook || stage.sceneEdge == 4 || stage.hasReadingBookmark)
                            [stage selectScene:18];
                    }
                    break;
            }
#endif
            return;
        }
#endif
        auto &m = self->_motion;
        if (!m.stage.index && !m.floating.rig) return;
        if (action == DockStageEnd || action == DockStageComplete) {
            m.dockAction = Event::normal;
            m.dockClosing = m.dockBook || (self->_busy && m.dockCandidate == Event::closeBook);
            m.changed = true;
        }
        if (action != DockStageRead && (action != DockStageComplete || reduced)) return;
        if (!desktop.idle() || desktop.audio.reading || self->_invitation || m.invite != -1 ||
            m.waveRequested || m.stage.page >= 0 || m.stage.stride >= 0 || m.stage.arm >= 0 ||
            m.stage.workReply >= 0 || m.stage.greet || m.floating.clip || m.shown.salute >= 0 ||
            m.stage.hold > m.last || (m.floating.reaction && m.last < m.floating.tap + 1.05) ||
            self->_event.type != Input::none || [self->_pointer hasPendingInput]) return;
        m.dockAction = action == DockStageRead ? Event::closeBook : Event::wave;
        m.changed = true;
    };
#if defined(PET_INSTRUMENTATION) && defined(AETHERIA_H_SCENES)
    desktop.dockProbe = ^NSDictionary *{
        HNativeStage *stage = self->_skins.stage;
        if (!stage.fullScene) return nil;
        return @{@"edge":@(stage.sceneEdge), @"pose":@(stage.scenePose), @"face":@(stage.sceneFace),
                 @"page":@(stage.scenePage), @"peak":@(stage.scenePeak), @"frames":@(self->_seq),
                 @"bookmark":@(stage.hasReadingBookmark), @"restores":@(stage.readingRestores),
                 @"hasHold":@(stage.hasHold), @"holdingBook":@(stage.holdingBook),
                 @"canReopen":@(stage.canReopenBook),
                 @"autoPaused":@(stage.autoPausedReading)};
    };
#endif
#endif
    desktop.apply = ^(NSDictionary *binding, id packet) {
        // NSNumber compares true equal to 1. Reject malformed scopes before
        // comparing, and never clear sequence history on a malformed frame.
        if (binding && !Motion::validBinding(binding)) {
            [self consume:nil];
            return;
        }
        binding = binding ?: @{};
        if (![self->_motion.binding isEqual:binding]) {
            [self cancelPulse];
            self->_generation++;
#ifdef AETHERIA_OPTIONAL_SKIN
            [self->_skins.stage reset];
#endif
            [desktop.audio stop];
#ifdef AETHERIA_SIDE_DOCK
            [desktop projectDock:nil binding:nil];
#endif
            self->_motion.binding = binding;
            self->_motion.packet = nil;
            self->_motion.voicedCommand = self->_motion.candidateVoice = nil;
            [self->_motion.seen removeAllObjects];
            [self->_motion.retired removeAllObjects];
        }
        [self consume:packet];
    };
    _pointer.controls = desktop;
#ifdef AETHERIA_OPTIONAL_SKIN
    _skins = [OptionalSkin new];
#endif
    desktop.replaceStage = ^(NSString *path){
        [self cancelPulse];
        [self releaseStage];
        self->_file = path;
        self->_event = {};
        // Drop gestures and one-shot feedback from the old appearance.
        // Keep the binding, sequence fence and retired identities.
#ifdef AETHERIA_SIDE_DOCK
        self->_motion.dockAction = Event::normal;
        self->_motion.dockBook = self->_motion.dockClosing = false;
#endif
        self->_motion.pending = {};
        self->_motion.waveRequested = false;
        self->_motion.baseline = {};
#ifdef AETHERIA_OPTIONAL_SKIN
        if (!path && !self->_skins.stage) {
            [self->_window orderOut:nil];
            [desktop positionBadges];
            return;
        }
#endif
        self->_displayed = 0;
        self->_pulsing = NO;
        [self open];
        self->_motion.seedFeedback();
        [self->_window orderFrontRegardless];
        [desktop positionBadges];
    };
    desktop.layoutPet = ^(PetLayout layout){ [self fitDesktop:layout]; };
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(screenChanged:)
        name:NSApplicationDidChangeScreenParametersNotification object:nil];
    [desktop start:(NSPanel *)_window];
    _pointer.menu = desktop.menu;
#ifdef AETHERIA_OPTIONAL_SKIN
    void (^swap)(NSString *) = desktop.replaceStage;
    desktop.replaceStage = ^(NSString *path){
        [self->_skins detach];
#ifdef AETHERIA_H_CANDIDATE
        self->_skins.basePath = path;
        [self->_skins updateSelection];
#endif
        swap(path);
    };
    __weak Preview *weak = self;
    _skins.reload = ^{
        Preview *host = weak;
#ifdef AETHERIA_H_CANDIDATE
        if (!host) return;
        [host->_skins updateSelection];
        swap(host->_skins.chatOnly ? nil : host->_skins.basePath);
#else
        if (host) swap(host->_file);
#endif
    };
#ifdef AETHERIA_H_CANDIDATE
    _skins.basePath = _file;
#endif
    [_skins install:desktop.menu];
#ifdef AETHERIA_H_CANDIDATE
    if (_skins.deferredBase) return;
#endif
#endif
    if (!_file) return;
#endif
    [self open];
    if (_desktop) [_window orderFrontRegardless];
#ifdef NATIVE_DESKTOP
    [desktop positionBadges];
#endif
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
#ifdef AETHERIA_H_CANDIDATE
      if (!self->_engine || ![self visible]) return;
#endif
      if (!self->_started)
          [self finish:9];
    });
}
@end
#ifndef NATIVE_DESKTOP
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
#endif
int main(int argc, char **argv) {
#ifdef NATIVE_DESKTOP
    if (argc == 2 && !strcmp(argv[1],"--check-avatar")) @autoreleasepool {
        NSFileHandle *input = checkedStageInput();
        if (!input) return 8;
        Renderer r;
        r.dev = MTLCreateSystemDefaultDevice();
        if (!r.dev) return 8;
        r.load([NSString stringWithFormat:@"/dev/fd/%d",input.fileDescriptor]);
        // Check even lazy frames that are invisible on the first draw.
        for (NSString *name in r.pool.images) @autoreleasepool {
            StagePool::decode(r.pool.file,r.pool.start,r.pool.images[name]);
        }
        r.setup([NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"Audit.metal"]);
        // Validate the entire clip library and both local donors before
        // replacing a working signed snapshot, even when idle renders fine.
        auto probe = [&](Pose p) {
            check(r.pose(p,false),"stage preflight");
            auto test=r.encode(false,false);
            [test commit];
            [test waitUntilCompleted];
            unsigned *bits=(unsigned *)r.status.contents;
            check(test.status==MTLCommandBufferStatusCompleted && !bits[0] && bits[1]==r.expectedMask,
                  "stage coverage");
        };
        if (r.pool.file) {
            for (double direction:{-1.,1.}) for (double blink:{0.,.5,1.})
                probe({.g=direction,.blink=blink,.dy=-direction,.open=.5});
        }
        if (r.pool.insets) {
            for (int i=0;i<48;i++) @autoreleasepool {
                Pose p;
                p.salute=i;
                if (r.pool.floating) p.fin=i%32;
                else { p.work=true; p.face=8; }
                probe(p);
            }
        }
        if (r.pool.floating) {
            for (NSString *key in r.pool.images) @autoreleasepool {
                if (!floatDetail(r.pool.floating,key)) probe({.frameKey=key});
            }
            NSArray *faces=r.pool.floating[@"faces"];
            for (int i=1;i<faces.count;i++) if (FaceBinding::atlas(r.pool.floating,i)) {
                for (double blink:{0.,.5,1.}) @autoreleasepool {
                    probe({.g=1,.face=i,.blink=blink,.dy=-1});
                    probe({.g=-1,.face=i,.blink=blink,.dy=1,.articulating=true,.lips={0,1}});
                }
            }
            probe({.blink=1,.open=1});
            if (r.pool.floating[@"portrait"]) for (unsigned i=0;i<7;++i) {
                Pose test;
                test.blink=i/6.;
                test.lips={};
                test.lips[i]=1;
                probe(test);
            }
        }
        if (!r.pose({},false)) return 8;
        auto cmd = r.encode(true,false);
        [cmd commit];
        [cmd waitUntilCompleted];
        unsigned *status = (unsigned *)r.status.contents;
        return cmd.status==MTLCommandBufferStatusCompleted && !status[0] && status[1]==r.expectedMask ? 0 : 8;
    }
    protocol = true;
#else
    protocol = argc == 3;
#endif
    @autoreleasepool {
#ifndef NATIVE_DESKTOP
        if (argc == 3 && !strcmp(argv[1], "--verify")) {
            verify(@(argv[2]), NSProcessInfo.processInfo.arguments[0].stringByDeletingLastPathComponent);
            return 0;
        }
#endif
        record(@"launch");
        auto app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Preview *delegate = [Preview new];
        app.delegate = delegate;
        [app run];
    }
}
