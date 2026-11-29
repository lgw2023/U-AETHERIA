#import <AppKit/AppKit.h>

@interface PetOutfits : NSObject
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background;
- (void)bindCharacter:(NSString *)character;
- (void)restore;
- (void)visibilityChanged:(BOOL)visible;
- (void)addMenu:(NSMenu *)menu;
- (void)action:(NSString *)name;
- (void)setAllowsMotion:(BOOL)allowed;
- (void)stopMotion;
- (void)cancel;
- (void)finish;
- (NSDictionary *)metrics;
#ifdef PET_INSTRUMENTATION
@property(copy) NSString *testStopRoute;
@property(copy) NSNumber *testStopIndex;
#endif
@property(readonly) BOOL displaying;
@property(readonly) BOOL awaitingCore;
@end
