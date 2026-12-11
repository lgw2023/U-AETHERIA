#import "WorkshopPlayer.h"

@class PetOutfits;

// Main-thread state. Blocking private bridge calls run on the serial I/O queue.
@interface WorkshopFollower : NSObject
- (instancetype)initWithPlayer:(WorkshopPlayer *)player binding:(NSDictionary *)binding;
- (void)setStaticTarget:(PetOutfits *)target scope:(NSDictionary *)scope;
- (void)restoreBinding:(NSDictionary *)binding;
- (void)configureVisible:(BOOL)visible automatic:(BOOL)automatic motion:(BOOL)motion expressions:(BOOL)expressions;
@property(copy) void (^willReplaceCommand)(void);
@property(readonly) NSDictionary *completedIdle;
@property(readonly) NSDictionary *companionIdle;
@property(readonly) NSDictionary *ambientIdle;
@property(readonly) BOOL switching;
- (void)poll;
- (void)notice:(BOOL)connected;
- (BOOL)observesEmptyState;
- (void)finish;
- (void)bind:(NSDictionary *)body completion:(void (^)(NSDictionary *))completion;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)pollMetrics;
#endif
@end
