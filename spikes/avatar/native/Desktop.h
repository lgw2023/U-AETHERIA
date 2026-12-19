#import <AppKit/AppKit.h>

@interface Desktop : NSObject
@property(copy) void (^apply)(NSDictionary *binding, id packet);
@property(copy) void (^cancel)(void);
@property(copy) BOOL (^idle)(void);
@property(copy) NSDictionary *(^health)(void);
@property(readonly) NSMenu *menu;
@property(readonly) NSString *token;
- (NSString *)prepare;
- (void)start:(NSPanel *)panel;
- (void)reply:(NSDictionary *)state;
- (void)lost;
- (void)finish;
@end
