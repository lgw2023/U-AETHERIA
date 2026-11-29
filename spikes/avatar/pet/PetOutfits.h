#import <AppKit/AppKit.h>

@interface PetOutfits : NSObject
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background;
- (void)bindCharacter:(NSString *)character;
- (void)restore;
- (void)visibilityChanged:(BOOL)visible;
- (void)addMenu:(NSMenu *)menu;
- (void)action:(NSString *)name;
- (void)cancel;
- (void)finish;
- (NSDictionary *)metrics;
@property(readonly) BOOL displaying;
@property(readonly) BOOL awaitingCore;
@end
