#import "PerchDockAnchor.h"
@class PerchView;
@protocol DockChatService, DockProactiveService;

@interface PerchPanel : NSPanel
- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences;
- (void)present;
- (void)connectChat:(id<DockChatService>)service;
- (void)connectProactive:(id<DockProactiveService>)service;
- (void)collapse;
@property(nonatomic, readonly) BOOL expanded, blade;
- (void)toggleBlade;
- (void)updatePointer:(NSPoint)screenPoint;
- (void)resetPosition:(id)sender;
@property(nonatomic, readonly) PerchDockAnchor dockAnchor;
@property(nonatomic, copy) void (^onExpandRequested)(PerchDockAnchor anchor);
@property(nonatomic, readonly, getter=isHovering) BOOL hovering;
@end
