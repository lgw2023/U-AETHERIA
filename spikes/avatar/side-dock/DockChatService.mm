#import "DockChatService.h"

@implementation DockAttachment
- (instancetype)initWithKind:(DockAttachmentKind)kind name:(NSString *)name detail:(NSString *)detail
                     preview:(NSString *)preview thumbnail:(NSImage *)thumbnail {
    if ((self = [super init])) {
        _kind = kind;
        _displayName = [name copy];
        _detail = [detail copy];
        _previewText = [preview copy];
        _thumbnailImage = [(id)thumbnail copy];
    }
    return self;
}
@end

@implementation DockTechDetail
- (instancetype)initWithModel:(NSString *)model route:(NSString *)route persona:(NSString *)persona {
    if ((self = [super init])) {
        _model = [model copy];
        _route = [route copy];
        _persona = [persona copy];
    }
    return self;
}
@end

@implementation DockMemoryCard
- (instancetype)initWithTitle:(NSString *)title body:(NSString *)body source:(NSString *)source
                       detail:(DockTechDetail *)detail {
    if ((self = [super init])) {
        _title = [title copy];
        _body = [body copy];
        _source = [source copy];
        _detail = detail;
    }
    return self;
}
@end

@implementation DockMessage
- (instancetype)initWithText:(NSString *)text fromUser:(BOOL)user memory:(DockMemoryCard *)memory {
    return [self initWithText:text fromUser:user memory:memory attachments:@[]];
}
- (instancetype)initWithText:(NSString *)text fromUser:(BOOL)user memory:(DockMemoryCard *)memory
                 attachments:(NSArray<DockAttachment *> *)attachments {
    if ((self = [super init])) {
        _text = [text copy];
        _fromUser = user;
        _memory = memory;
        _attachments = [attachments copy];
    }
    return self;
}
@end

@implementation DockConversation
- (instancetype)initWithID:(NSString *)identifier title:(NSString *)title
                  messages:(NSArray<DockMessage *> *)messages draft:(NSString *)draft {
    if ((self = [super init])) {
        _identifier = [identifier copy];
        _title = [title copy];
        _messages = [messages copy];
        _draft = [draft copy];
    }
    return self;
}
@end

@implementation DockMemoryLink
- (instancetype)initWithID:(NSString *)identifier index:(NSUInteger)index card:(DockMemoryCard *)card {
    if ((self = [super init])) {
        _conversationID = [identifier copy];
        _messageIndex = index;
        _card = card;
    }
    return self;
}
@end
