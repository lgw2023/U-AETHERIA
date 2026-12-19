#import <AppKit/AppKit.h>
#import "DockChatService.h"

@interface DockChatView : NSView
- (instancetype)initWithService:(id<DockChatService>)service;
@property(nonatomic, copy) void (^collapse)(void);
@property(nonatomic) BOOL pinned, light, mirrored, reducedMotion;
@property(nonatomic, readonly) NSTextView *editor;
@property(nonatomic, readonly) BOOL streaming;
- (void)stop;
@end
