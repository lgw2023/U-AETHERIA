#import "DockChatService.h"
#import "DockProactiveService.h"
#import "DockVoiceInputService.h"

NS_ASSUME_NONNULL_BEGIN
// One immutable binding per panel. All three protocols run on the main queue.
__attribute__((objc_subclassing_restricted))
@interface DockRuntimeServices : NSObject
@property(nonatomic, strong, readonly) id<DockChatService> chat;
@property(nonatomic, strong, readonly) id<DockProactiveService> proactive;
@property(nonatomic, strong, readonly) id<DockVoiceInputService> voice;
- (instancetype)initWithChat:(id<DockChatService>)chat
                   proactive:(id<DockProactiveService>)proactive
                       voice:(id<DockVoiceInputService>)voice;
- (instancetype)init NS_UNAVAILABLE;
+ (instancetype)defaultMockServices;
// Temporary conversations never share the injected chat store.
+ (id<DockChatService>)isolatedTemporaryChat;
@end
NS_ASSUME_NONNULL_END
