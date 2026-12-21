#import <AppKit/AppKit.h>
#import "DockChatService.h"

@interface DockConstellation : NSView
@property(nonatomic, copy) void (^preview)(DockMemoryLink *), (^jump)(DockMemoryLink *);
@property(nonatomic) BOOL light;
@property(nonatomic, copy) NSString *topic;
@property(nonatomic, copy) void (^selectTopic)(NSString *, BOOL);
@property(nonatomic, readonly) DockMemoryLink *firstMatch;
@property(nonatomic, readonly) NSArray<NSValue *> *labelRects;
@property(nonatomic, readonly) NSArray<NSValue *> *targets;
@property(nonatomic, readonly) NSIndexSet *matches;
- (void)load:(id<DockChatService>)service query:(NSString *)query;
- (CGFloat)arrange:(CGFloat)width height:(CGFloat)height;
- (NSInteger)indexAt:(NSPoint)point;
- (NSInteger)parentOfStar:(NSUInteger)index; // -1 for a cluster hub
- (void)highlight:(NSInteger)index;
@end
