#import "DockHotKey.h"
#import <Carbon/Carbon.h>

static constexpr EventHotKeyID shortcut = {'UaSD', 1};

@interface DockHotKey ()
@property(nonatomic, copy) void (^action)(void);
@end

static OSStatus handleShortcut(EventHandlerCallRef, EventRef event, void *context) {
    EventHotKeyID received{};
    if (GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID, nullptr,
                          sizeof(received), nullptr, &received) != noErr ||
        received.signature != shortcut.signature || received.id != shortcut.id) return eventNotHandledErr;
    DockHotKey *key = (__bridge DockHotKey *)context;
    key.action();
    return noErr;
}

@implementation DockHotKey {
    EventHotKeyRef _registration;
    EventHandlerRef _handler;
}

- (instancetype)initWithShift:(BOOL)shift action:(void (^)(void))action {
    if (!(self = [super init])) return nil;
    _action = [action copy];
    EventTypeSpec type = {kEventClassKeyboard, kEventHotKeyPressed};
    if (InstallApplicationEventHandler(handleShortcut, 1, &type, (__bridge void *)self, &_handler) != noErr)
        return nil;
    if (RegisterEventHotKey(kVK_Space, controlKey | optionKey | (shift ? shiftKey : 0), shortcut, GetApplicationEventTarget(),
                            kEventHotKeyExclusive, &_registration) != noErr) {
        [self invalidate];
        return nil;
    }
    return self;
}

- (void)invalidate {
    if (_registration) UnregisterEventHotKey(_registration);
    if (_handler) RemoveEventHandler(_handler);
    _registration = nullptr;
    _handler = nullptr;
}
- (void)dealloc { [self invalidate]; }
@end
