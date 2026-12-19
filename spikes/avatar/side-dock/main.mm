#import "PerchAvatarLayer.h"
#import "PerchPanel.h"
#import "PerchView.h"

@interface PerchApp : NSObject <NSApplicationDelegate>
@end

@implementation PerchApp {
    PerchPanel *_panel;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSString *path = [NSUserDefaults.standardUserDefaults stringForKey:@"avatarImage"];
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:path];
    if (!avatar) {
        fprintf(stderr, "Cannot display avatar PNG. Using star badge.\n");
        avatar = [[PerchAvatarLayer alloc] initWithPNG:nil];
    }
    _panel = [[PerchPanel alloc] initWithPerch:[[PerchView alloc] initWithAvatar:avatar]];
    [_panel present];
}

- (void)applicationWillTerminate:(NSNotification *)note {
    [_panel close];
}
@end

int main() {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) PerchApp *delegate = [PerchApp new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}
