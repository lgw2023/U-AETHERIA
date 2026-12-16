// An offline, non-persistent preview. No HTTP listener and no access to screen contents.
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <CommonCrypto/CommonDigest.h>

static const char header[]="AVATAR-STUDIO/1\n";
static NSString *readAvatar(NSURL *url){
    NSNumber *size=nil,*regular=nil;
    [url getResourceValue:&size forKey:NSURLFileSizeKey error:nil];
    [url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:nil];
    if(!regular.boolValue || size.unsignedLongLongValue>96*1024*1024)return nil;
    NSData *data=[NSData dataWithContentsOfURL:url];
    NSUInteger prefix=sizeof(header)-1,offset=prefix+65;
    if(data.length<=offset||data.length!=size.unsignedLongLongValue)return nil;
    const unsigned char *bytes=data.bytes;
    if(memcmp(bytes,header,prefix)||bytes[offset-1]!='\n')return nil;
    unsigned char hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes+offset,(CC_LONG)(data.length-offset),hash);
    for(int i=0;i<32;i++){
        const char *hex="0123456789abcdef";
        if(bytes[prefix+2*i]!=hex[hash[i]>>4]||bytes[prefix+2*i+1]!=hex[hash[i]&15])return nil;
    }
    return [[NSString alloc] initWithBytes:bytes+offset length:data.length-offset encoding:NSUTF8StringEncoding];
}

@interface Preview : NSObject<NSApplicationDelegate,NSWindowDelegate,WKScriptMessageHandler,WKNavigationDelegate>
@property NSWindow *window;
@property WKWebView *active,*candidate;
@property NSString *payload,*verifiedID;
@property NSURL *initial,*page;
@property BOOL testing,live;
@property NSInteger run;
@end

@implementation Preview
- (void)layout:(BOOL)solo {
    NSRect screen=(_window.screen?:NSScreen.mainScreen).visibleFrame;
    CGFloat width=solo?486:MIN(1130,screen.size.width-20);
    CGFloat height=solo?545:MIN(714,screen.size.height-38);
    NSRect old=_window.frame;
    NSRect frame=[_window frameRectForContentRect:NSMakeRect(0,0,width,height)];
    frame.origin.x=NSMidX(old)-NSWidth(frame)*.5;
    frame.origin.y=NSMidY(old)-NSHeight(frame)*.5;
    [_window setFrame:[_window constrainFrameRect:frame toScreen:_window.screen] display:YES];
    _window.hasShadow=!solo;
}
- (void)discard:(WKWebView *)web {
    [web.configuration.userContentController removeScriptMessageHandlerForName:@"preview"];
    [web stopLoading];[web removeFromSuperview];
}
- (void)reject:(NSString *)reason {
    [self discard:_candidate];_candidate=nil;_payload=nil;
    NSLog(@"Preview: %@",reason);
    if(_live)exit(22);
    if(_testing){
        if(_run==1&&_active){
            _run++;
            NSArray *args=NSProcessInfo.processInfo.arguments;
            NSUInteger idx=[args indexOfObject:@"--swap"];
            if(idx==NSNotFound||idx+1>=args.count)exit(17);
            [_active evaluateJavaScript:@"document.getElementById('pair').dataset.revision" completionHandler:^(id value,NSError *err){
                if(err||![value isEqual:self->_verifiedID])exit(18);
                NSLog(@"Rejected bad package and preserved %@",value);
                [self openPackage:[NSURL fileURLWithPath:args[idx+1]]];
            }];
            return;
        }
        exit(10);
    }
    NSAlert *alert=[NSAlert new];alert.messageText=@"无法打开桌宠包";
    alert.informativeText=reason;
    [alert runModal];
    if(!_active)[NSApp terminate:nil];
}
- (void)openPackage:(NSURL *)url {
    if(_candidate||!url.isFileURL)return;
    _payload=readAvatar(url);
    if(!_payload){[self reject:@"文件格式、大小或 SHA-256 校验不通过。"];return;}
    WKWebViewConfiguration *c=[WKWebViewConfiguration new];
    c.websiteDataStore=WKWebsiteDataStore.nonPersistentDataStore;
    [c.userContentController addScriptMessageHandler:self name:@"preview"];
    if(_testing){
        [c.userContentController addUserScript:[[WKUserScript alloc] initWithSource:@"window.verifyHost=true" injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
    }
    _candidate=[[WKWebView alloc] initWithFrame:_window.contentView.bounds configuration:c];
    _candidate.navigationDelegate=self;
    _candidate.autoresizingMask=NSViewWidthSizable|NSViewHeightSizable;
    [_candidate setValue:@NO forKey:@"drawsBackground"];
    // Keep the live pet visible until a new revision has actually rendered.
    [_window.contentView addSubview:_candidate positioned:NSWindowBelow relativeTo:_active];
    [_candidate loadFileURL:_page allowingReadAccessToURL:_page];
    __weak WKWebView *pending=_candidate;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,45*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        if(pending && self.candidate==pending)[self reject:@"载入超时。"];
    });
}
- (void)sendNext:(NSUInteger)start {
    WKWebView *web=_candidate;
    NSUInteger length=MIN((NSUInteger)2000000,_payload.length-start);
    if(CFStringIsSurrogateHighCharacter([_payload characterAtIndex:start+length-1]))length--;
    if(!length){[self reject:@"角色数据不完整。"];return;}
    NSString *chunk=[_payload substringWithRange:NSMakeRange(start,length)];
    BOOL last=start+length==_payload.length;
    [web callAsyncJavaScript:@"window.acceptChunk(chunk,last)" arguments:@{@"chunk":chunk,@"last":@(last)}
        inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(id result,NSError *err){
        if(web!=self.candidate)return;
        if(err){[self reject:err.localizedDescription];return;}
        if(!last)[self sendNext:start+length];
    }];
}
- (void)userContentController:(WKUserContentController *)c didReceiveScriptMessage:(WKScriptMessage *)message {
    if(!message.frameInfo.mainFrame||!message.frameInfo.request.URL.isFileURL)return;
    NSDictionary *data=message.body;
    NSString *kind=data[@"kind"];
    if(message.webView==_candidate){
        if([kind isEqual:@"request"]){[self sendNext:0];return;}
        if([kind isEqual:@"failed"]){[self reject:data[@"reason"]];return;}
        if(![kind isEqual:@"ready"])return;
        [self discard:_active];_active=_candidate;_candidate=nil;_payload=nil;
        [self layout:YES];
        _window.title=[@"Avatar Studio  ·  " stringByAppendingString:data[@"name"]];
        [_window makeFirstResponder:_active];
        if(_live){[self exercise];return;}
        if(_testing){
            if(_run==1)exit(19);
            if(_run==2&&[_verifiedID isEqual:data[@"revision"]])exit(20);
            _verifiedID=data[@"revision"];
            [self exercise];
        }
        return;
    }
    if(message.webView!=_active)return;
    if([kind isEqual:@"layout"])[self layout:[data[@"solo"] boolValue]];
    if([kind isEqual:@"open"]&&!_candidate){
        NSOpenPanel *panel=NSOpenPanel.openPanel;
        panel.allowsMultipleSelection=NO;panel.canChooseDirectories=NO;
        [panel beginSheetModalForWindow:_window completionHandler:^(NSModalResponse result){
            if(result==NSModalResponseOK)[self openPackage:panel.URL];
        }];
    }
}
- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    handler([action.request.URL isEqual:_page]?WKNavigationActionPolicyAllow:WKNavigationActionPolicyCancel);
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web {
    if(web==_candidate)[self reject:@"预览进程意外终止。"];
    else if(web==_active)[_window close];
}
- (BOOL)application:(NSApplication *)app openFile:(NSString *)filename {
    if([NSProcessInfo.processInfo.arguments containsObject:@"--verify"])return YES;
    NSURL *file=[NSURL fileURLWithPath:filename];
    if(_window)[self openPackage:file];else _initial=file;
    return YES;
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSArray *args=NSProcessInfo.processInfo.arguments;
    _testing=[args containsObject:@"--verify"];
    _live=[args containsObject:@"--live-check"];
    _page=[NSBundle.mainBundle URLForResource:@"player" withExtension:@"html"];
    _window=[[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,486,545)
       styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable
       backing:NSBackingStoreBuffered defer:NO];
    _window.delegate=self;_window.releasedWhenClosed=NO;
    _window.title=@"Avatar Studio  ·  载入中";
    _window.opaque=NO;_window.backgroundColor=NSColor.clearColor;
    _window.level=NSFloatingWindowLevel;
    [_window center];[_window orderFrontRegardless];
    NSUInteger idx=[args indexOfObject:@"--package"];
    if(idx!=NSNotFound&&idx+1<args.count)_initial=[NSURL fileURLWithPath:args[idx+1]];
    [self openPackage:_initial?:[NSBundle.mainBundle URLForResource:@"default" withExtension:@"avatar"]];
    if(_testing||_live)dispatch_after(dispatch_time(DISPATCH_TIME_NOW,120*NSEC_PER_SEC),dispatch_get_main_queue(),^{exit(11);});
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {return YES;}
- (void)exercise {
    NSString *script=[NSString stringWithContentsOfURL:[NSBundle.mainBundle URLForResource:(_live?@"live":@"verify") withExtension:@"js"] encoding:NSUTF8StringEncoding error:nil];
    [_active callAsyncJavaScript:script arguments:@{@"compact":@(_run>0)} inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(id result,NSError *err){
        if(err||!result){NSLog(@"%@",err);exit(12);}
        NSString *prefix=self.live?@"live":[NSString stringWithFormat:@"host%ld",(long)self.run];
        NSData *data=[NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingSortedKeys|NSJSONWritingPrettyPrinted error:nil];
        if(![data writeToFile:[prefix stringByAppendingString:@".json"] options:NSDataWritingWithoutOverwriting error:nil])exit(13);
        [self.active takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *image,NSError *error){
            if(!image||error)exit(14);
            NSData *png=[[[NSBitmapImageRep alloc] initWithData:image.TIFFRepresentation] representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
            if(![png writeToFile:[prefix stringByAppendingString:@".png"] options:NSDataWritingWithoutOverwriting error:nil])exit(15);
            NSArray *args=NSProcessInfo.processInfo.arguments;
            NSUInteger idx=[args indexOfObject:@"--swap"];
            if(!self.run&&idx!=NSNotFound&&idx+1<args.count){
                self.run=1;
                NSUInteger bad=[args indexOfObject:@"--reject"];
                if(bad==NSNotFound||bad+1>=args.count)exit(21);
                [self openPackage:[NSURL fileURLWithPath:args[bad+1]]];return;
            }
            [self.window close];
        }];
    }];
}
@end

int main(int argc,const char **argv){
    @autoreleasepool{
        [NSApplication sharedApplication];
        Preview *preview=[Preview new];NSApp.delegate=preview;
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [NSApp run];
    }
    return 0;
}
