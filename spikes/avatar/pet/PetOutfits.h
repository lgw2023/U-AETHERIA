#import <AppKit/AppKit.h>

typedef void (^PetDrawValidation)(void (^reply)(BOOL valid));

@interface PetOutfits : NSObject
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background;
- (void)bindCharacter:(NSString *)character;
- (void)restore;
- (void)visibilityChanged:(BOOL)visible;
- (void)addMenu:(NSMenu *)menu;
- (void)action:(NSString *)name;
- (void)setAllowsMotion:(BOOL)allowed;
- (void)stopMotion;
@property(copy) void (^willChangePresentation)(BOOL manual);
@property BOOL watchBaseBinding;
@property(readonly) BOOL ownsPresentation;
- (NSDictionary *)automaticScope;
- (void)prepareAutomatic;
- (void)retireAutomatic;
- (void)presentAutomatic:(NSString *)code request:(NSDictionary *)request
                   valid:(BOOL (^)(void))valid validateDraw:(PetDrawValidation)validateDraw
                 receipt:(void (^)(NSArray *))receipt;
- (NSDictionary *)expressionWatch;
- (void)checkedWatch:(NSDictionary *)watch reply:(NSDictionary *)reply;
- (void)cancel;
- (void)finish;
- (NSDictionary *)metrics;
#ifdef PET_INSTRUMENTATION
@property(copy) NSString *testStopRoute;
@property(copy) NSString *testExpressionDraw;
@property(copy) NSString *testRepairSample;
@property(copy) NSNumber *testStopIndex;
#endif
@property(readonly) BOOL displaying;
@property(readonly) BOOL awaitingCore;
@end
