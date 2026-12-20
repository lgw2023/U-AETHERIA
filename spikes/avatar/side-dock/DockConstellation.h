#import <AppKit/AppKit.h>
#import "DockChatService.h"

@interface DockConstellation : NSView
@property(nonatomic, copy) void (^preview)(DockMemoryLink *), (^jump)(DockMemoryLink *);
@property(nonatomic) BOOL light;
@property(nonatomic, readonly) NSArray<NSValue *> *targets;
@property(nonatomic, readonly) NSIndexSet *matches;
- (void)load:(id<DockChatService>)service query:(NSString *)query;
- (CGFloat)arrange:(CGFloat)width height:(CGFloat)height;
- (NSInteger)indexAt:(NSPoint)point;
- (void)highlight:(NSInteger)index;
@end
