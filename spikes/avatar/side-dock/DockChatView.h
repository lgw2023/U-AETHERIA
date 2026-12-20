#import <AppKit/AppKit.h>
#import "DockChatService.h"
#import "DockExpression.h"

typedef NS_ENUM(NSInteger, DockFeedback) {
    DockQuiet, DockTyping, DockThinking, DockReplied, DockRemembered
};

@class DockHaptics;
@interface DockChatView : NSView
- (instancetype)initWithService:(id<DockChatService>)service;
@property(nonatomic, copy) void (^collapse)(void), (^toggleBlade)(void);
@property(nonatomic, copy) void (^feedback)(DockFeedback);
@property(nonatomic) BOOL blade, pinned, light, mirrored, reducedMotion;
@property(nonatomic, readonly) NSTextView *editor;
@property(nonatomic, readonly) BOOL streaming;
@property(nonatomic, copy) void (^command)(NSString *), (^modeChanged)(BOOL);
@property(nonatomic, readonly) BOOL ephemeral;
@property(nonatomic) NSPasteboard *pasteboard;
- (BOOL)handleCommandKey:(unsigned short)code;
@property(nonatomic) NSUserDefaults *preferences;
@property(nonatomic) DockHaptics *haptics;
@property(nonatomic, copy) void (^endFocus)(void);
@property(nonatomic, copy) NSString *soundName;
@property(nonatomic) NSInteger focusSeconds;
- (void)showStatus:(DockExpressionState)state;
- (void)receiveOpening:(DockMessage *)message;
@property(nonatomic, readonly) NSArray<DockAttachment *> *draftAttachments;
- (BOOL)attach:(NSArray<DockAttachment *> *)items;
- (void)removeAttachment:(NSButton *)sender;
- (void)stop;
@end
