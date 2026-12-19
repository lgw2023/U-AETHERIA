#import <AppKit/AppKit.h>
#import "DockChatService.h"

@interface DockChatView : NSView
- (instancetype)initWithService:(id<DockChatService>)service;
@property(nonatomic, copy) void (^collapse)(void), (^toggleBlade)(void);
@property(nonatomic) BOOL blade, pinned, light, mirrored, reducedMotion;
@property(nonatomic, readonly) NSTextView *editor;
@property(nonatomic, readonly) BOOL streaming;
- (void)stop;
@end
