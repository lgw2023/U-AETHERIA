#import "DockChatService.h"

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
    if ((self = [super init])) {
        _text = [text copy];
        _fromUser = user;
        _memory = memory;
    }
    return self;
}
@end
