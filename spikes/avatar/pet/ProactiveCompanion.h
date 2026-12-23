#import <AppKit/AppKit.h>

@class PortraitView;

static inline NSPoint companionOrigin(NSRect work, NSRect anchor, NSSize size) {
    CGFloat x = NSMinX(anchor) - size.width - 10;
    if (x < NSMinX(work)) x = NSMaxX(anchor) + 10;
    x = MAX(NSMinX(work), MIN(x, NSMaxX(work) - size.width));
    CGFloat y = MAX(NSMinY(work), MIN(NSMaxY(anchor) - size.height, NSMaxY(work) - size.height));
    return NSMakePoint(x, y);
}

@interface ProactiveCompanion : NSObject
- (instancetype)initWithPet:(NSPanel *)pet journalDirectory:(NSURL *)directory;
@property(nonatomic, copy) NSDictionary *binding;
@property(copy) NSDictionary *(^presentationScope)(void);
@property(copy) NSNumber *(^cognitionIdle)(void);
@property(copy) NSDictionary *(^loadExpression)(NSDictionary *scope, NSString *state);
@property(copy) PortraitView *(^portrait)(void);
@property(copy) void (^openChat)(void);
- (void)poll;
@property(nonatomic) BOOL desktop;
@property(copy) NSString *desktopToken;
@property(copy) void (^cancelPulse)(void);
@property(copy) void (^invitationDisplayed)(void);
- (void)desktopLost;
@property(copy) void (^willPresent)(void);
@property(readonly) BOOL ownsPresentation;
- (void)interrupt;
#ifdef NATIVE_DESKTOP
@property(copy) void (^statusChanged)(NSDictionary *state);
#ifdef AETHERIA_SIDE_DOCK
@property(copy) BOOL (^dockPresent)(NSString *text, void (^complete)(NSString *action));
@property(copy) BOOL (^dockVisible)(NSString *text, NSScreen *screen);
@property(copy) void (^dockWithdraw)(void);
#endif
- (void)shortcutPause:(BOOL)pause status:(NSDictionary *)status;
#endif
- (void)openSettings;
- (void)finish;
#ifdef PET_INSTRUMENTATION
- (void)probe:(NSDictionary *)command;
- (NSDictionary *)metrics;
#endif
@end
