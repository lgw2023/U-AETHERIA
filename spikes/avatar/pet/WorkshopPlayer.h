#import <AppKit/AppKit.h>

// The native portrait owns both static artwork and one-shot workshop playback.
@interface WorkshopPlayer : NSObject
- (instancetype)initWithView:(NSImageView *)view options:(NSDictionary *)options;
- (void)addMenusTo:(NSMenu *)menu target:(id)target action:(SEL)action motionAllowed:(BOOL)allowed;
- (BOOL)select:(NSString *)command motionAllowed:(BOOL)allowed;
// Receipts describe writes to this player's NSImageView. A clip completes after its last frame.
- (void)presentState:(NSString *)state animateThinking:(BOOL)animate expressions:(BOOL)expressions
             receipt:(void (^)(NSArray<NSString *> *stages))receipt;
- (NSString *)imageDigest;
- (void)cancelMotion;
- (NSDictionary *)state;
#ifdef PET_INSTRUMENTATION
// Bounded, in-memory native assignment events. Reading drains the buffer.
- (NSDictionary *)drainTrace;
- (NSUInteger)traceSequence;
#endif
@end
