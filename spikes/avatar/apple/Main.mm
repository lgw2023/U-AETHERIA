#import "Spike.h"
#import <WebKit/WebKit.h>
#import <sys/resource.h>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#define View NSView
#else
#import <UIKit/UIKit.h>
#define View UIView
#endif

#if TARGET_OS_OSX
@protocol DisplayProbe <NSObject>
- (void)measureDisplays;
@end
#endif
NSURL *baseURL;
NSDictionary *config;
double nowMs(void) { return CACurrentMediaTime() * 1000; }
NSData *loadAsset(NSString *path) {
    NSURL *url = [baseURL URLByAppendingPathComponent:path];
    return [NSData dataWithContentsOfURL:url];
}
id post(NSString *path, NSDictionary *body) {
    NSMutableURLRequest *r = [NSMutableURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:path]];
    r.HTTPMethod = @"POST";
    r.timeoutInterval = 5;
    r.HTTPBody = [NSJSONSerialization dataWithJSONObject:body options:0 error:nil];
    [r setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    NSData *data = [NSURLConnection sendSynchronousRequest:r returningResponse:nil error:nil];
    return data
               ? [NSJSONSerialization JSONObjectWithData:data options:NSJSONReadingFragmentsAllowed error:nil]
               : nil;
}
void evidence(NSDictionary *body) {
    NSMutableDictionary *row = [body mutableCopy];
    struct rusage u;
    getrusage(RUSAGE_SELF, &u);
    row[@"uptime_ms"] = @(nowMs());
    row[@"shell_peak_rss_mib"] = @(u.ru_maxrss / 1048576.);
    row[@"shell_cpu_s"] =
        @(u.ru_utime.tv_sec + u.ru_stime.tv_sec + (u.ru_utime.tv_usec + u.ru_stime.tv_usec) / 1e6);
    row[@"thermal_state"] = @(NSProcessInfo.processInfo.thermalState);
    post(@"evidence", row);
#if TARGET_OS_OSX
    if ([body[@"kind"] isEqual:@"sleep_probe"]) {
        dispatch_async(dispatch_get_main_queue(), ^{
            NSNotificationCenter *nc = NSWorkspace.sharedWorkspace.notificationCenter;
            [nc postNotificationName:NSWorkspaceWillSleepNotification object:nil];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 500 * NSEC_PER_MSEC), dispatch_get_main_queue(),
                           ^{
                               [nc postNotificationName:NSWorkspaceDidWakeNotification object:nil];
                           });
        });
    }
    if ([body[@"kind"] isEqual:@"lifecycle_probe"]) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [(id<DisplayProbe>)NSApp.delegate measureDisplays];
            [NSApp hide:nil];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 900 * NSEC_PER_MSEC), dispatch_get_main_queue(),
                           ^{
                               [NSApp unhide:nil];
                               [NSApp activateIgnoringOtherApps:YES];
                           });
        });
    }
#endif
}

@interface Surface : NSObject <WKScriptMessageHandler, WKNavigationDelegate>
@property(nonatomic, strong) View *view;
@property(nonatomic, strong) WKWebView *web;
@property(nonatomic, strong) MetalAvatar *metal;
- (void)show:(BOOL)show;
@end
@implementation Surface
- (instancetype)init {
    if (!(self = [super init]))
        return nil;
    if ([config[@"backend"] isEqual:@"metal"]) {
        MTKView *view = [[MTKView alloc] initWithFrame:CGRectMake(0, 0, 384, 512)
                                                device:MTLCreateSystemDefaultDevice()];
        self.view = [[View alloc] initWithFrame:CGRectMake(0, 0, 384, 512)];
        [self.view addSubview:view];
        view.translatesAutoresizingMaskIntoConstraints = NO;
        NSLayoutConstraint *fitWidth = [view.widthAnchor constraintEqualToAnchor:self.view.widthAnchor];
        fitWidth.priority = 750;
        [NSLayoutConstraint activateConstraints:@[
            fitWidth, [view.widthAnchor constraintLessThanOrEqualToAnchor:self.view.widthAnchor],
            [view.heightAnchor constraintLessThanOrEqualToAnchor:self.view.heightAnchor],
            [view.widthAnchor constraintEqualToAnchor:view.heightAnchor multiplier:0.75],
            [view.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
            [view.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor]
        ]];
        self.metal = [[MetalAvatar alloc] initWithView:view];
    } else {
        WKWebViewConfiguration *wk = [WKWebViewConfiguration new];
        wk.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
        [wk.userContentController addScriptMessageHandler:self name:@"evidence"];
        self.web = [[WKWebView alloc] initWithFrame:CGRectMake(0, 0, 384, 512) configuration:wk];
        self.web.navigationDelegate = self;
        self.view = self.web;
        [self.web
            loadRequest:[NSURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:@"index.html"]]];
    }
    return self;
}
- (void)webView:(WKWebView *)web
    decidePolicyForNavigationAction:(WKNavigationAction *)nav
                    decisionHandler:(void (^)(WKNavigationActionPolicy))decision {
    decision([nav.request.URL.absoluteString hasPrefix:[baseURL.absoluteString stringByAppendingString:@"/"]]
                 ? WKNavigationActionPolicyAllow
                 : WKNavigationActionPolicyCancel);
}
- (void)userContentController:(WKUserContentController *)controller
      didReceiveScriptMessage:(WKScriptMessage *)msg {
    if (msg.frameInfo.isMainFrame && [msg.body isKindOfClass:NSDictionary.class])
        evidence(msg.body);
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web {
    evidence(@{@"kind" : @"web_process_exit"});
    [web reload];
}
- (void)show:(BOOL)visible {
    [self.metal visible:visible];
    [self.web
        evaluateJavaScript:visible ? @"window.avatarVisibility?.(true)" : @"window.avatarVisibility?.(false)"
         completionHandler:nil];
}
@end

#if TARGET_OS_OSX
@interface Delegate : NSObject <NSApplicationDelegate, NSWindowDelegate, DisplayProbe>
@property(strong) NSWindow *window;
@property(strong) Surface *surface;
@end
@implementation Delegate
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.surface = [Surface new];
    self.window = [[NSWindow alloc]
        initWithContentRect:NSMakeRect(0, 0, 420, 580)
                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                    backing:NSBackingStoreBuffered
                      defer:NO];
    if ([config[@"bench"] boolValue]) {
        self.window.level = NSFloatingWindowLevel;
        self.window.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces;
    }
    self.window.title = @"U-AETHERIA · Spike B";
    self.window.delegate = self;
    self.window.contentView = self.surface.view;
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    NSNotificationCenter *nc = NSWorkspace.sharedWorkspace.notificationCenter;
    [nc addObserver:self selector:@selector(sleep:) name:NSWorkspaceWillSleepNotification object:nil];
    [nc addObserver:self selector:@selector(wake:) name:NSWorkspaceDidWakeNotification object:nil];
}
- (void)measureDisplays {
    if ([config[@"display_probe"] boolValue]) {
        for (NSScreen *screen in NSScreen.screens) {
            [self.window setFrameOrigin:screen.visibleFrame.origin];
            [self.window displayIfNeeded];
            evidence(@{
                @"kind" : @"display",
                @"scale" : @(self.window.backingScaleFactor),
                @"width" : @(self.window.screen.frame.size.width),
                @"height" : @(self.window.screen.frame.size.height)
            });
        }
        [self.window center];
    }
}
- (void)sleep:(NSNotification *)n {
    [self.surface show:NO];
}
- (void)windowDidMiniaturize:(NSNotification *)n {
    [self.surface show:NO];
}
- (void)windowDidDeminiaturize:(NSNotification *)n {
    [self.surface show:YES];
}
- (void)wake:(NSNotification *)n {
    [self.surface show:!NSApp.hidden];
}
- (void)applicationDidHide:(NSNotification *)n {
    [self.surface show:NO];
}
- (void)applicationDidUnhide:(NSNotification *)n {
    [self.surface show:YES];
}
- (void)windowDidChangeOcclusionState:(NSNotification *)n {
    BOOL visible = (self.window.occlusionState & NSWindowOcclusionStateVisible) != 0;
    evidence(@{
        @"kind" : @"occlusion",
        @"visible" : @(visible),
        @"app_hidden" : @(NSApp.hidden),
        @"window_visible" : @(self.window.visible)
    });
    [self.surface show:visible];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {
    return YES;
}
@end
#else
@interface Delegate : UIResponder <UIApplicationDelegate>
@property(strong, nonatomic) UIWindow *window;
@property(strong) Surface *surface;
@end
@implementation Delegate
- (BOOL)application:(UIApplication *)app didFinishLaunchingWithOptions:(NSDictionary *)opts {
    self.surface = [Surface new];
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    UIViewController *vc = [UIViewController new];
    vc.view = self.surface.view;
    self.window.rootViewController = vc;
    [self.window makeKeyAndVisible];
    return YES;
}
- (void)applicationDidEnterBackground:(UIApplication *)app {
    [self.surface show:NO];
}
- (void)applicationWillEnterForeground:(UIApplication *)app {
    [self.surface show:YES];
}
@end
#endif
int main(int argc, char **argv) {
    @autoreleasepool {
        NSString *url = [[NSUserDefaults standardUserDefaults] stringForKey:@"spikeURL"];
        baseURL = [NSURL URLWithString:url];
        if (![baseURL.host isEqual:@"127.0.0.1"] || ![baseURL.scheme isEqual:@"http"])
            return 2;
        NSData *data = loadAsset(@"config.json");
        if (!data)
            return 3;
        config = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
#if TARGET_OS_OSX
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) Delegate *delegate = [Delegate new];
        app.delegate = delegate;
        [app run];
        (void)delegate;
        return 0;
#else
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(Delegate.class));
#endif
    }
}
