#import "WorkshopPlayer.h"

// Main-thread state. Blocking private bridge calls run on the serial I/O queue.
@interface WorkshopFollower : NSObject
- (instancetype)initWithPlayer:(WorkshopPlayer *)player binding:(NSDictionary *)binding;
- (void)restoreBinding:(NSDictionary *)binding;
- (void)configureVisible:(BOOL)visible automatic:(BOOL)automatic motion:(BOOL)motion expressions:(BOOL)expressions;
- (void)poll;
- (void)finish;
- (void)bind:(NSDictionary *)body completion:(void (^)(NSDictionary *))completion;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)pollMetrics;
#endif
@end
