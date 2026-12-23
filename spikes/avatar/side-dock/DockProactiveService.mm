#import "DockProactiveService.h"

@implementation DockWhisperItem
- (instancetype)initWithText:(NSString *)text memory:(DockMemoryCard *)memory {
    if ((self = [super init])) {
        _identifier = NSUUID.UUID.UUIDString;
        _opening = [[DockMessage alloc] initWithText:text fromUser:NO memory:memory];
    }
    return self;
}
@end
