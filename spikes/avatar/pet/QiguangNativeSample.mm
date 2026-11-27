#import "PortraitView.h"
#import "WorkshopPlayer.h"
#import "../apple/Spike.h"
#import <CommonCrypto/CommonDigest.h>
#import <ImageIO/ImageIO.h>
#import <QuartzCore/QuartzCore.h>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <thread>

#ifndef PET_INSTRUMENTATION
#error QiguangNativeSample is an opt-in instrumentation executable
#endif

// Private, verified inputs only. No Core, HTTP, default-pet or asset-contract path.
static NSDictionary<NSString *, NSData *> *verifiedAssets;
double nowMs(void) { return CACurrentMediaTime() * 1000.; }
NSData *loadAsset(NSString *route) { return verifiedAssets[route]; }

static void require(BOOL value, NSString *message) {
    if (!value) [NSException raise:@"QiguangNativeSampleError" format:@"%@", message];
}

static NSString *sha256(NSData *data) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *result = [NSMutableString new];
    for (unsigned char byte : digest) [result appendFormat:@"%02x", byte];
    return result;
}

static BOOL positiveInteger(id value) {
    return [value isKindOfClass:NSNumber.class] && std::isfinite([value doubleValue]) &&
        [value doubleValue] > 0 && [value doubleValue] == std::floor([value doubleValue]);
}

static void writeExclusive(NSData *data, NSString *path) {
    NSError *error = nil;
    require(data && [data writeToFile:path options:NSDataWritingWithoutOverwriting error:&error],
            error.localizedDescription ?: @"Cannot write new evidence file");
}

static void prepareOutputDirectory(NSString *directory) {
    require(directory.isAbsolutePath, @"Evidence directory must be absolute");
    NSString *resolved = directory.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSString *source = [NSString stringWithUTF8String:__FILE__];
    if (source.isAbsolutePath) {
        NSString *repo = source.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent
            .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.stringByResolvingSymlinksInPath;
        require(![resolved isEqual:repo] && ![resolved hasPrefix:[repo stringByAppendingString:@"/"]],
                @"Native evidence must stay outside the source repository");
    }
    NSFileManager *files = NSFileManager.defaultManager;
    BOOL isDirectory = NO;
    if ([files fileExistsAtPath:directory isDirectory:&isDirectory]) {
        NSError *error = nil;
        NSArray *contents = [files contentsOfDirectoryAtPath:directory error:&error];
        require(isDirectory && contents && contents.count == 0, @"Evidence directory must be new or empty");
    } else require([files createDirectoryAtPath:directory withIntermediateDirectories:YES
        attributes:@{NSFilePosixPermissions: @0700} error:nil], @"Cannot create evidence directory");
}

static NSDictionary *readBundle(NSString *path) {
    require([path isKindOfClass:NSString.class] && path.isAbsolutePath, @"Sample path must be absolute");
    NSData *json = [NSData dataWithContentsOfFile:path];
    NSError *error = nil;
    id input = json ? [NSJSONSerialization JSONObjectWithData:json options:0 error:&error] : nil;
    require([input isKindOfClass:NSDictionary.class], @"Cannot read sample JSON object");
    require([input[@"schema"] isEqual:@"qiguang-native-sample/v1"], @"Unsupported private sample schema");
    BOOL original = [input[@"input_kind"] isEqual:@"original"];
    require(original || [input[@"input_kind"] isEqual:@"synthetic"], @"Input kind must be original or synthetic");
    require([input[@"source_commit"] isKindOfClass:NSString.class] && [input[@"source_commit"] length] > 0,
            @"Source commit must be recorded");
    NSDictionary *assets = input[@"assets"], *expressions = input[@"expressions"], *cycle = input[@"cycle"];
    require([assets isKindOfClass:NSDictionary.class] && assets.count == 43, @"Expected exactly 43 semantic asset routes");
    require([expressions isKindOfClass:NSDictionary.class] && expressions.count == 2,
            @"Expected full and half expression maps");
    require([input[@"neutral"] isEqual:@"full/E02"], @"Neutral route must be the accepted full/E02");
    NSMutableSet *required = [NSMutableSet new];
    NSMutableArray *clips = [NSMutableArray new];
    for (NSString *form in @[@"full", @"half"]) {
        NSDictionary *rows = expressions[form];
        require([rows isKindOfClass:NSDictionary.class] && rows.count == 8, @"Each form needs all eight expressions");
        for (NSUInteger index = 1; index <= 8; ++index) {
            NSString *identifier = [NSString stringWithFormat:@"E%02lu", (unsigned long)index];
            NSString *route = [NSString stringWithFormat:@"%@/%@", form, identifier];
            require([rows[identifier] isEqual:route], @"Expression routes must preserve their form and E01–E08 identities");
            [required addObject:route];
        }
    }
    require([cycle isKindOfClass:NSDictionary.class] && [cycle[@"id"] isEqual:@"cycle-r02-full"] &&
            [cycle[@"total_ms"] isEqual:@8360], @"Expected the accepted R02 full cycle, 8360 ms");
    NSArray *segments = cycle[@"segments"];
    require([segments isKindOfClass:NSArray.class] && segments.count == 32, @"R02 full cycle must contain 32 segments");
    NSSet *poseIDs = [NSSet setWithArray:@[@"P00", @"P04", @"B01", @"B02", @"B03", @"B04", @"B05", @"B06",
        @"T01", @"T02", @"T03", @"T04", @"T05", @"T06", @"U01", @"U02", @"U03", @"U04", @"U05", @"U06",
        @"D01", @"D02", @"D03", @"D04", @"D05", @"M01", @"M02"]];
    NSMutableSet *foundPoses = [NSMutableSet new];
    NSMutableArray *frames = [NSMutableArray new], *durations = [NSMutableArray new];
    NSUInteger total = 0, readCount = 0, returnLookCount = 0, bridgeCount = 0;
    for (id entry in segments) {
        require([entry isKindOfClass:NSDictionary.class], @"Each cycle segment must be an object");
        NSString *pose = entry[@"pose"], *route = entry[@"route"], *phase = entry[@"phase"];
        require([poseIDs containsObject:pose] && [route isEqual:[@"cycle/" stringByAppendingString:pose]],
                @"Cycle route must match a required R02 pose");
        require([phase isKindOfClass:NSString.class] && phase.length > 0 && positiveInteger(entry[@"duration_ms"]),
                @"Cycle phases require positive integer durations");
        NSUInteger duration = [entry[@"duration_ms"] unsignedIntegerValue];
        require(duration <= 8360, @"Cycle segment duration exceeds the full timing budget");
        total += duration;
        if ([phase isEqual:@"read"]) { require([pose isEqual:@"B06"] && duration == 1600, @"Reading must retain B06 / 1600 ms"); ++readCount; }
        if ([pose isEqual:@"P04"] && duration == 400 && [phase isEqual:@"hold"]) ++returnLookCount;
        if ([pose isEqual:@"M01"] || [pose isEqual:@"M02"]) { require(duration == 120, @"R02 bridges must retain 120 ms"); ++bridgeCount; }
        [foundPoses addObject:pose]; [required addObject:route]; [frames addObject:route]; [durations addObject:entry[@"duration_ms"]];
    }
    NSDictionary *last = segments.lastObject;
    require([foundPoses isEqualToSet:poseIDs] && total == 8360 && readCount == 1 && returnLookCount == 1 && bridgeCount == 2 &&
            [last[@"pose"] isEqual:@"P00"] && [last[@"phase"] isEqual:@"idle-return"] && [last[@"duration_ms"] isEqual:@300],
            @"R02 dependencies, reading, return-look or final idle hold differ from the accepted sample");
    require([required isEqualToSet:[NSSet setWithArray:assets.allKeys]], @"Asset map contains missing or unexpected routes");

    NSString *base = path.stringByDeletingLastPathComponent.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSString *prefix = [base stringByAppendingString:@"/"];
    NSMutableDictionary *dataByDigest = [NSMutableDictionary new], *dataByRoute = [NSMutableDictionary new];
    for (NSString *route in [[required allObjects] sortedArrayUsingSelector:@selector(compare:)]) {
        NSDictionary *item = assets[route];
        require([item isKindOfClass:NSDictionary.class], @"Each asset entry must be an object");
        NSString *relative = item[@"path"], *digest = item[@"sha256"];
        require([relative isKindOfClass:NSString.class] && relative.length && !relative.isAbsolutePath &&
                ![relative.pathComponents containsObject:@".."], @"Asset paths must stay inside the sample package");
        NSString *file = [base stringByAppendingPathComponent:relative].stringByStandardizingPath.stringByResolvingSymlinksInPath;
        require([file hasPrefix:prefix], @"Asset path resolves outside the sample package");
        require([digest isKindOfClass:NSString.class] && digest.length == 64 && positiveInteger(item[@"bytes"]) &&
                [item[@"bytes"] unsignedLongLongValue] <= 20 * 1024 * 1024 &&
                positiveInteger(item[@"width"]) && positiveInteger(item[@"height"]), @"Invalid asset digest, byte count or dimensions");
        NSData *bytes = [NSData dataWithContentsOfFile:file];
        require(bytes.length == [item[@"bytes"] unsignedLongLongValue] && [sha256(bytes ?: [NSData data]) isEqual:digest],
                [@"Asset bytes or digest mismatch: " stringByAppendingString:route]);
        const unsigned char signature[] = {137, 80, 78, 71, 13, 10, 26, 10};
        const unsigned char *png = (const unsigned char *)bytes.bytes;
        require(bytes.length >= 33 && std::memcmp(bytes.bytes, signature, 8) == 0 && png[24] == 8 && png[25] == 6,
                @"Expected an 8-bit RGBA PNG stream");
        CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)bytes, NULL);
        CGImageRef image = source ? CGImageSourceCreateImageAtIndex(source, 0,
            (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCacheImmediately: @YES}) : NULL;
        if (source) CFRelease(source);
        BOOL half = [route hasPrefix:@"half/"];
        NSUInteger width = [item[@"width"] unsignedIntegerValue], height = [item[@"height"] unsignedIntegerValue];
        BOOL valid = image && CGImageGetWidth(image) == width && CGImageGetHeight(image) == height &&
            CGImageGetBitsPerComponent(image) == 8 && CGImageGetColorSpace(image) &&
            CGColorSpaceGetModel(CGImageGetColorSpace(image)) == kCGColorSpaceModelRGB &&
            CGImageGetAlphaInfo(image) != kCGImageAlphaNone &&
            CGImageGetAlphaInfo(image) != kCGImageAlphaNoneSkipFirst && CGImageGetAlphaInfo(image) != kCGImageAlphaNoneSkipLast;
        if (image) CGImageRelease(image);
        require(valid, [@"Cannot fully decode the declared 8-bit RGBA PNG: " stringByAppendingString:route]);
        require(original ? width == 1086 && height == (half ? 1024 : 1448) :
                width * (half ? 1024 : 1448) == height * 1086,
                @"Original dimensions or synthetic canvas proportions do not match the accepted form");
        if (!dataByDigest[digest]) dataByDigest[digest] = bytes;
        dataByRoute[route] = dataByDigest[digest];
        [clips addObject:@{@"name": route, @"frames": @[route], @"ms": @[@0], @"mirror": @NO}];
    }
    require(dataByDigest.count == 42 && [assets[@"full/E02"][@"sha256"] isEqual:assets[@"cycle/P00"][@"sha256"]],
            @"Expected 42 unique PNGs with the identical E02/P00 neutral original");
    [clips addObject:@{@"name": @"cycle-r02-full", @"frames": frames, @"ms": durations, @"mirror": @NO}];
    dataByRoute[@"portrait"] = dataByRoute[@"full/E02"];
    NSImage *idle = [[NSImage alloc] initWithData:dataByRoute[@"full/E02"]];
    require(idle != nil, @"Neutral PNG could not be loaded by AppKit");
    return @{@"manifest": input, @"manifest_sha256": sha256(json), @"data": dataByRoute,
             @"idle": idle, @"options": @{@"clips": clips, @"expressions": @[]}};
}

@interface QiguangNativeController : NSObject <NSApplicationDelegate, NSWindowDelegate>
- (instancetype)initWithBundle:(NSDictionary *)bundle output:(NSString *)directory automation:(BOOL)automation
                 fixtureSystem:(NSInteger)fixtureSystem;
- (void)start;
- (void)command:(NSDictionary *)command;
- (void)shutdown:(NSString *)reason;
@end

@implementation QiguangNativeController {
    NSDictionary *_bundle;
    WorkshopPlayer *_player;
    NSImageView *_portrait;
    NSWindow *_window;
    NSFileHandle *_journal;
    NSString *_directory;
    NSTimer *_traceTimer;
    NSPopUpButton *_form, *_expression;
    NSButton *_reduce;
    NSTextField *_status;
    BOOL _automation, _userReduced, _manuallyHidden, _closing;
    NSUInteger _generation, _messageSequence;
    NSInteger _fixtureSystem;
}

- (void)emit:(NSDictionary *)row {
    NSMutableDictionary *payload = [row mutableCopy];
    if (!payload[@"at_ms"]) payload[@"at_ms"] = @(nowMs());
    payload[@"generation"] = @(_generation);
    payload[@"player_generation"] = @(_generation);
    payload[@"message_seq"] = @(++_messageSequence);
    NSData *json = [NSJSONSerialization dataWithJSONObject:payload options:NSJSONWritingSortedKeys error:nil];
    require(json != nil, @"Cannot encode native evidence row");
    NSMutableData *line = [json mutableCopy]; [line appendBytes:"\n" length:1];
    [_journal writeData:line];
    std::fwrite(line.bytes, 1, line.length, stdout); std::fflush(stdout);
}

- (BOOL)systemReduced {
    return _fixtureSystem >= 0 ? _fixtureSystem == 1 : NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
}
- (BOOL)motionAllowed { return !_userReduced && ![self systemReduced]; }
- (BOOL)isHidden { return _manuallyHidden || _window.miniaturized || !_window.visible || NSApp.hidden; }

- (NSDictionary *)state {
    NSDictionary *player = [_player state];
    NSString *selection = player[@"selection"], *route = @"full/E02";
    if ([selection isEqual:@"cycle-r02-full"]) {
        NSUInteger frame = [player[@"frame"] unsignedIntegerValue];
        NSArray *segments = _bundle[@"manifest"][@"cycle"][@"segments"];
        if (frame < segments.count) route = segments[frame][@"route"];
    } else if (_bundle[@"manifest"][@"assets"][selection]) route = selection;
    return @{@"player": player ?: @{}, @"route": route, @"image_digest": [_player imageDigest] ?: @"",
        @"reduced_motion": @(![self motionAllowed]), @"user_reduced_motion": @(_userReduced),
        @"system_reduced_motion": @([self systemReduced]), @"hidden": @([self isHidden]),
        @"actual_system_reduce_motion": @(NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion),
        @"effective_system_reduce_motion": @([self systemReduced]),
        @"system_motion_input": _fixtureSystem >= 0 ? @"fixture" : @"system", @"player_generation": @(_generation),
        @"active_timers": @([player[@"playing"] boolValue]), @"asset_routes": @43, @"unique_png": @42,
        @"source_commit": _bundle[@"manifest"][@"source_commit"], @"input_kind": _bundle[@"manifest"][@"input_kind"],
        @"manifest_sha256": _bundle[@"manifest_sha256"], @"window_backing_scale": @(_window.backingScaleFactor),
        @"viewport_pt": @[@186, @248]};
}

- (void)drain {
    NSDictionary *snapshot = [_player drainTrace];
    // Reassigning the popup selection and label invalidates even a static window.
    if (![snapshot[@"events"] count] && ![snapshot[@"dropped"] unsignedIntegerValue]) return;
    NSMutableDictionary *row = [snapshot mutableCopy]; row[@"kind"] = @"trace";
    [self emit:row];
    NSDictionary *state = snapshot[@"state"];
    _status.stringValue = [state[@"playing"] boolValue] ?
        [NSString stringWithFormat:@"取放书 · %lu / 32", (unsigned long)[state[@"frame"] unsignedIntegerValue] + 1] :
        [state[@"selection"] isEqual:@"待机"] ? @"待机" : state[@"selection"];
    NSString *selection = state[@"selection"];
    if ([selection isEqual:@"待机"]) { [_form selectItemAtIndex:0]; [_expression selectItemAtIndex:1]; }
    else if ([selection hasPrefix:@"full/E"] || [selection hasPrefix:@"half/E"]) {
        [_form selectItemAtIndex:[selection hasPrefix:@"full/"] ? 0 : 1];
        [_expression selectItemAtIndex:[[selection substringFromIndex:6] integerValue] - 1];
    }
}

- (void)replaceBundle:(NSDictionary *)bundle {
    // Construct the new idle/player before mutating the confirmed session.
    NSImageView *view = makePortraitView(bundle[@"idle"], NSMakeRect(20, 62, 186, 248), @"栖光原生样本");
    view.autoresizingMask = NSViewNotSizable;
    WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:view options:bundle[@"options"]];
    if (_player) { [_player select:@"待机" motionAllowed:NO]; [self drain]; }
    [_portrait removeFromSuperview];
    verifiedAssets = bundle[@"data"];
    _bundle = bundle; _portrait = view; _player = player; ++_generation;
    [_window.contentView addSubview:view];
    [_player select:@"待机" motionAllowed:NO];
}

- (instancetype)initWithBundle:(NSDictionary *)bundle output:(NSString *)directory automation:(BOOL)automation
                 fixtureSystem:(NSInteger)fixtureSystem {
    if ((self = [super init])) {
        _directory = directory; _automation = automation; _fixtureSystem = fixtureSystem;
        NSString *journal = [directory stringByAppendingPathComponent:@"session.ndjson"];
        writeExclusive([NSData data], journal); _journal = [NSFileHandle fileHandleForWritingAtPath:journal];
        require(_journal != nil, @"Cannot open native evidence journal");
        _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 610, 330)
            styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
            backing:NSBackingStoreBuffered defer:NO];
        _window.title = @"栖光 C03 · 原生样本"; _window.delegate = self; _window.releasedWhenClosed = NO;
        _window.contentView.wantsLayer = YES;
        _window.contentView.layer.backgroundColor = [NSColor colorWithSRGBRed:245./255 green:245./255 blue:247./255 alpha:1].CGColor;
        NSTextField *title = [NSTextField labelWithString:@"基础装 · R02 完整取放书"];
        title.frame = NSMakeRect(236, 277, 350, 26); title.font = [NSFont systemFontOfSize:17 weight:NSFontWeightSemibold];
        [_window.contentView addSubview:title];
        _form = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(236, 228, 110, 30) pullsDown:NO];
        [_form addItemsWithTitles:@[@"全身", @"半身"]]; _form.target = self; _form.action = @selector(selectUI:);
        [_window.contentView addSubview:_form];
        _expression = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(354, 228, 226, 30) pullsDown:NO];
        [_expression addItemsWithTitles:@[@"E01 自然微笑", @"E02 平静", @"E03 惊讶", @"E04 害羞", @"E05 鼓腮", @"E06 闭眼轻笑", @"E07 认真", @"E08 委屈"]];
        [_expression selectItemAtIndex:1]; _expression.target = self; _expression.action = @selector(selectUI:);
        [_window.contentView addSubview:_expression];
        NSButton *play = [NSButton buttonWithTitle:@"播放完整轮" target:self action:@selector(playUI:)];
        play.frame = NSMakeRect(236, 174, 158, 34); [_window.contentView addSubview:play];
        NSButton *stop = [NSButton buttonWithTitle:@"停止并回待机" target:self action:@selector(stopUI:)];
        stop.frame = NSMakeRect(408, 174, 172, 34); [_window.contentView addSubview:stop];
        _reduce = [NSButton checkboxWithTitle:@"减少动态效果" target:self action:@selector(reduceUI:)];
        _reduce.frame = NSMakeRect(236, 128, 320, 30); [_window.contentView addSubview:_reduce];
        _status = [NSTextField labelWithString:@"待机"]; _status.frame = NSMakeRect(236, 83, 350, 26);
        [_window.contentView addSubview:_status];
        NSTextField *hint = [NSTextField labelWithString:@"完整轮结束后回到平静待机；表情可随时切换。"];
        hint.frame = NSMakeRect(20, 20, 570, 24); hint.font = [NSFont systemFontOfSize:12];
        [_window.contentView addSubview:hint];
        [self replaceBundle:bundle];
    }
    return self;
}

- (void)start {
    NSApp.delegate = self;
    NSMenu *menu = [NSMenu new]; NSMenuItem *application = [menu addItemWithTitle:@"栖光样本" action:nil keyEquivalent:@""];
    application.submenu = [NSMenu new];
    [application.submenu addItemWithTitle:@"退出栖光样本" action:@selector(terminate:) keyEquivalent:@"q"];
    NSApp.mainMenu = menu;
    [_window center]; [_window makeKeyAndOrderFront:nil]; [_window orderFrontRegardless];
    if (!_automation) [NSApp activateIgnoringOtherApps:YES];
    NSNotificationCenter *notifications = NSNotificationCenter.defaultCenter;
    [notifications addObserver:self selector:@selector(visibilityChanged:) name:NSApplicationDidHideNotification object:nil];
    [notifications addObserver:self selector:@selector(visibilityChanged:) name:NSWindowDidMiniaturizeNotification object:_window];
    [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(reducedChanged:)
        name:NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification object:nil];
    __weak QiguangNativeController *weak = self;
    // This poll only drains assignments; the unchanged WorkshopPlayer owns every
    // animation deadline. Empty polls write nothing and perform no image capture.
    _traceTimer = [NSTimer timerWithTimeInterval:.02 repeats:YES block:^(NSTimer *timer) { [weak drain]; }];
    [NSRunLoop.mainRunLoop addTimer:_traceTimer forMode:NSRunLoopCommonModes];
    [self drain]; [self emit:@{@"kind": @"ready", @"state": [self state]}];
    if (_automation) {
        std::thread([weak] {
            std::string line;
            while (std::getline(std::cin, line)) {
                @autoreleasepool {
                    NSData *bytes = line.size() <= 65536 ? [NSData dataWithBytes:line.data() length:line.size()] : nil;
                    id object = bytes ? [NSJSONSerialization JSONObjectWithData:bytes options:0 error:nil] : nil;
                    NSDictionary *command = [object isKindOfClass:NSDictionary.class] ? object : @{@"op": @"invalid"};
                    dispatch_async(dispatch_get_main_queue(), ^{ [weak command:command]; });
                }
            }
            dispatch_async(dispatch_get_main_queue(), ^{ [weak shutdown:@"eof"]; });
        }).detach();
    }
}

- (void)selectUI:(id)sender {
    [self command:@{@"op": @"select", @"form": _form.indexOfSelectedItem == 0 ? @"full" : @"half",
        @"expression": [NSString stringWithFormat:@"E%02ld", (long)_expression.indexOfSelectedItem + 1]}];
}
- (void)playUI:(id)sender { [self command:@{@"op": @"play"}]; }
- (void)stopUI:(id)sender { [self command:@{@"op": @"stop"}]; }
- (void)reduceUI:(id)sender { [self command:@{@"op": @"reduce", @"value": @(_reduce.state == NSControlStateValueOn)}]; }

- (void)visibilityChanged:(NSNotification *)notification {
    if (!_closing && [self isHidden]) {
        [_player select:@"待机" motionAllowed:NO]; [self drain];
        [self emit:@{@"kind": @"visibility", @"source": @"AppKit-notification", @"state": [self state]}];
    }
}
- (void)reducedChanged:(NSNotification *)notification {
    if (!_closing) {
        if (![self motionAllowed]) [_player select:@"待机" motionAllowed:NO];
        [self drain]; [self emit:@{@"kind": @"accessibility", @"source": @"NSWorkspace", @"state": [self state]}];
    }
}

- (NSArray *)snapshot:(NSString *)label {
    require(![[_player state][@"playing"] boolValue], @"Snapshots are static-only; stop or select a pose before capture");
    NSCharacterSet *unsafe = [NSCharacterSet characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"].invertedSet;
    require([label isKindOfClass:NSString.class] && label.length > 0 && label.length <= 80 &&
        [label rangeOfCharacterFromSet:unsafe].location == NSNotFound, @"Snapshot label must be a safe ASCII name");
    NSMutableArray *files = [NSMutableArray new];
    NSArray *names = @[@"light", @"dark"];
    NSArray *colors = @[[NSColor colorWithSRGBRed:245./255 green:245./255 blue:247./255 alpha:1],
                       [NSColor colorWithSRGBRed:24./255 green:33./255 blue:43./255 alpha:1]];
    for (NSInteger scale = 1; scale <= 2; ++scale) for (NSUInteger index = 0; index < 2; ++index) {
        NSBitmapImageRep *image = nativePortraitSnapshot(_portrait, scale, colors[index]);
        NSData *png = [image representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        NSString *file = [NSString stringWithFormat:@"%@-%ldx-%@.png", label, (long)scale, names[index]];
        writeExclusive(png, [_directory stringByAppendingPathComponent:file]);
        [files addObject:@{@"file": file, @"sha256": sha256(png), @"bytes": @(png.length),
            @"width_px": @(image.pixelsWide), @"height_px": @(image.pixelsHigh),
            @"background": names[index], @"render_scale": @(scale), @"render_scale_kind": @"offscreen_render_scale"}];
    }
    NSDictionary *metadata = @{@"kind": @"snapshot", @"label": label, @"state": [self state], @"files": files,
        @"scope": @"Actual PortraitView offscreen rendering; not physical 2x display or desktop capture evidence"};
    writeExclusive([NSJSONSerialization dataWithJSONObject:metadata options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys error:nil],
        [_directory stringByAppendingPathComponent:[label stringByAppendingString:@".json"]]);
    return files;
}

- (void)command:(NSDictionary *)command {
    if (_closing) return;
    NSString *op = command[@"op"];
    NSMutableDictionary *ack = [@{@"kind": @"ack", @"request_id": command[@"request_id"] ?: NSNull.null,
        @"op": [op isKindOfClass:NSString.class] ? op : @"invalid", @"ok": @YES} mutableCopy];
    @try {
        if ([op isEqual:@"select"]) {
            NSString *route = nil;
            if ([command[@"pose"] isKindOfClass:NSString.class]) route = [@"cycle/" stringByAppendingString:command[@"pose"]];
            else if ([command[@"form"] isKindOfClass:NSString.class] && [command[@"expression"] isKindOfClass:NSString.class])
                route = _bundle[@"manifest"][@"expressions"][command[@"form"]][command[@"expression"]];
            require(route && _bundle[@"manifest"][@"assets"][route], @"Unknown expression or sample pose");
            require([_player select:route motionAllowed:NO], @"Native player could not select the verified image");
        } else if ([op isEqual:@"play"]) {
            if (![self motionAllowed] || [self isHidden]) {
                [_player select:@"待机" motionAllowed:NO]; ack[@"result"] = @"static-neutral";
            } else require([_player select:@"cycle-r02-full" motionAllowed:YES], @"Native player could not start the cycle");
        } else if ([op isEqual:@"stop"]) {
            [_player select:@"待机" motionAllowed:NO];
        } else if ([op isEqual:@"reduce"]) {
            require([command[@"value"] isKindOfClass:NSNumber.class], @"reduce requires a boolean value");
            _userReduced = [command[@"value"] boolValue]; _reduce.state = _userReduced ? NSControlStateValueOn : NSControlStateValueOff;
            if (_userReduced) [_player select:@"待机" motionAllowed:NO];
        } else if ([op isEqual:@"hide"]) {
            require([command[@"value"] isKindOfClass:NSNumber.class], @"hide requires a boolean value");
            _manuallyHidden = [command[@"value"] boolValue];
            if (_manuallyHidden) { [_player select:@"待机" motionAllowed:NO]; [_window orderOut:nil]; }
            else { [_window deminiaturize:nil]; [_window makeKeyAndOrderFront:nil]; [_window orderFrontRegardless]; }
        } else if ([op isEqual:@"reload"]) {
            NSDictionary *next = readBundle(command[@"sample"]); // A failed load leaves the current session untouched.
            require(_fixtureSystem < 0 || [next[@"manifest"][@"input_kind"] isEqual:@"synthetic"],
                    @"The system motion fixture is permitted only for synthetic input");
            [self replaceBundle:next];
        } else if ([op isEqual:@"snapshot"]) {
            ack[@"files"] = [self snapshot:command[@"label"]];
        } else if (![op isEqual:@"state"] && ![op isEqual:@"quit"]) {
            require(NO, @"Unknown sample command");
        }
    } @catch (NSException *exception) {
        ack[@"ok"] = @NO; ack[@"error"] = exception.reason ?: exception.name;
    }
    [self drain]; ack[@"state"] = [self state]; [self emit:ack];
    if ([op isEqual:@"quit"]) [self shutdown:@"quit"];
}

- (void)shutdown:(NSString *)reason {
    if (_closing) return;
    _closing = YES;
    [_player select:@"待机" motionAllowed:NO]; [self drain];
    NSDictionary *lastState = [self state];
    [_traceTimer invalidate]; _traceTimer = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [_window orderOut:nil]; _window.delegate = nil;
    _player = nil; _portrait.image = nil; _bundle = nil; verifiedAssets = nil;
    [self emit:@{@"kind": @"shutdown", @"reason": reason, @"active_timers": @0,
        @"trace_timer_active": @NO, @"asset_routes": @0, @"cached_images": @0,
        @"window_visible": @(_window.visible), @"last_state": lastState}];
    [_journal synchronizeFile]; [_journal closeFile]; _journal = nil;
    [NSApp stop:self];
    [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined location:NSZeroPoint modifierFlags:0
        timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0] atStart:NO];
}
- (void)windowWillClose:(NSNotification *)notification { [self shutdown:@"window-close"]; }
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    [self shutdown:@"application-quit"]; return NSTerminateCancel;
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        BOOL automation = NO;
        NSInteger fixtureSystem = -1;
        BOOL validArguments = argc >= 3;
        for (int index = 3; index < argc && validArguments; ++index) {
            if (std::strcmp(argv[index], "--automation") == 0 && !automation) automation = YES;
            else if (std::strcmp(argv[index], "--fixture-system-reduce-motion") == 0 && fixtureSystem < 0 && index + 1 < argc) {
                ++index;
                if (std::strcmp(argv[index], "off") == 0) fixtureSystem = 0;
                else if (std::strcmp(argv[index], "on") == 0) fixtureSystem = 1;
                else validArguments = NO;
            } else validArguments = NO;
        }
        if (!validArguments) {
            std::fprintf(stderr, "Usage: qiguang-native-sample SAMPLE.json OUTPUT_DIRECTORY [--automation] "
                "[--fixture-system-reduce-motion off|on]\n"); return 2;
        }
        @try {
            // Player's optional per-assignment capture would skew the measured clock.
            unsetenv("AETHERIA_WORKSHOP_CAPTURE");
            NSString *input = [NSString stringWithUTF8String:argv[1]], *directory = [NSString stringWithUTF8String:argv[2]];
            prepareOutputDirectory(directory);
            [NSApplication sharedApplication];
            [NSApp setActivationPolicy:automation ? NSApplicationActivationPolicyAccessory : NSApplicationActivationPolicyRegular];
            NSDictionary *bundle = readBundle(input);
            require(fixtureSystem < 0 || [bundle[@"manifest"][@"input_kind"] isEqual:@"synthetic"],
                    @"The system motion fixture is permitted only for synthetic input");
            QiguangNativeController *controller = [[QiguangNativeController alloc] initWithBundle:bundle
                output:directory automation:automation fixtureSystem:fixtureSystem];
            [controller start]; [NSApp run];
            [controller shutdown:@"run-loop-ended"];
            return 0;
        } @catch (NSException *exception) {
            std::fprintf(stderr, "Native sample failed: %s\n", (exception.reason ?: exception.name).UTF8String); return 1;
        }
    }
}
