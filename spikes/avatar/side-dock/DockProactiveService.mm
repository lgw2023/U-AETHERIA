#import "DockProactiveService.h"

@implementation DockWhisperItem {
    __weak id<DockProactiveService> _originService;
    NSUInteger _proactiveGeneration;
    BOOL _terminal;
}
- (BOOL)claimFrom:(id<DockProactiveService>)service generation:(NSUInteger)generation {
    if (!service || !generation || _proactiveGeneration) return NO;
    _originService = service;
    _proactiveGeneration = generation;
    return YES;
}
- (void)settle:(DockWhisperReceipt)receipt {
    if (!_proactiveGeneration || _terminal) return;
    _terminal = YES;
    [_originService acknowledge:self receipt:receipt];
}
- (instancetype)initWithText:(NSString *)text memory:(DockMemoryCard *)memory {
    if ((self = [super init])) {
        _identifier = NSUUID.UUID.UUIDString;
        _opening = [[DockMessage alloc] initWithText:text fromUser:NO memory:memory];
    }
    return self;
}
@end
