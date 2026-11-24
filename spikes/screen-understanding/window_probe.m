// Standalone local experiment. The only allowed pixels belong to this process's synthetic window.
#import <AppKit/AppKit.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <sys/resource.h>

static void report(NSDictionary *row) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:row options:NSJSONWritingSortedKeys error:NULL];
    if (data) {
        fwrite(data.bytes, 1, data.length, stdout);
        fputc('\n', stdout);
        fflush(stdout);
    }
}

@interface FixtureView : NSView
@end
@implementation FixtureView
- (void)drawRect:(NSRect)dirty {
    [[NSColor colorWithSRGBRed:0 green:1 blue:0 alpha:1] setFill];
    NSRectFill(self.bounds);
    [[NSColor colorWithSRGBRed:0 green:0 blue:1 alpha:1] setFill];
    NSRectFill(NSMakeRect(0, 0, self.bounds.size.width / 2, self.bounds.size.height));
}
@end

static NSDictionary *pixels(CGImageRef image) {
    size_t width = CGImageGetWidth(image), height = CGImageGetHeight(image);
    if (width != 320 || height != 200)
        return @{@"width": @(width), @"height": @(height), @"matches_fixture": @NO};
    NSMutableData *rgba = [NSMutableData dataWithLength:width * height * 4];
    CGColorSpaceRef colors = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef ctx = CGBitmapContextCreate(rgba.mutableBytes, width, height, 8, width*4, colors,
                                             kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(colors);
    if (!ctx)
        return @{@"matches_fixture": @NO};
    CGContextDrawImage(ctx, CGRectMake(0, 0, width, height), image);
    CGContextRelease(ctx);
    const uint8_t *bytes = rgba.bytes;
    NSUInteger blue = 0, green = 0, other = 0;
    for (NSUInteger i = 0; i < width * height; ++i) {
        const uint8_t *p = bytes + 4*i;
        if (p[0] < 75 && p[1] < 75 && p[2] > 170 && p[3] > 230)
            ++blue;
        else if (p[0] < 75 && p[1] > 170 && p[2] < 75 && p[3] > 230)
            ++green;
        else
            ++other;
    }
    return @{@"width": @(width), @"height": @(height), @"rgba_bytes": @(rgba.length),
             @"blue_pixels": @(blue), @"green_pixels": @(green), @"other_pixels": @(other),
             @"matches_fixture": @(blue > 30000 && green > 30000 && other < 1500)};
}

@interface WindowProbe : NSObject<NSApplicationDelegate, SCContentSharingPickerObserver>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, strong) NSWindow *excludedWindow;
@property(nonatomic, copy) NSString *mode;
@property(nonatomic) CGWindowID fixtureID;
@property(nonatomic) NSUInteger calls;
@property(nonatomic) NSTimeInterval deadline;
@property(nonatomic) BOOL ended;
@property(nonatomic) BOOL revoked;
@end

@implementation WindowProbe
- (void)finish:(NSString *)outcome details:(NSDictionary *)details {
    if (self.ended)
        return;
    self.ended = YES;
    if ([self.mode isEqualToString:@"picker"]) {
        SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
        [picker removeObserver:self];
        picker.active = NO;
    }
    NSMutableDictionary *row = [details mutableCopy] ?: [NSMutableDictionary new];
    row[@"outcome"] = outcome;
    row[@"mode"] = self.mode;
    row[@"capture_calls"] = @(self.calls);
    report(row);
    [NSApp terminate:nil];
}

- (NSString *)leaseFailure {
    if (self.revoked)
        return @"revoked";
    if (NSProcessInfo.processInfo.systemUptime >= self.deadline)
        return @"expired";
    if (!self.window.visible || self.window.windowNumber != self.fixtureID)
        return @"target_closed_or_changed";
    return nil;
}

- (void)capture:(SCContentFilter *)filter window:(SCWindow *)target {
    if (self.ended || self.calls)
        return;
    NSString *failure = [self leaseFailure];
    if (failure) {
        [self finish:failure details:nil];
        return;
    }
    SCRunningApplication *owner = target.owningApplication;
    if (!target || target.windowID != self.fixtureID || !owner.bundleIdentifier.length ||
        owner.processID != NSProcessInfo.processInfo.processIdentifier ||
        ![owner.bundleIdentifier isEqualToString:NSBundle.mainBundle.bundleIdentifier] ||
        filter.style != SCShareableContentStyleWindow || filter.includedWindows.count != 1 ||
        filter.includedWindows.firstObject.windowID != self.fixtureID) {
        [self finish:@"target_unknown_or_excluded" details:nil];
        return;
    }
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = 320;
    config.height = 200;
    config.capturesAudio = NO;
    config.captureMicrophone = NO;
    config.showsCursor = NO;
    config.includeChildWindows = NO;
    config.ignoreShadowsSingleWindow = YES;
    ++self.calls;
    NSTimeInterval started = NSProcessInfo.processInfo.systemUptime;
    [SCScreenshotManager captureImageWithFilter:filter configuration:config
                             completionHandler:^(CGImageRef image, NSError *error) {
        if (image)
            CGImageRetain(image);
        dispatch_async(dispatch_get_main_queue(), ^{
            NSString *late = [self leaseFailure];
            NSMutableDictionary *result = [NSMutableDictionary new];
            result[@"latency_ms"] = @((NSProcessInfo.processInfo.systemUptime - started) * 1000.0);
            struct rusage usage = {0};
            if (getrusage(RUSAGE_SELF, &usage) == 0)
                result[@"peak_rss_bytes"] = @(usage.ru_maxrss);
            if (image && !late)
                [result addEntriesFromDictionary:pixels(image)];
            if (image)
                CGImageRelease(image);
            if (error)
                result[@"sck_error_code"] = @(error.code);
            [self finish:late ?: (error ? @"capture_failed" :
                          ([result[@"matches_fixture"] boolValue] ? @"captured_synthetic_window" : @"unexpected_pixels"))
                   details:result];
        });
    }];
    if ([self.mode isEqualToString:@"revoke-in-flight"])
        self.revoked = YES;
}

- (void)searchOwnWindow {
    [SCShareableContent getCurrentProcessShareableContentWithCompletionHandler:
        ^(SCShareableContent *content, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self.ended)
                    return;
                SCWindow *target = nil;
                for (SCWindow *window in content.windows)
                    if (window.windowID == self.fixtureID) {
                        target = window;
                        break;
                    }
                if (!target) {
                    [self finish:@"own_fixture_unavailable" details:@{@"sck_error_code": @(error.code)}];
                    return;
                }
                if ([self.mode isEqualToString:@"excluded"]) {
                    for (SCWindow *window in content.windows)
                        if (window.windowID == self.excludedWindow.windowNumber) {
                            target = window;
                            break;
                        }
                    if (target.windowID == self.fixtureID) {
                        [self finish:@"excluded_fixture_unavailable" details:nil];
                        return;
                    }
                }
                SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:target];
                if ([self.mode isEqualToString:@"expired"])
                    self.deadline = 0;
                else if ([self.mode isEqualToString:@"revoked"])
                    self.revoked = YES;
                else if ([self.mode isEqualToString:@"closed"])
                    [self.window close];
                [self capture:filter window:[self.mode isEqualToString:@"unknown"] ? nil : target];
            });
        }];
}

- (NSWindow *)makeWindow:(CGFloat)x title:(NSString *)title {
    NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(x, 360, 320, 200)
                                                 styleMask:NSWindowStyleMaskBorderless
                                                   backing:NSBackingStoreBuffered defer:NO];
    window.title = title;
    window.contentView = [[FixtureView alloc] initWithFrame:NSMakeRect(0, 0, 320, 200)];
    window.level = NSFloatingWindowLevel;
    window.hasShadow = NO;
    window.releasedWhenClosed = NO;
    [window orderFrontRegardless];
    return window;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.window = [self makeWindow:240 title:@"U-AETHERIA M2.3 Synthetic Blue-Green" ];
    self.fixtureID = (CGWindowID)self.window.windowNumber;
    self.deadline = NSProcessInfo.processInfo.systemUptime + 30;
    BOOL tcc = CGPreflightScreenCaptureAccess();
    report(@{@"event": @"preflight", @"screen_recording": @(tcc), @"fixture_window_created": @(self.fixtureID != 0),
             @"camera_picker_property": @([SCContentSharingPickerConfiguration instancesRespondToSelector:NSSelectorFromString(@"setShowsCameraControl:")]),
             @"mic_picker_property": @([SCContentSharingPickerConfiguration instancesRespondToSelector:NSSelectorFromString(@"setShowsMicrophoneControl:")]),
             @"display_excluding_applications_api": @([SCContentFilter instancesRespondToSelector:@selector(initWithDisplay:excludingApplications:exceptingWindows:)])});
    if ([self.mode isEqualToString:@"require-tcc"] && !tcc) {
        [self finish:@"tcc_not_granted" details:nil];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 29 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [self finish:@"timeout" details:nil];
    });
    if ([@[@"picker", @"excluded"] containsObject:self.mode])
        self.excludedWindow = [self makeWindow:600 title:@"U-AETHERIA M2.3 Synthetic Excluded"];
    if ([self.mode isEqualToString:@"picker"]) {
        [NSApp activate];
        SCContentSharingPickerConfiguration *config = [SCContentSharingPickerConfiguration new];
        config.allowedPickerModes = SCContentSharingPickerModeSingleWindow;
        config.excludedWindowIDs = @[@(self.excludedWindow.windowNumber)];
        config.excludedBundleIDs = @[@"org.uaetheria.spike.synthetic-excluded"];
        config.allowsChangingSelectedContent = NO;
        SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
        picker.defaultConfiguration = config;
        picker.maximumStreamCount = @1;
        [picker addObserver:self];
        picker.active = YES;
        [picker present];
        report(@{@"event": @"picker_present_called", @"window_exclusions": @1, @"bundle_exclusions": @1});
    } else {
        [self searchOwnWindow];
    }
}

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didCancelForStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self finish:@"picker_cancelled" details:@{@"nil_stream": @(stream == nil)}];
    });
}

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didUpdateWithFilter:(SCContentFilter *)filter
                   forStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        report(@{@"event": @"picker_updated", @"nil_stream": @(stream == nil), @"window_count": @(filter.includedWindows.count)});
        if (stream || filter.style != SCShareableContentStyleWindow || filter.includedWindows.count != 1) {
            [self finish:@"picker_scope_rejected" details:nil];
            return;
        }
        [self capture:filter window:filter.includedWindows.firstObject];
    });
}

- (void)contentSharingPickerStartDidFailWithError:(NSError *)error {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self finish:@"picker_failed" details:@{@"sck_error_code": @(error.code)}];
    });
}
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSString *mode = argc == 2 ? [NSString stringWithUTF8String:argv[1]] : nil;
        if (![@[@"own-window", @"require-tcc", @"unknown", @"closed", @"expired", @"revoked", @"revoke-in-flight", @"excluded", @"picker"] containsObject:mode ?: @""])
            return 2;
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        WindowProbe *probe = [WindowProbe new];
        probe.mode = mode;
        app.delegate = probe;
        [app run];
    }
    return 0;
}
