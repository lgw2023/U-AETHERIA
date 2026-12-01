// M2.2 local preview. Each child receives one grant lease via inherited stdio.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <unistd.h>
#ifdef AETHERIA_IDLE_ONLY
#import <Security/AuthSession.h>
#endif

static NSDictionary *config;
static BOOL suspended;
static NSString *previousStatus, *suppressionReason, *previousReason;
static double lastPublished;
static NSDictionary *previousPayload;
static long long now(void) {
  return llround(NSDate.date.timeIntervalSince1970 * 1000);
}
static void emit(NSString *state, NSDictionary *payload) {
  // Preserve a current sample inside the Core TTL, suppress identical interim
  // reads.
  double uptime = NSProcessInfo.processInfo.systemUptime;
  NSString *reason =
      [state isEqual:@"sensitive_context_suppressed"] ? suppressionReason : nil;
  if ((previousReason == reason || [previousReason isEqual:reason]) &&
      [state isEqual:previousStatus] &&
      ((!payload && !previousPayload) || [payload isEqual:previousPayload]) &&
      uptime - lastPublished < [config[@"refresh_s"] doubleValue])
    return;
  lastPublished = uptime;
  previousPayload = payload;
  previousStatus = state;
  previousReason = reason;
  NSMutableDictionary *frame = [@{
    @"state" : state,
    @"observed_at" : @(now())
  } mutableCopy];
  if (reason)
    frame[@"reason"] = reason;
  if (payload)
    frame[@"payload"] = payload;
  NSData *data = [NSJSONSerialization dataWithJSONObject:frame
                                                 options:0
                                                   error:NULL];
  if (!data || fwrite(data.bytes, 1, data.length, stdout) != data.length ||
      fputc('\n', stdout) == EOF || fflush(stdout))
    exit(0);
}
static void suppressContext(NSString *reason) {
  suppressionReason = reason;
  emit(@"sensitive_context_suppressed", nil);
}
static void lifecycle(NSString *event) {
  NSDictionary *f = @{
    @"state" : @"suspended",
    @"lifecycle" : event,
    @"observed_at" : @(now())
  };
  NSData *data = [NSJSONSerialization dataWithJSONObject:f
                                                 options:0
                                                   error:NULL];
  fwrite(data.bytes, 1, data.length, stdout);
  fputc('\n', stdout);
  fflush(stdout);
  previousPayload = nil;
  previousStatus = nil;
}
#ifndef AETHERIA_IDLE_ONLY
static id attribute(AXUIElementRef element, CFStringRef name) {
  CFTypeRef value = NULL;
  if (AXUIElementCopyAttributeValue(element, name, &value) != kAXErrorSuccess)
    return nil;
  return CFBridgingRelease(value);
}
static BOOL validLabel(NSString *label, NSUInteger limit) {
  if (![label isKindOfClass:NSString.class] || !label.length ||
      label.length > limit)
    return NO;
  NSCharacterSet *unsafe =
      [NSCharacterSet characterSetWithCharactersInString:@"/\\"];
  return [label rangeOfCharacterFromSet:unsafe].location == NSNotFound &&
         [label rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet]
                 .location == NSNotFound;
}
static void captureWindow(NSRunningApplication *app, NSString *category) {
  // Only user-named AX identifiers on explicitly listed applications may be
  // inspected.
  NSMutableSet *windows = [NSMutableSet set];
  for (NSDictionary *r in config[@"rules"])
    if ([r[@"rule"] isEqual:@"window_allow"] &&
        [app.bundleIdentifier isEqual:r[@"bundle_id"]])
      [windows addObject:r[@"window_identifier"]];
  if (!AXIsProcessTrusted()) {
    emit(@"permission_denied", nil);
    return;
  }
  if (!windows.count) {
    suppressContext(@"window_unknown");
    return;
  }
  AXUIElementRef application =
      AXUIElementCreateApplication(app.processIdentifier);
  AXUIElementSetMessagingTimeout(application, 0.25);
  id focused = attribute(application, kAXFocusedWindowAttribute);
  id activeElement = attribute(application, kAXFocusedUIElementAttribute);
  CFRelease(application);
  if (!activeElement || CFGetTypeID((__bridge CFTypeRef)activeElement) !=
                            AXUIElementGetTypeID()) {
    suppressContext(@"window_unknown");
    return;
  }
  AXUIElementRef element = (__bridge AXUIElementRef)activeElement;
  NSString *role = attribute(element, kAXRoleAttribute),
           *subrole = attribute(element, kAXSubroleAttribute);
  if (!role ||
      [subrole isEqual:(__bridge NSString *)kAXSecureTextFieldSubrole] ||
      [role isEqual:(__bridge NSString *)kAXTextFieldRole] ||
      [role isEqual:(__bridge NSString *)kAXTextAreaRole]) {
    suppressContext(@"window_unknown");
    return;
  }
  if (!focused ||
      CFGetTypeID((__bridge CFTypeRef)focused) != AXUIElementGetTypeID()) {
    suppressContext(@"window_unknown");
    return;
  }
  AXUIElementRef window = (__bridge AXUIElementRef)focused;
  NSString *identifier = attribute(window, kAXIdentifierAttribute);
  if (![windows containsObject:identifier ?: @""] ||
      ![attribute(window, kAXSubroleAttribute)
          isEqual:(__bridge NSString *)kAXStandardWindowSubrole] ||
      ![attribute(window, kAXMinimizedAttribute) isEqual:@NO]) {
    suppressContext(@"window_unknown");
    return;
  }
  NSMutableDictionary *p =
      [@{@"bundle_id" : app.bundleIdentifier, @"window_id" : identifier}
          mutableCopy];
  if ([category isEqual:@"window_title"]) {
    NSString *title = attribute(window, kAXTitleAttribute);
    if (!validLabel(title, 160)) {
      suppressContext(@"unsafe_label");
      return;
    }
    p[@"title"] = title;
  } else {
    id position = attribute(window, kAXPositionAttribute),
       size = attribute(window, kAXSizeAttribute);
    CGPoint pt;
    CGSize sz;
    if (!position || !size ||
        CFGetTypeID((__bridge CFTypeRef)position) != AXValueGetTypeID() ||
        CFGetTypeID((__bridge CFTypeRef)size) != AXValueGetTypeID() ||
        !AXValueGetValue((__bridge AXValueRef)position, kAXValueCGPointType,
                         &pt) ||
        !AXValueGetValue((__bridge AXValueRef)size, kAXValueCGSizeType, &sz)) {
      emit(@"provider_unavailable", nil);
      return;
    }
    p[@"visible"] = @YES;
    p[@"bounds"] = @[
      @(llround(pt.x)), @(llround(pt.y)), @(llround(sz.width)),
      @(llround(sz.height))
    ];
  }
  if (NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier !=
      app.processIdentifier) {
    suppressContext(@"app_changed");
    return;
  }
  emit(@"active", p);
}
#endif
static void capture(void) {
  if (now() >= [config[@"expires_at"] longLongValue] || getppid() == 1)
    exit(0);
  NSDictionary *session = CFBridgingRelease(CGSessionCopyCurrentDictionary());
  if (suspended ||
      ![session[(__bridge NSString *)kCGSessionOnConsoleKey] boolValue] ||
      [session[@"CGSSessionScreenIsLocked"] boolValue]) {
    emit(@"suspended", nil);
    return;
  }
#ifdef AETHERIA_IDLE_ONLY
  static SecuritySessionId sessionID;
  SecuritySessionId currentID;
  NSNumber *uid = session[(__bridge NSString *)kCGSessionUserIDKey];
  if (SessionGetInfo(callerSecuritySession, &currentID, NULL) != errSessionSuccess ||
      !uid || uid.unsignedIntValue != getuid()) {
    emit(@"suspended", nil);
    return;
  }
  if (sessionID && sessionID != currentID) exit(0);
  sessionID = currentID;
#endif
  NSString *category = config[@"data_category"];
  NSRunningApplication *app = nil;
  if ([config[@"check_app"] boolValue]) {
    app = NSWorkspace.sharedWorkspace.frontmostApplication;
    if (!app.bundleIdentifier.length || app.terminated) {
      suppressContext(@"app_unknown");
      return;
    }
    for (NSDictionary *rule in config[@"rules"])
      if ([rule[@"rule"] isEqual:@"exclude"] &&
          [rule[@"bundle_id"] isEqual:app.bundleIdentifier]) {
        suppressContext(@"app_excluded");
        return;
      }
  }
  if ([category isEqual:@"idle_state"]) {
    // Idle grants authorize only a time difference. No NSEvent, input tap or
    // coordinates.
    double seconds;
#ifdef AETHERIA_IDLE_FIXTURE
    static unsigned samples;
    if ([config[@"synthetic_idle"] boolValue]) {
      seconds = samples++ % 24 < 7 ? 35 : 0;
    } else
#endif
    seconds = CGEventSourceSecondsSinceLastEventType(
        kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType);
    if (!isfinite(seconds) || seconds < 0) {
      emit(@"provider_unavailable", nil);
      return;
    }
    if (app && NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier != app.processIdentifier) {
      suppressContext(@"app_changed");
      return;
    }
    emit(
        @"active", @{
          @"state" : seconds >= [config[@"idle_threshold_s"] doubleValue]
              ? @"idle"
              : @"active",
#ifndef AETHERIA_IDLE_ONLY
          @"idle_bucket_s" : @(5 * (int)(fmin(86400, seconds) / 5))
#endif
        });
  }
#ifndef AETHERIA_IDLE_ONLY
  else if ([category isEqual:@"frontmost_app"]) {
    if (!validLabel(app.localizedName, 128)) {
      suppressContext(@"app_unknown");
      return;
    }
    emit(@"active", @{
      @"bundle_id" : app.bundleIdentifier,
      @"display_name" : app.localizedName
    });
  } else if ([category isEqual:@"window_metadata"] ||
             [category isEqual:@"window_title"])
    captureWindow(app, category);
#endif
}
int main(void) {
  @autoreleasepool {
    char line[65537];
    if (!fgets(line, sizeof(line), stdin) || !strchr(line, '\n'))
      return 1;
    NSDictionary *start = [NSJSONSerialization
        JSONObjectWithData:[NSData dataWithBytes:line length:strlen(line)]
                   options:0
                     error:NULL];
    if (![start isKindOfClass:NSDictionary.class] ||
        ![start[@"method"] isEqual:@"perception.observation.start"])
      return 2;
    config = start[@"payload"];
    if (![config isKindOfClass:NSDictionary.class] ||
        ![config[@"observation_types"]
            isEqual:@[ config[@"data_category"] ?: @"" ]] ||
        ![@[
          @"frontmost_app", @"idle_state", @"window_metadata", @"window_title"
        ] containsObject:config[@"data_category"] ?: @""] ||
        [config[@"interval_s"] doubleValue] < 1 ||
        [config[@"refresh_s"] doubleValue] < 1)
      return 2;
#ifdef AETHERIA_IDLE_ONLY
#ifndef AETHERIA_IDLE_FIXTURE
    if ([config[@"synthetic_idle"] boolValue]) return 2;
#endif
    if (![config[@"data_category"] isEqual:@"idle_state"] || ![config[@"idle_only"] isEqual:@YES]) return 2;
#endif
    // Host teardown closes the pipe even after SIGKILL. The child cannot
    // outlive its grant supervisor.
    dispatch_source_t parent = dispatch_source_create(
        DISPATCH_SOURCE_TYPE_READ, STDIN_FILENO, 0, dispatch_get_main_queue());
    dispatch_source_set_event_handler(parent, ^{
      exit(0);
    });
    dispatch_resume(parent);
    NSNotificationCenter *nc = NSWorkspace.sharedWorkspace.notificationCenter;
    if ([config[@"check_app"] boolValue])
      for (NSString *name in @[
             NSWorkspaceDidActivateApplicationNotification,
             NSWorkspaceDidTerminateApplicationNotification
           ])
        [nc addObserverForName:name
                        object:nil
                         queue:NSOperationQueue.mainQueue
                    usingBlock:^(NSNotification *n) {
                      capture();
                    }];
    for (NSString *name in @[
           NSWorkspaceWillSleepNotification,
           NSWorkspaceSessionDidResignActiveNotification
         ])
      [nc addObserverForName:name
                      object:nil
                       queue:NSOperationQueue.mainQueue
                  usingBlock:^(NSNotification *n) {
                    suspended = YES;
                    lifecycle([n.name isEqual:NSWorkspaceWillSleepNotification]
                                  ? @"will_sleep"
                                  : @"session_resigned");
                  }];
    for (NSString *name in @[
           NSWorkspaceDidWakeNotification,
           NSWorkspaceSessionDidBecomeActiveNotification
         ])
      [nc addObserverForName:name
                      object:nil
                       queue:NSOperationQueue.mainQueue
                  usingBlock:^(NSNotification *n) {
                    lifecycle([n.name isEqual:NSWorkspaceDidWakeNotification]
                                  ? @"did_wake"
                                  : @"session_activated");
                    exit(0);
                  }];
    [NSTimer scheduledTimerWithTimeInterval:[config[@"interval_s"] doubleValue]
                                    repeats:YES
                                      block:^(NSTimer *t) {
                                        capture();
                                      }];
    capture();
    [[NSRunLoop mainRunLoop] run];
    (void)parent;
    return 0;
  }
}
