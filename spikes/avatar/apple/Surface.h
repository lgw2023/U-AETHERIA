#import "Spike.h"
#import <WebKit/WebKit.h>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#define View NSView
extern id<NSApplicationDelegate> petDelegate(void);
#else
#import <UIKit/UIKit.h>
#define View UIView
#endif
@interface Surface : NSObject <WKScriptMessageHandler, WKScriptMessageHandlerWithReply, WKNavigationDelegate>
@property(nonatomic, strong) View *view;
@property(nonatomic, strong) WKWebView *web;
@property(nonatomic, strong) MetalAvatar *metal;
- (void)releaseWeb;
- (void)show:(BOOL)visible;
@end
