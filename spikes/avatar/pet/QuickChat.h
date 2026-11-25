#import <AppKit/AppKit.h>

typedef void (^ChatBindingCompletion)(NSDictionary *result);
typedef void (^ChatBind)(NSDictionary *selection, ChatBindingCompletion completion);

@interface QuickChat : NSObject <NSWindowDelegate>
- (instancetype)initWithBind:(ChatBind)bind;
@property (nonatomic, copy) void (^validatedBinding)(NSDictionary *binding);
- (void)open;
- (void)stop;
#ifdef PET_INSTRUMENTATION
- (BOOL)timerActive;
- (void)probe:(NSDictionary *)command;
#endif
@end
