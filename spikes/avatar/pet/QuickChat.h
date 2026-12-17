#import <AppKit/AppKit.h>

typedef void (^ChatBindingCompletion)(NSDictionary *result);
typedef void (^ChatBind)(NSDictionary *selection, ChatBindingCompletion completion);

@interface PetNoticeReader : NSObject <NSURLSessionDataDelegate>
- (instancetype)initWithDelivery:(ChatBindingCompletion)delivery;
- (void)stop;
@end

@interface QuickChat : NSObject <NSWindowDelegate>
- (instancetype)initWithBind:(ChatBind)bind;
@property (nonatomic, copy) void (^openCompanionSettings)(void);
@property (nonatomic, copy) void (^validatedBinding)(NSDictionary *binding);
@property (nonatomic, copy) void (^bindingArchived)(NSDictionary *binding, BOOL archived);
@property(readonly) BOOL occupiesPresentation;
@property(readonly) NSNumber *cognitionIdle;
- (void)open;
- (void)stop;
- (void)coreRestarted;
- (void)observeNotice:(NSDictionary *)frame;
#ifdef PET_INSTRUMENTATION
- (BOOL)timerActive;
- (void)probe:(NSDictionary *)command;
#endif
@end
