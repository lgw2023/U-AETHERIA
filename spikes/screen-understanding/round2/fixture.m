#import "probe.h"

@interface FixturePattern : NSView
@end

@implementation FixturePattern
- (void)drawRect:(NSRect)dirtyRect {
    BOOL decoy = [NSBundle.mainBundle.bundleIdentifier isEqualToString:@DECOY_ID];
    [[NSColor colorWithSRGBRed:decoy green:!decoy blue:0 alpha:1] setFill];
    NSRectFill(self.bounds);
    if (!decoy) {
        [[NSColor colorWithSRGBRed:0 green:0 blue:1 alpha:1] setFill];
        NSRectFill(NSMakeRect(0, 0, WIDTH / 2, HEIGHT));
    }
}
@end

@interface FixtureApp : NSObject <NSApplicationDelegate>
@property(nonatomic, strong) NSWindow *window;
@end

@implementation FixtureApp
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    BOOL decoy = [NSBundle.mainBundle.bundleIdentifier isEqualToString:@DECOY_ID];
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(decoy ? 460 : 100, 350, WIDTH, HEIGHT)
                                               styleMask:NSWindowStyleMaskBorderless
                                                 backing:NSBackingStoreBuffered defer:NO];
    self.window.title = decoy ? @"M2.3 Synthetic Red" : @"M2.3 Synthetic Blue-Green";
    self.window.contentView = [[FixturePattern alloc] initWithFrame:NSMakeRect(0, 0, WIDTH, HEIGHT)];
    self.window.hasShadow = NO;
    [self.window orderFrontRegardless];
    [self.window displayIfNeeded];
    NSView *view = self.window.contentView;
    NSRect bounds = view.bounds, backing = [view convertRectToBacking:bounds];
    printf("{\"pid\":%d,\"window_id\":%ld,\"bounds_points\":[%g,%g,%g,%g],"
           "\"backing_scale\":%g,\"backing_size_pixels\":[%g,%g]}\n",
           getpid(), (long)self.window.windowNumber, NSMinX(bounds), NSMinY(bounds),
           NSWidth(bounds), NSHeight(bounds), self.window.backingScaleFactor, NSWidth(backing), NSHeight(backing));
    fflush(stdout);
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        FixtureApp *fixture = [FixtureApp new];
        app.delegate = fixture;
        [app run];
    }
    return 0;
}
