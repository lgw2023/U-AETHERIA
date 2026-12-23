#import "DockRuntimeServices.h"
#import "DockMockChatService.h"
#import "DockMockProactiveService.h"

@implementation DockRuntimeServices
+ (BOOL)accessInstanceVariablesDirectly { return NO; }
- (instancetype)initWithChat:(id<DockChatService>)chat
                   proactive:(id<DockProactiveService>)proactive
                       voice:(id<DockVoiceInputService>)voice {
    if (!chat || !proactive || !voice || !(self = [super init])) return nil;
    _chat = chat;
    _proactive = proactive;
    _voice = voice;
    return self;
}
+ (instancetype)defaultMockServices {
    DockMockChatService *chat = [DockMockChatService new];
    return [[self alloc] initWithChat:chat proactive:[[DockMockProactiveService alloc] initWithChat:chat]
                                voice:[DockMockVoiceInputService new]];
}
+ (id<DockChatService>)isolatedTemporaryChat { return [[DockMockChatService alloc] initTemporary]; }
@end
