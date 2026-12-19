#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

@interface DockTechDetail : NSObject
@property(readonly, copy) NSString *model, *route, *persona;
- (instancetype)initWithModel:(NSString *)model route:(NSString *)route persona:(NSString *)persona;
- (instancetype)init NS_UNAVAILABLE;
@end

@interface DockMemoryCard : NSObject
@property(readonly, copy) NSString *title, *body, *source;
@property(readonly) DockTechDetail *detail;
- (instancetype)initWithTitle:(NSString *)title body:(NSString *)body source:(NSString *)source
                       detail:(DockTechDetail *)detail;
- (instancetype)init NS_UNAVAILABLE;
@end

@interface DockMessage : NSObject
@property(readonly) BOOL fromUser;
@property(readonly, copy) NSString *text;
@property(readonly, nullable) DockMemoryCard *memory;
- (instancetype)initWithText:(NSString *)text fromUser:(BOOL)user memory:(nullable DockMemoryCard *)memory;
- (instancetype)init NS_UNAVAILABLE;
@end

// Main queue only. Retain the handle until completion. Cancellation is terminal.
@protocol DockTurnStream <NSObject>
- (void)cancel;
@end

@protocol DockChatService <NSObject>
- (NSArray<DockMessage *> *)initialMessages;
// Deliver immutable cumulative snapshots asynchronously. Only the final snapshot has memory.
- (id<DockTurnStream>)replyTo:(NSString *)prompt
                       update:(void (^)(DockMessage *message, BOOL final))update;
@end
NS_ASSUME_NONNULL_END
