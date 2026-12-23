#import "DockChatService.h"

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, DockWhisperReceipt) {
    DockWhisperAccepted, DockWhisperClosed, DockWhisperTimedOut, DockWhisperSuppressed
};

@protocol DockProactiveService;
@interface DockWhisperItem : NSObject
@property(readonly, copy) NSString *identifier;
@property(readonly) DockMessage *opening;
- (instancetype)initWithText:(NSString *)text memory:(nullable DockMemoryCard *)memory;
- (instancetype)init NS_UNAVAILABLE;
// A delivery is single-use even when replayed by an already retired callback.
- (BOOL)claimFrom:(id<DockProactiveService>)service generation:(NSUInteger)generation;
- (void)settle:(DockWhisperReceipt)receipt;
@end

// Main queue. The presenter sends exactly one terminal receipt per delivery.
// Suppression is transient (busy, locked, asleep). Mute is a wall-clock deadline.
@protocol DockProactiveService <NSObject>
// Fire synchronously on main, before releasing the original receipt sink.
@property(nonatomic, copy, nullable) void (^revoked)(void);
@property(nonatomic, copy, nullable) void (^deliver)(DockWhisperItem *item);
@property(nonatomic) BOOL suppressed, demoEnabled;
@property(nonatomic, copy, nullable) NSDate *mutedUntil;
- (void)preview;
- (void)acknowledge:(DockWhisperItem *)item receipt:(DockWhisperReceipt)receipt;
- (void)invalidate;
@end

NS_ASSUME_NONNULL_END
