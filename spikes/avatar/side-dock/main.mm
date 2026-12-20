#import "DockMockChatService.h"
#import "DockMockProactiveService.h"
#import "PerchAvatarLayer.h"
#import "PerchPanel.h"
#import "PerchView.h"

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

static NSString *const domain = @"org.uaetheria.side-dock";

static int acquireInstance() {
    NSFileManager *manager = NSFileManager.defaultManager;
    NSURL *root = [manager URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    NSURL *directory = [root URLByAppendingPathComponent:domain isDirectory:YES];
    if (![manager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:nil]) return -1;
    NSURL *file = [directory URLByAppendingPathComponent:[domain stringByAppendingString:@".lock"]];
    int fd = open(file.fileSystemRepresentation, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return -1;
    if (flock(fd, LOCK_EX | LOCK_NB) == 0) return fd;
    int result = errno == EWOULDBLOCK ? -2 : -1;
    close(fd);
    return result;
}

@interface PerchApp : NSObject <NSApplicationDelegate>
@end

@implementation PerchApp {
    PerchPanel *_panel;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSDictionary *args = [NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain];
    PerchView *view = [[PerchView alloc] initWithImages:args];
    NSLog(@"表情槽位已加载 %lu",(unsigned long)view.slotCount);
    NSUserDefaults *defaults = [[NSUserDefaults alloc] initWithSuiteName:[domain stringByAppendingString:@".preferences"]];
    _panel = [[PerchPanel alloc] initWithPerch:view preferences:defaults];
    id<DockChatService> chat = [DockMockChatService new];
    [_panel connectChat:chat];
    [_panel connectProactive:[[DockMockProactiveService alloc] initWithChat:chat]];
    [_panel present];
}

- (void)applicationWillTerminate:(NSNotification *)note {
    [_panel close];
}
@end

int main() {
    @autoreleasepool {
        int lock = acquireInstance();
        if (lock < 0) {
            fprintf(stderr, "%s\n", lock == -2 ? "SideDock is already running." : "Cannot acquire instance lock.");
            return lock == -2 ? 0 : 1;
        }
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) PerchApp *delegate = [PerchApp new];
        app.delegate = delegate;
        [app run];
        close(lock);
    }
    return 0;
}
