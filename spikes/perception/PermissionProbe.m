// Candidate comparison against exactly one window created by our test harness.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>

int main(int argc, const char **argv) {
  @autoreleasepool {
    if (argc != 4)
      return 2;
    pid_t pid = atoi(argv[1]);
    NSRunningApplication *fixture =
        [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
    if (![fixture.bundleIdentifier
            isEqual:@"org.uaetheria.perception-fixture-a"])
      return 3;
    CGWindowID identifier = (CGWindowID)strtoul(argv[2], NULL, 10);
    if (!identifier)
      return 3;
    NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionIncludingWindow, identifier));
    NSDictionary *w = windows.count == 1 ? windows.firstObject : nil;
    if (!w || [w[(__bridge NSString *)kCGWindowOwnerPID] intValue] != pid ||
        [w[(__bridge NSString *)kCGWindowNumber] unsignedIntValue] !=
            identifier)
      return 4;
    NSDictionary *report = @{
      @"single_fixture_window" : @YES,
      @"ax_trusted" : @(AXIsProcessTrusted()),
      @"screen_recording_preflight" : @(CGPreflightScreenCaptureAccess()),
      @"quartz_has_bounds" : @(w[(__bridge NSString *)kCGWindowBounds] != nil),
      @"quartz_has_owner_pid" :
          @(w[(__bridge NSString *)kCGWindowOwnerPID] != nil),
      @"quartz_has_number" : @(w[(__bridge NSString *)kCGWindowNumber] != nil),
      @"quartz_has_title" : @(w[(__bridge NSString *)kCGWindowName] != nil)
    };
    NSData *data = [NSJSONSerialization dataWithJSONObject:report
                                                   options:0
                                                     error:NULL];
    return [data writeToFile:[NSString stringWithUTF8String:argv[3]]
                  atomically:YES]
               ? 0
               : 5;
  }
}
