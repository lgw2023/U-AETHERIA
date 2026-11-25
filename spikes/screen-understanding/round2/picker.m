#import "probe.h"
#import <os/log.h>

static BOOL matchingSession(uid_t expected, BOOL requireConsole) {
#ifdef SPIKE_IDENTITY_ONLY
    (void)expected;
    (void)requireConsole;
    return NO;
#else
    if (!expected || expected != geteuid())
        return NO;
    NSDictionary *session = CFBridgingRelease(CGSessionCopyCurrentDictionary());
    return (!requireConsole || [session[(__bridge NSString *)kCGSessionOnConsoleKey] boolValue]) &&
           [session[(__bridge NSString *)kCGSessionLoginDoneKey] boolValue] &&
           [session[(__bridge NSString *)kCGSessionUserIDKey] unsignedIntValue] == expected;
#endif
}

BOOL sessionAllowsProbe(uid_t expected, NSString *mode) {
    // Crash tests hold a built-in PNG and may run in the inactive test Aqua session.
    return matchingSession(expected, ![mode isEqualToString:@"crash"]);
}

static BOOL usesSyntheticFrame(NSString *mode) {
    return [mode isEqualToString:@"lifecycle"] || [mode isEqualToString:@"crash"];
}

BOOL signedInSession(uid_t expected) {
    return matchingSession(expected, NO);
}

static NSURL *fixtureBundleURL(void) {
    NSURL *host = NSBundle.mainBundle.bundleURL;
#ifdef SPIKE_HELPER
    // Capture.xpc is nested under Host.app/Contents/XPCServices.
    for (NSUInteger level = 0; level < 3; ++level)
        host = host.URLByDeletingLastPathComponent;
#endif
    return [host.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"AetheriaBlueGreen.app"
                                                              isDirectory:YES].URLByResolvingSymlinksInPath;
}

static BOOL fixtureLaunchMatches(pid_t pid) {
    NSURL *fixture = fixtureBundleURL();
    NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
    NSURL *executable = [fixture URLByAppendingPathComponent:@"Contents/MacOS/BlueGreen"];
    return app && !app.terminated && [app.bundleIdentifier isEqualToString:@FIXTURE_ID] &&
        [app.bundleURL.URLByResolvingSymlinksInPath.path isEqualToString:fixture.path] &&
        [app.executableURL.URLByResolvingSymlinksInPath.path isEqualToString:executable.path];
}

static BOOL fixtureWindowMatches(pid_t pid, CGWindowID window, NSMutableDictionary *diagnostics) {
    // Quartz encodes CGWindowIDs as pointer-sized values in an array without callbacks.
    const void *windowID = (const void *)(uintptr_t)window;
    CFArrayRef ids = CFArrayCreate(kCFAllocatorDefault, &windowID, 1, NULL);
    if (!ids)
        return NO;
    NSArray *info = CFBridgingRelease(CGWindowListCreateDescriptionFromArray(ids));
    CFRelease(ids);
    NSDictionary *entry = info.count == 1 ? info.firstObject : nil;
    BOOL matches = [entry[(__bridge NSString *)kCGWindowNumber] unsignedIntValue] == window &&
                   [entry[(__bridge NSString *)kCGWindowOwnerPID] intValue] == pid;
    diagnostics[@"window_record_count"] = @(info.count);
    diagnostics[@"window_record_matches"] = @(matches);
    return matches;
}

NSDictionary *fixtureIdentity(pid_t pid, CGWindowID window) {
    NSMutableDictionary *identity = [@{@"event": @"fixture_identity"} mutableCopy];
    BOOL matchesLaunch = fixtureLaunchMatches(pid);
    identity[@"fixture_launch_matches"] = @(matchesLaunch);
    BOOL matches = matchesLaunch && fixtureWindowMatches(pid, window, identity);
    identity[@"matches"] = @(matches);
    return identity;
}

// CGRectNull and other non-finite SDK values cannot be serialized as JSON numbers.
static id rectReceipt(CGRect rect) {
    if (!isfinite(rect.origin.x) || !isfinite(rect.origin.y) ||
        !isfinite(rect.size.width) || !isfinite(rect.size.height))
        return NSNull.null;
    return @[@(rect.origin.x), @(rect.origin.y), @(rect.size.width), @(rect.size.height)];
}

@interface PickerProbe ()
@property(nonatomic) uid_t uid;
@property(nonatomic) pid_t fixturePID;
@property(nonatomic) CGWindowID windowID;
@property(nonatomic, copy) NSString *mode;
@property(nonatomic, copy) void (^event)(NSDictionary *);
@property(nonatomic, copy) void (^done)(NSDictionary *);
@property(nonatomic, strong) NSUUID *generation;
@property(nonatomic, strong) SCContentSharingPicker *picker;
@property(nonatomic, strong) NSMutableArray *notifications;
@property(nonatomic, strong) NSTimer *deadline;
@property(nonatomic, strong) NSTimer *poll;
@property(nonatomic) CGImageRef heldFrame;
@property(nonatomic, copy) NSString *frameSource;
@property(nonatomic, copy) NSDictionary *heldPixels;
@property(nonatomic) BOOL initialPreflight;
@property(nonatomic) NSUInteger captureCalls;
@end

@implementation PickerProbe
- (instancetype)initWithUID:(uid_t)uid fixturePID:(pid_t)pid window:(CGWindowID)window
                    options:(NSString *)mode event:(void (^)(NSDictionary *))event
                       done:(void (^)(NSDictionary *))done {
    self = [super init];
    if (self) {
        _uid = uid;
        _fixturePID = pid;
        _windowID = window;
        _mode = [mode copy];
        _event = [event copy];
        _done = [done copy];
    }
    return self;
}

- (NSString *)invalidReasonRequiringWindow:(BOOL)requiresWindow {
    if (!sessionAllowsProbe(self.uid, self.mode))
        return @"session_inactive";
    if (!usesSyntheticFrame(self.mode) && CGPreflightScreenCaptureAccess() != self.initialPreflight)
        return @"permission_changed";
    if (!fixtureLaunchMatches(self.fixturePID) ||
        (requiresWindow && !fixtureWindowMatches(self.fixturePID, self.windowID, nil)))
        return @"fixture_closed_or_changed";
    return nil;
}

- (void)start {
    self.generation = [NSUUID UUID];
    if (!sessionAllowsProbe(self.uid, self.mode)) {
        [self stop:@"isolated_console_required"];
        return;
    }
    if (![self.mode isEqualToString:@"crash"]) {
        self.initialPreflight = CGPreflightScreenCaptureAccess();
        self.event(@{@"event": @"preflight", @"screen_recording": @(self.initialPreflight)});
    }
    NSDictionary *identity = fixtureIdentity(self.fixturePID, self.windowID);
    self.event(identity);
    if (![identity[@"fixture_launch_matches"] boolValue]) {
        [self stop:@"fixture_identity_unavailable"];
        return;
    }
    self.notifications = [NSMutableArray new];
    NSNotificationCenter *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    for (NSString *notification in @[NSWorkspaceWillSleepNotification, NSWorkspaceSessionDidResignActiveNotification]) {
        id token = [workspace addObserverForName:notification object:nil queue:NSOperationQueue.mainQueue
                                     usingBlock:^(NSNotification *note) {
            [self stop:[note.name isEqualToString:NSWorkspaceWillSleepNotification] ? @"will_sleep" : @"session_resigned"];
        }];
        [self.notifications addObject:token];
    }
    NSTimeInterval timeout = [self.mode isEqualToString:@"cancel"] ? 40 : 100;
    self.deadline = [NSTimer scheduledTimerWithTimeInterval:timeout repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        [self stop:@"timeout"];
    }];
    self.poll = [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *timer) {
        (void)timer;
        NSString *reason = [self invalidReasonRequiringWindow:self.captureCalls != 0];
        if (reason) [self stop:reason];
    }];

    if (usesSyntheticFrame(self.mode)) {
        self.heldFrame = createSyntheticFrame();
        if (!self.heldFrame) {
            [self stop:@"synthetic_fixture_unavailable"];
            return;
        }
        NSMutableDictionary *row = [processIdentity() mutableCopy];
        self.frameSource = @"built_in_synthetic";
        row[@"frame_source"] = self.frameSource;
        row[@"event"] = @"synthetic_frame_held";
        row[@"held_frames"] = @1;
        self.event(row);
        return;
    }

    SCContentSharingPickerConfiguration *config = [SCContentSharingPickerConfiguration new];
    config.allowedPickerModes = SCContentSharingPickerModeSingleWindow;
    config.excludedBundleIDs = [self.mode isEqualToString:@"reject"] ? @[] : @[@HOST_ID, @DECOY_ID];
    config.allowsChangingSelectedContent = NO;
    self.picker = SCContentSharingPicker.sharedPicker;
    self.picker.defaultConfiguration = config;
    self.picker.maximumStreamCount = @1;
    [self.picker addObserver:self];
    self.picker.active = YES;
    [self.picker presentPickerUsingContentStyle:SCShareableContentStyleWindow];
    self.event(@{@"event": @"picker_presented", @"display_enabled": @NO,
                 @"excluded_bundle_count": @(config.excludedBundleIDs.count)});
}

- (void)finish:(NSString *)reason pixels:(NSDictionary *)pixels {
    if (!self.generation)
        return;
    self.generation = nil;
    [self.deadline invalidate];
    [self.poll invalidate];
    NSNotificationCenter *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    for (id token in self.notifications)
        [workspace removeObserver:token];
    [self.notifications removeAllObjects];
    [self.picker removeObserver:self];
    self.picker.active = NO;
    self.picker = nil;
    BOOL droppedFrame = self.heldFrame != NULL;
    if (self.heldFrame) {
        CGImageRelease(self.heldFrame);
        self.heldFrame = NULL;
    }
    NSMutableDictionary *row = [(pixels ?: self.heldPixels) mutableCopy] ?: [NSMutableDictionary new];
    row[@"frame_source"] = self.frameSource ?: @"none";
    row[@"outcome"] = reason;
    if (usesSyntheticFrame(self.mode))
        row[@"synthetic_buffer"] = @YES;
    row[@"capture_calls"] = @(self.captureCalls);
    row[@"artifacts"] = @0;
    row[@"picker_active"] = @NO;
    row[@"observer_bound"] = @NO;
    row[@"generation_active"] = @NO;
    row[@"held_frame_released"] = @(droppedFrame);
    row[@"held_frames_remaining"] = @0;
    row[@"image_files_created"] = @0;
    row[@"image_fds_created"] = @0;
    if ([self.mode isEqualToString:@"crash"])
        os_log(OS_LOG_DEFAULT, "U-AETHERIA synthetic cleanup: outcome=%{public}s frame_released=%{public}d",
               reason.UTF8String, droppedFrame);
    self.done(row);
}

- (void)stop:(NSString *)reason {
    [self finish:reason pixels:nil];
}

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didCancelForStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!self.generation) return;
        self.event(@{@"event": @"didCancelFor", @"nil_stream": @(stream == nil)});
        [self stop:(stream == nil ? @"picker_cancelled" : @"unexpected_stream")];
    });
}

- (void)contentSharingPickerStartDidFailWithError:(NSError *)error {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!self.generation) return;
        self.event(@{@"event": @"picker_start_failed", @"error_code": @(error.code)});
        [self stop:@"picker_failed"];
    });
}

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didUpdateWithFilter:(SCContentFilter *)filter
                   forStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!self.generation) return;
        if (self.captureCalls) {
            [self stop:@"duplicate_picker_update"];
            return;
        }
        SCWindow *target = filter.includedWindows.firstObject;
        BOOL targetMatches = target.windowID == self.windowID &&
            target.owningApplication.processID == self.fixturePID &&
            [target.owningApplication.bundleIdentifier isEqualToString:@FIXTURE_ID];
        self.event(@{@"event": @"didUpdateWith", @"nil_stream": @(stream == nil),
                     @"filter_style": @(filter.style), @"window_count": @(filter.includedWindows.count),
                     @"display_count": @(filter.includedDisplays.count), @"target_matches": @(targetMatches)});
        if (stream || !filter || filter.style != SCShareableContentStyleWindow ||
            filter.includedWindows.count != 1 || filter.includedDisplays.count || !targetMatches) {
            [self stop:@"picker_scope_rejected"];
            return;
        }
        if ([self.mode isEqualToString:@"cancel"] || [self.mode isEqualToString:@"reject"]) {
            [self stop:@"capture_disabled_for_negative_case"];
            return;
        }
        NSString *reason = [self invalidReasonRequiringWindow:YES];
        if (reason) {
            [self stop:reason];
            return;
        }
        [self capture:filter];
    });
}

- (void)capture:(SCContentFilter *)filter {
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = WIDTH;
    config.height = HEIGHT;
    config.capturesAudio = NO;
    config.captureMicrophone = NO;
    config.showsCursor = NO;
    config.includeChildWindows = NO;
    config.ignoreShadowsSingleWindow = YES;
    NSUUID *generation = self.generation;
    ++self.captureCalls;
    CGRect rect = filter.contentRect;
    CGFloat scale = filter.pointPixelScale;
    CGFloat pixelWidth = rect.size.width * scale, pixelHeight = rect.size.height * scale;
    self.event(@{@"event": @"captureImage_called", @"capture_calls": @(self.captureCalls),
                 @"content_rect_points": rectReceipt(rect),
                 @"point_pixel_scale": isfinite(scale) ? @(scale) : NSNull.null,
                 @"content_size_pixels": isfinite(pixelWidth) && isfinite(pixelHeight) ?
                     @[@(pixelWidth), @(pixelHeight)] : NSNull.null,
                 @"destination_rect_pixels": rectReceipt(config.destinationRect),
                 @"should_be_opaque": @(config.shouldBeOpaque),
                 @"requested_size_pixels": @[@(config.width), @(config.height)],
                 @"scales_to_fit": @(config.scalesToFit), @"preserves_aspect_ratio": @(config.preservesAspectRatio),
                 @"capture_resolution": @(config.captureResolution)});
    [SCScreenshotManager captureImageWithFilter:filter configuration:config
                             completionHandler:^(CGImageRef image, NSError *error) {
        if (image) CGImageRetain(image);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.generation != generation) {
                if (image) CGImageRelease(image);
                self.event(@{@"event": @"stale_capture_discarded", @"image_released": @(image != NULL)});
                return;
            }
            NSString *reason = [self invalidReasonRequiringWindow:YES];
            if (reason || error || !image) {
                if (image) CGImageRelease(image);
                [self finish:reason ?: @"capture_failed" pixels:@{@"error_code": @(error.code)}];
                return;
            }
            BOOL hold = [self.mode isEqualToString:@"hold"];
            NSDictionary *pixels = validatePixels(image, hold ? &self->_heldFrame : NULL);
            CGImageRelease(image);
            if (![pixels[@"matches_fixture"] boolValue]) {
                self.frameSource = @"captured_unvalidated";
                [self finish:@"unexpected_pixels" pixels:pixels];
                return;
            }
            self.frameSource = @"captured_validated_fixture";
            if (self.heldFrame) {
                self.heldPixels = pixels;
                self.event(@{@"event": @"frame_held", @"frame_source": self.frameSource,
                             @"matches_fixture": @YES, @"held_frames": @1});
                return;
            }
            [self finish:@"captured_synthetic_window" pixels:pixels];
        });
    }];
}
@end
