#import <AppKit/AppKit.h>

@interface ServiceWindow : NSObject <NSWindowDelegate, NSTextFieldDelegate>
@property(nonatomic, copy) void (^routeChanged)(void);
- (void)open;
- (void)close;
- (void)coreRestarted;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
