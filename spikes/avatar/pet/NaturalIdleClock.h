#import <Foundation/Foundation.h>

// Main-run-loop schedule only. PetOutfits owns all portrait assignments.
@interface NaturalIdleClock : NSObject
@property(copy) NSDictionary *(^currentScope)(void);
@property(copy) NSDictionary *(^assign)(NSString *code);
@property(copy) NSDictionary *(^releaseFrame)(void);
@property(copy) void (^didEnd)(NSDictionary *record);
@property(readonly) NSUInteger pendingTimers;
- (void)reconcile;
- (void)retire:(NSString *)reason;
@end
