#import <AppKit/AppKit.h>

@interface AppearancePreview : NSObject
- (instancetype)initWithView:(NSImageView *)view;
@property(copy) void (^changed)(void);
@property(readonly) NSString *status;
@property(readonly) BOOL motionActive;
- (void)selectOutfit:(NSString *)outfit;
- (void)updateResources:(NSDictionary *)resources motionAllowed:(BOOL)allowed;
- (NSString *)reasonFor:(NSString *)action;
- (void)perform:(NSString *)action;
- (void)visibilityChanged;
- (void)installed;
- (void)close;
#ifdef PET_INSTRUMENTATION
+ (NSDictionary *)liveResources;
- (NSDictionary *)metrics;
#endif
@end
