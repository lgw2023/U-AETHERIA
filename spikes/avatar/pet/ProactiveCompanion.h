#import <AppKit/AppKit.h>

@class PortraitView;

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
@property(copy) void (^willPresent)(void);
@property(readonly) BOOL ownsPresentation;
- (void)interrupt;
- (void)openSettings;
- (void)finish;
#ifdef PET_INSTRUMENTATION
- (void)probe:(NSDictionary *)command;
- (NSDictionary *)metrics;
#endif
@end
