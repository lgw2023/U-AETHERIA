#import "../side-dock/DockRuntimeServices.h"
typedef NS_ENUM(NSInteger, DockStageAction) {
    DockStageRead, DockStagePage, DockStageEnd, DockStageComplete,
    DockStageConversation, DockStageResumeReading
};
#ifdef PET_INSTRUMENTATION
void verifyDockRoutes(void);
#endif
@class PerchPanel, ProactiveCompanion, AudioEngine;

@interface DesktopDockBridge : NSObject <DockChatService, DockProactiveService>
- (instancetype)initWithCompanion:(ProactiveCompanion *)companion audio:(AudioEngine *)audio images:(NSDictionary *)images;
- (void)start:(NSDictionary *)scope;
- (void)open;
- (void)poll;
- (void)project:(NSDictionary *)packet binding:(NSDictionary *)binding;
- (void)resetProjection;
@property(nonatomic,copy) void (^stage)(DockStageAction);
@property(nonatomic,copy) void (^openTextService)(void);
- (void)shutdown;
@property(nonatomic,readonly) BOOL available;
@property(nonatomic,readonly) BOOL retired;
@property(nonatomic,readonly) PerchPanel *panel;
@property(nonatomic,readonly) BOOL ready;
@property(nonatomic,copy) void (^fallback)(void);
@end
