#import <AppKit/AppKit.h>

// Each consumer owns its cache. Publication is synchronized with background smile preparation.
@interface WorkshopImages : NSObject
- (instancetype)initWithOptions:(NSDictionary *)options;
- (NSImage *)frame:(NSString *)route mirror:(BOOL)mirror;
- (NSImage *)expression:(NSString *)name;
- (NSArray<NSImage *> *)framesForClip:(NSDictionary *)clip operation:(NSOperation *)operation;
@property(readonly) NSUInteger sourceCount, expressionCount;
@end

NSString *workshopImageDigest(NSImage *image);

// The native portrait owns both static artwork and one-shot workshop playback.
@interface WorkshopPlayer : NSObject
- (instancetype)initWithView:(NSImageView *)view options:(NSDictionary *)options;
- (void)addMenusTo:(NSMenu *)menu target:(id)target action:(SEL)action motionAllowed:(BOOL)allowed;
- (BOOL)select:(NSString *)command motionAllowed:(BOOL)allowed;
// Receipts describe writes to this player's NSImageView. A clip completes after its last frame.
- (void)presentState:(NSString *)state animateThinking:(BOOL)animate expressions:(BOOL)expressions
             receipt:(void (^)(NSArray<NSString *> *stages))receipt;
// Verified full-canvas frames, already decoded for one transient play instance.
- (void)playFrames:(NSArray<NSImage *> *)frames routes:(NSArray<NSString *> *)routes
         durations:(NSArray<NSNumber *> *)durations valid:(BOOL (^)(void))valid
          assigned:(void (^)(NSUInteger index))assigned ended:(void (^)(BOOL finished))ended;
@property(readonly) BOOL idleDrawn;
- (NSImage *)smileImage;
- (NSImage *)staticExpression:(NSString *)name;
- (NSString *)imageDigest;
- (void)cancelMotion;
- (NSDictionary *)state;
#ifdef PET_INSTRUMENTATION
// Bounded, in-memory native assignment events. Reading drains the buffer.
- (NSDictionary *)drainTrace;
- (NSUInteger)traceSequence;
#endif
@end
