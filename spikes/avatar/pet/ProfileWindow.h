#import <AppKit/AppKit.h>

@interface ProfileWindow : NSObject <NSWindowDelegate>
@property(nonatomic, copy) void (^saved)(NSString *character, BOOL created);
- (void)openForOwner:(NSString *)owner character:(NSString *)character;
- (void)invalidateCharacter:(NSString *)character;
- (void)close;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
