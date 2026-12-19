#import "DockChatService.h"

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, DockWhisperReceipt) {
    DockWhisperAccepted, DockWhisperClosed, DockWhisperTimedOut, DockWhisperSuppressed
};

@interface DockWhisperItem : NSObject
@property(readonly, copy) NSString *identifier;
@property(readonly) DockMessage *opening;
- (instancetype)initWithText:(NSString *)text memory:(nullable DockMemoryCard *)memory;
- (instancetype)init NS_UNAVAILABLE;
@end

// Main queue. The presenter sends exactly one terminal receipt per delivery.
// Suppression is transient (busy, locked, asleep). Mute is a wall-clock deadline.
@protocol DockProactiveService <NSObject>
@property(nonatomic, copy, nullable) void (^deliver)(DockWhisperItem *item);
@property(nonatomic) BOOL suppressed, demoEnabled;
@property(nonatomic, copy, nullable) NSDate *mutedUntil;
- (void)preview;
- (void)acknowledge:(DockWhisperItem *)item receipt:(DockWhisperReceipt)receipt;
- (void)invalidate;
@end

NS_ASSUME_NONNULL_END
