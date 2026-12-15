#include "Geometry.hpp"
#import <AppKit/AppKit.h>
#import <CommonCrypto/CommonDigest.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <WebKit/WebKit.h>

#include "PetPanel.inc"

typedef void (^Reply)(id, NSString *);
#include "Channel.inc"
static dispatch_queue_t logger;
static dispatch_semaphore_t capacity;
static void record(NSString *kind, NSDictionary *data) {
    NSDictionary *event = @{
        @"native" : kind,
        @"time" : @(CACurrentMediaTime()),
        @"wall" : @(NSDate.date.timeIntervalSince1970),
        @"data" : data
    };
    if (dispatch_semaphore_wait(capacity, DISPATCH_TIME_NOW))
        abort();
    dispatch_async(logger, ^{
      NSData *json = [NSJSONSerialization dataWithJSONObject:event options:0 error:nullptr];
      if (!json)
          abort();
      fwrite(json.bytes, 1, json.length, stdout);
      fputc('\n', stdout);
      dispatch_semaphore_signal(capacity);
    });
}
static void after(double t, dispatch_block_t action) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, t * NSEC_PER_SEC), dispatch_get_main_queue(), action);
}
static void save(CGImageRef image, NSString *path) {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithCGImage:image];
    NSData *data = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    if (![data writeToFile:path atomically:YES])
        record(@"saveFailed", @{});
}
static NSArray *rect(NSRect r) { return @[ @(r.origin.x), @(r.origin.y), @(r.size.width), @(r.size.height) ]; }

#include "WindowStream.inc"
#include "MetalOutput.inc"
#ifdef QG_R30
#include "Chat.inc"

// A real close can arrive between drawable acquisition and submission.
// Conceal immediately, but keep the drawable alive for the normal quit drain.
@interface CompanionPanel : PetPanel
@property(copy) dispatch_block_t requestClose;
@end

@implementation CompanionPanel {
    BOOL _requested;
}
- (void)close {
    if (!self.requestClose) {
        [super close];
        return;
    }
    if (_requested) return;
    _requested = YES;
    self.requestClose();
}
@end
#endif

@interface Candidate
    : NSObject <NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKScriptMessageHandlerWithReply>
@property(strong) NSDictionary *config;
@end

@implementation Candidate {
    PetPanel *_panel;
    WKWebView *_view;
    NSWindow *_cover;
    NSURL *_url;
    NSInteger _epoch, _restart;
    BOOL _poseBusy;
    BOOL _live, _finishing, _ready;
    NSView *_stage;
    MetalOutput *_output;
    WindowStream *_stream;
    NSString *_folder;
    NSTimer *_health;
    double _last;
#ifdef QG_R30
    QuickChat *_chat;
    NSStatusItem *_statusItem;
    dispatch_queue_t _controls;
    dispatch_source_t _quitSignal;
    BOOL _writingChat;
    NSInteger _capture;
}
#include "Controls.inc"
#else
}
#endif
- (void)state:(NSString *)label {
    record(label, @{
        @"epoch" : @(_epoch),
        @"frame" : rect(_panel.frame),
        @"work" : rect(_panel.screen.visibleFrame),
        @"scales" : [NSScreen.screens valueForKey:@"backingScaleFactor"],
        @"scale" : @(_panel.backingScaleFactor),
        @"visible" : @(_panel.visible),
        @"mini" : @(_panel.miniaturized),
        @"active" : @(NSApp.active),
        @"appHidden" : @(NSApp.hidden),
        @"unoccluded" : @((_panel.occlusionState & NSWindowOcclusionStateVisible) != 0),
        @"thermal" : @(NSProcessInfo.processInfo.thermalState)
    });
}
- (void)place:(CGFloat)width move:(BOOL)move {
    NSRect r = (_panel.screen ?: NSScreen.mainScreen).visibleFrame;
    auto anchor = Pet::defaultPlacement;
    if (move) {
        anchor.x = .58;
        anchor.y = .3;
    }
    anchor.width = width;
    Pet::Rect p = Pet::place(anchor, {r.origin.x, r.origin.y, r.size.width, r.size.height});
    if (width == 564)
        p.h = std::min(r.size.height, p.w * 728. / 564.);
    [_panel setFrame:NSMakeRect(round(p.x), round(p.y), p.w, p.h) display:YES];
    [self state:move ? @"moved" : @"placed"];
}
- (void)dispatch:(NSString *)action {
    if (!_ready || !_live || _finishing)
        return;
#ifndef QG_R30
    if ([action isEqual:@"hide"] || [action isEqual:@"stop"] || [action isEqual:@"quit"])
        [_output invalidate:_output.floorEpoch + 1];
#endif
    [_view callAsyncJavaScript:@"window.control(command)"
                     arguments:@{@"command" : action}
                       inFrame:nil
                inContentWorld:WKContentWorld.pageWorld
             completionHandler:nil];
}
- (void)selected:(NSMenuItem *)item {
    [self dispatch:item.representedObject];
}
- (void)menu:(NSEvent *)event {
#ifdef QG_R30
    [NSMenu popUpContextMenu:_statusItem.menu withEvent:event forView:_stage];
    return;
#endif
    NSMenu *menu = [NSMenu new];
    for (NSArray *pair in @[
             @[ @"转身并行走", @"play" ], @[ @"回到正面", @"front" ], @[ @"暂停", @"pause" ],
             @[ @"继续", @"resume" ], @[ @"停稳", @"stop" ], @[ @"退出候选", @"quit" ]
         ]) {
        NSMenuItem *item = [menu addItemWithTitle:pair[0] action:@selector(selected:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = pair[1];
    }
    [NSMenu popUpContextMenu:menu withEvent:event forView:_stage];
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _url = [NSURL URLWithString:_config[@"url"]];
    _folder = _config[@"out"];
    _live = [_config[@"mode"] isEqual:@"live"];
#ifdef QG_R30
    Class panelClass = CompanionPanel.class;
#else
    Class panelClass = PetPanel.class;
#endif
    _panel = [[panelClass alloc]
        initWithContentRect:NSMakeRect(0, 0, 186, 248)
                  styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel |
                            NSWindowStyleMaskMiniaturizable
                    backing:NSBackingStoreBuffered
                      defer:NO];
#ifdef QG_R30
    _live=YES;
    _panel.title=@"栖光 · PT01 离线候选";
#else
    _panel.title = @"栖光 · R29 隔离候选";
#endif
    _panel.opaque = NO;
    _panel.backgroundColor = NSColor.clearColor;
    _panel.hasShadow = NO;
    _panel.hidesOnDeactivate = NO;
    _panel.releasedWhenClosed = NO;
    _panel.level = NSFloatingWindowLevel;
    _panel.delegate = self;
    _panel.ignoresMouseEvents = !_live;
    __weak Candidate *weak = self;
#ifdef QG_R30
    ((CompanionPanel *)_panel).requestClose = ^{
      Candidate *owner = weak;
      if (!owner || owner->_finishing) return;
      record(@"panelCloseRequested", @{});
      if (!owner->_ready) {
          [owner finish:6];
          return;
      }
      [owner controlItem:owner->_statusItem.menu.itemArray.lastObject];
      after(1.5, ^{ [weak finish:6]; });
    };
#endif
    _panel.tap = ^(NSPoint) {
#ifdef QG_R30
      [weak openChat];
#else
      [weak dispatch:@"play"];
#endif
    };
    _panel.actions = ^(NSEvent *e) {
      [weak menu:e];
    };
    _panel.moved = ^{
      [weak clamp];
    };
    _stage = [NSView new];
    _stage.wantsLayer = YES;
#ifdef QG_R30
    _stage.layer.opacity = 0;
#endif
    _panel.contentView = _stage;
    [self place:[_config[@"width"] doubleValue] move:NO];
    _health = [NSTimer scheduledTimerWithTimeInterval:5
                                              repeats:YES
                                                block:^(NSTimer *timer) {
                                                  (void)timer;
                                                  [weak health];
                                                }];
    if ([_config[@"options"][@"windowStream"] boolValue]) {
        [_panel orderFrontRegardless];
        _stream = [WindowStream new];
        _stream.folder = _folder;
        _last = CACurrentMediaTime();
        [_stream start:_panel
                 ready:^(BOOL ok) {
                   if (ok)
                       [self load];
                   else
                       [self finish:8];
                 }];
    } else
        [self load];
}
- (void)clamp {
    NSRect r = _panel.screen.visibleFrame, f = _panel.frame;
    [_panel
        setFrameOrigin:NSMakePoint(std::clamp(NSMinX(f), NSMinX(r), MAX(NSMinX(r), NSMaxX(r) - NSWidth(f))),
                                   std::clamp(NSMinY(f), NSMinY(r), MAX(NSMinY(r), NSMaxY(r) - NSHeight(f))))];
    [self state:@"dragged"];
}
- (void)health {
    [self state:@"health"];
    if (getppid() == 1)
        [self finish:3];
    if ((!_live || !_ready) && CACurrentMediaTime() - _last > 35)
        [self finish:4];
}
- (void)load {
    ++_epoch;
    _last = CACurrentMediaTime();
    WKWebViewConfiguration *cfg = [WKWebViewConfiguration new];
    cfg.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;
    cfg.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    [cfg.userContentController addScriptMessageHandlerWithReply:self
                                                   contentWorld:WKContentWorld.pageWorld
                                                           name:@"candidate"];
    WKUserScript *errors = [[WKUserScript alloc]
          initWithSource:
              @"window.addEventListener('error',e=>window.webkit.messageHandlers.candidate.postMessage({kind:'"
              @"failure',data:{reason:e.message||'load',file:e.filename||e.target.src||''}}),true)"
           injectionTime:WKUserScriptInjectionTimeAtDocumentStart
        forMainFrameOnly:YES];
    [cfg.userContentController addUserScript:errors];
    _view = [[WKWebView alloc] initWithFrame:_stage.bounds configuration:cfg];
    _view.navigationDelegate = self;
    _view.underPageBackgroundColor = NSColor.clearColor;
    _view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    _view.alphaValue = 0;
    [_stage addSubview:_view];
    _output = [[MetalOutput alloc] initWithStage:_stage epoch:_epoch];
    [_panel orderFrontRegardless];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:_url];
    [request setValue:_config[@"token"] forHTTPHeaderField:@"X-Candidate"];
    if ([_config[@"mode"] isEqual:@"loadfail"]) {
        [self recover:@"injectedLoadError"];
        return;
    }
    [_view loadRequest:request];
    [self state:@"launch"];
}
- (void)detach {
    _ready = NO;
    [_output invalidate:NSIntegerMax];
    _output = nil;
    [_panel orderOut:nil];
    [_view.configuration.userContentController removeScriptMessageHandlerForName:@"candidate"
                                                                    contentWorld:WKContentWorld.pageWorld];
    _view.navigationDelegate = nil;
    [_view stopLoading];
    [_view removeFromSuperview];
    _view = nil;
}
- (void)finish:(int)code {
    if (_finishing)
        return;
    _finishing = YES;
    [_health invalidate];
#ifdef QG_R30
    if (_quitSignal) dispatch_source_cancel(_quitSignal);
    [_chat stop];
    if (_statusItem) [NSStatusBar.systemStatusBar removeStatusItem:_statusItem];
#endif
    if (_stream) {
        [_stream stop:^{
          [self closePanel:code];
        }];
    } else
        [self closePanel:code];
}
- (void)closePanel:(int)code {
    [self detach];
    [_cover orderOut:nil];
#ifdef QG_R30
    ((CompanionPanel *)_panel).requestClose = nil;
    shutdown(chatFD,SHUT_RDWR);
#endif
    [_panel close];
    record(@"closed", @{@"code" : @(code), @"epoch" : @(_epoch)});
    after(.35, ^{
      dispatch_sync(logger, ^{
        fflush(stdout);
      });
      exit(code);
    });
}
- (void)recover:(NSString *)reason {
    if (_finishing)
        return;
    [self detach];
    record(@"retired", @{@"reason" : reason, @"epoch" : @(_epoch)});
#ifdef QG_R30
    [self finish:5]; // This service grants only one WebKit lease per launch.
    return;
#endif
    if (_restart++ || !(_live || [_config[@"mode"] isEqual:@"fault"])) {
        [self finish:5];
        return;
    }
    after(.25, ^{
      [self load];
    });
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)view {
    if (view == _view)
        [self recover:@"webContentTerminated"];
}
- (void)webView:(WKWebView *)view
    decidePolicyForNavigationAction:(WKNavigationAction *)a
                    decisionHandler:(void (^)(WKNavigationActionPolicy))decision {
    BOOL ok = view == _view && a.targetFrame.mainFrame && [a.request.URL isEqual:_url] && !_ready;
    decision(ok ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)view didFailProvisionalNavigation:(WKNavigation *)nav withError:(NSError *)e {
    if (view == _view) {
        record(@"navigationError", @{@"code" : @(e.code)});
        [self finish:6];
    }
}
- (void)windowDidMiniaturize:(NSNotification *)n {
    [self state:@"mini"];
    [self dispatch:@"hide"];
}
- (void)windowDidDeminiaturize:(NSNotification *)n {
    [self state:@"demini"];
    [self dispatch:@"show"];
}
- (void)applicationDidHide:(NSNotification *)n {
    [self state:@"appHidden"];
    [self dispatch:@"hide"];
}
- (void)applicationDidUnhide:(NSNotification *)n {
    [self state:@"appShown"];
    [self dispatch:@"show"];
}
- (void)windowWillClose:(NSNotification *)n {
    if (n.object == _panel && !_finishing) {
        [self dispatch:@"quit"];
        after(1.5,^{[self finish:6];});
    }
}
- (void)windowDidChangeOcclusionState:(NSNotification *)n {
    [self state:@"occlusion"];
#ifndef QG_R30
    if (_ready && _live)
        [self dispatch:(_panel.occlusionState & NSWindowOcclusionStateVisible) ? @"show" : @"hide"];
#endif
}
- (void)cycle:(NSString *)op reply:(Reply)reply {
    if ([op isEqual:@"mini"])
        [_panel miniaturize:nil];
    if ([op isEqual:@"hide"])
        [_panel orderOut:nil];
    if ([op isEqual:@"appHide"])
        [NSApp hide:nil];
    if ([op isEqual:@"cover"]) {
        _cover = [[NSWindow alloc] initWithContentRect:NSInsetRect(_panel.frame, -4, -4)
                                             styleMask:NSWindowStyleMaskBorderless
                                               backing:NSBackingStoreBuffered
                                                 defer:NO];
        _cover.releasedWhenClosed = NO;
        _cover.backgroundColor = NSColor.darkGrayColor;
        _cover.ignoresMouseEvents = YES;
        _cover.level = _panel.level + 1;
        [_cover orderFrontRegardless];
    }
    after(.85, ^{
      [self state:op];
      [self->_cover orderOut:nil];
      self->_cover = nil;
      if ([op isEqual:@"appHide"])
          [NSApp unhideWithoutActivation];
      if ([op isEqual:@"mini"])
          [self->_panel deminiaturize:nil];
      [self->_panel orderFrontRegardless];
      after(.3, ^{
        [self state:@"restored"];
        reply(@YES, nil);
      });
    });
}
// Sampling is asynchronous. Never suspend the motion clock to wait for a screenshot.
- (void)observe:(NSUInteger)i {
    if (!_ready || _finishing || i >= 36)
        return;
    [self capture:[NSString stringWithFormat:@"moving%02lu", (unsigned long)i]
            reply:^(id result, NSString *err) {
              if ([result boolValue] && !err)
                  after(.14, ^{
                    [self observe:i + 1];
                  });
            }];
}
// Limit every capture to the current process and the exact candidate window.
// No desktop rectangle, display capture, permission request or child windows.
- (void)sample:(NSString *)label reply:(Reply)reply {
    [self state:label];

    NSString *path = [_folder stringByAppendingPathComponent:label];

    [_view takeSnapshotWithConfiguration:nil
                       completionHandler:^(NSImage *image, NSError *error) {
                         if (image)
                             save([image CGImageForProposedRect:nullptr context:nil hints:nil],
                                  [path stringByAppendingString:@"-web.png"]);
                         else
                             record(@"snapshotError", @{@"code" : @(error.code)});
                         [self capture:label reply:reply];
                       }];
}
- (void)capture:(NSString *)label reply:(Reply)reply {
    CGWindowID number = (CGWindowID)_panel.windowNumber;
    NSString *path = [_folder stringByAppendingPathComponent:label];
    CGFloat scale = _panel.backingScaleFactor;
    NSSize size = _panel.frame.size;
    [SCShareableContent
        getCurrentProcessShareableContentWithCompletionHandler:^(SCShareableContent *content, NSError *error) {
          SCWindow *match = nil;
          for (SCWindow *w in content.windows) {
              if (w.windowID == number && w.owningApplication.processID == getpid())
                  match = w;
          }
          if (!match) {
              dispatch_async(dispatch_get_main_queue(), ^{
                record(@"ownWindowUnavailable", @{@"code" : @(error.code)});
                reply(@NO, nil);
              });
              return;
          }
          SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:match];
          SCStreamConfiguration *cfg = [SCStreamConfiguration new];
          cfg.showsCursor = NO;
          cfg.includeChildWindows = NO;
          cfg.ignoreShadowsSingleWindow = YES;
          cfg.width = round(size.width * scale);
          cfg.height = round(size.height * scale);
          cfg.backgroundColor = NSColor.clearColor.CGColor;
          [SCScreenshotManager
              captureImageWithFilter:filter
                       configuration:cfg
                   completionHandler:^(CGImageRef img, NSError *e) {
                     if (img)
                         save(img, [path stringByAppendingString:@"-window.png"]);
                     BOOL success = img != nullptr;
                     dispatch_async(dispatch_get_main_queue(), ^{
                       record(@"capture", @{@"label" : label, @"ok" : @(success), @"code" : @(e.code)});
                       reply(@(success), nil);
                     });
                   }];
        }];
}

- (void)userContentController:(WKUserContentController *)controller
      didReceiveScriptMessage:(WKScriptMessage *)message
                 replyHandler:(Reply)reply {
    double entry = CACurrentMediaTime() * 1000;
    WKSecurityOrigin *origin = message.frameInfo.securityOrigin;
    if (_finishing || message.webView != _view || !message.frameInfo.mainFrame ||
        ![origin.host isEqual:_url.host] || ![origin.protocol isEqual:@"http"] ||
        origin.port != _url.port.integerValue) {
        reply(nil, @"Retired or foreign document");
        return;
    }
    _last = CACurrentMediaTime();
    NSDictionary *body = message.body;
    NSString *kind = body[@"kind"];
    NSDictionary *data = body[@"data"];
#ifdef QG_R30
    if ([kind isEqual:@"ui"]) { [self exercise:data reply:reply];return; }
    if ([kind isEqual:@"visibility"]) {
        BOOL shown=[data[@"allowed"] boolValue];
        _stage.layer.opacity=shown ? 1 : 0;
        _panel.ignoresMouseEvents=!shown;
        [self state:shown?@"restored":@"concealed"];
    }
#endif
    if ([kind isEqual:@"clock"]) {
        reply(@{@"entry" : @(entry), @"exit" : @(CACurrentMediaTime() * 1000)}, nil);
        return;
    }
    if ([kind isEqual:@"cut"] && [_config[@"mode"] isEqual:@"disconnect"]) {
        shutdown(channel, SHUT_RDWR);
        reply(@YES, nil);
        return;
    }
    if ([kind isEqual:@"pose"]) {
        if (!_ready || _poseBusy || ![_config[@"options"][@"pose"] isEqual:@"direct"]) {
            reply(nil, @"unexpected pose");
            return;
        }
        _poseBusy = YES;
        NSInteger epoch = _epoch;
        dispatch_async(io, ^{
          double begin = CACurrentMediaTime() * 1000;
          NSMutableDictionary *r = [poseReply(data[@"body"]) mutableCopy];
          double end = CACurrentMediaTime() * 1000;
          dispatch_async(dispatch_get_main_queue(), ^{
            r[@"native"] = @[ @(entry), @(begin), @(end), @(CACurrentMediaTime() * 1000) ];
#ifdef QG_R30
            r[@"focused"]=@(self.chatWindow.isKeyWindow && [self.chatWindow.firstResponder isKindOfClass:NSTextView.class]);
            r[@"pauseAge"]=@(lastEdit>0 ? CACurrentMediaTime()-lastEdit : 0);
            r[@"attention"]=@(lastEdit>0 && (self.chatWindow.isKeyWindow || [_config[@"qa"] boolValue]));
#endif
            self->_poseBusy = NO;
            if (r && epoch == self->_epoch && self->_ready)
                reply(r, nil);
            else
                reply(nil, @"pose channel retired");
          });
        });
        return;
    }
    if ([kind isEqual:@"pixels"]) {
        if (!_ready) {
            reply(nil, @"not ready");
            return;
        }
        [_output show:data entry:entry reply:reply];
        return;
    }
    if ([kind isEqual:@"invalidate"] && [data[@"session"] isEqual:_output.session]) {
        NSInteger floor = [data[@"epoch"] integerValue];
        if ([data[@"clear"] boolValue])
            [_output invalidate:floor];
        else
            _output.floorEpoch = MAX(_output.floorEpoch, floor);
        record(@"invalidated", @{
            @"epoch" : @(floor),
            @"blank" : @(!_output.surface),
            @"requested" : data[@"requested"],
            @"session" : _output.session
        });
    }
    if ([kind isEqual:@"advance"] && [data[@"session"] isEqual:_output.session] &&
        [data[@"epoch"] integerValue] == _output.floorEpoch) {
        _output.generation = MAX(_output.generation, [data[@"generation"] integerValue]);
    }
    if ([kind isEqual:@"sample"]) {
        NSString *s = data[@"label"];
        if (!s.length || s.length > 32 ||
            [s rangeOfCharacterFromSet:NSCharacterSet.alphanumericCharacterSet.invertedSet].length) {
            reply(nil, @"Invalid label");
            return;
        }
        NSString *png = data[@"png"];
        NSData *bytes =
            [[NSData alloc] initWithBase64EncodedString:[png componentsSeparatedByString:@","].lastObject
                                                options:0];
        [bytes writeToFile:[_folder stringByAppendingPathComponent:[s stringByAppendingString:@"-canvas.png"]]
                atomically:YES];
        record(@"sample", @{@"label" : s, @"sequence" : data[@"sequence"]});
        [self sample:s reply:reply];
        return;
    }
    if ([_config[@"qa"] boolValue] || !_live || ![@[ @"frame", @"pixelTrace", @"pcm", @"rejected" ] containsObject:kind])
        record(@"web", body);
    if ([kind isEqual:@"options"]) {
        NSMutableDictionary *options = [_config[@"options"] mutableCopy];
        options[@"windowId"] = @(_epoch);
        if (_restart && !_live)
            options[@"mode"] = @"recovered";
        reply(options, nil);
        return;
    }
    if ([kind isEqual:@"ready"]) {
        if (_ready) {
            reply(nil, @"duplicate ready");
            return;
        }
        _output.session = data[@"session"];
        __weak Candidate *owner = self;
        _output.failed = ^{
          [owner finish:7];
        };
        _output.marked = _stream != nil;
        _output.serial = [_config[@"options"][@"pixels"] isEqual:@"serial"];
        _output.pressure =
            [@[ @"pressure", @"fault", @"exitTest", @"disconnect" ] containsObject:_config[@"mode"]];
        _output.budget = [_config[@"options"][@"budget"] integerValue];
        _ready = YES;
#ifdef QG_R30
        [self installChat];
#endif
        _output.audit = [@[ @"observe", @"pairs", @"control" ] containsObject:_config[@"mode"]];
    }
    if ([kind isEqual:@"begin"] && [_config[@"mode"] isEqual:@"observe"])
        after(.3, ^{
          [self observe:0];
        });
    if ([kind isEqual:@"cycle"]) {
        [self cycle:data[@"action"] reply:reply];
        return;
    }
    if ([kind isEqual:@"size"])
        [self place:[data[@"width"] doubleValue] move:NO];
    if ([kind isEqual:@"move"])
        [self place:_panel.frame.size.width move:YES];
    if ([kind isEqual:@"tone"]) {
        NSString *tone = data[@"tone"];
        NSColor *color = [tone isEqual:@"light"]  ? NSColor.whiteColor
                         : [tone isEqual:@"dark"] ? NSColor.blackColor
                                                  : NSColor.clearColor;
        _stage.layer.backgroundColor = color.CGColor;
    }
    reply(@YES, nil);
    if ([kind isEqual:@"lost"])
        [self recover:@"contextLost"];
    if ([kind isEqual:@"failure"])
        [self finish:2];
    if ([kind isEqual:@"done"])
        after(.15, ^{
          [self finish:0];
        });
}
@end

int main() {
    @autoreleasepool {
        NSDictionary *config = [NSJSONSerialization
            JSONObjectWithData:[NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile]
                       options:0
                         error:nullptr];
        if (!config)
            return 1;
        logger = dispatch_queue_create("r24.log", DISPATCH_QUEUE_SERIAL);
        capacity = dispatch_semaphore_create(1024);
        setvbuf(stdout, nullptr, _IOFBF, 65536);
        io = dispatch_queue_create("r24.io", dispatch_queue_attr_make_with_qos_class(
                                                 DISPATCH_QUEUE_SERIAL, QOS_CLASS_USER_INITIATED, 0));
        channel = [config[@"channel"] intValue];
        int yes = 1;
        struct timeval timeout = {3, 0};
        setsockopt(channel, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
        setsockopt(channel, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
        setsockopt(channel, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Candidate *candidate = [Candidate new];
        candidate.config = config;
        app.delegate = candidate;
        [app run];
    }
    return 0;
}
