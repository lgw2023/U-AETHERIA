#import "DockProactiveService.h"

@interface DockMockProactiveService : NSObject <DockProactiveService>
- (instancetype)initWithChat:(id<DockChatService>)chat;
- (void)inject:(DockWhisperItem *)item;
@property(nonatomic, readonly) DockWhisperItem *lastItem;
@property(nonatomic, readonly) DockWhisperReceipt lastReceipt;
@end
