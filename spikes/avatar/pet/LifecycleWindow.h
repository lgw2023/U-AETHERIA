#import <AppKit/AppKit.h>

@interface LifecycleWindow : NSObject <NSWindowDelegate>
@property(nonatomic, copy) void (^changed)(NSDictionary *current, NSString *method);
@property(nonatomic, copy) void (^inspectProfile)(NSString *character);
- (void)openForOwner:(NSString *)owner;
- (void)close;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
