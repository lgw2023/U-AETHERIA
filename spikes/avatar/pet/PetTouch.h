#import "PortraitView.h"

// One mounted transient portrait. The underlying player retains its selection and receipts.
@interface PetTouch : NSObject
- (instancetype)initWithStage:(NSView *)stage log:(NSURL *)url;
@property(copy) NSDictionary *(^currentScope)(void);
@property(copy) void (^validateDraw)(void (^reply)(BOOL));
@property(copy) void (^didPresent)(NSImage *image, double at);
@property(copy) void (^didEnd)(NSString *phase, NSString *reason);
@property(readonly) PortraitView *visiblePortrait;
@property(readonly) BOOL active, loading;
- (void)request:(NSDictionary *)scope source:(PortraitView *)source
           load:(NSImage *(^)(void))load;
- (void)skip:(NSString *)reason;
- (void)retire:(NSString *)reason;
- (void)finish;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)metrics;
@property(copy) NSString *drawFixture;
#endif
@end
