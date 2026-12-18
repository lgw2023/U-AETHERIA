// Test-only AppKit host for a locally built, checked live-review page.
// One private stdin pipe per preview. No listener, window capture or pet settings.
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <objc/message.h>

@interface SignalWindow : NSObject <NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate>
@property NSWindow *panel;
@property WKWebView *view;
@property NSURL *file;
@property BOOL ready;
@end

@implementation SignalWindow
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSArray *args=NSProcessInfo.processInfo.arguments;
    if(args.count!=3)exit(2);
    _file=[NSURL fileURLWithPath:args[1]];
    WKWebViewConfiguration *config=[WKWebViewConfiguration new];
    config.websiteDataStore=WKWebsiteDataStore.nonPersistentDataStore;
    [config.userContentController addScriptMessageHandler:self name:@"avatarPreview"];
    NSData *json=[args[2] dataUsingEncoding:NSUTF8StringEncoding];
    NSDictionary *binding=[NSJSONSerialization JSONObjectWithData:json options:0 error:nil];
    if(![binding isKindOfClass:NSDictionary.class]||binding.count!=2||
       !binding[@"core_epoch"]||!binding[@"presentation_generation"])exit(2);
    NSData *safe=[NSJSONSerialization dataWithJSONObject:binding options:0 error:nil];
    NSString *source=[@"window.avatarBinding=" stringByAppendingString:
        [[NSString alloc] initWithData:safe encoding:NSUTF8StringEncoding]];
    [config.userContentController addUserScript:[[WKUserScript alloc] initWithSource:source
        injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    _panel=[[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,880,620)
        styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
    _panel.title=@"Avatar Studio · 隔离联动测试";
    _panel.ignoresMouseEvents=YES;
    _panel.level=NSFloatingWindowLevel;
    _panel.releasedWhenClosed=NO;
    _view=[[WKWebView alloc] initWithFrame:_panel.contentView.bounds configuration:config];
    _view.navigationDelegate=self;
    _panel.contentView=_view;
    [_panel center];
    [_panel orderFrontRegardless];
    [_view loadFileURL:_file allowingReadAccessToURL:_file];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,30*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        if(!self.ready)exit(3);
    });
}
- (void)webView:(WKWebView *)view decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    handler([action.request.URL isEqual:_file]?WKNavigationActionPolicyAllow:WKNavigationActionPolicyCancel);
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)view {exit(4);}
- (void)reply:(NSDictionary *)result {
    NSMutableDictionary *row=[result mutableCopy];
    row[@"visible"]=@(_panel.visible&&_panel.onActiveSpace&&(_panel.occlusionState&NSWindowOcclusionStateVisible));
    // Same WebKit attribution as the pet instrumentation build.
    for(NSString *key in @[@"web",@"gpu",@"network"]){
        SEL selector=NSSelectorFromString([NSString stringWithFormat:@"_%@ProcessIdentifier",key]);
        if([_view respondsToSelector:selector])
            row[key]=@(((pid_t (*)(id,SEL))objc_msgSend)(_view,selector));
    }
    NSData *data=[NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
    if(!data)exit(5);
    fwrite(data.bytes,1,data.length,stdout);puts("");fflush(stdout);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        char line[2048];
        if(!fgets(line,sizeof(line),stdin)){
            dispatch_async(dispatch_get_main_queue(),^{
                [self.view stopLoading];
                [self.view.configuration.userContentController removeScriptMessageHandlerForName:@"avatarPreview"];
                [self.panel close];
                [NSApp terminate:nil];
            });
            return;
        }
        if(!strchr(line,'\n'))exit(6);
        id packet=[NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:line length:strlen(line)]
            options:NSJSONReadingFragmentsAllowed error:nil];
        if(!packet)exit(6);
        dispatch_async(dispatch_get_main_queue(),^{
            [self.view callAsyncJavaScript:@"return window.avatarPreview(packet)" arguments:@{@"packet":packet}
                inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(id result,NSError *error){
                    if(error||![result isKindOfClass:NSDictionary.class])exit(7);
                    [self reply:result];
                }];
        });
    });
}
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if(message.webView!=_view||!message.frameInfo.mainFrame||![message.body isEqual:@"ready"]||_ready)exit(8);
    _ready=YES;
    [self reply:@{@"ready":@YES}];
}
@end

int main(void){
    @autoreleasepool {
        NSApplication *app=NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        SignalWindow *delegate=[SignalWindow new];
        app.delegate=delegate;
        [app run];
    }
}
