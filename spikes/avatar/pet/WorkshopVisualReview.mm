#import "PortraitView.h"
#import "WorkshopPlayer.h"
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>
#include <cstdio>

#ifndef PET_INSTRUMENTATION
#error WorkshopVisualReview is an instrumentation-only executable
#endif

// The Python wrapper has already verified hashes and staged these exact bytes.
// This loader has no HTTP/Core fallback and reads only the supplied local map.
static NSDictionary<NSString *, NSString *> *assetFiles;
static NSMutableDictionary<NSString *, NSData *> *assetBytes;

double nowMs(void) { return CACurrentMediaTime() * 1000.; }

NSData *loadAsset(NSString *route) {
    if (assetBytes[route]) return assetBytes[route];
    NSString *path = assetFiles[route];
    if (!path) return nil;
    NSData *bytes = [NSData dataWithContentsOfFile:path];
    if (bytes) assetBytes[route] = bytes;
    return bytes;
}

static void require(BOOL valid, NSString *message) {
    if (!valid)
        @throw [NSException exceptionWithName:@"WorkshopVisualReviewError" reason:message userInfo:nil];
}

static void prepareDirectory(NSString *directory) {
    require(directory.isAbsolutePath, @"Output directory must be an absolute path");
    NSFileManager *files = NSFileManager.defaultManager;
    BOOL isDirectory = NO;
    NSError *error = nil;
    if ([files fileExistsAtPath:directory isDirectory:&isDirectory]) {
        require(isDirectory, @"Output path is not a directory");
        NSArray *entries = [files contentsOfDirectoryAtPath:directory error:&error];
        require(entries && entries.count == 0, @"Output directory must be empty; existing evidence is never overwritten");
    } else {
        require([files createDirectoryAtPath:directory withIntermediateDirectories:YES attributes:nil error:&error],
                error.localizedDescription ?: @"Cannot create output directory");
    }
}

static void writeData(NSData *data, NSString *path) {
    NSError *error = nil;
    require(data && [data writeToFile:path options:NSDataWritingWithoutOverwriting error:&error],
            error.localizedDescription ?: [@"Cannot write review output: " stringByAppendingString:path]);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 3) {
            std::fprintf(stderr, "Usage: workshop-visual-review INPUT.json OUTPUT_DIRECTORY\n");
            return 2;
        }
        @try {
            NSString *inputPath = [NSString stringWithUTF8String:argv[1]];
            NSString *directory = [NSString stringWithUTF8String:argv[2]];
            NSData *inputBytes = [NSData dataWithContentsOfFile:inputPath];
            NSError *error = nil;
            id input = inputBytes ? [NSJSONSerialization JSONObjectWithData:inputBytes options:0 error:&error] : nil;
            require([input isKindOfClass:NSDictionary.class], error.localizedDescription ?: @"Cannot read review input object");
            NSDictionary *options = input[@"options"];
            assetFiles = input[@"assets"];
            NSArray *scenes = input[@"scenes"];
            require([options isKindOfClass:NSDictionary.class] &&
                    [options[@"clips"] isKindOfClass:NSArray.class] &&
                    [options[@"expressions"] isKindOfClass:NSArray.class], @"Expected options.clips and options.expressions arrays");
            require([assetFiles isKindOfClass:NSDictionary.class], @"Expected local assets map");
            for (id route in assetFiles) {
                id path = assetFiles[route];
                require([route isKindOfClass:NSString.class] && [path isKindOfClass:NSString.class] &&
                        [path isAbsolutePath], @"Asset entries must map route strings to absolute local paths");
            }
            require([scenes isKindOfClass:NSArray.class] && scenes.count > 0, @"Expected at least one review scene");
            NSMutableSet *identifiers = [NSMutableSet new];
            NSMutableArray *clips = [options[@"clips"] mutableCopy];
            NSMutableDictionary<NSString *, NSString *> *commands = [NSMutableDictionary new];
            NSCharacterSet *safe = [NSCharacterSet characterSetWithCharactersInString:
                @"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"].invertedSet;
            for (id entry in scenes) {
                require([entry isKindOfClass:NSDictionary.class], @"Each scene must be an object");
                NSDictionary *scene = entry;
                NSString *identifier = scene[@"id"], *kind = scene[@"kind"], *name = scene[@"name"];
                require([identifier isKindOfClass:NSString.class] && identifier.length > 0 && identifier.length <= 100 &&
                        [identifier rangeOfCharacterFromSet:safe].location == NSNotFound &&
                        ![identifiers containsObject:identifier], @"Scene ids must be unique safe ASCII names (letters, digits, _ or -)");
                [identifiers addObject:identifier];
                require([name isKindOfClass:NSString.class] && name.length > 0, @"Each scene needs a name");
                if ([kind isEqual:@"idle"]) {
                    commands[identifier] = @"待机";
                } else if ([kind isEqual:@"expression"]) {
                    require([options[@"expressions"] containsObject:name], @"Expression scene is absent from original options");
                    commands[identifier] = name;
                } else {
                    require([kind isEqual:@"frame"], @"Scene kind must be idle, expression or frame");
                    NSString *route = scene[@"route"];
                    require([route isKindOfClass:NSString.class] && assetFiles[route], @"Frame scene needs a staged asset route");
                    NSString *command = [@"__visual_review__/" stringByAppendingString:identifier];
                    require(![options[@"expressions"] containsObject:command], @"Review command collides with an expression");
                    for (NSDictionary *clip in options[@"clips"])
                        require(![clip[@"name"] isEqual:command], @"Review command collides with an original clip");
                    [clips addObject:@{@"name": command, @"frames": @[route], @"ms": @[@0],
                                       @"mirror": @([scene[@"mirror"] boolValue])}];
                    commands[identifier] = command;
                }
            }
            assetBytes = [NSMutableDictionary new];
            NSData *idleBytes = loadAsset(@"portrait");
            NSImage *idle = idleBytes ? [[NSImage alloc] initWithData:idleBytes] : nil;
            require(idle != nil, @"The staged portrait is missing or cannot be decoded");
            prepareDirectory(directory);
            [NSApplication sharedApplication];
            NSImageView *view = makePortraitView(idle, NSMakeRect(0, 0, 186, 248), @"Native portrait review");
            // Keep the production expression_crop and per-route frame_drop_fraction.
            // Only timing is isolated; the real player still applies every visual adjustment.
            NSMutableDictionary *reviewOptions = [options mutableCopy];
            reviewOptions[@"clips"] = clips;
            WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:view options:reviewOptions];
            NSArray<NSString *> *backgroundNames = @[@"light", @"dark"];
            NSArray<NSString *> *backgroundHex = @[@"#F5F5F7", @"#18212B"];
            NSArray<NSColor *> *backgrounds = @[
                [NSColor colorWithSRGBRed:245. / 255 green:245. / 255 blue:247. / 255 alpha:1],
                [NSColor colorWithSRGBRed:24. / 255 green:33. / 255 blue:43. / 255 alpha:1]
            ];
            NSMutableArray *rows = [NSMutableArray new];
            for (NSDictionary *scene in scenes) {
                @autoreleasepool {
                    NSString *identifier = scene[@"id"], *command = commands[identifier];
                    require([player select:command motionAllowed:NO],
                            [@"Native player could not select scene: " stringByAppendingString:identifier]);
                    require(view.image && ![[player state][@"playing"] boolValue], @"Visual review must select a static image");
                    NSMutableArray *images = [NSMutableArray new];
                    for (NSInteger scale = 1; scale <= 2; ++scale) {
                        for (NSUInteger b = 0; b < backgrounds.count; ++b) {
                            NSBitmapImageRep *bitmap = nativePortraitSnapshot(view, scale, backgrounds[b]);
                            NSString *file = [NSString stringWithFormat:@"%@-%ldx-%@.png", identifier, scale, backgroundNames[b]];
                            writeData([bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}],
                                      [directory stringByAppendingPathComponent:file]);
                            [images addObject:@{@"file": file, @"render_scale": @(scale),
                                @"background": backgroundNames[b], @"background_hex": backgroundHex[b],
                                @"width_px": @(bitmap.pixelsWide), @"height_px": @(bitmap.pixelsHigh)}];
                        }
                    }
                    NSMutableDictionary *row = [scene mutableCopy];
                    row[@"selection_command"] = command;
                    row[@"player_state"] = [player state];
                    row[@"selected_image_pt"] = @{@"width": @(view.image.size.width), @"height": @(view.image.size.height)};
                    row[@"images"] = images;
                    [rows addObject:row];
                }
            }
            NSDictionary *manifest = @{
                @"schema_version": @1, @"renderer": @"NSImageView / WorkshopPlayer",
                @"capture_method": @"NSView displayRectIgnoringOpacity:inContext:",
                @"render_scale_kind": @"offscreen_render_scale",
                @"scope": @"Static native view rendering; not monitor backing-scale, desktop, motion timing or residency evidence",
                @"viewport_pt": @{@"width": @186, @"height": @248},
                @"source_options": options, @"scenes": rows,
                @"os": NSProcessInfo.processInfo.operatingSystemVersionString
            };
            NSData *json = [NSJSONSerialization dataWithJSONObject:manifest
                options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys error:&error];
            writeData(json, [directory stringByAppendingPathComponent:@"manifest.json"]);
            std::printf("Rendered %lu scenes (%lu PNGs) to %s\n", scenes.count, scenes.count * 4, directory.UTF8String);
            return 0;
        } @catch (NSException *exception) {
            std::fprintf(stderr, "Native visual review failed: %s\n", (exception.reason ?: exception.name).UTF8String);
            return 1;
        }
    }
}
