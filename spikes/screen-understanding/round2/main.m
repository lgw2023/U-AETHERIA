#import "probe.h"
#import <xpc/xpc.h>

static NSData *json(NSDictionary *row) {
    return [NSJSONSerialization dataWithJSONObject:row options:NSJSONWritingSortedKeys error:NULL];
}

void report(NSDictionary *row) {
    NSMutableDictionary *record = [row mutableCopy];
    record[@"unix_time"] = @(NSDate.date.timeIntervalSince1970);
    NSData *data = json(record);
    if (data) {
        fwrite(data.bytes, 1, data.length, stdout);
        fputc('\n', stdout);
        fflush(stdout);
    }
}

NSDictionary *processIdentity(void) {
    return @{@"bundle_id": NSBundle.mainBundle.bundleIdentifier, @"pid": @(getpid()), @"ppid": @(getppid()),
             @"filter_secure_coding": @([SCContentFilter conformsToProtocol:@protocol(NSSecureCoding)])};
}

static NSDictionary *screenRecordingState(NSString *mode) {
    BOOL preflight = CGPreflightScreenCaptureAccess();
    NSMutableDictionary *row = [processIdentity() mutableCopy];
    row[@"outcome"] = @"preflight";
    row[@"screen_recording"] = @(preflight);
    if ([mode isEqualToString:@"request"]) {
        BOOL granted = preflight || CGRequestScreenCaptureAccess();
        row[@"request_returned"] = @(granted);
        if (preflight)
            row[@"outcome"] = @"already_authorized";
        else
            row[@"outcome"] = granted ? @"restart_required" : @"request_not_granted";
    }
    return row;
}

// A deterministic 2 × 2 RGBA PNG. Capture bytes never enter this protocol.
static const uint8_t png[] = {
    137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82,
    0, 0, 0, 2, 0, 0, 0, 2, 8, 6, 0, 0, 0, 114, 182, 13,
    36, 0, 0, 0, 17, 73, 68, 65, 84, 120, 156, 99, 96, 96, 248, 255,
    159, 1, 4, 97, 12, 0, 65, 208, 7, 249, 187, 172, 182, 209, 0, 0,
    0, 0, 73, 69, 78, 68, 174, 66, 96, 130,
};

CGImageRef createSyntheticFrame(void) {
    CGDataProviderRef source = CGDataProviderCreateWithData(NULL, png, sizeof(png), NULL);
    if (!source)
        return NULL;
    CGImageRef image = CGImageCreateWithPNGDataProvider(source, NULL, false, kCGRenderingIntentDefault);
    CGDataProviderRelease(source);
    return image;
}

NSDictionary *consumeSyntheticPNG(const void *bytes, size_t length) {
    if (!bytes || length != sizeof(png) || memcmp(bytes, png, length) != 0)
        return @{@"outcome": @"synthetic_input_rejected"};
    uint8_t receiver[sizeof(png)];
    memcpy(receiver, bytes, length);
    NSString *digest = sha256(receiver, length);
    clearBytes(receiver, sizeof(receiver));
    return @{@"outcome": @"mock_processed", @"bytes": @(length), @"sha256": digest,
             @"receiver_copy_released": @YES, @"attachments_created": @0, @"network_requests": @0};
}

#ifdef SPIKE_HELPER
static void putRow(xpc_object_t message, NSDictionary *row) {
    NSData *data = json(row);
    xpc_dictionary_set_data(message, "metadata", data.bytes, data.length);
}

static PickerProbe *activePicker;

static void reply(xpc_connection_t peer, xpc_object_t request, NSDictionary *row) {
    xpc_object_t response = xpc_dictionary_create_reply(request);
    if (response) {
        putRow(response, row);
        xpc_connection_send_message(peer, response);
    }
}

static void acceptPeer(xpc_connection_t peer) {
    if (xpc_connection_set_peer_code_signing_requirement(peer, SPIKE_HOST_REQUIREMENT) != 0) {
        xpc_connection_cancel(peer);
        return;
    }
    xpc_connection_set_target_queue(peer, dispatch_get_main_queue());
    __weak xpc_connection_t connection = peer;
    __block BOOL pickerStarted = NO;
    __block PickerProbe *picker;
    xpc_connection_set_event_handler(peer, ^(xpc_object_t request) {
        xpc_connection_t client = connection;
        if (xpc_get_type(request) == XPC_TYPE_ERROR) {
            [picker stop:@"connection_invalidated"];
            picker = nil;
            return;
        }
        if (!client || xpc_get_type(request) != XPC_TYPE_DICTIONARY ||
            xpc_connection_get_euid(client) != geteuid())
            return;
        const char *operation = xpc_dictionary_get_string(request, "operation");
        if (!operation)
            return;
        NSString *mode = @(operation);
        if ([mode isEqualToString:@"auth"]) {
            size_t length = 0;
            const void *bytes = xpc_dictionary_get_data(request, "fixture_png", &length);
            NSMutableDictionary *row = [consumeSyntheticPNG(bytes, length) mutableCopy];
            [row addEntriesFromDictionary:processIdentity()];
            row[@"client_pid"] = @(xpc_connection_get_pid(client));
            reply(client, request, row);
            return;
        }
        uid_t uid = (uid_t)xpc_dictionary_get_uint64(request, "uid");
        if ([mode isEqualToString:@"fixture-check"] && signedInSession(uid)) {
            pid_t pid = (pid_t)xpc_dictionary_get_uint64(request, "fixture_pid");
            CGWindowID window = (CGWindowID)xpc_dictionary_get_uint64(request, "window_id");
            NSMutableDictionary *row = [fixtureIdentity(pid, window) mutableCopy];
            [row addEntriesFromDictionary:processIdentity()];
            reply(client, request, row);
            return;
        }
        if (!sessionAllowsProbe(uid, mode)) {
            reply(client, request, @{@"outcome": @"isolated_console_required"});
            return;
        }
        if ([mode isEqualToString:@"request"] || [mode isEqualToString:@"preflight"]) {
            reply(client, request, screenRecordingState(mode));
            return;
        }
        if (activePicker || pickerStarted ||
            ![@[@"select", @"cancel", @"reject", @"hold", @"lifecycle", @"crash"] containsObject:mode]) {
            reply(client, request, @{@"outcome": @"picker_request_rejected"});
            return;
        }
        pickerStarted = YES;
        picker = [[PickerProbe alloc] initWithUID:uid
                    fixturePID:(pid_t)xpc_dictionary_get_uint64(request, "fixture_pid")
                         window:(CGWindowID)xpc_dictionary_get_uint64(request, "window_id")
                        options:mode event:^(NSDictionary *row) {
            xpc_connection_t current = connection;
            if (!current) return;
            xpc_object_t event = xpc_dictionary_create(NULL, NULL, 0);
            putRow(event, row);
            xpc_connection_send_message(current, event);
        } done:^(NSDictionary *row) {
            xpc_connection_t current = connection;
            if (current) reply(current, request, row);
            activePicker = nil;
        }];
        activePicker = picker;
        [picker start];
    });
    xpc_connection_resume(peer);
}

int main(void) {
    xpc_main(acceptPeer);
}
#else
static NSDictionary *readRow(xpc_object_t message) {
    size_t length = 0;
    const void *bytes = xpc_dictionary_get_data(message, "metadata", &length);
    if (!bytes || !length || length > 8192)
        return nil;
    id row = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:bytes length:length]
                                            options:0 error:NULL];
    return [row isKindOfClass:NSDictionary.class] ? row : nil;
}

static void showRestartRequired(void) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"restart_required";
    alert.informativeText = @"退出后通过 LaunchServices 重新启动测试 App。";
    [alert addButtonWithTitle:@"退出"];
    [NSApp activate];
    [alert runModal];
}

@interface Host : NSObject <NSApplicationDelegate>
@property(nonatomic, copy) NSArray<NSString *> *args;
@property(nonatomic, strong) xpc_connection_t connection;
@property(nonatomic, strong) PickerProbe *picker;
@property(nonatomic, strong) NSWindow *rejectionWindow;
@property(nonatomic) BOOL finished;
@end

@implementation Host
- (void)finish:(NSDictionary *)row {
    if (self.finished) return;
    self.finished = YES;
    report(row);
    if (self.connection) {
        xpc_connection_cancel(self.connection);
        self.connection = nil;
    }
    [NSApp terminate:nil];
}

- (void)send:(NSString *)mode uid:(uid_t)uid pid:(pid_t)fixturePID window:(CGWindowID)window {
    NSString *hostID = NSBundle.mainBundle.bundleIdentifier;
    BOOL wrongClient = ![hostID isEqualToString:@HOST_ID];
    BOOL wrongService = [mode isEqualToString:@"wrong-service"];
    BOOL auth = wrongService || [mode isEqualToString:@"auth"];
    xpc_connection_t peer = xpc_connection_create(HELPER_ID, dispatch_get_main_queue());
    BOOL configured = xpc_connection_set_peer_code_signing_requirement(peer, wrongService ?
        "identifier \"org.uaetheria.spike.unrelated\"" : SPIKE_HELPER_REQUIREMENT) == 0;
    if (!configured) {
        [self finish:@{@"outcome": @"requirement_setup_failed"}];
        return;
    }
    self.connection = peer;
    xpc_connection_set_event_handler(peer, ^(xpc_object_t event) {
        if (xpc_get_type(event) == XPC_TYPE_DICTIONARY) {
            NSDictionary *row = readRow(event);
            if (row) report(row);
        }
    });
    xpc_connection_resume(peer);
    xpc_object_t request = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_string(request, "operation", auth ? "auth" : mode.UTF8String);
    xpc_dictionary_set_uint64(request, "uid", uid);
    xpc_dictionary_set_uint64(request, "fixture_pid", fixturePID);
    xpc_dictionary_set_uint64(request, "window_id", window);
    if (auth)
        xpc_dictionary_set_data(request, "fixture_png", png, sizeof(png));
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (auth ? 10 : 110) * NSEC_PER_SEC),
                   dispatch_get_main_queue(), ^{ [self finish:@{@"outcome": @"xpc_timeout"}]; });
    xpc_connection_send_message_with_reply(peer, request, dispatch_get_main_queue(), ^(xpc_object_t response) {
        if (xpc_get_type(response) != XPC_TYPE_DICTIONARY) {
            NSString *error = response == XPC_ERROR_PEER_CODE_SIGNING_REQUIREMENT ? @"peer_code_signing_requirement" :
                (response == XPC_ERROR_CONNECTION_INTERRUPTED ? @"connection_interrupted" : @"connection_invalid");
            [self finish:@{@"outcome": @"xpc_reply_error", @"error": error,
                           @"wrong_client": @(wrongClient), @"wrong_service": @(wrongService)}];
            return;
        }
        NSDictionary *row = readRow(response);
        if (auth && !wrongClient && !wrongService) {
            report(@{@"event": @"mock_host", @"result": consumeSyntheticPNG(png, sizeof(png))});
        }
        if ([row[@"outcome"] isEqualToString:@"restart_required"]) {
            showRestartRequired();
        }
        [self finish:row ?: @{@"outcome": @"invalid_xpc_metadata"}];
    });
}

static unsigned int number(NSString *value, unsigned int limit) {
    if (!value.length || [value rangeOfCharacterFromSet:
            [[NSCharacterSet characterSetWithCharactersInString:@"0123456789"] invertedSet]].location != NSNotFound)
        return 0;
    unsigned long long parsed = strtoull(value.UTF8String, NULL, 10);
    return parsed <= limit ? (unsigned int)parsed : 0;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    report(processIdentity());
    NSString *route = self.args.count > 1 ? self.args[1] : @"";
    if (self.args.count == 2 && [@[@"auth", @"wrong-service"] containsObject:route]) {
        [self send:route uid:0 pid:0 window:0];
        return;
    }
    if (![@[@"host", @"helper"] containsObject:route] || self.args.count < 4) {
        [self finish:@{@"outcome": @"explicit_spike_mode_required"}];
        return;
    }
    NSString *mode = self.args[2];
    uid_t uid = number(self.args[3], UINT_MAX);
    pid_t pid = self.args.count == 6 ? (pid_t)number(self.args[4], INT_MAX) : 0;
    CGWindowID window = self.args.count == 6 ? number(self.args[5], UINT_MAX) : 0;
    if ([mode isEqualToString:@"fixture-check"] && pid && window && signedInSession(uid)) {
        if ([route isEqualToString:@"helper"])
            [self send:mode uid:uid pid:pid window:window];
        else
            [self finish:fixtureIdentity(pid, window)];
        return;
    }
    if (!sessionAllowsProbe(uid, mode)) {
        [self finish:@{@"outcome": @"isolated_console_required"}];
        return;
    }
    if (self.args.count == 4 && [@[@"request", @"preflight"] containsObject:mode]) {
        if ([route isEqualToString:@"helper"]) {
            [self send:mode uid:uid pid:0 window:0];
            return;
        }
        NSDictionary *row = screenRecordingState(mode);
        if ([row[@"outcome"] isEqualToString:@"restart_required"])
            showRestartRequired();
        [self finish:row];
        return;
    }
    if (!pid || !window || ![@[@"select", @"cancel", @"reject", @"hold", @"lifecycle", @"crash"] containsObject:mode]) {
        [self finish:@{@"outcome": @"fixture_metadata_required"}];
        return;
    }
    if ([mode isEqualToString:@"reject"]) {
        self.rejectionWindow = [[NSWindow alloc] initWithContentRect:NSMakeRect(280, 90, WIDTH, HEIGHT)
                                                          styleMask:NSWindowStyleMaskBorderless
                                                            backing:NSBackingStoreBuffered defer:NO];
        self.rejectionWindow.title = @"M2.3 Synthetic Host";
        self.rejectionWindow.backgroundColor = NSColor.yellowColor;
        [self.rejectionWindow orderFrontRegardless];
    }
    [NSApp activate];
    if ([route isEqualToString:@"helper"]) {
        [self send:mode uid:uid pid:pid window:window];
        return;
    }
    self.picker = [[PickerProbe alloc] initWithUID:uid fixturePID:pid window:window options:mode
                      event:^(NSDictionary *row) { report(row); }
                       done:^(NSDictionary *row) { [self finish:row]; }];
    [self.picker start];
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Host *host = [Host new];
        host.args = NSProcessInfo.processInfo.arguments;
        app.delegate = host;
        [app run];
    }
    return 0;
}
#endif
