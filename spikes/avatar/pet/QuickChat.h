#import <AppKit/AppKit.h>

typedef void (^ChatBindingCompletion)(NSDictionary *result);
typedef void (^ChatBind)(NSDictionary *selection, ChatBindingCompletion completion);

@interface QuickChat : NSObject <NSWindowDelegate>
- (instancetype)initWithBind:(ChatBind)bind;
@property (nonatomic, copy) void (^openCompanionSettings)(void);
@property (nonatomic, copy) void (^validatedBinding)(NSDictionary *binding);
@property (nonatomic, copy) void (^bindingArchived)(NSDictionary *binding, BOOL archived);
@property(readonly) BOOL occupiesPresentation;
@property(readonly) NSNumber *cognitionIdle;
#ifdef NATIVE_DESKTOP
- (void)openService:(id)sender;
- (void)openInbox:(NSDictionary *)scope;
- (BOOL)previewFile:(NSString *)name bytes:(NSData *)bytes image:(BOOL)image;
#endif
- (void)open;
- (void)stop;
@property(nonatomic, copy) void (^stopAudio)(void);
@property(nonatomic, copy) void (^readReply)(NSString *text);
- (void)interruptAudio;
- (void)coreRestarted;
#ifdef PET_INSTRUMENTATION
- (BOOL)timerActive;
- (void)probe:(NSDictionary *)command;
#endif
@end
