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
#include <sys/stat.h>
#include <thread>
#include <vector>
#include <zlib.h>

#ifndef PET_INSTRUMENTATION
#error QiguangWorkClosingSample is an opt-in instrumentation executable
#endif
#if !defined(QIGUANG_WORK_BUILD_SOURCE_COMMIT) || !defined(QIGUANG_WORK_BUILD_SOURCE_DIRTY) || !defined(QIGUANG_WORK_TIMING_SHA256)
#error Build this sample with build_qiguang_work_sample.sh to record its source identity
#endif

// This executable owns one build-bound private work review session. The production
// player, portrait view, Core binding and default desktop-pet entry are unchanged.
static NSDictionary<NSString *, NSData *> *verifiedAssets;
double nowMs(void) { return CACurrentMediaTime() * 1000.; }
NSData *loadAsset(NSString *route) { return verifiedAssets[route]; }

static void require(BOOL value, NSString *message) {
    if (!value) [NSException raise:@"QiguangWorkClosingSampleError" format:@"%@", message];
}

static NSString *sha256(NSData *data) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *result = [NSMutableString new];
    for (unsigned char byte : digest) [result appendFormat:@"%02x", byte];
    return result;
}

static BOOL boolean(id value) {
    return [value isKindOfClass:NSNumber.class] &&
        CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID();
}

static BOOL integer(id value, BOOL allowZero = NO) {
    return [value isKindOfClass:NSNumber.class] && !boolean(value) &&
        !CFNumberIsFloatType((__bridge CFNumberRef)value) &&
        std::isfinite([value doubleValue]) && [value doubleValue] >= (allowZero ? 0 : 1) &&
        [value doubleValue] == std::floor([value doubleValue]);
}

static BOOL hexString(id value, NSUInteger length) {
    if (![value isKindOfClass:NSString.class] || [value length] != length) return NO;
    NSCharacterSet *invalid = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"].invertedSet;
    return [value rangeOfCharacterFromSet:invalid].location == NSNotFound;
}

static BOOL exactKeys(id object, NSArray<NSString *> *keys) {
    return [object isKindOfClass:NSDictionary.class] &&
        [[NSSet setWithArray:[object allKeys]] isEqualToSet:[NSSet setWithArray:keys]];
}

// NSDictionary's normal equality treats JSON false and 0 (and 1.0 and 1) as
// equal. Receipt counters, flags and durations must preserve their JSON types.
static BOOL sameJSON(id actual, id expected) {
    if ([expected isKindOfClass:NSDictionary.class]) {
        if (!exactKeys(actual, [expected allKeys])) return NO;
        for (NSString *key in expected) if (!sameJSON(actual[key], expected[key])) return NO;
        return YES;
    }
    if ([expected isKindOfClass:NSArray.class]) {
        if (![actual isKindOfClass:NSArray.class] || [actual count] != [expected count]) return NO;
        for (NSUInteger index = 0; index < [expected count]; ++index)
            if (!sameJSON(actual[index], expected[index])) return NO;
        return YES;
    }
    if ([expected isKindOfClass:NSNumber.class]) {
        if (boolean(expected)) return boolean(actual) && [actual isEqual:expected];
        return integer(actual, YES) && [actual isEqual:expected];
    }
    return [actual isEqual:expected];
}

static unsigned long pngU32(const unsigned char *bytes) {
    return ((unsigned long)bytes[0] << 24) | ((unsigned long)bytes[1] << 16) |
        ((unsigned long)bytes[2] << 8) | bytes[3];
}

// A portable byte-level check precedes ImageIO's full native decode. Some image
// decoders tolerate bad CRCs or trailing bytes, which this package contract does
// not. Inflate is bounded by the exact RGBA scanline count, including Adam7.
static bool validPNG(const unsigned char *bytes, size_t count, size_t width, size_t height) {
    const unsigned char signature[] = {137, 80, 78, 71, 13, 10, 26, 10};
    if (count < 8 || std::memcmp(bytes, signature, 8) != 0) return false;
    size_t position = 8;
    bool header = false, ended = false, idatFinished = false, payloadSeen = false;
    unsigned char interlace = 0;
    std::vector<unsigned char> compressed;
    while (position < count) {
        if (count - position < 12) return false;
        size_t size = pngU32(bytes + position);
        if (size > count - position - 12) return false;
        size_t end = position + size + 12;
        const unsigned char *kind = bytes + position + 4, *body = bytes + position + 8;
        for (size_t index = 0; index < 4; ++index)
            if (!((kind[index] >= 'A' && kind[index] <= 'Z') || (kind[index] >= 'a' && kind[index] <= 'z')))
                return false;
        if ((kind[2] & 32) || crc32(0, kind, (uInt)(size + 4)) != pngU32(bytes + end - 4)) return false;
        if (!header) {
            if (std::memcmp(kind, "IHDR", 4) || size != 13 || pngU32(body) != width || pngU32(body + 4) != height ||
                !width || !height || width * height > 4 * 1024 * 1024 || body[8] != 8 || body[9] != 6 ||
                body[10] || body[11] || body[12] > 1) return false;
            interlace = body[12]; header = true;
        } else if (!std::memcmp(kind, "IHDR", 4)) return false;
        else if (!std::memcmp(kind, "IDAT", 4)) {
            if (idatFinished) return false;
            compressed.insert(compressed.end(), body, body + size); payloadSeen = true;
        } else if (!std::memcmp(kind, "IEND", 4)) {
            if (size || end != count) return false;
            ended = true; break;
        } else {
            bool palette = !std::memcmp(kind, "PLTE", 4);
            if (!(kind[0] & 32) && !palette) return false;
            if (palette && (payloadSeen || !size || size % 3 || size > 768)) return false;
            idatFinished = payloadSeen;
        }
        position = end;
    }
    if (!header || !ended || !payloadSeen || compressed.empty()) return false;
    const size_t passes[][4] = {{0, 0, 8, 8}, {4, 0, 8, 8}, {0, 4, 4, 8}, {2, 0, 4, 4},
        {0, 2, 2, 4}, {1, 0, 2, 2}, {0, 1, 1, 2}};
    std::vector<size_t> rows;
    size_t length = 0;
    for (size_t pass = 0; pass < (interlace ? 7 : 1); ++pass) {
        size_t x = interlace ? passes[pass][0] : 0, y = interlace ? passes[pass][1] : 0;
        size_t dx = interlace ? passes[pass][2] : 1, dy = interlace ? passes[pass][3] : 1;
        size_t columns = width > x ? (width - x + dx - 1) / dx : 0;
        size_t number = height > y ? (height - y + dy - 1) / dy : 0;
        if (columns && number) for (size_t row = 0; row < number; ++row) {
            rows.push_back(columns * 4 + 1); length += columns * 4 + 1;
        }
    }
    std::vector<unsigned char> pixels(length + 1);
    z_stream stream = {};
    stream.next_in = compressed.data(); stream.avail_in = (uInt)compressed.size();
    stream.next_out = pixels.data(); stream.avail_out = (uInt)pixels.size();
    if (inflateInit(&stream) != Z_OK) return false;
    int result = inflate(&stream, Z_FINISH);
    bool valid = result == Z_STREAM_END && stream.total_out == length && stream.avail_in == 0;
    inflateEnd(&stream);
    if (!valid) return false;
    size_t offset = 0;
    for (size_t stride : rows) { if (pixels[offset] > 4) return false; offset += stride; }
    return true;
}

static NSString *sourceRepository(void) {
    NSString *source = [NSString stringWithUTF8String:__FILE__];
    if (!source.isAbsolutePath) return nil;
    return source.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent
        .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.stringByResolvingSymlinksInPath;
}

static void requireOutsideRepository(NSString *path) {
    NSString *repo = sourceRepository();
    NSString *resolved = path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    require(!repo || (![resolved isEqual:repo] && ![resolved hasPrefix:[repo stringByAppendingString:@"/"]]),
            @"Private samples and evidence must stay outside the source repository");
}

static NSData *regularBytes(NSString *path, NSUInteger limit) {
    struct stat metadata;
    require(lstat(path.fileSystemRepresentation, &metadata) == 0 && S_ISREG(metadata.st_mode) &&
            metadata.st_size > 0 && (unsigned long long)metadata.st_size <= limit,
            @"Input must be a bounded regular file, not a symbolic link");
    NSData *data = [NSData dataWithContentsOfFile:path];
    require(data && data.length == (NSUInteger)metadata.st_size, @"Input changed or could not be read completely");
    return data;
}

static void writeExclusive(NSData *data, NSString *path) {
    NSError *error = nil;
    require(data && [data writeToFile:path options:NSDataWritingWithoutOverwriting error:&error],
            error.localizedDescription ?: @"Cannot write new evidence file");
}

static void prepareOutputDirectory(NSString *directory) {
    require(directory.isAbsolutePath, @"Evidence directory must be absolute");
    requireOutsideRepository(directory);
    NSFileManager *files = NSFileManager.defaultManager;
    BOOL isDirectory = NO;
    if ([files fileExistsAtPath:directory isDirectory:&isDirectory]) {
        NSArray *contents = [files contentsOfDirectoryAtPath:directory error:nil];
        require(isDirectory && contents && contents.count == 0, @"Evidence directory must be new or empty");
    } else require([files createDirectoryAtPath:directory withIntermediateDirectories:YES
        attributes:@{NSFilePosixPermissions: @0700} error:nil], @"Cannot create evidence directory");
}

// The build embeds exactly one checked recipe. Manifests cannot choose or redefine it.
static NSDictionary *profile(void) {
    static NSDictionary *value = nil;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        NSData *data = [@QIGUANG_WORK_PROFILE_JSON dataUsingEncoding:NSUTF8StringEncoding];
        value = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        require(value != nil, @"Invalid build profile");
    });
    return value;
}

static NSDictionary *controlPolicy(void) { return profile()[@"policy"]; }
static NSString *clipName(void) { return profile()[@"sequence"][@"id"]; }
static BOOL joined(void) { return [clipName() isEqual:@"work-close-putdown"]; }

static void verifyProvenance(NSDictionary *provenance, BOOL original, NSDictionary *approved) {
    require([provenance isKindOfClass:NSDictionary.class], @"Missing sample provenance");
    NSMutableDictionary *bound = [provenance mutableCopy];
    [bound removeObjectForKey:@"input_verification"];
    require([bound[@"timing_source"][@"sha256"] isEqual:@QIGUANG_WORK_TIMING_SHA256],
            @"Sample timing source differs from the compiled source digest");
    require(sameJSON(bound, profile()[@"provenance"]), @"Sample provenance differs from the build inputs");
    NSUInteger count = approved.count;
    NSMutableDictionary *byID = [NSMutableDictionary new];
    for (NSDictionary *source in approved.allValues) byID[source[@"id"]] = source;
    NSDictionary *intake = provenance[@"input_verification"];
    if (!original) {
        require(sameJSON(intake, @{@"status": @"synthetic", @"original_files_read": @0, @"generator": @"rgba-geometric-v1"}),
                @"Synthetic input must preserve its explicit preparation receipt");
        return;
    }
    require(exactKeys(intake, @[@"status", @"selected_groups", @"semantic_assets", @"required_semantic_assets",
            @"unique_sha256", @"roots_supplied", @"files_checked", @"files_read", @"counts", @"required_missing", @"results"]) &&
            [intake[@"status"] isEqual:@"verified"] &&
            [intake[@"selected_groups"] isEqual:@[profile()[@"group"]]] &&
            sameJSON(intake[@"required_missing"], @0) && sameJSON(intake[@"semantic_assets"], @(count)) &&
            sameJSON(intake[@"required_semantic_assets"], @(count)) && sameJSON(intake[@"unique_sha256"], @(count)) &&
            sameJSON(intake[@"counts"], @{@"verified": @(count), @"missing": @0, @"mismatch": @0, @"conflict": @0}) &&
            integer(intake[@"roots_supplied"]), @"Original work art requires a complete registered-source intake receipt");
    NSArray *records = intake[@"results"];
    require([records isKindOfClass:NSArray.class] && records.count == count, @"Original intake must contain one record per route");
    NSMutableSet *seen = [NSMutableSet new], *readFiles = [NSMutableSet new];
    for (id record in records) {
        require(exactKeys(record, @[@"id", @"required", @"status", @"expected", @"matches"]), @"Invalid original intake record");
        NSString *identifier = record[@"id"];
        NSDictionary *source = [identifier isKindOfClass:NSString.class] ? byID[identifier] : nil;
        require(source && ![seen containsObject:identifier] && boolean(record[@"required"]) &&
                [record[@"required"] boolValue] && [record[@"status"] isEqual:@"verified"],
                @"Duplicate, unknown or unverified work-source intake");
        [seen addObject:identifier];
        NSDictionary *expected = @{@"bytes": source[@"bytes"], @"sha256": source[@"sha256"]};
        require(sameJSON(record[@"expected"], expected), @"Original intake identity differs from accepted art");
        NSArray *matches = record[@"matches"];
        require([matches isKindOfClass:NSArray.class] && matches.count, @"Original intake has no verified source file");
        for (id match in matches) {
            require(exactKeys(match, @[@"root", @"filename", @"status", @"bytes", @"sha256"]) && integer(match[@"root"]) &&
                    [match[@"root"] unsignedIntegerValue] <= [intake[@"roots_supplied"] unsignedIntegerValue] &&
                    [match[@"status"] isEqual:@"read"] && [match[@"filename"] isEqual:source[@"filename"]] &&
                    sameJSON(match[@"bytes"], source[@"bytes"]) && [match[@"sha256"] isEqual:source[@"sha256"]],
                    @"Original intake file differs from its accepted source");
            NSString *identity = [NSString stringWithFormat:@"%@/%@", match[@"root"], match[@"filename"]];
            require(![readFiles containsObject:identity], @"Original intake repeats a source file");
            [readFiles addObject:identity];
        }
    }
    require(seen.count == count && integer(intake[@"files_read"]) && integer(intake[@"files_checked"]) &&
            [intake[@"files_read"] unsignedIntegerValue] == readFiles.count &&
            [intake[@"files_checked"] unsignedIntegerValue] == readFiles.count,
            @"Original intake file counts differ from verified records");
}

static NSDictionary *readBundle(NSString *path) {
    require([path isKindOfClass:NSString.class] && path.isAbsolutePath && [path.lastPathComponent isEqual:@"sample.json"],
            @"Sample path must be an absolute sample.json path");
    requireOutsideRepository(path);
    struct stat rootMetadata;
    require(lstat(path.stringByDeletingLastPathComponent.fileSystemRepresentation, &rootMetadata) == 0 &&
            S_ISDIR(rootMetadata.st_mode), @"Work sample must have a direct regular parent directory");
    NSData *json = regularBytes(path, 1024 * 1024);
    id input = [NSJSONSerialization JSONObjectWithData:json options:0 error:nil];
    require(exactKeys(input, @[@"schema", @"input_kind", @"source_commit", @"assets", @"sequence", @"control_policy", @"provenance"]),
            @"Work sample must contain exactly its seven declared top-level fields");
    require([input[@"schema"] isEqual:profile()[@"schema"]], @"Unsupported private work-sample schema");
    BOOL original = [input[@"input_kind"] isEqual:@"original"];
    require(original || [input[@"input_kind"] isEqual:@"synthetic"], @"Input kind must be original or synthetic");
    require(hexString(input[@"source_commit"], 40), @"Source commit must be a complete Git SHA");
    if (joined()) require([input[@"source_commit"] isEqual:@QIGUANG_WORK_BUILD_SOURCE_COMMIT],
                          @"Sample source commit differs from the executable build");
    require(sameJSON(input[@"control_policy"], controlPolicy()),
            @"Work sample control policy differs from the declared native scope");
    NSDictionary *approved = profile()[@"sources"], *assets = input[@"assets"], *sequence = input[@"sequence"];
    require(exactKeys(assets, approved.allKeys), @"Work sample requires exactly its registered semantic asset routes");
    verifyProvenance(input[@"provenance"], original, approved);
    require(sameJSON(sequence, profile()[@"sequence"]), @"Sequence differs from the accepted build profile");
    NSArray *segments = sequence[@"segments"];
    NSArray *frames = [segments valueForKey:@"route"], *durations = [segments valueForKey:@"duration_ms"];

    NSString *base = path.stringByDeletingLastPathComponent.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSFileManager *files = NSFileManager.defaultManager;
    NSArray *rootMembers = [files contentsOfDirectoryAtPath:base error:nil];
    require(rootMembers && [[NSSet setWithArray:rootMembers] isEqualToSet:[NSSet setWithArray:@[@"sample.json", @"images"]]],
            @"Work sample root must contain only sample.json and images");
    NSString *imageDirectory = [base stringByAppendingPathComponent:@"images"];
    struct stat imageMetadata;
    require(lstat(imageDirectory.fileSystemRepresentation, &imageMetadata) == 0 && S_ISDIR(imageMetadata.st_mode),
            @"Work sample images must be a direct regular directory");
    NSMutableDictionary *dataByRoute = [NSMutableDictionary new];
    NSMutableSet *digests = [NSMutableSet new], *imageNames = [NSMutableSet new];
    NSMutableArray *clips = [NSMutableArray new];
    for (NSString *route in frames) {
        NSDictionary *entry = assets[route];
        require(exactKeys(entry, @[@"path", @"sha256", @"bytes", @"width", @"height"]), @"Unexpected work asset metadata");
        NSString *digest = entry[@"sha256"];
        require(hexString(digest, 64) && integer(entry[@"bytes"]) && [entry[@"bytes"] unsignedLongLongValue] <= 20 * 1024 * 1024 &&
                integer(entry[@"width"]) && integer(entry[@"height"]), @"Invalid work-image digest, size or dimensions");
        NSString *name = [digest stringByAppendingString:@".png"];
        require([entry[@"path"] isEqual:[@"images/" stringByAppendingString:name]], @"Work images must use content-addressed paths");
        if (original) require([entry[@"sha256"] isEqual:approved[route][@"sha256"]] &&
            [entry[@"bytes"] isEqual:approved[route][@"bytes"]], @"Original work-image identity differs from accepted art");
        else for (NSDictionary *source in approved.allValues)
            require(![digest isEqual:source[@"sha256"]], @"Accepted original pixels cannot be relabeled as a synthetic fixture");
        NSString *imagePath = [imageDirectory stringByAppendingPathComponent:name];
        require([files fileExistsAtPath:imagePath], [NSString stringWithFormat:@"Missing PNG for %@", route]);
        NSData *data = regularBytes(imagePath, 20 * 1024 * 1024);
        require(data.length == [entry[@"bytes"] unsignedLongLongValue] && [sha256(data) isEqual:digest],
                @"Work-image bytes or digest differ from the verified manifest");
        NSUInteger width = original ? 1086 : 186, height = original ? 1448 : 248;
        require(validPNG((const unsigned char *)data.bytes, data.length, width, height),
                @"Work PNG requires valid CRCs, complete bounded RGBA8 scanlines and no trailing data");
        CGImageSourceRef imageSource = CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL);
        CGImageRef image = imageSource ? CGImageSourceCreateImageAtIndex(imageSource, 0,
            (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCacheImmediately: @YES}) : NULL;
        if (imageSource) CFRelease(imageSource);
        BOOL valid = image && CGImageGetWidth(image) == width && CGImageGetHeight(image) == height &&
            [entry[@"width"] unsignedIntegerValue] == width && [entry[@"height"] unsignedIntegerValue] == height &&
            CGImageGetBitsPerComponent(image) == 8 && CGImageGetColorSpace(image) &&
            CGColorSpaceGetModel(CGImageGetColorSpace(image)) == kCGColorSpaceModelRGB &&
            CGImageGetAlphaInfo(image) != kCGImageAlphaNone &&
            CGImageGetAlphaInfo(image) != kCGImageAlphaNoneSkipFirst && CGImageGetAlphaInfo(image) != kCGImageAlphaNoneSkipLast;
        if (image) CGImageRelease(image);
        require(valid, @"Cannot completely decode a work image with its required RGBA8 canvas");
        NSImage *native = [[NSImage alloc] initWithData:data];
        require(native != nil, @"Work image could not be decoded by AppKit");
        dataByRoute[route] = data;
        [digests addObject:digest]; [imageNames addObject:name];
        [clips addObject:@{@"name": route, @"frames": @[route], @"ms": @[@0], @"mirror": @NO}];
    }
    NSArray *actualImages = [files contentsOfDirectoryAtPath:imageDirectory error:nil];
    require(digests.count == approved.count && actualImages && [[NSSet setWithArray:actualImages] isEqualToSet:imageNames],
            @"Work sample must contain one distinct PNG per route");
    [clips addObject:@{@"name": clipName(), @"frames": frames, @"ms": durations, @"mirror": @NO}];
    // Internal idle image used by WorkshopPlayer after the last hold.
    dataByRoute[@"portrait"] = dataByRoute[controlPolicy()[@"complete"]];
    NSImage *idle = [[NSImage alloc] initWithData:dataByRoute[@"portrait"]];
    return @{@"manifest": input, @"manifest_sha256": sha256(json), @"data": dataByRoute,
        @"idle": idle, @"options": @{@"clips": clips, @"expressions": @[]}};
}

@interface QiguangWorkClosingController : NSObject <NSApplicationDelegate, NSWindowDelegate>
- (instancetype)initWithBundle:(NSDictionary *)bundle output:(NSString *)directory automation:(BOOL)automation
                 fixtureSystem:(NSInteger)fixtureSystem;
- (void)start;
- (void)command:(NSDictionary *)command;
- (void)shutdown:(NSString *)reason;
@end

@implementation QiguangWorkClosingController {
    NSDictionary *_bundle;
    WorkshopPlayer *_player;
    NSImageView *_portrait;
    NSWindow *_window;
    NSFileHandle *_journal;
    NSString *_directory;
    NSTimer *_traceTimer;
    NSPopUpButton *_pose;
    NSButton *_reduce, *_play;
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
    require(json != nil, @"Cannot encode native work evidence");
    NSMutableData *line = [json mutableCopy]; [line appendBytes:"\n" length:1];
    [_journal writeData:line];
    std::fwrite(line.bytes, 1, line.length, stdout); std::fflush(stdout);
}

- (BOOL)systemReduced {
    return _fixtureSystem >= 0 ? _fixtureSystem == 1 : NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
}
- (BOOL)motionAllowed { return !_userReduced && ![self systemReduced]; }
- (BOOL)isHidden { return _manuallyHidden || _window.miniaturized || !_window.visible || NSApp.hidden; }

- (NSString *)currentRoute {
    NSDictionary *player = [_player state];
    NSString *selection = player[@"selection"];
    if ([selection isEqual:clipName()]) {
        NSUInteger frame = [player[@"frame"] unsignedIntegerValue];
        NSArray *segments = _bundle[@"manifest"][@"sequence"][@"segments"];
        if (frame < segments.count) return segments[frame][@"route"];
    }
    if (selection && _bundle[@"manifest"][@"assets"][selection]) return selection;
    return controlPolicy()[@"complete"]; // The unchanged player's internal portrait / completion.
}

- (NSDictionary *)state {
    NSString *route = [self currentRoute];
    NSDictionary *source = _bundle[@"manifest"][@"assets"][route], *player = [_player state];
    NSRect windowFrame = _window.frame, portraitFrame = _portrait.frame, portraitBounds = _portrait.bounds;
    return @{@"player": player ?: @{}, @"route": route, @"image_digest": [_player imageDigest] ?: @"",
        @"source_sha256": source[@"sha256"], @"source_size_px": @[source[@"width"], source[@"height"]],
        @"reduced_motion": @(![self motionAllowed]), @"user_reduced_motion": @(_userReduced),
        @"system_reduced_motion": @([self systemReduced]), @"hidden": @([self isHidden]),
        @"actual_system_reduce_motion": @(NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion),
        @"effective_system_reduce_motion": @([self systemReduced]),
        @"system_motion_input": _fixtureSystem >= 0 ? @"fixture" : @"system", @"player_generation": @(_generation),
        @"active_timers": @([player[@"playing"] boolValue]), @"asset_routes": @([_bundle[@"manifest"][@"assets"] count]), @"unique_png": @([_bundle[@"manifest"][@"assets"] count]),
        @"source_commit": _bundle[@"manifest"][@"source_commit"], @"input_kind": _bundle[@"manifest"][@"input_kind"],
        @"build_source_commit": [NSString stringWithUTF8String:QIGUANG_WORK_BUILD_SOURCE_COMMIT],
        @"build_source_dirty": @((BOOL)QIGUANG_WORK_BUILD_SOURCE_DIRTY),
        @"manifest_sha256": _bundle[@"manifest_sha256"], @"sample_schema": _bundle[@"manifest"][@"schema"],
        @"sequence": _bundle[@"manifest"][@"sequence"], @"control_policy": controlPolicy(),
        @"pause_resume_supported": @NO, @"portrait_route": controlPolicy()[@"complete"],
        @"window_visible": @(_window.visible),
        @"occlusion_visible": @((_window.occlusionState & NSWindowOcclusionStateVisible) != 0),
        @"window_number": @(_window.windowNumber),
        @"window_backing_scale": @(_window.backingScaleFactor),
        @"window_frame_pt": @[@(windowFrame.origin.x), @(windowFrame.origin.y), @(windowFrame.size.width), @(windowFrame.size.height)],
        @"portrait_frame_pt": @[@(portraitFrame.origin.x), @(portraitFrame.origin.y), @(portraitFrame.size.width), @(portraitFrame.size.height)],
        @"viewport_pt": @[@(portraitBounds.size.width), @(portraitBounds.size.height)]};
}

- (void)updateControls {
    NSDictionary *player = [_player state];
    NSString *route = [self currentRoute];
    NSArray *routes = [profile()[@"sequence"][@"segments"] valueForKey:@"route"];
    NSUInteger selected = [routes indexOfObject:route];
    if (selected != NSNotFound) [_pose selectItemAtIndex:selected];
    _play.enabled = [self motionAllowed] && ![self isHidden];
    _status.stringValue = [player[@"playing"] boolValue] ?
        [NSString stringWithFormat:@"合书 · %lu / %lu", (unsigned long)[player[@"frame"] unsignedIntegerValue] + 1, (unsigned long)routes.count] :
        [NSString stringWithFormat:@"%@ · 静态", [route substringFromIndex:5]];
}

- (void)drain {
    NSDictionary *snapshot = [_player drainTrace];
    // Static windows do not continuously invalidate controls or capture images.
    if (![snapshot[@"events"] count] && ![snapshot[@"dropped"] unsignedIntegerValue]) return;
    NSMutableDictionary *row = [snapshot mutableCopy]; row[@"kind"] = @"trace";
    [self emit:row]; [self updateControls];
}

- (void)selectStatic:(NSString *)route {
    require(_bundle[@"manifest"][@"assets"][route] && [_player select:route motionAllowed:NO],
            @"Cannot select the verified work pose");
}

- (void)cancelKeepingCurrent {
    if ([[_player state][@"playing"] boolValue]) [self selectStatic:[self currentRoute]];
}

- (void)replaceBundle:(NSDictionary *)bundle {
    NSImageView *view = makePortraitView(bundle[@"idle"], NSMakeRect(20, 62, 186, 248), @"栖光工作装原生样本");
    view.autoresizingMask = NSViewNotSizable;
    WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:view options:bundle[@"options"]];
    // readBundle fully checks every file before this point. Failed reloads never
    // cancel, replace or increment the confirmed player's generation.
    if (_player) { [self cancelKeepingCurrent]; [self drain]; }
    [_portrait removeFromSuperview];
    verifiedAssets = bundle[@"data"];
    _bundle = bundle; _portrait = view; _player = player; ++_generation;
    [self selectStatic:[self motionAllowed] ? controlPolicy()[@"entry"] : controlPolicy()[@"reduced"]];
    [_window.contentView addSubview:view];
}

- (instancetype)initWithBundle:(NSDictionary *)bundle output:(NSString *)directory automation:(BOOL)automation
                 fixtureSystem:(NSInteger)fixtureSystem {
    if ((self = [super init])) {
        _directory = directory; _automation = automation; _fixtureSystem = fixtureSystem;
        NSString *journal = [directory stringByAppendingPathComponent:@"session.ndjson"];
        writeExclusive([NSData data], journal); _journal = [NSFileHandle fileHandleForWritingAtPath:journal];
        require(_journal != nil, @"Cannot open native work evidence journal");
        _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 610, 330)
            styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
            backing:NSBackingStoreBuffered defer:NO];
        // Keep the automation window visible above ordinary windows without activating the app.
        if (_automation) _window.level = NSFloatingWindowLevel;
        _window.title = joined() ? @"栖光 · 工作装合书至空手" : @"栖光 · 工作装合书原生样本"; _window.delegate = self; _window.releasedWhenClosed = NO;
        _window.contentView.wantsLayer = YES;
        _window.contentView.layer.backgroundColor = [NSColor colorWithSRGBRed:245./255 green:245./255 blue:247./255 alpha:1].CGColor;
        NSTextField *title = [NSTextField labelWithString:joined() ? @"工作装 · 合书至空手" : @"工作装 · 四姿势合书"];
        title.frame = NSMakeRect(236, 277, 350, 26); title.font = [NSFont systemFontOfSize:17 weight:NSFontWeightSemibold];
        [_window.contentView addSubview:title];
        _pose = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(236, 228, 344, 30) pullsDown:NO];
        [_pose addItemsWithTitles:joined() ? [profile()[@"sequence"][@"segments"] valueForKey:@"pose"] : @[@"WP01 展开书", @"WP04 窄 V 合拢", @"WP05 转书换握", @"WP03 腰前闭书"]];
        _pose.target = self; _pose.action = @selector(selectUI:); [_window.contentView addSubview:_pose];
        _play = [NSButton buttonWithTitle:joined() ? @"播放完整动作" : @"播放一次合书" target:self action:@selector(playUI:)];
        _play.frame = NSMakeRect(236, 174, 158, 34); [_window.contentView addSubview:_play];
        NSButton *stop = [NSButton buttonWithTitle:joined() ? @"停止并回空手" : @"停止并回展开书" target:self action:@selector(stopUI:)];
        stop.frame = NSMakeRect(408, 174, 172, 34); [_window.contentView addSubview:stop];
        _reduce = [NSButton checkboxWithTitle:@"减少动态效果" target:self action:@selector(reduceUI:)];
        _reduce.frame = NSMakeRect(236, 128, 320, 30); [_window.contentView addSubview:_reduce];
        _status = [NSTextField labelWithString:@"静态"]; _status.frame = NSMakeRect(236, 83, 350, 26);
        [_window.contentView addSubview:_status];
        NSTextField *hint = [NSTextField labelWithString:joined() ? @"播放结束保持空手，可随时改选静态姿势。" : @"播放结束保持闭书；可随时改选静态姿势。"];
        hint.frame = NSMakeRect(20, 20, 570, 24); hint.font = [NSFont systemFontOfSize:12];
        [_window.contentView addSubview:hint];
        [self replaceBundle:bundle];
    }
    return self;
}

- (void)start {
    NSApp.delegate = self;
    NSMenu *menu = [NSMenu new]; NSMenuItem *application = [menu addItemWithTitle:@"栖光工作装样本" action:nil keyEquivalent:@""];
    application.submenu = [NSMenu new];
    [application.submenu addItemWithTitle:@"退出工作装样本" action:@selector(terminate:) keyEquivalent:@"q"];
    NSApp.mainMenu = menu;
    [_window center]; [_window makeKeyAndOrderFront:nil]; [_window orderFrontRegardless];
    if (!_automation) [NSApp activateIgnoringOtherApps:YES];
    NSNotificationCenter *notifications = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[NSApplicationDidHideNotification, NSApplicationDidUnhideNotification])
        [notifications addObserver:self selector:@selector(visibilityChanged:) name:name object:nil];
    for (NSNotificationName name in @[NSWindowDidMiniaturizeNotification, NSWindowDidDeminiaturizeNotification])
        [notifications addObserver:self selector:@selector(visibilityChanged:) name:name object:_window];
    [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(reducedChanged:)
        name:NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification object:nil];
    __weak QiguangWorkClosingController *weak = self;
    _traceTimer = [NSTimer timerWithTimeInterval:.02 repeats:YES block:^(NSTimer *timer) { [weak drain]; }];
    [NSRunLoop.mainRunLoop addTimer:_traceTimer forMode:NSRunLoopCommonModes];
    [self drain]; [self updateControls]; [self emit:@{@"kind": @"ready", @"state": [self state]}];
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
    NSArray *poses = [profile()[@"sequence"][@"segments"] valueForKey:@"pose"];
    [self command:@{@"op": @"select", @"pose": poses[_pose.indexOfSelectedItem]}];
}
- (void)playUI:(id)sender { [self command:@{@"op": @"play"}]; }
- (void)stopUI:(id)sender { [self command:@{@"op": @"stop"}]; }
- (void)reduceUI:(id)sender { [self command:@{@"op": @"reduce", @"value": @(_reduce.state == NSControlStateValueOn)}]; }

- (void)visibilityChanged:(NSNotification *)notification {
    if (!_closing) {
        if ([self isHidden]) [self cancelKeepingCurrent];
        [self drain]; [self updateControls];
        [self emit:@{@"kind": @"visibility", @"source": @"AppKit-notification", @"state": [self state]}];
    }
}

- (void)reducedChanged:(NSNotification *)notification {
    if (!_closing) {
        if (![self motionAllowed] && [[_player state][@"playing"] boolValue]) [self selectStatic:controlPolicy()[@"reduced"]];
        [self drain]; [self updateControls];
        [self emit:@{@"kind": @"accessibility", @"source": @"NSWorkspace", @"state": [self state]}];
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
    BOOL closeWindow = NO;
    NSMutableDictionary *ack = [@{@"kind": @"ack", @"request_id": command[@"request_id"] ?: NSNull.null,
        @"op": [op isKindOfClass:NSString.class] ? op : @"invalid", @"ok": @YES} mutableCopy];
    @try {
        if ([op isEqual:@"select"]) {
            require([command[@"pose"] isKindOfClass:NSString.class], @"select requires a registered WP pose");
            [self selectStatic:[@"work/" stringByAppendingString:command[@"pose"]]];
        } else if ([op isEqual:@"play"]) {
            if ([self isHidden]) {
                [self cancelKeepingCurrent]; ack[@"result"] = @"static-hidden-current";
            } else if (![self motionAllowed]) {
                [self selectStatic:controlPolicy()[@"reduced"]]; ack[@"result"] = @"static-reduced";
            } else require([_player select:clipName() motionAllowed:YES], @"Native player could not start work closing");
        } else if ([op isEqual:@"stop"]) {
            [self selectStatic:controlPolicy()[@"stop"]];
        } else if ([op isEqual:@"reduce"]) {
            require(boolean(command[@"value"]), @"reduce requires a boolean value");
            _userReduced = [command[@"value"] boolValue]; _reduce.state = _userReduced ? NSControlStateValueOn : NSControlStateValueOff;
            if (_userReduced && [[_player state][@"playing"] boolValue]) [self selectStatic:controlPolicy()[@"reduced"]];
        } else if ([op isEqual:@"hide"]) {
            require(boolean(command[@"value"]), @"hide requires a boolean value");
            _manuallyHidden = [command[@"value"] boolValue];
            if (_manuallyHidden) { [self cancelKeepingCurrent]; [_window orderOut:nil]; }
            else { [_window deminiaturize:nil]; [_window makeKeyAndOrderFront:nil]; [_window orderFrontRegardless]; }
        } else if ([op isEqual:@"reload"]) {
            NSDictionary *next = readBundle(command[@"sample"]);
            require(_fixtureSystem < 0 || [next[@"manifest"][@"input_kind"] isEqual:@"synthetic"],
                    @"The system motion fixture is permitted only for synthetic input");
            [self replaceBundle:next];
        } else if ([op isEqual:@"snapshot"]) {
            ack[@"files"] = [self snapshot:command[@"label"]];
        } else if ([op isEqual:@"pause"] || [op isEqual:@"resume"]) {
            require(NO, @"Pause and resume are not supported by this native sample");
        } else if ([op isEqual:@"close-window"]) {
            closeWindow = YES;
        } else if (![op isEqual:@"state"] && ![op isEqual:@"quit"]) {
            require(NO, @"Unknown work-sample command");
        }
    } @catch (NSException *exception) {
        ack[@"ok"] = @NO; ack[@"error"] = exception.reason ?: exception.name;
    }
    [self drain]; [self updateControls]; ack[@"state"] = [self state]; [self emit:ack];
    if ([op isEqual:@"quit"]) [self shutdown:@"quit"];
    else if (closeWindow) [_window performClose:nil]; // The real window delegate owns this shutdown path.
}

- (void)shutdown:(NSString *)reason {
    if (_closing) return;
    _closing = YES;
    [self cancelKeepingCurrent]; [self drain];
    NSDictionary *lastState = [self state];
    [_traceTimer invalidate]; _traceTimer = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [_window orderOut:nil]; _window.delegate = nil;
    _player = nil; _portrait.image = nil; _bundle = nil; verifiedAssets = nil;
    [self emit:@{@"kind": @"shutdown", @"reason": reason, @"active_timers": @0,
        @"trace_timer_active": @(_traceTimer.valid), @"observers_removed": @YES, @"asset_routes": @(verifiedAssets.count), @"cached_images": @0,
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
            std::fprintf(stderr, "Usage: qiguang-work-sample SAMPLE.json OUTPUT_DIRECTORY [--automation] "
                "[--fixture-system-reduce-motion off|on]\n"); return 2;
        }
        @try {
            unsetenv("AETHERIA_WORKSHOP_CAPTURE");
            NSString *input = [NSString stringWithUTF8String:argv[1]], *directory = [NSString stringWithUTF8String:argv[2]];
            prepareOutputDirectory(directory);
            [NSApplication sharedApplication];
            [NSApp setActivationPolicy:automation ? NSApplicationActivationPolicyAccessory : NSApplicationActivationPolicyRegular];
            NSDictionary *bundle = readBundle(input);
            require(fixtureSystem < 0 || [bundle[@"manifest"][@"input_kind"] isEqual:@"synthetic"],
                    @"The system motion fixture is permitted only for synthetic input");
            QiguangWorkClosingController *controller = [[QiguangWorkClosingController alloc] initWithBundle:bundle
                output:directory automation:automation fixtureSystem:fixtureSystem];
            [controller start]; [NSApp run];
            [controller shutdown:@"run-loop-ended"];
            return 0;
        } @catch (NSException *exception) {
            std::fprintf(stderr, "Native work sample failed: %s\n", (exception.reason ?: exception.name).UTF8String); return 1;
        }
    }
}
