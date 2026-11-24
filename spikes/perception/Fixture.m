// A test-owned, text-free document window. Its receipt timestamps only its own
// activation.
#import <AppKit/AppKit.h>
@interface Fixture : NSObject <NSApplicationDelegate>
@end
@implementation Fixture {
  NSWindow *_window;
}
- (void)receipt:(NSString *)kind {
  printf("{\"event\":\"%s\",\"wall_ms\":%.0f}\n", kind.UTF8String,
         NSDate.date.timeIntervalSince1970 * 1000);
  fflush(stdout);
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
  _window = [[NSWindow alloc]
      initWithContentRect:NSMakeRect(80, 80, 330, 120)
                styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
                  backing:NSBackingStoreBuffered
                    defer:NO];
  _window.title = @"合成窗口 · L1";
  [_window setAccessibilityIdentifier:@"fixture-main"];
  NSButton *button = [NSButton buttonWithTitle:@"记录本次输入时间"
                                        target:self
                                        action:@selector(mark:)];
  button.identifier = @"fixture-button";
  _window.contentView = button;
  [_window makeFirstResponder:button];
  [_window makeKeyAndOrderFront:nil];
  printf("{\"event\":\"ready\",\"window\":%ld}\n", (long)_window.windowNumber);
  fflush(stdout);
  dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
    char buffer[64];
    while (fgets(buffer, sizeof(buffer), stdin)) {
      if (!strcmp(buffer, "foreground\n"))
        dispatch_async(dispatch_get_main_queue(), ^{
          NSDictionary *session =
              CFBridgingRelease(CGSessionCopyCurrentDictionary());
          BOOL available = [session[(__bridge NSString *)kCGSessionOnConsoleKey]
                               boolValue] &&
                           ![session[@"CGSSessionScreenIsLocked"] boolValue];
          BOOL foreground =
              NSWorkspace.sharedWorkspace.frontmostApplication
                  .processIdentifier ==
              NSRunningApplication.currentApplication.processIdentifier;
          printf("{\"event\":\"foreground\",\"available\":%s,\"frontmost\":%s,"
                 "\"bundle_known\":%s}\n",
                 available ? "true" : "false", foreground ? "true" : "false",
                 NSRunningApplication.currentApplication.bundleIdentifier.length
                     ? "true"
                     : "false");
          fflush(stdout);
        });
      if (!strcmp(buffer, "test-click\n"))
        dispatch_async(dispatch_get_main_queue(), ^{
          NSPoint point = [_window
              convertPointToScreen:
                  [_window.contentView
                      convertPoint:NSMakePoint(
                                       NSMidX(_window.contentView.bounds),
                                       NSMidY(_window.contentView.bounds))
                            toView:nil]];
          if (!NSApp.active ||
              [NSWindow windowNumberAtPoint:point
                  belowWindowWithWindowNumber:0] != _window.windowNumber)
            return;
          NSRect main = NSScreen.screens.firstObject.frame;
          CGPoint target = CGPointMake(point.x, NSMaxY(main) - point.y);
          for (NSNumber *type in @[
                 @(kCGEventMouseMoved), @(kCGEventLeftMouseDown),
                 @(kCGEventLeftMouseUp)
               ]) {
            CGEventRef event = CGEventCreateMouseEvent(
                NULL, (CGEventType)type.intValue, target, kCGMouseButtonLeft);
            CGEventPost(kCGHIDEventTap, event);
            CFRelease(event);
          }
        });
      if (!strcmp(buffer, "activate\n"))
        dispatch_async(dispatch_get_main_queue(), ^{
          [_window makeKeyAndOrderFront:nil];
          [_window makeFirstResponder:_window.contentView];
          [NSApp activateIgnoringOtherApps:YES];
        });
    }
    dispatch_async(dispatch_get_main_queue(), ^{
      [NSApp terminate:nil];
    });
  });
}
- (void)applicationDidBecomeActive:(NSNotification *)n {
  printf("{\"event\":\"activated\",\"wall_ms\":%.0f,\"bundle_known\":%s}\n",
         NSDate.date.timeIntervalSince1970 * 1000,
         NSBundle.mainBundle.bundleIdentifier.length ? "true" : "false");
  fflush(stdout);
}
- (void)mark:(id)sender {
  [self receipt:@"user_input"];
}
@end
int main(void) {
  @autoreleasepool {
    NSApplication *app = NSApplication.sharedApplication;
    [app setActivationPolicy:NSApplicationActivationPolicyRegular];
    Fixture *f = [Fixture new];
    app.delegate = f;
    [app run];
    (void)f;
    return 0;
  }
}
