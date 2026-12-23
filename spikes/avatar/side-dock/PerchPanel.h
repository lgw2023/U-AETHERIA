#import "PerchDockAnchor.h"
@class PerchView, DockHaptics;
@class DockRuntimeServices;

@interface PerchPanel : NSPanel
- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences
                       services:(DockRuntimeServices *)services;
- (void)present;
- (void)openChat;
- (void)withdrawWhisper;
- (BOOL)witnessedText:(NSString *)text screen:(NSScreen *)screen;
@property(nonatomic, readonly) DockHaptics *haptics;
@property(nonatomic, copy) void (^focusChanged)(BOOL active, BOOL completed);
@property(nonatomic, copy) void (^openTextService)(void);
- (void)startFocus:(NSInteger)seconds;
- (void)endFocus;
- (void)collapse;
@property(nonatomic, readonly) BOOL expanded, blade;
- (void)toggleBlade;
- (void)updatePointer:(NSPoint)screenPoint;
- (void)resetPosition:(id)sender;
@property(nonatomic, readonly) PerchDockAnchor dockAnchor;
@property(nonatomic, copy) void (^onExpandRequested)(PerchDockAnchor anchor);
@property(nonatomic, readonly, getter=isHovering) BOOL hovering;
@end
