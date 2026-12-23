#import <AppKit/AppKit.h>
#import "DockChatService.h"
#import "DockExpression.h"
#import "DockRuntimeServices.h"

typedef NS_ENUM(NSInteger, DockFeedback) {
    DockQuiet, DockTyping, DockThinking, DockReplied, DockRemembered, DockListening
};

@class DockHaptics;
@interface DockChatView : NSView
- (instancetype)initWithServices:(DockRuntimeServices *)services;
- (BOOL)handleShortcut:(NSString *)key repeated:(BOOL)repeated;
@property(nonatomic, copy) void (^collapse)(void), (^toggleBlade)(void);
@property(nonatomic, copy) void (^feedback)(DockFeedback);
@property(nonatomic) BOOL blade, pinned, light, mirrored, reducedMotion;
@property(nonatomic, readonly) NSTextView *editor;
@property(nonatomic, readonly) BOOL streaming;
@property(nonatomic, copy) void (^command)(NSString *), (^modeChanged)(BOOL);
@property(nonatomic, readonly) BOOL ephemeral, listening;
@property(nonatomic, readonly) NSUInteger noteCount;
@property(nonatomic,readonly) id<DockVoiceInputService> voiceService;
- (void)toggleVoice:(id)sender;
@property(nonatomic) NSPasteboard *pasteboard;
- (BOOL)handleCommandKey:(unsigned short)code;
@property(nonatomic) NSUserDefaults *preferences;
@property(nonatomic) DockHaptics *haptics;
@property(nonatomic, copy) void (^endFocus)(void);
@property(nonatomic, copy) NSString *soundName;
@property(nonatomic) NSInteger focusSeconds;
@property(nonatomic, copy) NSString *routeNotice;
- (void)showStatus:(DockExpressionState)state;
- (void)receiveOpening:(DockMessage *)message;
@property(nonatomic, readonly) NSArray<DockAttachment *> *draftAttachments;
- (BOOL)attach:(NSArray<DockAttachment *> *)items;
- (void)removeAttachment:(NSButton *)sender;
- (void)discardExpandedViews;
- (void)restoreExpandedViews;
- (void)stop;
- (void)revokeAccess;
@property(nonatomic,readonly) BOOL browsing;
@property(nonatomic,readonly) NSString *memoryQuery;
- (void)refreshArchive;
- (void)refreshConversation;
@end
