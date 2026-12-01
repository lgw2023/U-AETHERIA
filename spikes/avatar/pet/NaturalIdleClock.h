#import <Foundation/Foundation.h>

// Main-run-loop schedule only. PetOutfits owns all portrait assignments.
@interface NaturalIdleClock : NSObject
@property(copy) NSDictionary *(^currentScope)(void);
@property(copy) NSDictionary *(^assign)(NSString *code);
@property(copy) NSDictionary *(^releaseFrame)(void);
@property(copy) void (^didEnd)(NSDictionary *record);
@property(readonly) NSUInteger pendingTimers;
#ifdef PET_INSTRUMENTATION
@property(readonly) double testWaitDeadlineMs;
- (void)atPhase:(NSUInteger)phase once:(void (^)(dispatch_block_t replayTimer))action;
#endif
- (void)reconcile;
- (void)retire:(NSString *)reason;
@end
