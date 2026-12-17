#import <AppKit/AppKit.h>

@interface SocialWindow : NSObject <NSWindowDelegate>
- (void)openForOwner:(NSString *)owner character:(NSString *)character name:(NSString *)name;
- (void)invalidate;
- (void)follow;
- (void)close;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@property (readonly) BOOL visible;
@end
