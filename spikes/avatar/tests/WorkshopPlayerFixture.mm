#import "../pet/WorkshopPlayer.h"
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>
#include <cmath>
#include <cstdio>

// This fixture exercises the real AppKit player with generated in-memory pixels.
// It never opens a desktop window, loads character artwork, or connects to Core.
static NSMutableDictionary<NSString *, NSData *> *assets;
static NSMutableDictionary<NSString *, NSNumber *> *loads;
static NSMutableArray<NSDictionary *> *results;

double nowMs(void) { return CACurrentMediaTime() * 1000.; }

@interface FixtureImageView : NSImageView
@property(nonatomic) NSUInteger assignmentCount;
@property(nonatomic) NSUInteger idleAssignments;
@property(nonatomic, strong) NSImage *idleForAudit;
@end

@implementation FixtureImageView
- (void)setImage:(NSImage *)image {
    [super setImage:image];
    if (image) {
        ++_assignmentCount;
        if (image == _idleForAudit)
            ++_idleAssignments;
    }
}
@end

NSData *loadAsset(NSString *path) {
    loads[path] = @([loads[path] unsignedIntegerValue] + 1);
    return assets[path];
}

static void check(BOOL ok, NSString *message) {
    if (!ok)
        @throw [NSException exceptionWithName:@"WorkshopFixtureFailure" reason:message userInfo:nil];
}

static void spin(double seconds) {
    double end = NSProcessInfo.processInfo.systemUptime + seconds;
    while (NSProcessInfo.processInfo.systemUptime < end) {
        @autoreleasepool {
            if (![NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode
                                    beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.005]])
                [NSThread sleepForTimeInterval:0.001];
        }
    }
}

static NSData *pattern(NSUInteger width, NSUInteger height, NSUInteger seed) {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
        initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:height bitsPerSample:8
        samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
        bytesPerRow:width * 4 bitsPerPixel:32];
    unsigned char *p = rep.bitmapData;
    for (NSUInteger y = 0; y < height; y++) {
        for (NSUInteger x = 0; x < width; x++) {
            NSUInteger i = (y * width + x) * 4;
            p[i] = (x * 17 + y * 3 + seed * 23) % 256;
            p[i + 1] = (x * 5 + y * 19 + seed * 7) % 256;
            p[i + 2] = (x / 500 * 31 + seed * 43 + 7) % 256;
            p[i + 3] = 255;
        }
    }
    NSData *data = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    check(data != nil, @"Synthetic PNG encoding failed");
    return data;
}

static NSBitmapImageRep *pixels(NSImage *image) {
    CGImageRef cg = [image CGImageForProposedRect:NULL context:nil hints:nil];
    check(cg != nil, @"NSImage did not render a CGImage");
    return [[NSBitmapImageRep alloc] initWithCGImage:cg];
}

static void samePixel(NSBitmapImageRep *a, NSInteger ax, NSInteger ay,
                      NSBitmapImageRep *b, NSInteger bx, NSInteger by) {
    NSColor *ca = [[a colorAtX:ax y:ay] colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
    NSColor *cb = [[b colorAtX:bx y:by] colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
    check(ca && cb && std::abs(ca.redComponent - cb.redComponent) < 0.012 &&
          std::abs(ca.greenComponent - cb.greenComponent) < 0.012 &&
          std::abs(ca.blueComponent - cb.blueComponent) < 0.012 &&
          std::abs(ca.alphaComponent - cb.alphaComponent) < 0.012,
          [NSString stringWithFormat:@"Pixel mismatch at (%ld,%ld) and (%ld,%ld): %@ vs %@", ax, ay, bx, by, ca, cb]);
}

static NSDictionary *options(void) {
    return @{
        @"expressions": @[@"自然微笑", @"平静", @"惊讶", @"害羞", @"鼓腮", @"闭眼轻笑", @"认真", @"委屈"],
        @"clips": @[
            @{@"name": @"休闲", @"frames": @[@"eat/0", @"eat/1", @"eat/2", @"eat/3"],
              @"ms": @[@370, @360, @360, @3420], @"mirror": @NO},
            @{@"name": @"向右行走", @"frames": @[@"side"], @"ms": @[@0], @"mirror": @NO},
            @{@"name": @"向左行走", @"frames": @[@"side"], @"ms": @[@0], @"mirror": @YES},
            @{@"name": @"等待确认", @"frames": @[@"wait"], @"ms": @[@0], @"mirror": @NO},
            @{@"name": @"工作", @"frames": @[@"work/0", @"work/1", @"work/2"],
              @"ms": @[@360, @360, @360], @"mirror": @NO},
            @{@"name": @"缺失素材", @"frames": @[@"missing"], @"ms": @[@100], @"mirror": @NO}
        ]
    };
}

static NSImageView *view(void) {
    FixtureImageView *v = [[FixtureImageView alloc] initWithFrame:NSMakeRect(0, 0, 186, 248)];
    v.imageScaling = NSImageScaleProportionallyUpOrDown;
    v.image = [[NSImage alloc] initWithData:assets[@"idle"]];
    v.idleForAudit = v.image;
    return v;
}

static void selected(WorkshopPlayer *player, NSString *name, BOOL playing, BOOL allowed) {
    check([player select:name motionAllowed:allowed], [@"Selection failed: " stringByAppendingString:name]);
    check([[player state] isEqual:@{@"selection": name, @"frame": @0, @"playing": @(playing)}],
          [@"Wrong selection state: " stringByAppendingString:name]);
}

static void passed(NSString *name, NSDictionary *details) {
    NSMutableDictionary *row = [details mutableCopy];
    row[@"name"] = name;
    row[@"passed"] = @YES;
    [results addObject:row];
}

static void timing(void) {
    NSImageView *v = view();
    NSImage *idle = v.image;
    WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:v options:options()];
    selected(player, @"休闲", YES, YES);
    double deadline = NSProcessInfo.processInfo.systemUptime + 6;
    while ([[player state][@"playing"] boolValue] && NSProcessInfo.processInfo.systemUptime < deadline)
        spin(0.01);
    NSDictionary *trace = [player drainTrace];
    NSArray *events = trace[@"events"];
    check([trace[@"dropped"] integerValue] == 0 && events.count == 5, @"Eating trace lost or added frames");
    double start = [events[0][@"at_ms"] doubleValue];
    NSArray *expected = @[@0, @370, @730, @1090, @4510];
    NSMutableArray *observed = [NSMutableArray new];
    id playback = events[0][@"playback_id"];
    for (NSUInteger i = 0; i < events.count; i++) {
        NSDictionary *event = events[i];
        double elapsed = [event[@"at_ms"] doubleValue] - start;
        double tolerance = i == 4 ? 350 : 220;
        check(std::abs(elapsed - [expected[i] doubleValue]) <= tolerance,
              [NSString stringWithFormat:@"Frame %lu timing %.2f ms differs from %@ ms", i, elapsed, expected[i]]);
        check([event[@"playback_id"] isEqual:playback], @"Eating playback ID changed mid-clip");
        check([event[@"event"] isEqual:i == 4 ? @"complete" : @"frame"], @"Unexpected eating event");
        if (i < 4) {
            check([event[@"frame"] unsignedIntegerValue] == i, @"Eating frame order changed");
            check([event[@"image_key"] isEqual:[NSString stringWithFormat:@"eat/%lu", i]], @"Eating source frame changed");
        }
        [observed addObject:@(elapsed)];
    }
    check(v.image == idle && [[player state][@"selection"] isEqual:@"待机"] &&
          [trace[@"active_timers"] integerValue] == 0, @"Eating did not return to idle and retire its timer");
    passed(@"eating_four_frames_and_idle", @{@"expected_ms": expected, @"observed_ms": observed, @"trace": trace});
}

static void cancellation(void) {
    NSMutableArray<WorkshopPlayer *> *players = [NSMutableArray new];
    NSMutableArray<NSImageView *> *views = [NSMutableArray new];
    NSMutableArray<NSImage *> *expectedImages = [NSMutableArray new];
    NSArray *targets = @[@"惊讶", @"等待确认", @"待机", @"工作"];
    for (NSString *target in targets) {
        NSImageView *v = view();
        WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:v options:options()];
        selected(player, @"休闲", YES, YES);
        if ([target isEqual:@"待机"])
            [player cancelMotion];
        else
            selected(player, target, [target isEqual:@"工作"], YES);
        [players addObject:player];
        [views addObject:v];
        [expectedImages addObject:[target isEqual:@"工作"] ? ((FixtureImageView *)v).idleForAudit : v.image];
    }
    // Wait beyond the abandoned eating clips' complete 4510 ms duration.
    spin(4.7);
    for (NSUInteger i = 0; i < players.count; i++) {
        NSDictionary *trace = [players[i] drainTrace];
        NSArray *events = trace[@"events"];
        check([trace[@"dropped"] integerValue] == 0 && events.count >= 2, @"Incomplete cancellation evidence");
        id original = events[0][@"playback_id"];
        NSUInteger frames = 0, cancels = 0;
        for (NSDictionary *event in events) {
            if (![event[@"playback_id"] isEqual:original])
                continue;
            frames += [event[@"event"] isEqual:@"frame"];
            cancels += [event[@"event"] isEqual:@"cancel"];
            check(![event[@"event"] isEqual:@"complete"], @"Cancelled clip completed over the new selection");
        }
        check(frames == 1 && cancels == 1 && [trace[@"active_timers"] integerValue] == 0,
              @"A cancelled timer advanced or remained active");
        BOOL work = [targets[i] isEqual:@"工作"];
        NSString *finalSelection = work ? @"待机" : targets[i];
        check(views[i].image == expectedImages[i] && [[players[i] state][@"selection"] isEqual:finalSelection],
              @"Old playback overwrote the replacement image");
        FixtureImageView *v = (FixtureImageView *)views[i];
        check(v.assignmentCount == (work ? 6 : 3) && v.idleAssignments == (i >= 2 ? 1 : 0),
              @"Replacement assigned an unwanted intermediate idle image");
        if (work) {
            NSMutableArray *workEvents = [NSMutableArray new];
            for (NSDictionary *event in events)
                if (![event[@"playback_id"] isEqual:original])
                    [workEvents addObject:event];
            check(workEvents.count == 4, @"Work replacement did not produce three frames and completion");
            double start = [workEvents[0][@"at_ms"] doubleValue];
            id playback = workEvents[0][@"playback_id"];
            for (NSUInteger n = 0; n < workEvents.count; n++) {
                NSDictionary *event = workEvents[n];
                check([event[@"playback_id"] isEqual:playback] &&
                      [event[@"event"] isEqual:n == 3 ? @"complete" : @"frame"], @"Work playback identity/order changed");
                if (n < 3)
                    check([event[@"frame"] unsignedIntegerValue] == n &&
                          [event[@"image_key"] isEqual:[NSString stringWithFormat:@"work/%lu", n]], @"Work source sequence changed");
                check(std::abs([event[@"at_ms"] doubleValue] - start - n * 360) <= 220,
                      @"Work replacement timing changed");
            }
        }
    }
    passed(@"cancel_and_replace_without_stale_frames", @{@"selections": targets, @"observation_ms": @4700});
}

static void expressionsAndMirror(WorkshopPlayer *player, NSImageView *v) {
    NSImage *sheet = [[NSImage alloc] initWithData:assets[@"workshop/expressions"]];
    NSBitmapImageRep *board = pixels(sheet);
    NSArray *names = options()[@"expressions"];
    for (NSUInteger column = 0; column < names.count; column++) {
        selected(player, names[column], NO, NO);
        NSBitmapImageRep *crop = pixels(v.image);
        check(crop.pixelsWide == 440 && crop.pixelsHigh == 539, @"Expression crop dimensions changed");
        for (NSArray *point in @[@[@0, @0], @[@439, @0], @[@0, @538], @[@439, @538], @[@219, @269]]) {
            NSInteger x = [point[0] integerValue], y = [point[1] integerValue];
            samePixel(crop, x, y, board, column * 500 + 30 + x, 86 + y);
        }
    }
    selected(player, @"向右行走", NO, YES);
    NSBitmapImageRep *right = pixels(v.image);
    selected(player, @"向左行走", NO, YES);
    NSBitmapImageRep *left = pixels(v.image);
    check(left.pixelsWide == right.pixelsWide && left.pixelsHigh == right.pixelsHigh, @"Mirroring changed dimensions");
    for (NSArray *point in @[@[@5, @7], @[@16, @11], @[@45, @52], @[@58, @32]]) {
        NSInteger x = [point[0] integerValue], y = [point[1] integerValue];
        samePixel(left, x, y, right, right.pixelsWide - 1 - x, y);
    }
    passed(@"eight_expression_crops_and_horizontal_mirror", @{@"expression_count": @8, @"crop_pixels": @[@440, @539]});
}

static void deepSeekPlacement(void) {
    NSMutableDictionary *spec = [options() mutableCopy];
    spec[@"frame_drop_fraction"] = @{@"wait": @(20.0/256)};
    spec[@"expression_crop"] = @[@16, @82, @468, @552];
    NSImageView *v = view();
    WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:v options:spec];
    selected(player, @"等待确认", NO, NO);
    NSBitmapImageRep *source = pixels([[NSImage alloc] initWithData:assets[@"wait"]]);
    NSBitmapImageRep *placed = pixels(v.image);
    check(placed.pixelsWide == 64 && placed.pixelsHigh == 64, @"Anchor correction changed canvas");
    check([placed colorAtX:32 y:4].alphaComponent == 0, @"Expected cleared top after anchor correction");
    samePixel(placed, 32, 5, source, 32, 0);
    samePixel(placed, 32, 63, source, 32, 58);
    NSBitmapImageRep *board = pixels([[NSImage alloc] initWithData:assets[@"workshop/expressions"]]);
    for (NSUInteger i = 0; i < 8; ++i) {
        selected(player, spec[@"expressions"][i], NO, NO);
        NSBitmapImageRep *crop = pixels(v.image);
        check(crop.pixelsWide == 468 && crop.pixelsHigh == 552, @"DeepSeek expression dimensions changed");
        samePixel(crop, 0, 0, board, i*500+16, 82);
        samePixel(crop, 467, 551, board, i*500+483, 633);
    }
    passed(@"deepseek_anchor_and_board", @{@"fixture_drop_px": @5, @"crop_pixels": @[@468, @552]});
}

static void staticAndFailure(WorkshopPlayer *player, NSImageView *v) {
    selected(player, @"惊讶", NO, NO);
    NSImage *image = v.image;
    check(![player select:@"休闲" motionAllowed:NO], @"Reduced motion allowed animation");
    check(![player select:@"缺失素材" motionAllowed:YES], @"Missing image was accepted");
    check(![player select:@"未知动作" motionAllowed:YES], @"Unknown selection was accepted");
    check(v.image == image && [[player state][@"selection"] isEqual:@"惊讶"], @"Rejected selection changed the last good image");
    [player cancelMotion];
    check(v.image == image, @"Cancelling motion erased a static expression");
    selected(player, @"等待确认", NO, NO);
    image = v.image;
    spin(0.15);
    check(v.image == image && ![[player state][@"playing"] boolValue], @"Waiting pose did not hold still");
    NSMenu *menu = [NSMenu new];
    [player addMenusTo:menu target:nil action:NULL motionAllowed:NO];
    NSMenu *motions = [menu itemWithTitle:@"角色动作"].submenu;
    check(![motions itemWithTitle:@"休闲"].enabled && [motions itemWithTitle:@"等待确认"].enabled &&
          [motions itemWithTitle:@"待机"].enabled, @"Reduced-motion menu state changed");
    passed(@"static_holds_reduced_motion_and_failed_selection", @{});
}

static void boundedReuse(WorkshopPlayer *player) {
    // Warm the fixed repertoire before checking that subsequent selections reuse it.
    selected(player, @"休闲", YES, YES);
    [player cancelMotion];
    selected(player, @"工作", YES, YES);
    [player cancelMotion];
    NSDictionary *before = [player drainTrace];
    NSDictionary *loadCounts = [loads copy];
    for (NSUInteger i = 0; i < 1000; i++) {
        @autoreleasepool {
            selected(player, @"休闲", YES, YES);
            selected(player, @"惊讶", NO, YES);
            selected(player, @"工作", YES, YES);
            selected(player, @"等待确认", NO, NO);
            selected(player, @"待机", NO, NO);
        }
    }
    NSDictionary *after = [player drainTrace];
    check([after[@"capacity"] integerValue] == 256 && [after[@"events"] count] == 256 &&
          [after[@"dropped"] integerValue] > 0, @"Trace did not bound and report overflow");
    check([before[@"cached_images"] isEqual:after[@"cached_images"]] &&
          [after[@"expression_images"] integerValue] == 8 &&
          [after[@"active_timers"] integerValue] == 0 && [loads isEqual:loadCounts],
          @"Repeated selection grew caches, reread sources or retained a timer");
    NSUInteger previous = 0;
    for (NSDictionary *event in after[@"events"]) {
        NSUInteger sequence = [event[@"seq"] unsignedIntegerValue];
        check(sequence > previous, @"Trace sequence is not strictly increasing");
        previous = sequence;
    }
    NSDictionary *empty = [player drainTrace];
    check([empty[@"events"] count] == 0 && [empty[@"dropped"] integerValue] == 0, @"Trace drain retained old events");
    passed(@"1000_selection_cycles_bounded_cache_and_trace", @{
        @"cycles": @1000, @"cached_images": after[@"cached_images"],
        @"expression_images": after[@"expression_images"], @"trace_capacity": after[@"capacity"],
        @"overflow_reported": after[@"dropped"], @"active_timers": after[@"active_timers"]
    });
}

static void restartSameClip(WorkshopPlayer *player) {
    [player drainTrace];
    selected(player, @"休闲", YES, YES);
    selected(player, @"休闲", YES, YES);
    [player cancelMotion];
    NSDictionary *trace = [player drainTrace];
    NSArray *events = trace[@"events"];
    check([trace[@"dropped"] integerValue] == 0 && events.count == 5,
          @"Same-clip restart did not leave complete transition evidence");
    NSArray *kinds = @[@"frame", @"cancel", @"frame", @"cancel", @"static"];
    for (NSUInteger i = 0; i < kinds.count; i++)
        check([events[i][@"event"] isEqual:kinds[i]], @"Same-clip restart skipped cancellation");
    check(![events[0][@"playback_id"] isEqual:events[2][@"playback_id"]] &&
          [events[0][@"playback_id"] isEqual:events[1][@"playback_id"]] &&
          [events[2][@"playback_id"] isEqual:events[3][@"playback_id"]] &&
          [events[2][@"frame"] integerValue] == 0 && [trace[@"active_timers"] integerValue] == 0,
          @"Same-clip restart reused an old playback ID or timer");
    passed(@"same_clip_restart_has_new_identity_and_frame_zero", @{});
}

static void releaseWhilePlaying(void) {
    __weak WorkshopPlayer *released;
    NSImageView *v = view();
    @autoreleasepool {
        WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:v options:options()];
        released = player;
        selected(player, @"休闲", YES, YES);
    }
    check(released == nil, @"Timer retained its owning player");
    NSImage *last = v.image;
    spin(0.5);
    check(v.image == last, @"Released player changed its old image view");
    passed(@"release_during_playback", @{});
}

static void receiptChain(NSArray *receipts, NSString *terminal) {
    NSArray *expected = @[
        @[@"accepted"], @[@"accepted", @"started"],
        @[@"accepted", @"started", @"visual_committed"],
        @[@"accepted", @"started", @"visual_committed", terminal]
    ];
    check([receipts isEqual:expected], [@"Unexpected receipt chain ending in " stringByAppendingString:terminal]);
}

static void presentationReceipts(void) {
    NSImageView *naturalView = view(), *replacementView = view(), *cancelView = view();
    WorkshopPlayer *natural = [[WorkshopPlayer alloc] initWithView:naturalView options:options()];
    WorkshopPlayer *replacement = [[WorkshopPlayer alloc] initWithView:replacementView options:options()];
    WorkshopPlayer *cancelled = [[WorkshopPlayer alloc] initWithView:cancelView options:options()];
    NSMutableArray *completed = [NSMutableArray new], *interrupted = [NSMutableArray new];
    NSMutableArray *speaking = [NSMutableArray new], *cancelReceipts = [NSMutableArray new];
    NSMutableArray *attentive = [NSMutableArray new];
    __weak WorkshopPlayer *weakReplacement = replacement, *weakCancelled = cancelled;
    NSString *replacementIdle = [replacement imageDigest], *cancelIdle = [cancelled imageDigest];
    [natural presentState:@"thinking" animateThinking:YES expressions:YES receipt:^(NSArray<NSString *> *stages) {
        [completed addObject:stages];
    }];
    [replacement presentState:@"thinking" animateThinking:YES expressions:YES receipt:^(NSArray<NSString *> *stages) {
        [interrupted addObject:stages];
        if ([stages.lastObject isEqual:@"interrupted"])
            check([[weakReplacement state][@"selection"] isEqual:@"待机"] &&
                  [[weakReplacement imageDigest] isEqual:replacementIdle], @"Interrupted receipt did not describe the assigned idle image");
    }];
    [replacement presentState:@"speaking" animateThinking:NO expressions:YES receipt:^(NSArray<NSString *> *stages) {
        [speaking addObject:stages];
    }];
    [cancelled presentState:@"thinking" animateThinking:YES expressions:YES receipt:^(NSArray<NSString *> *stages) {
        [cancelReceipts addObject:stages];
        if ([stages.lastObject isEqual:@"interrupted"]) {
            check([[weakCancelled state][@"selection"] isEqual:@"待机"] &&
                  [[weakCancelled imageDigest] isEqual:cancelIdle], @"Cancellation receipt was sent before idle assignment");
            // Re-enter cancellation while delivering the old receipt. Its callback is already detached.
            [weakCancelled cancelMotion];
        }
    }];
    [cancelled cancelMotion];
    [cancelled presentState:@"attentive" animateThinking:NO expressions:YES receipt:^(NSArray<NSString *> *stages) {
        [attentive addObject:stages];
    }];
    double deadline = NSProcessInfo.processInfo.systemUptime + 2;
    while ([[natural state][@"playing"] boolValue] && NSProcessInfo.processInfo.systemUptime < deadline)
        spin(0.01);
    spin(0.05); // Also pass the original deadlines of the two slightly later cancelled clips.
    receiptChain(completed, @"completed");
    receiptChain(interrupted, @"interrupted");
    receiptChain(speaking, @"completed");
    receiptChain(cancelReceipts, @"interrupted");
    receiptChain(attentive, @"completed");
    check([[natural state][@"selection"] isEqual:@"认真"] &&
          [[replacement state][@"selection"] isEqual:@"自然微笑"] &&
          [[cancelled state][@"selection"] isEqual:@"平静"], @"Presentation completion or interruption restored the wrong pose");
    NSDictionary *trace = [natural drainTrace];
    NSUInteger frames = 0;
    for (NSDictionary *event in trace[@"events"])
        if ([event[@"event"] isEqual:@"frame"] && [event[@"selection"] isEqual:@"工作"])
            ++frames;
    check(frames == 3 && [trace[@"dropped"] integerValue] == 0 &&
          [trace[@"active_timers"] integerValue] == 0 && [natural imageDigest].length == 64,
          @"Thinking did not complete all three work frames with a stable final image");
    passed(@"presentation_receipts_complete_interrupt_and_reentrant_cancel", @{
        @"thinking": completed, @"interrupted": interrupted, @"speaking": speaking,
        @"cancelled": cancelReceipts, @"attentive": attentive, @"work_frames": @(frames)
    });
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) {
            std::fprintf(stderr, "Usage: workshop-player-tests REPORT.json\n");
            return 2;
        }
        assets = [NSMutableDictionary new];
        loads = [NSMutableDictionary new];
        results = [NSMutableArray new];
        NSMutableDictionary *report = [@{
            @"schema_version": @1, @"platform": @"macOS AppKit", @"fixtures": @"synthetic in-memory pixels",
            @"scope": @"native image assignments, timer lifecycle, crop pixels and cache reuse; no original-character visual sign-off",
            @"os": NSProcessInfo.processInfo.operatingSystemVersionString,
            @"commit": NSProcessInfo.processInfo.environment[@"GITHUB_SHA"] ?: @"local",
            @"cases": results
        } mutableCopy];
        int code = 0;
        @try {
            [NSApplication sharedApplication];
            for (NSUInteger i = 0; i < 4; i++)
                assets[[NSString stringWithFormat:@"eat/%lu", i]] = pattern(64, 64, i + 1);
            for (NSUInteger i = 0; i < 3; i++)
                assets[[NSString stringWithFormat:@"work/%lu", i]] = pattern(64, 64, i + 10);
            assets[@"side"] = pattern(64, 64, 6);
            assets[@"wait"] = pattern(64, 64, 7);
            assets[@"idle"] = pattern(64, 64, 8);
            assets[@"workshop/expressions"] = pattern(4000, 665, 9);
            timing();
            cancellation();
            NSImageView *v = view();
            WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:v options:options()];
            expressionsAndMirror(player, v);
            deepSeekPlacement();
            staticAndFailure(player, v);
            restartSameClip(player);
            boundedReuse(player);
            releaseWhilePlaying();
            presentationReceipts();
            report[@"passed"] = @YES;
        } @catch (NSException *e) {
            report[@"passed"] = @NO;
            report[@"error"] = e.reason ?: e.name;
            code = 1;
        }
        NSError *error = nil;
        NSData *json = [NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingPrettyPrinted error:&error];
        NSString *path = [NSString stringWithUTF8String:argv[1]];
        if (!json || ![json writeToFile:path options:NSDataWritingAtomic error:&error]) {
            std::fprintf(stderr, "Could not write native fixture report: %s\n", error.description.UTF8String);
            return 2;
        }
        std::printf("%s\n", [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding].UTF8String);
        return code;
    }
}
