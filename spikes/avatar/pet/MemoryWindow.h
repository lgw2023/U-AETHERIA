#import <AppKit/AppKit.h>

@interface MemoryWindow : NSObject <NSWindowDelegate>
@property (copy) void (^changed)(NSString *character);
- (void)open;
- (void)close;
- (void)bind:(NSDictionary *)binding title:(NSString *)title;
- (void)connectionLost:(NSString *)reason;
- (void)addSource:(NSDictionary *)row;
- (void)clearSources;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
