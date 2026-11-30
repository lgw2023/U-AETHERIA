#import <AppKit/AppKit.h>

@interface ConversationWindow : NSObject <NSWindowDelegate, NSTextFieldDelegate>
@property (nonatomic, copy) void (^bindSelection)(NSDictionary *selection);
@property (nonatomic, copy) BOOL (^isBound)(NSDictionary *target);
@property (nonatomic, copy) void (^continueChat)(NSDictionary *target);
@property (nonatomic, copy) void (^changed)(NSDictionary *current);
- (void)openForOwner:(NSString *)owner character:(NSString *)character select:(NSDictionary *)current;
- (void)invalidateSearch;
- (void)close;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
