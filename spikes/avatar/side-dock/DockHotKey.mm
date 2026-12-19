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

// An explicit choice, including the default combination, takes precedence.
// M2 saved hotKeyShift only when the user selected a key.
+ (OSStatus)chooseIn:(NSUserDefaults *)prefs attempt:(OSStatus (^)(BOOL))attempt {
    if ([prefs objectForKey:@"hotKeyShift"] && ![prefs boolForKey:@"hotKeyAutomatic"])
        return attempt([prefs boolForKey:@"hotKeyShift"]);
    OSStatus result = attempt(NO);
    BOOL shift = result == eventHotKeyExistsErr;
    if (shift) result = attempt(YES);
    if (result == noErr) {
        [prefs setBool:YES forKey:@"hotKeyAutomatic"];
        [prefs setBool:shift forKey:@"hotKeyShift"];
    }
    return result;
}

- (instancetype)initWithPreferences:(NSUserDefaults *)prefs action:(void (^)(void))action {
    if (!(self = [super init])) return nil;
    _action = [action copy];
    EventTypeSpec type = {kEventClassKeyboard, kEventHotKeyPressed};
    if (InstallApplicationEventHandler(handleShortcut, 1, &type, (__bridge void *)self, &_handler) != noErr)
        return nil;
    OSStatus result = [DockHotKey chooseIn:prefs attempt:^OSStatus(BOOL shift) {
        return RegisterEventHotKey(kVK_Space, controlKey | optionKey | (shift ? shiftKey : 0),
                                   shortcut, GetApplicationEventTarget(), kEventHotKeyExclusive,
                                   &self->_registration);
    }];
    if (result != noErr) {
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
