#import <AppKit/AppKit.h>

@class PortraitView;

typedef void (^PetDrawValidation)(void (^reply)(BOOL valid));

@interface PetOutfits : NSObject
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background
                 idle:(NSImage *)idle bytes:(NSData *)bytes;
@property(copy) void (^selectDefault)(NSString *selectionID);
- (void)bindCharacter:(NSString *)character;
- (void)restore;
- (void)visibilityChanged:(BOOL)visible;
- (void)addMenu:(NSMenu *)menu;
@property(copy) void (^openManager)(void);
@property(copy) void (^changed)(void);
@property(nonatomic) NSUInteger sessionGeneration;
@property(copy) NSString *managerOwner;
- (NSDictionary *)performAction:(NSString *)name owner:(NSString *)owner;
- (void)cancelRequest:(NSDictionary *)request;
- (NSDictionary *)appearanceState;
- (NSDictionary *)observation;
- (void)observed:(NSDictionary *)result forScope:(NSDictionary *)scope;
@property(readonly) BOOL reconciling;
- (void)action:(NSString *)name;
- (void)setAllowsMotion:(BOOL)allowed;
@property(copy) void (^stopAmbient)(void);
@property(copy) BOOL (^ambientScheduled)(void);
@property(readonly) NSUInteger portraitDraws;
- (void)stopMotion;
@property(readonly) BOOL ambientOwnsOrCanAcquire;
- (NSDictionary *)assignAmbientImage:(NSImage *)image code:(NSString *)code;
- (NSDictionary *)releaseAmbientImage;
@property(copy) void (^willChangePresentation)(BOOL manual);
@property(copy) void (^willRetireStatic)(void);
@property(readonly) PortraitView *touchPortrait;
@property(readonly) PortraitView *companionPortrait;
@property(readonly) NSString *staticSelection;
@property(readonly) NSDictionary *staticOwnership;
@property BOOL watchStaticBinding;
@property(readonly) BOOL ownsPresentation, defaultPresented;
@property(readonly) NSString *activeOutfit, *neutralCode, *appearanceLabel;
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
@property BOOL testLateDraw;
@property(copy) void (^testPickerReturn)(void);
@property(copy) NSNumber *testStopIndex;
#endif
@property(readonly) BOOL displaying;
@property(readonly) BOOL awaitingCore;
@property(readonly) BOOL returningDefault;
@end
