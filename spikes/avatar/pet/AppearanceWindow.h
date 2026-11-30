#import <AppKit/AppKit.h>

@interface AppearanceWindow : NSObject <NSWindowDelegate>
- (instancetype)initWithThumbnailCache:(NSMutableDictionary<NSString *,NSData *> *)cache;
@property(copy) void (^perform)(NSString *action, NSUInteger session);
@property(copy) void (^closed)(void);
@property(readonly) NSWindow *window;
- (void)openBeside:(NSWindow *)pet state:(NSDictionary *)state;
- (void)update:(NSDictionary *)state;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)previewMetrics;
+ (NSDictionary *)liveResources;
- (void)press:(NSString *)command;
#endif
@end
