#import <AppKit/AppKit.h>
#import "Audio.h"

#ifdef AETHERIA_SIDE_DOCK
#import "DesktopDockBridge.h"
#endif

NSFileHandle *checkedStageInput(void);

typedef NS_ENUM(NSInteger, PetLayout) { PetResize, PetRestore, PetReset };

@interface Desktop : NSObject
#ifdef AETHERIA_SIDE_DOCK
#ifdef AETHERIA_COMPANION
@property(copy) void (^retireCompanion)(void);
@property(copy) NSDictionary *(^companionStage)(void);
#endif
@property(copy) void (^dockStage)(DockStageAction);
- (void)projectDock:(NSDictionary *)packet binding:(NSDictionary *)binding;
#ifdef PET_INSTRUMENTATION
@property(copy) NSDictionary *(^dockProbe)(void);
#endif
#endif
@property(copy) void (^apply)(NSDictionary *binding, id packet);
@property(copy) void (^cancel)(void);
@property(copy) BOOL (^idle)(void);
@property(copy) NSDictionary *(^health)(void);
@property(copy) void (^replaceStage)(NSString *path);
@property(copy) void (^layoutPet)(PetLayout layout);
@property(readonly) BOOL positionLocked;
- (void)petMoved;
- (NSRect)frameForPixels:(NSSize)pixels layout:(PetLayout)layout;
@property(readonly) CGFloat zoom;
@property(readonly) AudioEngine *audio;
@property(readonly) double mouthOpen;
@property(readonly) BOOL passThrough;
- (void)positionBadges;
- (BOOL)acceptDrop:(NSPasteboard *)board perform:(BOOL)perform;
- (void)stepZoom:(NSInteger)direction;
@property(readonly) NSMenu *menu;
@property(readonly) NSString *token;
- (NSString *)prepare;
- (void)start:(NSPanel *)panel;
- (void)reply:(NSDictionary *)state;
- (void)lost;
- (void)finish;
@end
