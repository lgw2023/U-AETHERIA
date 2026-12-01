#import "WorkshopPlayer.h"
#import "PortraitView.h"
#import "../apple/Spike.h"
#import <ImageIO/ImageIO.h>
#import <CommonCrypto/CommonDigest.h>

typedef void (^ClipCompletion)(BOOL finished);

@implementation WorkshopImages {
    NSDictionary *_options;
    NSMutableDictionary<NSString *, NSImage *> *_images;
    NSArray<NSImage *> *_expressions;
}
- (instancetype)initWithOptions:(NSDictionary *)options {
    if ((self = [super init])) {
        _options = options;
        _images = [NSMutableDictionary new];
    }
    return self;
}
- (NSUInteger)sourceCount { @synchronized (self) { return _images.count; } }
- (NSUInteger)expressionCount { @synchronized (self) { return _expressions.count; } }

// Render derived frames in the source RGB profile. A deferred AppKit drawing
// image can adopt the display profile when it first rasterizes on a different Mac.
static NSImage *placedFrame(NSImage *source, BOOL mirror, CGFloat drop) {
    CGImageRef original = [source CGImageForProposedRect:NULL context:nil hints:nil];
    if (!original) return nil;
    size_t width = CGImageGetWidth(original), height = CGImageGetHeight(original);
    CGColorSpaceRef space = CGImageGetColorSpace(original);
    CGColorSpaceRef rgb = space && CGColorSpaceGetModel(space) == kCGColorSpaceModelRGB
        ? CGColorSpaceRetain(space) : CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(NULL, width, height, 8, 0, rgb, kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(rgb);
    if (!ctx) return nil;
    CGContextTranslateCTM(ctx, mirror ? width : 0, -round(drop * height));
    CGContextScaleCTM(ctx, mirror ? -1 : 1, 1);
    CGContextSetInterpolationQuality(ctx, kCGInterpolationNone);
    CGContextDrawImage(ctx, CGRectMake(0, 0, width, height), original);
    CGImageRef result = CGBitmapContextCreateImage(ctx);
    CGContextRelease(ctx);
    if (!result) return nil;
    NSImage *image = [[NSImage alloc] initWithCGImage:result size:source.size];
    CGImageRelease(result);
    return image;
}

- (NSImage *)frame:(NSString *)route mirror:(BOOL)mirror {
    NSString *key = mirror ? [@"mirror/" stringByAppendingString:route] : route;
    NSImage *image;
    @synchronized (self) { image = _images[key]; }
    if (image)
        return image;
    if (mirror) {
        image = placedFrame([self frame:route mirror:NO], YES, 0);
    } else {
        NSData *data = loadAsset(route);
        CGImageSourceRef source = data ? CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL) : NULL;
        CGImageRef cg = source ? CGImageSourceCreateImageAtIndex(source, 0,
            (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCacheImmediately:@YES}) : NULL;
        if (cg) {
            image = [[NSImage alloc] initWithCGImage:cg size:NSMakeSize(CGImageGetWidth(cg), CGImageGetHeight(cg))];
            CGImageRelease(cg);
        }
        if (source) CFRelease(source);
        CGFloat drop = [_options[@"frame_drop_fraction"][route] doubleValue];
        if (drop > 0) image = placedFrame(image, NO, drop);
    }
    if (image) {
        @synchronized (self) { _images[key] = image; }
    }
    return image;
}

- (NSArray<NSImage *> *)expressionImages {
    @synchronized (self) { if (_expressions) return _expressions; }
    NSImage *sheet = [self frame:@"workshop/expressions" mirror:NO];
    CGImageRef board = [sheet CGImageForProposedRect:NULL context:nil hints:nil];
    if (!board)
        return nil;
    // The pinned 4000px boards have eight 500px columns with captions above and below.
    size_t height = CGImageGetHeight(board);
    if (CGImageGetWidth(board) != 4000 || height <= 128) {
        @synchronized (self) {
            if (_images[@"workshop/expressions"] == sheet) [_images removeObjectForKey:@"workshop/expressions"];
        }
        return nil;
    }
    NSMutableArray *images = [NSMutableArray arrayWithCapacity:8];
    for (NSUInteger column = 0; column < 8; column++) {
        CGRect rect = CGRectMake(column * 500 + 30, 86, 440, height - 126);
        NSArray *cropSpec = _options[@"expression_crop"];
        if (cropSpec.count == 4 && height == 665)
            rect = CGRectMake(column * 500 + [cropSpec[0] doubleValue], [cropSpec[1] doubleValue],
                              [cropSpec[2] doubleValue], [cropSpec[3] doubleValue]);
        CGImageRef crop = CGImageCreateWithImageInRect(board, rect);
        if (!crop)
            return nil;
        [images addObject:[[NSImage alloc] initWithCGImage:crop size:rect.size]];
        CGImageRelease(crop);
    }
    @synchronized (self) {
        if (!_expressions) _expressions = [images copy];
        return _expressions;
    }
}

- (NSImage *)expression:(NSString *)name {
    NSArray *names = _options[@"expressions"];
    if (![names containsObject:name]) return nil;
    NSUInteger column = [names indexOfObject:name];
    NSArray *images = [self expressionImages];
    return column < images.count ? images[column] : nil;
}
- (NSArray<NSImage *> *)framesForClip:(NSDictionary *)clip operation:(NSOperation *)operation {
    NSMutableArray *frames = [NSMutableArray new];
    for (NSString *route in clip[@"frames"]) {
        if (operation.cancelled) return nil;
        NSImage *image = [self frame:route mirror:[clip[@"mirror"] boolValue]];
        if (!image) return nil;
        [frames addObject:image];
    }
    return frames;
}
@end

@implementation WorkshopPlayer {
    NSImageView *_view;
    NSImage *_idle;
    NSDictionary *_options;
    WorkshopImages *_art;
    NSArray<NSImage *> *_frames;
    NSArray<NSNumber *> *_durations;
    NSTimer *_timer;
    ClipCompletion _clipEnded;
    BOOL (^_valid)(void);
    void (^_assigned)(NSUInteger);
    double _nextPreparedFrameMs;
    NSString *_selection;
    NSUInteger _index;
#ifdef PET_INSTRUMENTATION
    NSMutableArray<NSDictionary *> *_trace;
    NSUInteger _traceSequence, _playbackID, _dropped;
    NSArray<NSString *> *_frameKeys;
    NSString *_imageKey;
    BOOL _mirror;
    NSString *_captureDirectory;
#endif
}

- (instancetype)initWithView:(NSImageView *)view options:(NSDictionary *)options {
    if ((self = [super init])) {
        _view = view;
        _idle = view.image;
        _options = options;
        _art = [[WorkshopImages alloc] initWithOptions:options];
        _selection = @"待机";
#ifdef PET_INSTRUMENTATION
        _trace = [NSMutableArray new];
        _imageKey = @"portrait";
        _captureDirectory = NSProcessInfo.processInfo.environment[@"AETHERIA_WORKSHOP_CAPTURE"];
#endif
    }
    return self;
}

- (void)dealloc {
    [_timer invalidate];
}

- (ClipCompletion)stopPlayback {
    // Detach the callback before any cleanup or user code can re-enter this player.
    ClipCompletion ended = _clipEnded;
    _clipEnded = nil;
    _valid = nil;
    _assigned = nil;
#ifdef PET_INSTRUMENTATION
    if (_timer)
        [self recordEvent:@"cancel" imageKey:nil];
#endif
    [_timer invalidate];
    _timer = nil;
    _frames = nil;
    _durations = nil;
    _index = 0;
#ifdef PET_INSTRUMENTATION
    _frameKeys = nil;
#endif
    return ended;
}

- (void)assignIdle {
    _selection = @"待机";
    _view.image = _idle;
#ifdef PET_INSTRUMENTATION
    ++_playbackID;
    [self recordEvent:@"static" imageKey:@"portrait"];
#endif
}

- (void)interruptPlayback {
    ClipCompletion ended = [self stopPlayback];
    if (ended) {
        // Automatic receipts have always observed the idle image at interruption.
        // Manual selections have no callback and replace the image directly.
        [self assignIdle];
        ended(NO);
    }
}

- (void)reset {
    ClipCompletion ended = [self stopPlayback];
    [self assignIdle];
    if (ended)
        ended(NO);
}

- (void)cancelMotion {
    if (_timer)
        [self reset];
}

- (void)showFrame {
    _view.image = _frames[_index];
    if (_assigned) _assigned(_index);
#ifdef PET_INSTRUMENTATION
    NSString *key = _frameKeys[_index];
    [self recordEvent:@"frame" imageKey:(_mirror ? [@"mirror/" stringByAppendingString:key] : key)];
#endif
    NSTimeInterval seconds = _durations[_index].doubleValue / 1000.;
    if (_assigned) {
        // Anchor the prepared clip to one monotonic timeline despite IPC/decoder scheduling jitter.
        // Keep the full final hold, and re-anchor after a stall rather than racing through poses.
        double now = nowMs();
        if (_index == 0 || _index + 1 == _frames.count || now - _nextPreparedFrameMs > 40)
            _nextPreparedFrameMs = now;
        _nextPreparedFrameMs += _durations[_index].doubleValue;
        seconds = MAX(0.001, (_nextPreparedFrameMs - now) / 1000.);
    }
    if (!seconds)
        return;
    __weak WorkshopPlayer *weak = self;
    _timer = [NSTimer timerWithTimeInterval:seconds repeats:NO block:^(NSTimer *timer) {
        WorkshopPlayer *player = weak;
        if (!player || player->_timer != timer)
            return;
        if (player->_valid && !player->_valid()) { [player reset]; return; }
        player->_timer = nil;
        if (++player->_index == player->_frames.count) {
            ClipCompletion ended = [player stopPlayback];
            player->_selection = @"待机";
            player->_view.image = player->_idle;
#ifdef PET_INSTRUMENTATION
            // Finish the original playback before its receipt selects a new static pose.
            [player recordEvent:@"complete" imageKey:@"portrait"];
#endif
            if (ended)
                ended(YES);
        } else
            [player showFrame];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
}

- (BOOL)select:(NSString *)command motionAllowed:(BOOL)allowed {
    if ([command isEqual:@"待机"]) {
        [self reset];
        return YES;
    }
    NSArray *names = _options[@"expressions"];
    NSUInteger column = [names indexOfObject:command];
    if (names.count && column != NSNotFound) {
        NSImage *image = [_art expression:command];
        if (!image)
            return NO;
        [self interruptPlayback];
        _view.image = image;
        _selection = command;
#ifdef PET_INSTRUMENTATION
        ++_playbackID;
        [self recordEvent:@"static" imageKey:[NSString stringWithFormat:@"expression/%lu", (unsigned long)column]];
#endif
        return YES;
    }
    for (NSDictionary *clip in _options[@"clips"]) {
        if (![clip[@"name"] isEqual:command])
            continue;
        NSArray *times = clip[@"ms"];
        if (!allowed && [times.firstObject integerValue] > 0)
            return NO;
        NSArray *frames = [_art framesForClip:clip operation:nil];
        if (!frames) return NO;
        [self interruptPlayback];
        _selection = command;
        _frames = frames;
        _durations = times;
#ifdef PET_INSTRUMENTATION
        ++_playbackID;
        _frameKeys = clip[@"frames"];
        _mirror = [clip[@"mirror"] boolValue];
#endif
        [self showFrame];
        return YES;
    }
    return NO;
}

- (void)playFrames:(NSArray<NSImage *> *)frames routes:(NSArray<NSString *> *)routes
         durations:(NSArray<NSNumber *> *)durations valid:(BOOL (^)(void))valid
          assigned:(void (^)(NSUInteger))assigned ended:(ClipCompletion)ended {
    [self interruptPlayback];
    if (!frames.count || frames.count != routes.count || frames.count != durations.count || !valid()) {
        ended(NO);
        return;
    }
    _selection = _options[@"title"];
    _frames = frames;
    _durations = durations;
    _valid = [valid copy];
    _assigned = [assigned copy];
    _clipEnded = [ended copy];
#ifdef PET_INSTRUMENTATION
    ++_playbackID;
    _frameKeys = routes;
    _mirror = NO;
#endif
    [self showFrame];
}

- (void)presentState:(NSString *)state animateThinking:(BOOL)animate expressions:(BOOL)expressions
             receipt:(void (^)(NSArray<NSString *> *))receipt {
    _idleDrawn = NO;
    receipt(@[@"accepted"]);
    NSDictionary *poses = @{@"idle": @"待机", @"unavailable": @"待机", @"attentive": @"平静",
                            @"thinking": @"认真", @"speaking": @"自然微笑"};
    NSString *pose = poses[state];
    if (pose && !expressions) pose = @"待机";
    NSArray *started = @[@"accepted", @"started"];
    NSArray *visible = [started arrayByAddingObject:@"visual_committed"];
    NSArray *done = [visible arrayByAddingObject:@"completed"];
    NSArray *failed = [started arrayByAddingObject:@"failed"];
    receipt(started);
    // Only a newly observed attentive -> thinking transition may start a clip.
    if (animate && [state isEqual:@"thinking"] && [self select:@"工作" motionAllowed:YES]) {
        [_view displayIfNeeded];
        receipt(visible);
        __weak WorkshopPlayer *weak = self;
        _clipEnded = ^(BOOL finished) {
            if (!finished) {
                receipt([visible arrayByAddingObject:@"interrupted"]);
                return;
            }
            WorkshopPlayer *player = weak;
            if (!player) return;
            BOOL restored = [player select:pose motionAllowed:NO];
            [player->_view displayIfNeeded];
            receipt(restored ? done : [visible arrayByAddingObject:@"failed"]);
        };
        return;
    }
    if (pose && [self select:pose motionAllowed:NO] && _view.image) {
        if ([state isEqual:@"idle"] && [_view respondsToSelector:@selector(displayForReceipt)]) {
            PortraitView *portrait = (PortraitView *)_view;
            if (!portrait.didDraw) {
                [portrait displayForReceipt];
                _idleDrawn = portrait.lastVisibleDrawMs > 0;
            }
        } else [_view displayIfNeeded];
        receipt(visible);
        receipt(done);
    } else {
        [self reset];
        receipt(failed);
    }
}

NSString *workshopImageDigest(NSImage *source) {
    CGImageRef image = [source CGImageForProposedRect:NULL context:nil hints:nil];
    if (!image) return nil;
    unsigned char pixels[32 * 32 * 4] = {};
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(pixels, 32, 32, 8, 128, space, kCGImageAlphaPremultipliedLast);
    CGColorSpaceRelease(space);
    if (!ctx) return nil;
    CGContextDrawImage(ctx, CGRectMake(0, 0, 32, 32), image);
    CGContextRelease(ctx);
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(pixels, sizeof(pixels), digest);
    NSMutableString *hex = [NSMutableString new];
    for (unsigned char byte : digest) [hex appendFormat:@"%02x", byte];
    return hex;
}

- (NSString *)imageDigest { return workshopImageDigest(_view.image); }

- (void)addMenusTo:(NSMenu *)menu target:(id)target action:(SEL)action motionAllowed:(BOOL)allowed {
    NSArray *clips = _options[@"clips"];
    NSArray *expressions = _options[@"expressions"];
    for (NSString *title in @[@"角色动作", @"角色表情"]) {
        BOOL motion = [title isEqual:@"角色动作"];
        NSArray *names = motion ? [clips valueForKey:@"name"] : expressions;
        if (!names.count)
            continue;
        NSMenuItem *parent = [menu addItemWithTitle:title action:nil keyEquivalent:@""];
        NSMenu *sub = [[NSMenu alloc] initWithTitle:title];
        sub.autoenablesItems = NO;
        parent.submenu = sub;
        for (NSString *name in [@[@"待机"] arrayByAddingObjectsFromArray:names]) {
            NSMenuItem *item = [sub addItemWithTitle:name action:action keyEquivalent:@""];
            item.target = target;
            item.representedObject = [@"workshop/" stringByAppendingString:name];
            item.enabled = !motion || allowed || [name isEqual:@"待机"] || [name isEqual:@"等待确认"];
            item.state = [_selection isEqual:name] ? NSControlStateValueOn : NSControlStateValueOff;
        }
    }
}

- (NSImage *)staticExpression:(NSString *)name { return [_art expression:name]; }
- (NSImage *)smileImage { return [_art expression:@"自然微笑"]; }

- (NSDictionary *)state {
    return @{@"selection": _selection, @"frame": @(_index), @"playing": @(_timer != nil)};
}

#ifdef PET_INSTRUMENTATION
- (NSUInteger)traceSequence { return _traceSequence; }

// An opt-in visual review run exports only this renderer's portrait view. Timed
// acceptance and residency leave capture disabled so PNG encoding cannot skew playback.
- (NSString *)captureView {
    if (!_view.window || NSIsEmptyRect(_view.bounds)) return nil;
    NSBitmapImageRep *bitmap = [_view bitmapImageRepForCachingDisplayInRect:_view.bounds];
    if (!bitmap) return nil;
    [_view cacheDisplayInRect:_view.bounds toBitmapImageRep:bitmap];
    NSString *name = [NSString stringWithFormat:@"%d-%lu.png", NSProcessInfo.processInfo.processIdentifier,
                      (unsigned long)_traceSequence];
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    if (![png writeToFile:[_captureDirectory stringByAppendingPathComponent:name] atomically:YES]) return nil;
    // Request the other density explicitly in a private bitmap. The real window
    // stays on its existing display and backing scale.
    NSInteger scale = _view.window.backingScaleFactor == 1 ? 2 : 1;
    NSSize size = _view.bounds.size;
    NSBitmapImageRep *scaled = [[NSBitmapImageRep alloc]
        initWithBitmapDataPlanes:NULL pixelsWide:lround(size.width * scale) pixelsHigh:lround(size.height * scale)
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace
        bytesPerRow:0 bitsPerPixel:0];
    if (!scaled) return nil;
    scaled.size = size;
    [_view cacheDisplayInRect:_view.bounds toBitmapImageRep:scaled];
    NSString *alt = [[name stringByDeletingPathExtension] stringByAppendingFormat:@"-offscreen-%ldx.png", (long)scale];
    NSData *other = [scaled representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    if (![other writeToFile:[_captureDirectory stringByAppendingPathComponent:alt] atomically:YES]) return nil;
    return name;
}

- (void)recordEvent:(NSString *)event imageKey:(NSString *)key {
    if (key)
        _imageKey = key;
    if (_trace.count == 256) {
        [_trace removeObjectAtIndex:0];
        ++_dropped;
    }
    ++_traceSequence;
    NSMutableDictionary *row = [@{@"seq": @(_traceSequence), @"playback_id": @(_playbackID),
                       @"at_ms": @(nowMs()), @"event": event, @"selection": _selection,
                       @"frame": @(_index), @"image_key": _imageKey} mutableCopy];
    if (_captureDirectory.length) row[@"capture"] = [self captureView];
    [_trace addObject:row];
}

- (NSDictionary *)drainTrace {
    NSDictionary *snapshot = @{@"events": [_trace copy], @"capacity": @256, @"dropped": @(_dropped),
                               @"captured_at_ms": @(nowMs()), @"state": [self state],
                               @"cached_images": @(_art.sourceCount), @"expression_images": @(_art.expressionCount),
                               @"active_timers": @(_timer != nil)};
    [_trace removeAllObjects];
    _dropped = 0;
    return snapshot;
}
#endif
@end
