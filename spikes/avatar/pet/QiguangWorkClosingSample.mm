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

// This executable owns only a private four-image review session. The production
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

// Approved source identities are independently checked by the native loader.
// A self-consistent manifest cannot relabel synthetic pixels as accepted art.
static NSDictionary *approvedSources(void) {
    return @{
        @"work/WP01": @{@"id": @"work.WP01", @"filename": @"qiguang-work-book-c03-wp01-hold-e02-raw.png",
            @"bytes": @1049694, @"sha256": @"0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7"},
        @"work/WP04": @{@"id": @"work.WP04", @"filename": @"qiguang-work-book-closing-c03-wp04-mid-raw.png",
            @"bytes": @1043555, @"sha256": @"bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b"},
        @"work/WP05": @{@"id": @"work.WP05", @"filename": @"qiguang-work-book-turn-c03-wp05-turn-raw.png",
            @"bytes": @1043365, @"sha256": @"e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be"},
        @"work/WP03": @{@"id": @"work.WP03", @"filename": @"qiguang-work-book-close-c03-wp03-closed-raw.png",
            @"bytes": @1022614, @"sha256": @"8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c"}
    };
}

static NSDictionary *controlPolicy(void) {
    return @{@"entry": @"work/WP01", @"stop": @"work/WP01", @"complete": @"work/WP03",
        @"reduced": @"work/WP03", @"hidden": @"cancel-and-keep-current", @"pause_resume": @NO};
}

static void verifyProvenance(NSDictionary *provenance, BOOL original, NSDictionary *approved) {
    require(exactKeys(provenance, @[@"review_index", @"timing_source", @"semantic_routes",
        @"art_visual_review_performed", @"original_files_modified", @"input_verification"]),
        @"Sample provenance fields differ from the private work-sample recipe");
    require(boolean(provenance[@"art_visual_review_performed"]) && ![provenance[@"art_visual_review_performed"] boolValue] &&
            boolean(provenance[@"original_files_modified"]) && ![provenance[@"original_files_modified"] boolValue],
            @"Package preparation cannot claim visual acceptance or modified source art");
    NSDictionary *review = provenance[@"review_index"], *timing = provenance[@"timing_source"];
    require(exactKeys(review, @[@"path", @"sha256", @"source_checks"]) &&
            [review[@"path"] isEqual:@"docs/art-direction/qiguang-work-closing-review-index.json"] &&
            [review[@"sha256"] isEqual:@"4e0633534cfb0ba04db280fb8bafeae5d74969851fd6d9699488e2ccc71cc400"],
            @"Missing checked work-source index");
    require(sameJSON(review[@"source_checks"], @{@"status": @"passed", @"source_records": @1,
        @"field_bindings": @13, @"semantic_assets": @4, @"unique_sha256": @4, @"errors": @[]}),
        @"Work-source index checks are incomplete");
    require(exactKeys(timing, @[@"path", @"sha256", @"export"]) &&
            [timing[@"path"] isEqual:@"spikes/avatar/art-preview/pose-preview-core.js"] &&
            [timing[@"export"] isEqual:@"getScript('work-close')"] &&
            [timing[@"sha256"] isEqual:@QIGUANG_WORK_TIMING_SHA256],
            @"Missing shared work-close timing source");
    NSMutableDictionary *routes = [NSMutableDictionary new], *byID = [NSMutableDictionary new];
    for (NSString *route in approved) {
        routes[route] = approved[route][@"id"];
        byID[approved[route][@"id"]] = approved[route];
    }
    require([provenance[@"semantic_routes"] isEqual:routes], @"Work semantic routes differ from accepted sources");
    NSDictionary *intake = provenance[@"input_verification"];
    if (!original) {
        require(sameJSON(intake, @{@"status": @"synthetic", @"original_files_read": @0, @"generator": @"rgba-geometric-v1"}),
                @"Synthetic input must preserve its explicit preparation receipt");
        return;
    }
    require(exactKeys(intake, @[@"status", @"selected_groups", @"semantic_assets", @"required_semantic_assets",
            @"unique_sha256", @"roots_supplied", @"files_checked", @"files_read", @"counts", @"required_missing", @"results"]) &&
            [intake[@"status"] isEqual:@"verified"] &&
            [intake[@"selected_groups"] isEqual:@[@"work-closing"]] &&
            sameJSON(intake[@"required_missing"], @0) && sameJSON(intake[@"semantic_assets"], @4) &&
            sameJSON(intake[@"required_semantic_assets"], @4) && sameJSON(intake[@"unique_sha256"], @4) &&
            sameJSON(intake[@"counts"], @{@"verified": @4, @"missing": @0, @"mismatch": @0, @"conflict": @0}) &&
            integer(intake[@"roots_supplied"]), @"Original work art requires a complete four-source intake receipt");
    NSArray *records = intake[@"results"];
    require([records isKindOfClass:NSArray.class] && records.count == 4, @"Original intake must contain four records");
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
    require(seen.count == 4 && integer(intake[@"files_read"]) && integer(intake[@"files_checked"]) &&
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
    require([input[@"schema"] isEqual:@"qiguang-work-closing-sample/v1"], @"Unsupported private work-sample schema");
    BOOL original = [input[@"input_kind"] isEqual:@"original"];
    require(original || [input[@"input_kind"] isEqual:@"synthetic"], @"Input kind must be original or synthetic");
    require(hexString(input[@"source_commit"], 40), @"Source commit must be a complete Git SHA");
    require(sameJSON(input[@"control_policy"], controlPolicy()),
            @"Work sample control policy differs from the declared native scope");
    NSDictionary *approved = approvedSources(), *assets = input[@"assets"], *sequence = input[@"sequence"];
    require(exactKeys(assets, approved.allKeys), @"Work sample requires exactly its four semantic asset routes");
    verifyProvenance(input[@"provenance"], original, approved);
    require(exactKeys(sequence, @[@"id", @"segments", @"total_ms"]) &&
            [sequence[@"id"] isEqual:@"work-close"] && sameJSON(sequence[@"total_ms"], @1200),
            @"Expected the accepted work-close sequence, 1200 ms");
    NSArray *segments = sequence[@"segments"];
    require([segments isKindOfClass:NSArray.class] && segments.count == 4, @"Work closing needs exactly four segments");
    NSArray *poses = @[@"WP01", @"WP04", @"WP05", @"WP03"];
    NSArray *phases = @[@"enter", @"close", @"turn-grip", @"closed"], *durations = @[@240, @240, @180, @540];
    NSMutableArray *frames = [NSMutableArray new];
    for (NSUInteger index = 0; index < 4; ++index) {
        NSDictionary *segment = segments[index];
        NSString *route = [@"work/" stringByAppendingString:poses[index]];
        require(exactKeys(segment, @[@"pose", @"route", @"phase", @"duration_ms"]) &&
                [segment[@"pose"] isEqual:poses[index]] && [segment[@"route"] isEqual:route] &&
                [segment[@"phase"] isEqual:phases[index]] && integer(segment[@"duration_ms"]) &&
                [segment[@"duration_ms"] isEqual:durations[index]], @"Work source order, phase or residence time changed");
        [frames addObject:route];
    }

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
        NSData *data = regularBytes([imageDirectory stringByAppendingPathComponent:name], 20 * 1024 * 1024);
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
    require(digests.count == 4 && actualImages && [[NSSet setWithArray:actualImages] isEqualToSet:imageNames],
            @"Work sample must contain exactly four distinct PNG files");
    [clips addObject:@{@"name": @"work-close", @"frames": frames, @"ms": durations, @"mirror": @NO}];
    // WorkshopPlayer's unchanged completion restores its idle image. This private
    // sample binds that internal image to the closed endpoint, then selects WP01
    // explicitly for entry and Stop. No second animation scheduler is introduced.
    dataByRoute[@"portrait"] = dataByRoute[@"work/WP03"];
    NSImage *idle = [[NSImage alloc] initWithData:dataByRoute[@"work/WP03"]];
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
    if ([selection isEqual:@"work-close"]) {
        NSUInteger frame = [player[@"frame"] unsignedIntegerValue];
        NSArray *segments = _bundle[@"manifest"][@"sequence"][@"segments"];
        if (frame < segments.count) return segments[frame][@"route"];
    }
    if (selection && _bundle[@"manifest"][@"assets"][selection]) return selection;
    return @"work/WP03"; // The unchanged player's internal portrait / completion.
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
        @"active_timers": @([player[@"playing"] boolValue]), @"asset_routes": @4, @"unique_png": @4,
        @"source_commit": _bundle[@"manifest"][@"source_commit"], @"input_kind": _bundle[@"manifest"][@"input_kind"],
        @"build_source_commit": [NSString stringWithUTF8String:QIGUANG_WORK_BUILD_SOURCE_COMMIT],
        @"build_source_dirty": @((BOOL)QIGUANG_WORK_BUILD_SOURCE_DIRTY),
        @"manifest_sha256": _bundle[@"manifest_sha256"], @"sample_schema": _bundle[@"manifest"][@"schema"],
        @"sequence": _bundle[@"manifest"][@"sequence"], @"control_policy": controlPolicy(),
        @"pause_resume_supported": @NO, @"portrait_route": @"work/WP03",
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
    NSArray *routes = @[@"work/WP01", @"work/WP04", @"work/WP05", @"work/WP03"];
    NSUInteger selected = [routes indexOfObject:route];
    if (selected != NSNotFound) [_pose selectItemAtIndex:selected];
    _play.enabled = [self motionAllowed] && ![self isHidden];
    _status.stringValue = [player[@"playing"] boolValue] ?
        [NSString stringWithFormat:@"合书 · %lu / 4", (unsigned long)[player[@"frame"] unsignedIntegerValue] + 1] :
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
    [self selectStatic:[self motionAllowed] ? @"work/WP01" : @"work/WP03"];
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
        _window.title = @"栖光 · 工作装合书原生样本"; _window.delegate = self; _window.releasedWhenClosed = NO;
        _window.contentView.wantsLayer = YES;
        _window.contentView.layer.backgroundColor = [NSColor colorWithSRGBRed:245./255 green:245./255 blue:247./255 alpha:1].CGColor;
        NSTextField *title = [NSTextField labelWithString:@"工作装 · 四姿势合书"];
        title.frame = NSMakeRect(236, 277, 350, 26); title.font = [NSFont systemFontOfSize:17 weight:NSFontWeightSemibold];
        [_window.contentView addSubview:title];
        _pose = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(236, 228, 344, 30) pullsDown:NO];
        [_pose addItemsWithTitles:@[@"WP01 展开书", @"WP04 窄 V 合拢", @"WP05 转书换握", @"WP03 腰前闭书"]];
        _pose.target = self; _pose.action = @selector(selectUI:); [_window.contentView addSubview:_pose];
        _play = [NSButton buttonWithTitle:@"播放一次合书" target:self action:@selector(playUI:)];
        _play.frame = NSMakeRect(236, 174, 158, 34); [_window.contentView addSubview:_play];
        NSButton *stop = [NSButton buttonWithTitle:@"停止并回展开书" target:self action:@selector(stopUI:)];
        stop.frame = NSMakeRect(408, 174, 172, 34); [_window.contentView addSubview:stop];
        _reduce = [NSButton checkboxWithTitle:@"减少动态效果" target:self action:@selector(reduceUI:)];
        _reduce.frame = NSMakeRect(236, 128, 320, 30); [_window.contentView addSubview:_reduce];
        _status = [NSTextField labelWithString:@"静态"]; _status.frame = NSMakeRect(236, 83, 350, 26);
        [_window.contentView addSubview:_status];
        NSTextField *hint = [NSTextField labelWithString:@"播放结束保持闭书；可随时改选静态姿势。"];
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
    NSArray *poses = @[@"WP01", @"WP04", @"WP05", @"WP03"];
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
        if (![self motionAllowed] && [[_player state][@"playing"] boolValue]) [self selectStatic:@"work/WP03"];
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
                [self selectStatic:@"work/WP03"]; ack[@"result"] = @"static-reduced";
            } else require([_player select:@"work-close" motionAllowed:YES], @"Native player could not start work closing");
        } else if ([op isEqual:@"stop"]) {
            [self selectStatic:@"work/WP01"];
        } else if ([op isEqual:@"reduce"]) {
            require(boolean(command[@"value"]), @"reduce requires a boolean value");
            _userReduced = [command[@"value"] boolValue]; _reduce.state = _userReduced ? NSControlStateValueOn : NSControlStateValueOff;
            if (_userReduced && [[_player state][@"playing"] boolValue]) [self selectStatic:@"work/WP03"];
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
