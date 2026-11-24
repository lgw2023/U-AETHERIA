// Test driver. Targets only the Settings process owned by our isolated preview
// Host.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <libproc.h>

static id value(AXUIElementRef e, CFStringRef key) {
  CFTypeRef v = NULL;
  if (AXUIElementCopyAttributeValue(e, key, &v) != kAXErrorSuccess)
    return nil;
  return CFBridgingRelease(v);
}
static AXUIElementRef find(AXUIElementRef e, NSString *role, NSString *key,
                           NSString *target, unsigned depth) {
  if (depth > 12)
    return NULL;
  if ([value(e, kAXRoleAttribute) isEqual:role] &&
      [value(e, (__bridge CFStringRef)key) isEqual:target])
    return (AXUIElementRef)CFRetain(e);
  for (id child in value(e, kAXChildrenAttribute)) {
    AXUIElementRef result =
        find((__bridge AXUIElementRef)child, role, key, target, depth + 1);
    if (result)
      return result;
  }
  return NULL;
}
int main(int argc, const char **argv) {
  @autoreleasepool {
    if (argc != 3 || !AXIsProcessTrusted())
      return 2;
    pid_t pid = atoi(argv[1]);
    char path[PROC_PIDPATHINFO_MAXSIZE] = {0};
    if (proc_pidpath(pid, path, sizeof(path)) <= 0 ||
        ![[NSString stringWithUTF8String:path]
            hasSuffix:@"/perception-bin/Settings"])
      return 3;
    AXUIElementRef app = AXUIElementCreateApplication(pid);
    NSString *op = [NSString stringWithUTF8String:argv[2]];
    NSString *label = @{
      @"resume" : @"恢复",
      @"revoke" : @"撤销全部授权",
      @"allow" : @"允许此窗口",
      @"exclude" : @"排除应用",
      @"unexclude" : @"移除排除",
      @"pause" : @"暂停全部"
    }[op];
    if (!label)
      return 4;
    if ([op isEqual:@"allow"] || [op isEqual:@"exclude"] ||
        [op isEqual:@"unexclude"]) {
      NSArray *placeholders = @[ @"应用 Bundle ID", @"窗口 AX 标识" ];
      NSArray *values =
          @[ @"org.uaetheria.perception-fixture-a", @"fixture-main" ];
      for (NSInteger i = 0; i < ([op isEqual:@"allow"] ? 2 : 1); i++) {
        AXUIElementRef field = find(app, @"AXTextField", @"AXPlaceholderValue",
                                    placeholders[i], 0);
        if (!field)
          return 5;
        AXError err = AXUIElementSetAttributeValue(
            field, kAXValueAttribute, (__bridge CFStringRef)values[i]);
        CFRelease(field);
        if (err != kAXErrorSuccess)
          return 6;
      }
    }
    AXUIElementRef button = find(app, @"AXButton", @"AXTitle", label, 0);
    if (!button)
      return 7;
    AXError err = AXUIElementPerformAction(button, kAXPressAction);
    CFRelease(button);
    CFRelease(app);
    return err == kAXErrorSuccess ? 0 : 8;
  }
}
