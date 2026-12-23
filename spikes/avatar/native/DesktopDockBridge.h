#import "../side-dock/DockRuntimeServices.h"
@class PerchPanel, ProactiveCompanion;

@interface DesktopDockBridge : NSObject <DockChatService, DockProactiveService>
- (instancetype)initWithCompanion:(ProactiveCompanion *)companion;
- (void)start:(NSDictionary *)scope;
- (void)open;
- (void)poll;
- (void)shutdown;
@property(nonatomic,readonly) BOOL available;
@property(nonatomic,readonly) BOOL retired;
@property(nonatomic,readonly) PerchPanel *panel;
@property(nonatomic,readonly) BOOL ready;
@property(nonatomic,copy) void (^fallback)(void);
@end
