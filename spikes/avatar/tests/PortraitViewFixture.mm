#import "../pet/PortraitView.h"
#import "../pet/WorkshopPlayer.h"
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

// Synthetic pixels exercise the real NSImageView layout and player mirroring.
// No window is shown and no desktop contents or private artwork are accessed.
static NSMutableDictionary<NSString *, NSData *> *assets;
static NSMutableArray<NSDictionary *> *results;
static NSString *outputDirectory;

double nowMs(void) { return CACurrentMediaTime() * 1000.; }
NSData *loadAsset(NSString *route) { return assets[route]; }

static void check(BOOL valid, NSString *message) {
    if (!valid)
        @throw [NSException exceptionWithName:@"PortraitViewFixtureFailure" reason:message userInfo:nil];
}

static void writeData(NSData *data, NSString *name) {
    NSError *error = nil;
    BOOL written = data && [data writeToFile:[outputDirectory stringByAppendingPathComponent:name]
        options:NSDataWritingWithoutOverwriting error:&error];
    check(written, error.localizedDescription ?: [@"Cannot write fixture artifact: " stringByAppendingString:name]);
}

static NSData *pattern(NSInteger width, NSInteger height) {
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc]
        initWithBitmapDataPlanes:NULL pixelsWide:width pixelsHigh:height bitsPerSample:8
        samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace
        bitmapFormat:NSBitmapFormatAlphaNonpremultiplied bytesPerRow:width * 4 bitsPerPixel:32];
    bitmap = [bitmap bitmapImageRepByRetaggingWithColorSpace:NSColorSpace.sRGBColorSpace];
    check(bitmap.bitmapData != nullptr, @"Cannot allocate synthetic source");
    std::memset(bitmap.bitmapData, 0, bitmap.bytesPerRow * bitmap.pixelsHigh);
    bitmap.size = NSMakeSize(width, height);
    for (NSInteger y = height / 10; y < height * 9 / 10; ++y) {
        for (NSInteger x = width / 10; x < width * 9 / 10; ++x) {
            unsigned char *pixel = bitmap.bitmapData + y * bitmap.bytesPerRow + x * 4;
            if (x < width * 2 / 5) {
                pixel[0] = 215; pixel[1] = 40; pixel[2] = 32; pixel[3] = 255;
                if (x >= width * 3 / 20 && x < width / 4 &&
                    y >= height * 3 / 20 && y < height * 3 / 10) {
                    pixel[0] = 245; pixel[1] = 205; pixel[2] = 30;
                }
            } else if (x >= width * 3 / 5) {
                pixel[0] = 30; pixel[1] = 90; pixel[2] = 230; pixel[3] = 255;
            } else if (y >= height * 3 / 10 && y < height * 7 / 10) {
                pixel[0] = 56; pixel[1] = 190; pixel[2] = 90; pixel[3] = 128;
            }
        }
    }
    return [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
}

struct Pixel { CGFloat red, green, blue, alpha; };

static Pixel pixelAt(NSBitmapImageRep *bitmap, NSInteger x, NSInteger y) {
    // Measure the encoded PNG's sRGB channel samples. colorAtX:y: can produce
    // an NSColor in a calibrated color space; converting that color again can
    // change the already-tagged sRGB values being tested here.
    NSUInteger raw[4] = {};
    [bitmap getPixel:raw atX:x y:y];
    BOOL alphaFirst = bitmap.hasAlpha && (bitmap.bitmapFormat & NSBitmapFormatAlphaFirst);
    NSUInteger rgb = alphaFirst ? 1 : 0;
    CGFloat alpha = bitmap.hasAlpha ? raw[alphaFirst ? 0 : 3] / 255. : 1;
    CGFloat divisor = 255;
    if (bitmap.hasAlpha && !(bitmap.bitmapFormat & NSBitmapFormatAlphaNonpremultiplied))
        divisor *= alpha;
    if (divisor == 0) return {0, 0, 0, 0};
    return {raw[rgb] / divisor, raw[rgb + 1] / divisor, raw[rgb + 2] / divisor, alpha};
}

static NSColor *sample(NSBitmapImageRep *bitmap, CGFloat x, CGFloat y, NSInteger scale) {
    NSInteger px = std::min(bitmap.pixelsWide - 1, (NSInteger)std::floor(x * scale));
    NSInteger py = std::min(bitmap.pixelsHigh - 1, (NSInteger)std::floor(y * scale));
    Pixel pixel = pixelAt(bitmap, px, py);
    return [NSColor colorWithSRGBRed:pixel.red green:pixel.green blue:pixel.blue alpha:pixel.alpha];
}

static void nearColor(NSColor *actual, NSColor *expected, CGFloat tolerance, NSString *message) {
    expected = [expected colorUsingColorSpace:NSColorSpace.sRGBColorSpace];
    check(std::abs(actual.redComponent - expected.redComponent) <= tolerance &&
          std::abs(actual.greenComponent - expected.greenComponent) <= tolerance &&
          std::abs(actual.blueComponent - expected.blueComponent) <= tolerance &&
          std::abs(actual.alphaComponent - expected.alphaComponent) <= tolerance,
          [NSString stringWithFormat:@"%@: actual RGBA=(%.6f, %.6f, %.6f, %.6f), expected=(%.6f, %.6f, %.6f, %.6f), tolerance=%.6f",
              message, actual.redComponent, actual.greenComponent, actual.blueComponent, actual.alphaComponent,
              expected.redComponent, expected.greenComponent, expected.blueComponent, expected.alphaComponent, tolerance]);
}

static NSDictionary *alphaGeometry(NSBitmapImageRep *bitmap, NSInteger scale, NSSize sourceSize) {
    NSInteger minX = bitmap.pixelsWide, minY = bitmap.pixelsHigh, maxX = -1, maxY = -1;
    for (NSInteger y = 0; y < bitmap.pixelsHigh; ++y) {
        for (NSInteger x = 0; x < bitmap.pixelsWide; ++x) {
            if (pixelAt(bitmap, x, y).alpha > 0.4) {
                minX = std::min(minX, x); minY = std::min(minY, y);
                maxX = std::max(maxX, x); maxY = std::max(maxY, y);
            }
        }
    }
    check(maxX >= minX && maxY >= minY, @"Portrait view rendered no visible pixels");
    double width = double(maxX - minX + 1) / scale, height = double(maxY - minY + 1) / scale;
    double centerX = double(minX + maxX + 1) / (2 * scale);
    double centerY = double(minY + maxY + 1) / (2 * scale);
    double fit = std::min(186. / sourceSize.width, 248. / sourceSize.height);
    // The source has a 10% transparent border on every side. The expected
    // nontransparent bounds therefore occupy 80% of its proportional fit.
    check(std::abs(width - sourceSize.width * fit * .8) <= 2 &&
          std::abs(height - sourceSize.height * fit * .8) <= 2 &&
          std::abs(centerX - 93) <= 1 && std::abs(centerY - 124) <= 1,
          [NSString stringWithFormat:@"Wrong centered proportional geometry at %ldx: %.2fx%.2f centered %.2f,%.2f",
              scale, width, height, centerX, centerY]);
    return @{@"render_scale": @(scale), @"alpha_threshold": @0.4,
             @"min_x_px": @(minX), @"min_y_px": @(minY), @"max_x_px": @(maxX), @"max_y_px": @(maxY),
             @"width_pt": @(width), @"height_pt": @(height), @"center_x_pt": @(centerX), @"center_y_pt": @(centerY)};
}

static NSBitmapImageRep *capture(NSImageView *view, NSInteger scale, NSColor *background, NSString *name) {
    NSGraphicsContext *before = NSGraphicsContext.currentContext;
    NSImage *image = view.image;
    NSRect frame = view.frame;
    NSBitmapImageRep *bitmap = nativePortraitSnapshot(view, scale, background);
    NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    writeData(png, name);
    check(bitmap.pixelsWide == 186 * scale && bitmap.pixelsHigh == 248 * scale &&
          NSEqualSizes(bitmap.size, NSMakeSize(186, 248)), @"Wrong bitmap pixel dimensions or point size");
    check(NSGraphicsContext.currentContext == before && view.image == image && NSEqualRects(view.frame, frame),
          @"Snapshot changed the current context or source view");
    check(view.window == nil, @"Offscreen fixture unexpectedly acquired a window");
    NSBitmapImageRep *decoded = [[NSBitmapImageRep alloc] initWithData:png];
    check(decoded && decoded.pixelsWide == bitmap.pixelsWide && decoded.pixelsHigh == bitmap.pixelsHigh &&
          decoded.bitsPerSample == 8 && !decoded.isPlanar &&
          decoded.samplesPerPixel == (decoded.hasAlpha ? 4 : 3) &&
          decoded.colorSpace.colorSpaceModel == NSColorSpaceModelRGB,
          @"Encoded PNG did not decode as the expected 8-bit RGB(A) pixels");
    return decoded;
}

static void mountedReceipt(NSImage *image) {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp finishLaunching];
    NSRect frame = NSMakeRect(460, 32, 186, 248);
    NSWindow *window = [[NSWindow alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless
                                                    backing:NSBackingStoreBuffered defer:NO];
    window.releasedWhenClosed = NO;
    window.level = NSFloatingWindowLevel;
    PortraitView *view = (PortraitView *)makePortraitView(image, window.contentView.bounds, @"Synthetic receipt");
    [window.contentView addSubview:view];
    [window orderFrontRegardless];
    @try {
        NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:3];
        while (!(window.occlusionState & NSWindowOcclusionStateVisible) && limit.timeIntervalSinceNow > 0) {
            NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:[NSDate dateWithTimeIntervalSinceNow:.02]
                                                   inMode:NSDefaultRunLoopMode dequeue:YES];
            if (event) [NSApp sendEvent:event];
        }
        [window display];
        view.didDraw = ^{};
        NSBitmapImageRep *bitmap = [view bitmapImageRepForCachingDisplayInRect:view.bounds];
        [view cacheDisplayInRect:view.bounds toBitmapImageRep:bitmap];
        nativePortraitSnapshot(view, 1, NSColor.clearColor);
        check(view.didDraw != nil, @"Offscreen drawing consumed the mounted ticket");
        [view displayForReceipt];
        check(view.didDraw == nil, @"Mounted screen draw failed to consume the ticket");
        [results addObject:@{@"name": @"mounted_receipt_excludes_bitmap_capture", @"passed": @YES}];
    } @finally {
        [window close];
    }
}

static void renderCases(void) {
    NSImage *image = [[NSImage alloc] initWithData:assets[@"portrait"]];
    NSImageView *view = makePortraitView(image, NSMakeRect(0, 0, 186, 248), @"Synthetic portrait");
    NSImageView *defaults = [NSImageView imageViewWithImage:image];
    check(view.image == image && view.imageScaling == NSImageScaleProportionallyUpOrDown &&
          view.imageAlignment == defaults.imageAlignment && view.imageAlignment == NSImageAlignCenter &&
          view.autoresizingMask == (NSViewWidthSizable | NSViewHeightSizable) &&
          [view.accessibilityLabel isEqual:@"Synthetic portrait"], @"Shared factory changed desktop portrait configuration");
    [results addObject:@{@"name": @"shared_factory_matches_pet_configuration", @"passed": @YES}];
    NSDictionary *options = @{@"expressions": @[], @"clips": @[
        @{@"name": @"Mirror", @"frames": @[@"portrait"], @"ms": @[@0], @"mirror": @YES}
    ]};
    WorkshopPlayer *player = [[WorkshopPlayer alloc] initWithView:view options:options];
    NSArray<NSString *> *backgroundNames = @[@"clear", @"light", @"dark"];
    NSArray<NSColor *> *backgrounds = @[
        NSColor.clearColor,
        [NSColor colorWithSRGBRed:245. / 255 green:245. / 255 blue:247. / 255 alpha:1],
        [NSColor colorWithSRGBRed:24. / 255 green:33. / 255 blue:43. / 255 alpha:1]
    ];
    NSColor *red = [NSColor colorWithSRGBRed:215. / 255 green:40. / 255 blue:32. / 255 alpha:1];
    NSColor *blue = [NSColor colorWithSRGBRed:30. / 255 green:90. / 255 blue:230. / 255 alpha:1];
    NSColor *yellow = [NSColor colorWithSRGBRed:245. / 255 green:205. / 255 blue:30. / 255 alpha:1];
    NSMutableDictionary<NSString *, NSBitmapImageRep *> *captured = [NSMutableDictionary new];
    // Produce both scales before assertions so a failed case retains every
    // normal/mirror PNG needed to diagnose drawing and density independently.
    for (NSInteger mirrored = 0; mirrored <= 1; ++mirrored) {
        NSString *pose = mirrored ? @"mirror" : @"normal";
        check([player select:mirrored ? @"Mirror" : @"待机" motionAllowed:NO], @"Real player could not select fixture pose");
        check(![[player state][@"playing"] boolValue], @"Static visual fixture started a motion timer");
        for (NSInteger scale = 1; scale <= 2; ++scale) {
            for (NSUInteger b = 0; b < backgrounds.count; ++b) {
                NSString *name = [NSString stringWithFormat:@"%@-%ldx-%@.png", pose, scale, backgroundNames[b]];
                captured[name] = capture(view, scale, backgrounds[b], name);
            }
        }
    }
    for (NSInteger mirrored = 0; mirrored <= 1; ++mirrored) {
        NSString *pose = mirrored ? @"mirror" : @"normal";
        for (NSInteger scale = 1; scale <= 2; ++scale) {
            NSMutableArray *geometries = [NSMutableArray new];
            for (NSUInteger b = 0; b < backgrounds.count; ++b) {
                NSString *name = [NSString stringWithFormat:@"%@-%ldx-%@.png", pose, scale, backgroundNames[b]];
                NSBitmapImageRep *bitmap = captured[name];
                nearColor(sample(bitmap, 46.5, 124, scale), mirrored ? blue : red, .025, @"Wrong left-side opaque color or mirror placement");
                nearColor(sample(bitmap, 139.5, 124, scale), mirrored ? red : blue, .025, @"Wrong right-side opaque color or mirror placement");
                CGFloat badgeX = mirrored ? 148.8 : 37.2;
                nearColor(sample(bitmap, badgeX, 98.425, scale), yellow, .025, @"Asymmetric top badge moved or flipped vertically");
                nearColor(sample(bitmap, badgeX, 149.575, scale), red, .025, @"Horizontal mirroring changed vertical pixel positions");
                NSColor *center = sample(bitmap, 93, 124, scale);
                if (b == 0) {
                    check(sample(bitmap, 3, 3, scale).alphaComponent < .01 &&
                          sample(bitmap, 10, 124, scale).alphaComponent < .01 &&
                          sample(bitmap, 93, 60, scale).alphaComponent < .01,
                          @"Transparent canvas margin became opaque");
                    nearColor(center, [NSColor colorWithSRGBRed:56. / 255 green:190. / 255 blue:90. / 255 alpha:128. / 255],
                              .025, @"Source semitransparency was lost");
                    [geometries addObject:alphaGeometry(bitmap, scale, image.size)];
                } else {
                    nearColor(sample(bitmap, 3, 3, scale), backgrounds[b], .01, @"Wrong opaque review background");
                    CGFloat alpha = 128. / 255;
                    NSColor *bg = backgrounds[b];
                    NSColor *expected = [NSColor colorWithSRGBRed:56. / 255 * alpha + bg.redComponent * (1 - alpha)
                        green:190. / 255 * alpha + bg.greenComponent * (1 - alpha)
                        blue:90. / 255 * alpha + bg.blueComponent * (1 - alpha) alpha:1];
                    nearColor(center, expected, .025, @"Semitransparent pixels did not composite over the requested background");
                }
            }
            [results addObject:@{@"name": [NSString stringWithFormat:@"%@_%ldx_geometry_alpha_backgrounds", pose, scale],
                                 @"passed": @YES, @"alpha_geometry": geometries}];
        }
    }
    for (NSString *pose in @[@"normal", @"mirror"]) {
        for (NSString *background in backgroundNames) {
            NSBitmapImageRep *one = captured[[NSString stringWithFormat:@"%@-1x-%@.png", pose, background]];
            NSBitmapImageRep *two = captured[[NSString stringWithFormat:@"%@-2x-%@.png", pose, background]];
            for (NSNumber *x in @[@3, @46.5, @93, @139.5, @180])
                nearColor(sample(one, x.doubleValue, 124, 1), sample(two, x.doubleValue, 124, 2), .025,
                          @"Interior color changed between offscreen render scales");
        }
    }
    [results addObject:@{@"name": @"cross_scale_interior_pixels", @"passed": @YES,
                         @"channel_tolerance": @0.025, @"edge_tolerance_pt": @2}];

    NSImage *tall = [[NSImage alloc] initWithData:assets[@"tall"]];
    NSImageView *tallView = makePortraitView(tall, NSMakeRect(0, 0, 186, 248), @"Tall synthetic portrait");
    NSMutableArray *tallGeometry = [NSMutableArray new];
    for (NSInteger scale = 1; scale <= 2; ++scale) {
        NSBitmapImageRep *bitmap = capture(tallView, scale, NSColor.clearColor,
            [NSString stringWithFormat:@"tall-%ldx-clear.png", scale]);
        [tallGeometry addObject:alphaGeometry(bitmap, scale, tall.size)];
    }
    [results addObject:@{@"name": @"tall_portrait_horizontal_centering", @"passed": @YES, @"alpha_geometry": tallGeometry}];
    BOOL rejected = NO;
    @try { nativePortraitSnapshot(view, 3, NSColor.clearColor); }
    @catch (NSException *exception) { rejected = [exception.name isEqual:NSInvalidArgumentException]; }
    check(rejected, @"Unsupported render scale was accepted");
    [results addObject:@{@"name": @"unsupported_scale_rejected", @"passed": @YES}];
    mountedReceipt(image);
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) {
            std::fprintf(stderr, "Usage: portrait-view-tests OUTPUT_DIRECTORY\n");
            return 2;
        }
        outputDirectory = [NSString stringWithUTF8String:argv[1]];
        NSFileManager *files = NSFileManager.defaultManager;
        BOOL isDirectory = NO;
        NSError *error = nil;
        BOOL exists = [files fileExistsAtPath:outputDirectory isDirectory:&isDirectory];
        NSArray *entries = exists && isDirectory ? [files contentsOfDirectoryAtPath:outputDirectory error:&error] : nil;
        if (!outputDirectory.isAbsolutePath || (exists && (!isDirectory || !entries || entries.count)) ||
            (!exists && ![files createDirectoryAtPath:outputDirectory withIntermediateDirectories:YES attributes:nil error:&error])) {
            std::fprintf(stderr, "Fixture output must be a new or empty absolute directory\n");
            return 2;
        }
        results = [NSMutableArray new];
        assets = [NSMutableDictionary new];
        NSMutableDictionary *report = [@{
            @"schema_version": @1, @"platform": @"macOS AppKit", @"fixtures": @"synthetic in-memory asymmetric transparent pixels",
            @"render_scale_kind": @"offscreen_render_scale", @"viewport_pt": @{@"width": @186, @"height": @248},
            @"pixel_measurement": @"Decoded PNG raw 8-bit sRGB channels with explicit alpha ordering and premultiplication",
            @"scope": @"NSImageView layout, transparency, compositing and real-player mirroring; no original-character visual sign-off",
            @"os": NSProcessInfo.processInfo.operatingSystemVersionString,
            @"commit": NSProcessInfo.processInfo.environment[@"GITHUB_SHA"] ?: @"local", @"cases": results
        } mutableCopy];
        int code = 0;
        @try {
            [NSApplication sharedApplication];
            assets[@"portrait"] = pattern(80, 40);
            assets[@"tall"] = pattern(40, 80);
            writeData(assets[@"portrait"], @"synthetic-source.png");
            writeData(assets[@"tall"], @"synthetic-tall-source.png");
            renderCases();
            report[@"passed"] = @YES;
        } @catch (NSException *exception) {
            report[@"passed"] = @NO;
            report[@"error"] = exception.reason ?: exception.name;
            code = 1;
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:report
            options:NSJSONWritingPrettyPrinted | NSJSONWritingSortedKeys error:&error];
        if (!json || ![json writeToFile:[outputDirectory stringByAppendingPathComponent:@"report.json"]
            options:NSDataWritingWithoutOverwriting error:&error]) {
            std::fprintf(stderr, "Cannot write portrait fixture report: %s\n", error.description.UTF8String);
            return 2;
        }
        std::printf("%s\n", [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding].UTF8String);
        return code;
    }
}
