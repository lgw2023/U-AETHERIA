#import "../apple/Surface.h"
#include "Geometry.hpp"
#import "PortraitView.h"
#import "PetOutfits.h"
#import "NaturalIdleClock.h"
#import "PetTouch.h"
#import "ProactiveCompanion.h"
#import "PetSettingsWindow.h"
#import "OutfitImages.h"
#import "AppearanceWindow.h"
#import "WorkshopFollower.h"
#import "QuickChat.h"
#import <Carbon/Carbon.h>
#import <notify.h>
#import <notify.h>
#import <CoreGraphics/CoreGraphics.h>
#ifdef PET_INSTRUMENTATION
#import <objc/message.h>
#endif

static NSString *screenID(NSScreen *screen) {
    NSNumber *n = screen.deviceDescription[@"NSScreenNumber"];
    if (!n)
        return @"";
    CFUUIDRef uuid = CGDisplayCreateUUIDFromDisplayID(n.unsignedIntValue);
    if (!uuid)
        return @"";
    NSString *value = CFBridgingRelease(CFUUIDCreateString(NULL, uuid));
    CFRelease(uuid);
    return value;
}
static Pet::Rect rect(NSRect r) { return {r.origin.x, r.origin.y, r.size.width, r.size.height}; }
static NSString *json(id value) {
    NSData *d = [NSJSONSerialization dataWithJSONObject:value
                                                options:NSJSONWritingFragmentsAllowed
                                                  error:nil];
    return [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding];
}
@interface PetPanel : NSPanel
@property(nonatomic) BOOL positionLocked;
- (BOOL)hasDisplacedGesture;
@property(copy) void (^tap)(NSPoint);
@property(copy) void (^moved)(void);
@property(copy) void (^actions)(NSEvent *);
@end
@implementation PetPanel {
    NSPoint _down, _origin;
    Pet::Gesture _gesture;
    BOOL _trackingLeft;
}
- (void)setPositionLocked:(BOOL)locked {
    if (_positionLocked == locked) return;
    _trackingLeft = NO;
    _positionLocked = locked;
}
- (BOOL)hasDisplacedGesture {
    return _trackingLeft && !_positionLocked && !_gesture.tap();
}
- (BOOL)canBecomeKeyWindow {
    return YES;
}
- (void)sendEvent:(NSEvent *)e {
    NSPoint screen = [self convertPointToScreen:e.locationInWindow];
    switch (e.type) {
    case NSEventTypeLeftMouseDown:
        _trackingLeft = YES;
        _down = screen;
        _origin = self.frame.origin;
        _gesture = Pet::Gesture(screen.x, screen.y);
        return;
    case NSEventTypeLeftMouseDragged:
        if (!_trackingLeft) return;
        if (_gesture.move(screen.x, screen.y) && !_positionLocked)
            [self setFrameOrigin:NSMakePoint(_origin.x + screen.x - _down.x, _origin.y + screen.y - _down.y)];
        return;
    case NSEventTypeLeftMouseUp:
        if (!_trackingLeft) return;
        _trackingLeft = NO;
        _gesture.move(screen.x, screen.y);
        if (_gesture.tap())
            self.tap(e.locationInWindow);
        else if (!_positionLocked)
            self.moved();
        return;
    case NSEventTypeRightMouseDown:
        _trackingLeft = NO;
        self.actions(e);
        return;
    default:
        [super sendEvent:e];
    }
}
@end

@interface PetController : NSObject <NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate>
@end
@implementation PetController {
    PetPanel *_panel;
    PetSettingsWindow *_settings;
    BOOL _saveFailed;
    NSString *_liveOutfit;
    NSView *_portrait;
    PetOutfits *_outfits;
    PetTouch *_touch;
    ProactiveCompanion *_companion;
    AppearanceWindow *_appearance;
    NSString *_appearanceOwner, *_importFeedback, *_defaultDisk;
    NSDictionary *_importTask, *_importHandle;
    dispatch_queue_t _importCommands;
    BOOL _cancelImportSent;
    NSOpenPanel *_samplePicker;
    NSMutableDictionary *_thumbnailCache;
    NSDictionary *_appearanceRequest, *_appearanceIdentity;
    NSUInteger _bindingGeneration;
    double _nextIdentityRead;
    BOOL _finishing;
#ifdef PET_INSTRUMENTATION
    NSNumber *_testReduced;
    NSString *_testAfterTouch;
#endif
    BOOL _hasPortrait;
    QuickChat *_chat;
    NSNumber *_lastCorePID;
    NSDictionary *_binding;
    WorkshopPlayer *_workshop;
    WorkshopFollower *_follower;
    NaturalIdleClock *_ambient;
    NSDictionary *_blinkFrames;
    NSString *_blinkRevision, *_blinkDiagnostic;
    BOOL _blinkLoading, _idleStopped, _blinkInstalling;
    NSTimer *_followTimer;
    BOOL _manualWorkshop;
    NSStatusItem *_tray;
    NSMenu *_menu;
    Surface *_surface;
    NSURL *_preferencesURL;
    NSMutableDictionary *_preferences;
    NSDictionary *_health;
    NSString *_avatar, *_asset;
    NSTimer *_deadline, *_timer;
    NSInteger _generation;
    BOOL _bindingArchived;
    BOOL _sleeping, _hidden, _ready, _showing, _timedOut, _polling, _sampling, _relocating;
    EventHotKeyRef _hotkey;
    id _restoreKeyMonitor;
    NSString *_desktop;
    double _desktopUntil;
    int _desktopAlive, _desktopMenu;
    NSString *_desktop;
    BOOL _desktopConfirmed;
    double _desktopUntil;
    int _desktopAlive, _desktopMenu;
}
static OSStatus restoreKey(EventHandlerCallRef call, EventRef event, void *context) {
    [(__bridge PetController *)context restoreInteraction:nil];
    return noErr;
}
- (void)stage:(NSString *)name {
    evidence(@{@"kind" : @"stage", @"stage" : name, @"generation" : @(_generation)});
}
// Paired developer launcher only. Keep the actual panel out of the window list
// while Metal is live. Its normal presence poll continues with available=false.
- (BOOL)pairDesktop {
    NSString *token = NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
    if (!_companion || [NSUserDefaults.standardUserDefaults boolForKey:@"parentPipe"] ||
        token.length != 32 || [token rangeOfCharacterFromSet:
            [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"].invertedSet].location != NSNotFound)
        return NO;
    NSString *name = [@"org.uaetheria.dev." stringByAppendingString:token];
    __weak PetController *weak = self;
    if (notify_register_dispatch([name stringByAppendingString:@".alive"].UTF8String,
                                 &_desktopAlive, dispatch_get_main_queue(), ^(int unused) {
        PetController *s = weak;
        if (!s || s->_finishing || !s->_desktop) return;
        s->_desktopUntil = NSProcessInfo.processInfo.systemUptime + 6;
        if (!s->_hidden) [s action:@"hide"];
        if (!s->_desktopConfirmed) {
            s->_desktopConfirmed = YES;
            [s reportWindow:@"metal_paired"];
        }
    }) != NOTIFY_STATUS_OK) return NO;
    if (notify_register_dispatch([name stringByAppendingString:@".menu"].UTF8String,
                                 &_desktopMenu, dispatch_get_main_queue(), ^(int unused) {
        PetController *s = weak;
        if (!s || s->_finishing || !s->_desktopUntil) return;
        // Leave the dispatch callback before entering AppKit's menu tracking loop.
        [s performSelector:@selector(showDesktopMenu) withObject:nil afterDelay:0];
    }) != NOTIFY_STATUS_OK) {
        notify_cancel(_desktopAlive);
        return NO;
    }
    _desktop = name;
    _desktopUntil = NSProcessInfo.processInfo.systemUptime + 12;
    _hidden = YES;
    return YES;
}
- (void)showDesktopMenu {
    if (!_desktopUntil || _finishing) return;
    [_menu popUpMenuPositioningItem:nil atLocation:NSEvent.mouseLocation inView:nil];
}
- (void)unpairDesktop {
    if (!_desktop) return;
    notify_cancel(_desktopAlive);
    notify_cancel(_desktopMenu);
    _desktop = nil;
    _desktopUntil = 0;
}
// Paired developer launcher only. Keep the actual panel out of the window list
// while Metal is live. Its normal presence poll continues with available=false.
- (BOOL)pairDesktop {
    NSString *token = NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
    if (!_companion || [NSUserDefaults.standardUserDefaults boolForKey:@"parentPipe"] ||
        token.length != 32 || [token rangeOfCharacterFromSet:
            [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"].invertedSet].location != NSNotFound)
        return NO;
    NSString *name = [@"org.uaetheria.dev." stringByAppendingString:token];
    __weak PetController *weak = self;
    if (notify_register_dispatch([name stringByAppendingString:@".alive"].UTF8String,
                                 &_desktopAlive, dispatch_get_main_queue(), ^(int unused) {
        PetController *s = weak;
        if (!s || s->_finishing || !s->_desktop) return;
        s->_desktopUntil = NSProcessInfo.processInfo.systemUptime + 6;
        if (!s->_hidden) [s action:@"hide"];
    }) != NOTIFY_STATUS_OK) return NO;
    if (notify_register_dispatch([name stringByAppendingString:@".menu"].UTF8String,
                                 &_desktopMenu, dispatch_get_main_queue(), ^(int unused) {
        PetController *s = weak;
        if (!s || s->_finishing || !s->_desktopUntil) return;
        [s->_menu popUpMenuPositioningItem:nil atLocation:NSEvent.mouseLocation inView:nil];
    }) != NOTIFY_STATUS_OK) {
        notify_cancel(_desktopAlive);
        return NO;
    }
    _desktop = name;
    _desktopUntil = NSProcessInfo.processInfo.systemUptime + 12;
    _hidden = YES;
    return YES;
}
- (void)unpairDesktop {
    if (!_desktop) return;
    notify_cancel(_desktopAlive);
    notify_cancel(_desktopMenu);
    _desktop = nil;
    _desktopUntil = 0;
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _avatar = @"loading";
    _asset = @"loading";
    _health = @{};
    NSString *path = [NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"];
    _preferencesURL = [NSURL fileURLWithPath:path];
    _preferences =
        [NSMutableDictionary dictionaryWithContentsOfURL:_preferencesURL] ?: [NSMutableDictionary dictionary];
    [self stage:@"renderer_started"];
    _panel = [[PetPanel alloc]
        initWithContentRect:NSMakeRect(0, 0, Pet::defaultPlacement.width, Pet::defaultPlacement.width / .75)
                  styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel |
                            NSWindowStyleMaskMiniaturizable
                    backing:NSBackingStoreBuffered
                      defer:NO];
    _panel.title = @"U-AETHERIA 桌面角色";
    _panel.opaque = NO;
    _panel.backgroundColor = NSColor.clearColor;
    _panel.hasShadow = NO;
    _panel.hidesOnDeactivate = NO;
    _panel.releasedWhenClosed = NO;
    _panel.delegate = self;
    _panel.collectionBehavior =
        NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
    _panel.positionLocked = [self flag:@"position_locked"];
    _panel.level = [_preferences[@"top"] boolValue] ? NSFloatingWindowLevel : NSNormalWindowLevel;
    _panel.ignoresMouseEvents = [_preferences[@"pass"] boolValue];
    __weak PetController *weak = self;
    _panel.tap = ^(NSPoint p) {
        [weak tap:p];
    };
    _panel.moved = ^{
        [weak interruptCompanion];
        [weak savePlacement];
        [weak restorePlacement];
        [weak updateStatus];
        [weak stage:@"drag_finished"];
    };
    _panel.actions = ^(NSEvent *e) {
        PetController *s = weak;
        [NSMenu popUpContextMenu:s->_menu withEvent:e forView:s->_panel.contentView];
    };
    [self restorePlacement];
    NSView *stage = [NSView new];
    _panel.contentView = stage;
    _surface = [Surface new];
    _surface.view.frame = stage.bounds;
    _surface.view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    [stage addSubview:_surface.view];
    NSString *appearance = config[@"appearance"];
    NSData *data = [config[@"portrait_available"] boolValue] ? loadAsset(@"portrait") : nil;
    NSImage *image = data ? [[NSImage alloc] initWithData:data] : nil;
    _hasPortrait = image != nil;
    if (image) {
        NSImageView *view = makePortraitView(image, stage.bounds, appearance);
        _portrait = view;
        if ([config[@"workshop"] count] || [config[@"static_outfits"] boolValue] || [config[@"workshop_link"] boolValue])
            _workshop = [[WorkshopPlayer alloc] initWithView:view options:config[@"workshop"]];
        [stage addSubview:view];
    } else {
        NSTextField *label = [NSTextField wrappingLabelWithString:
            [NSString stringWithFormat:@"%@ 形象素材缺失", appearance]];
        label.alignment = NSTextAlignmentCenter;
        label.translatesAutoresizingMaskIntoConstraints = NO;
        _portrait = label;
        [stage addSubview:label];
        [NSLayoutConstraint activateConstraints:@[
            [label.widthAnchor constraintLessThanOrEqualToAnchor:stage.widthAnchor],
            [label.centerXAnchor constraintEqualToAnchor:stage.centerXAnchor],
            [label.centerYAnchor constraintEqualToAnchor:stage.centerYAnchor]
        ]];
    }
    _binding = config[@"conversation_id"] ? @{@"character_id": config[@"character_id"],
        @"conversation_id": config[@"conversation_id"]} : @{};
    if ([config[@"workshop_link"] boolValue]) {
        NSDictionary *manual = _preferences[@"workshop_manual"];
        if ([manual[@"character"] isEqual:config[@"character_id"]] &&
            [manual[@"conversation"] isEqual:config[@"conversation_id"]]) {
            _manualWorkshop = YES;
            // A held expression can be reconstructed; a prior one-shot must not replay.
            [_workshop select:manual[@"selection"] motionAllowed:NO];
        }
        _follower = [[WorkshopFollower alloc] initWithPlayer:_workshop binding:_binding];
        _followTimer = [NSTimer timerWithTimeInterval:.25 repeats:YES block:^(NSTimer *timer) {
            [weak pollWorkshop];
        }];
        [NSRunLoop.mainRunLoop addTimer:_followTimer forMode:NSRunLoopCommonModes];
    }
    if ([config[@"static_outfits"] boolValue])
        _outfits = [[PetOutfits alloc] initWithStage:stage background:@[_surface.view, _portrait] idle:image bytes:data];
    _touch = [[PetTouch alloc] initWithStage:stage log:[[_preferencesURL URLByDeletingLastPathComponent]
                                            URLByAppendingPathComponent:@"touch-events.plist"]];
    if (config[@"natural_idle"] && _outfits) {
        _ambient = [NaturalIdleClock new];
        _ambient.currentScope = ^NSDictionary *{ return [weak ambientScope]; };
        _ambient.assign = ^NSDictionary *(NSString *code) {
            PetController *s = weak;
            return s ? [s->_outfits assignAmbientImage:s->_blinkFrames[code] code:code] : nil;
        };
        _ambient.releaseFrame = ^NSDictionary *{
            PetController *s = weak; return s ? [s->_outfits releaseAmbientImage] : nil;
        };
        _ambient.didEnd = ^(NSDictionary *record) {
            PetController *s = weak;
            if (s) evidence(@{@"kind":@"natural_idle_end", @"run":record,
                              @"portrait_draws":@(s->_outfits.portraitDraws), @"cached":@(s->_blinkFrames.count)});
        };
        _outfits.ambientScheduled = ^BOOL{ PetController *s = weak; return s && s->_ambient.pendingTimers; };
        _outfits.stopAmbient = ^{ PetController *s = weak; if (s) {
            s->_idleStopped = YES; [s->_ambient retire:@"stop"];
        }};
    }
    _touch.currentScope = ^NSDictionary *{ return [weak touchScope]; };
    _outfits.willRetireStatic = ^{ [weak retireAmbient:@"outfit"]; [weak retireTouch:@"outfit_scope"]; };
    if (_follower) {
        _companion = [[ProactiveCompanion alloc] initWithPet:_panel journalDirectory:
                      [_preferencesURL URLByDeletingLastPathComponent]];
        _companion.binding = _binding;
        _companion.presentationScope = ^NSDictionary *{ return [weak companionScope]; };
        _companion.portrait = ^PortraitView *{ return [weak companionPortrait]; };
        _companion.loadExpression = ^NSDictionary *(NSDictionary *scope, NSString *state) { return [weak companionImage:scope state:state]; };
        _companion.willPresent = ^{ [weak retireAmbient:@"companion"]; };
        _companion.cognitionIdle = ^NSNumber *{
            PetController *s = weak;
            NSNumber *idle = s ? s->_chat.cognitionIdle : nil;
            if (!idle) return nil;
            return @(idle.boolValue && !s->_finishing && !s->_sleeping && !s->_bindingArchived &&
                     !NSApp.hidden && [s->_health[@"core"] isEqual:@"online"] && s->_panel.isOnActiveSpace);
        };
        _companion.openChat = ^{ [weak action:@"chat"]; };
    }
    _follower.willReplaceCommand = ^{
        [weak retireAmbient:@"projection"];
        [weak retireTouch:@"projection"];
        [weak interruptCompanion];
    };
    _outfits.willChangePresentation = ^(BOOL manual) {
        PetController *owner = weak;
        if (!owner) return;
        [owner retireAmbient:@"presentation"];
        [owner retireTouch:@"presentation"];
        [owner interruptCompanion];
        if (!manual) {
            [owner->_follower setStaticTarget:nil scope:nil];
        } else if (!owner->_outfits.ownsPresentation || [owner->_preferences[@"qiguang_automatic"] boolValue]) {
            if (!owner->_outfits.ownsPresentation) owner->_manualWorkshop = YES;
            owner->_preferences[@"qiguang_automatic"] = @NO;
            [owner configureWorkshop];
            [owner save];
        }
    };
    _outfits.selectDefault = ^(NSString *selectionID) {
        PetController *s = weak;
        if (!s || !selectionID || [s->_preferences[@"default_selection"] isEqual:selectionID]) return;
        s->_manualWorkshop = YES;
        s->_preferences[@"qiguang_automatic"] = @NO;
        [s configureWorkshop];
        [s->_workshop select:@"待机" motionAllowed:NO];
        if (s->_binding.count)
            s->_preferences[@"workshop_manual"] = @{@"selection":@"待机", @"character":s->_binding[@"character_id"],
                                                  @"conversation":s->_binding[@"conversation_id"]};
        s->_preferences[@"default_selection"] = selectionID;
        [s save];
    };
    _outfits.openManager = ^{ [weak openAppearance]; };
    [self installMenus];
    if (![self pairDesktop]) [_panel orderFrontRegardless];
    [_outfits bindCharacter:config[@"character_id"]];
    NSNotificationCenter *ws = NSWorkspace.sharedWorkspace.notificationCenter;
    [ws addObserver:self selector:@selector(sleep:) name:NSWorkspaceWillSleepNotification object:nil];
    [ws addObserver:self selector:@selector(wake:) name:NSWorkspaceDidWakeNotification object:nil];
    [ws addObserver:self
           selector:@selector(space:)
               name:NSWorkspaceActiveSpaceDidChangeNotification
             object:nil];
    [ws addObserver:self
           selector:@selector(systemPreferences:)
               name:NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification
             object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self
                                           selector:@selector(received:)
                                               name:@"PetEvidence"
                                             object:nil];
    [self applyPreferences];
    [self updateVisibility];
    [self armDeadline];
    _timer = [NSTimer scheduledTimerWithTimeInterval:1
                                              target:self
                                            selector:@selector(poll:)
                                            userInfo:nil
                                             repeats:YES];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    _timer.tolerance = .15;
    [self stage:@"panel_ready"];
}
- (NSDictionary *)appearanceState {
    NSMutableDictionary *state = [[_outfits appearanceState] mutableCopy];
    BOOL connected = [_health[@"core"] isEqual:@"online"];
    NSString *character = _binding[@"character_id"] ?: [_outfits observation][@"character_id"];
    if ([character isEqual:@"local-avatar"]) character = nil;
    state[@"identity"] = [NSString stringWithFormat:@"角色　%@ · %@\n会话　%@%@",
        _appearanceIdentity[@"name"] ?: character ?: @"尚未绑定角色", connected ? @"已连接" : (_health.count ? @"未连接" : @"连接检查中"),
        _appearanceIdentity[@"conversation"] ?: _binding[@"conversation_id"] ?: @"尚未绑定", _bindingArchived || [_appearanceIdentity[@"archived"] boolValue] ? @"（已归档）" : @""];
    if (!state[@"active"] || ![state[@"active"] length] || [state[@"active"] isEqual:@"default"]) {
        if (!_outfits.displaying && !_hasPortrait) state[@"picture"] = @"默认形象 · 素材缺失";
    }
    NSMutableDictionary *resources = [state[@"resources"] mutableCopy];
    resources[@"default"] = [config[@"portrait_available"] boolValue] ? @"ready" : @"missing";
    state[@"resources"] = resources;
    if (_workshop && _outfits.defaultPresented)
        state[@"picture"] = [@"默认形象 · " stringByAppendingString:[_workshop state][@"selection"]];
    state[@"preview_motion_allowed"] = @([self motionAllowed]);
    state[@"can_bind"] = @(!character && connected);
    state[@"binding"] = _binding ?: @{};
    state[@"session"] = @(_bindingGeneration);
    BOOL outfit = _outfits.ownsPresentation;
    BOOL automatic = [self automaticPresentation];
    NSString *reason = nil;
    if (!_follower || !_binding.count || _bindingArchived || [_appearanceIdentity[@"archived"] boolValue]) reason = @"需要有效会话";
    else if (!connected) reason = @"等待连接 Core";
    else if (![self canShow]) reason = @"请先显示桌宠";
    else if ([self flag:@"still"]) reason = @"当前已暂停动作";
    else if (outfit && ![_outfits automaticScope]) reason = @"等待可用的静态衣装";
    else if (![self flag:@"expressions"]) reason = @"自动表情已关闭，保持平静";
    else if (outfit && ![state[@"resources"][[state[@"active"] isEqual:@"work"] ? @"work-expressions" : @"expressions"] isEqual:@"ready"]) reason = @"表情包尚未就绪";
    else if (outfit && ![state[@"automatic"] length]) reason = @"等候会话表现";
    state[@"mode"] = [NSString stringWithFormat:@"表现模式　%@ · %@", automatic ? @"自动" : @"手动",
                      automatic ? (reason ?: @"正在跟随当前会话") : (_follower ? @"手动接管" : @"尚未连接会话")];
    NSMutableDictionary *reasons = [state[@"reasons"] mutableCopy];
    if (!_follower || !_binding.count || _bindingArchived || [_appearanceIdentity[@"archived"] boolValue]) reasons[@"workshop_resume"] = @"需要有效会话";
    else if (outfit && ![_outfits automaticScope]) reasons[@"workshop_resume"] =
        [state[@"visible"] boolValue] ? @"请先应用可用的衣装" : @"请先显示桌宠";
    if (!character || !connected) {
        NSString *why = ![config[@"outfit_core_configured"] boolValue] ? @"启动桌宠时连接 Core" :
            (connected ? @"请先在快捷聊天中绑定角色" : @"等待连接 Core");
        reasons[@"outfit/restore"] = why;
        for (NSString *cmd in reasons.allKeys)
            if (![cmd hasPrefix:@"outfit/stop"] && ![cmd isEqual:@"outfit/cancel"]) reasons[cmd] = why;
    }
    for (NSString *key in @[@"base",@"work"]) {
        NSString *cmd = [@"outfit/play/" stringByAppendingString:key];
        if ([reasons[cmd] isEqual:@"动作已暂停或已启用减少动态"])
            reasons[cmd] = [self flag:@"still"] ? @"当前已暂停动作" : @"已开启减少动态";
    }
    NSString *targetReason = !_workshop ? @"默认全身待机原件缺失" :
        (!_outfits.defaultPresented ? @"请先完成默认形象的应用或取消桌宠预览" :
         (![self canShow] ? @"请先显示桌宠" : @""));
    for (NSString *name in [@[@"待机"] arrayByAddingObjectsFromArray:config[@"workshop"][@"expressions"] ?: @[]])
        reasons[[@"workshop/" stringByAppendingString:name]] = targetReason;
    for (NSDictionary *clip in config[@"workshop"][@"clips"]) {
        BOOL dynamic = [clip[@"ms"][0] integerValue] > 0;
        reasons[[@"workshop/" stringByAppendingString:clip[@"name"]]] =
            !targetReason.length && dynamic && ![self motionAllowed] ? @"动作已暂停或已启用减少动态" : targetReason;
    }
    if (!_hasPortrait) reasons[@"outfit/apply/default"] = @"默认全身待机原件缺失";
    BOOL importing = _importHandle || [_importTask[@"running"] boolValue];
    for (NSString *key in @[@"default", @"base", @"work"])
        if (importing) reasons[[@"import/" stringByAppendingString:key]] = @"请等待当前安装结束";
    if (_cancelImportSent || ![_appearanceOwner isEqual:_importHandle[@"owner"]])
        reasons[@"import/cancel"] = @"当前面板没有可取消的安装";
    state[@"default_disk"] = _defaultDisk ?: @"正在检查私有安装";
    state[@"import_task"] = _importTask ?: @{};
    state[@"import_feedback"] = _importFeedback ?: @"";
    state[@"reasons"] = reasons;
    return state;
}
- (void)refreshAppearance {
    if (_appearance.window) [_appearance update:[self appearanceState]];
}
- (void)observeImport:(NSDictionary *)task {
    if ([task[@"sequence"] unsignedIntegerValue] <= [_importTask[@"sequence"] unsignedIntegerValue]) return;
    _importTask = task;
    if ([task[@"import_id"] isEqual:_importHandle[@"import_id"]]) {
        _importFeedback = nil;
        if (![task[@"running"] boolValue]) _importHandle = nil;
    }
}
- (void)cancelImport:(NSString *)owner {
    if (_cancelImportSent || ![owner isEqual:_importHandle[@"owner"]]) return;
    NSDictionary *handle = _importHandle;
    _cancelImportSent = YES;
    dispatch_async(_importCommands, ^{ post(@"resource_cancel", handle); });
}
- (void)submitSample:(NSString *)path outfit:(NSString *)outfit owner:(NSString *)owner {
    NSDictionary *handle = @{@"owner":owner, @"import_id":NSUUID.UUID.UUIDString.lowercaseString};
    _importHandle = handle;
    _cancelImportSent = NO;
    _importFeedback = [NSString stringWithFormat:@"正在提交%@安装", [outfit isEqual:@"default"] ? @"默认资源" : ([outfit isEqual:@"base"] ? @"基础装" : @"工作装")];
    [self refreshAppearance];
    NSMutableDictionary *fields = [handle mutableCopy];
    fields[@"outfit"] = outfit;
    fields[@"sample"] = path;
    if (!_importCommands) _importCommands = dispatch_queue_create("org.uaetheria.resource-import", DISPATCH_QUEUE_SERIAL);
    __weak PetController *weak = self;
    dispatch_async(_importCommands, ^{
        NSDictionary *reply = post(@"resource_import", fields);
        if (!reply) post(@"resource_cancel", handle);
        dispatch_async(dispatch_get_main_queue(), ^{
            PetController *s = weak;
            if (!s || s->_importHandle != handle) return;
            [s observeImport:reply[@"task"]];
            if (![reply[@"task"][@"import_id"] isEqual:handle[@"import_id"]]) s->_importHandle = nil;
            if (![owner isEqual:s->_appearanceOwner]) return;
            s->_importFeedback = reply[@"error"] ?: (reply[@"task"] ? nil : @"未收到安装回执，请核对资源状态后重试");
            [s refreshAppearance];
        });
    });
}
- (void)chooseSampleFor:(NSString *)outfit owner:(NSString *)owner {
    if (_samplePicker || _importHandle || [_importTask[@"running"] boolValue]) return;
#ifdef PET_INSTRUMENTATION
    if (_outfits.testRepairSample && [config[@"probe"] boolValue]) {
        NSString *path = _outfits.testRepairSample;
        _outfits.testRepairSample = nil;
        if (path.length) [self submitSample:path outfit:outfit owner:owner];
        return;
    }
#endif
    NSOpenPanel *picker = NSOpenPanel.openPanel;
    _samplePicker = picker;
    NSString *name = [outfit isEqual:@"base"] ? @"基础装 C03 完整" : @"工作装完整或十四源";
    BOOL isDefault = [outfit isEqual:@"default"];
    picker.allowedFileTypes = isDefault ? @[@"zip"] : @[@"zip", @"json"];
    picker.message = isDefault ? @"选择已登记的八模型精选 ZIP" : [NSString stringWithFormat:@"选择%@样本 ZIP 或顶层 sample.json", name];
    __weak PetController *weak = self;
    [picker beginSheetModalForWindow:_appearance.window completionHandler:^(NSModalResponse response) {
        PetController *s = weak;
        if (!s || picker != s->_samplePicker || ![owner isEqual:s->_appearanceOwner]) return;
        s->_samplePicker = nil;
        if (response != NSModalResponseOK) return;
        [s submitSample:picker.URL.path outfit:outfit owner:owner];
    }];
}
- (void)openAppearance {
    if (!_appearance.window) {
        _appearanceOwner = NSUUID.UUID.UUIDString.lowercaseString;
        _importFeedback = nil;
        _outfits.managerOwner = _appearanceOwner;
        if (!_thumbnailCache) _thumbnailCache = [NSMutableDictionary new];
        _appearance = [[AppearanceWindow alloc] initWithThumbnailCache:_thumbnailCache];
        __weak PetController *weak = self;
        _outfits.changed = ^{ [weak refreshAppearance]; };
        NSString *owner = _appearanceOwner;
        _appearance.perform = ^(NSString *action, NSUInteger generation) {
            PetController *s = weak;
            if (!s || ![owner isEqual:s->_appearanceOwner] || !s->_appearance.window) return;
            if ([action hasPrefix:@"import/"]) {
                if ([action isEqual:@"import/cancel"]) [s cancelImport:owner];
                else [s chooseSampleFor:action.lastPathComponent owner:owner];
                return;
            }
            if (generation != s->_bindingGeneration) return;
            if ([action hasPrefix:@"appearance/resume/"]) {
                NSString *target = action.lastPathComponent;
                NSDictionary *state = [s appearanceState];
                NSString *active = [state[@"active"] length] ? state[@"active"] : @"default";
                if (![active isEqual:target] || [state[@"reasons"][@"workshop_resume"] length] ||
                    ([target isEqual:@"default"] && !s->_outfits.defaultPresented)) return;
                action = @"workshop_resume";
            }
            if ([action hasPrefix:@"workshop/"] && !s->_outfits.defaultPresented) return;
            if ([action isEqual:@"refresh"]) { s->_appearanceIdentity = nil; [s poll:nil]; return; }
            if ([action hasPrefix:@"outfit/"]) {
                NSDictionary *request = [s->_outfits performAction:action owner:s->_appearanceOwner];
                if (request) s->_appearanceRequest = request;
                [s configureWorkshop];
            } else [s action:action];
            [s refreshAppearance];
        };
        _appearance.closed = ^{
            PetController *s = weak;
            if (!s || ![owner isEqual:s->_appearanceOwner]) return;
            [s->_samplePicker cancel:nil];
            s->_samplePicker = nil;
            [s cancelImport:owner];
            s->_outfits.changed = nil;
            [s->_outfits cancelRequest:s->_appearanceRequest];
            s->_appearanceRequest = nil;
            s->_appearanceOwner = nil;
            s->_outfits.managerOwner = nil;
            s->_appearanceIdentity = nil;
            s->_appearance = nil;
        };
    }
    [_appearance openBeside:_panel state:[self appearanceState]];
}
- (void)installMenus {
    _menu = [NSMenu new];
    _menu.delegate = self;
    _tray = [NSStatusBar.systemStatusBar statusItemWithLength:NSSquareStatusItemLength];
    _tray.button.image = [NSImage imageWithSystemSymbolName:@"fish.fill"
                                   accessibilityDescription:@"U-AETHERIA 桌宠操作"];
    [_tray.button setAccessibilityLabel:@"U-AETHERIA 桌宠操作"];
    _tray.button.toolTip = @"U-AETHERIA 桌宠操作";
    _tray.menu = _menu;
    NSMenu *main = [NSMenu new];
    NSMenuItem *app = [NSMenuItem new];
    [main addItem:app];
    app.submenu = [NSMenu new];
    for (NSArray *info in @[
             @[ @"恢复交互", @"restoreInteraction:", @"r" ], @[ @"桌宠设置", @"settings:", @"," ],
             @[ @"关闭窗口", @"closeKeyWindow:", @"w" ], @[ @"退出", @"quit:", @"q" ]
         ]) {
        NSMenuItem *i = [app.submenu addItemWithTitle:info[0]
                                               action:NSSelectorFromString(info[1])
                                        keyEquivalent:info[2]];
        i.target = self;
    }
    if (_companion) {
        NSMenuItem *entry = [[NSMenuItem alloc] initWithTitle:@"主动陪伴…" action:@selector(menuAction:) keyEquivalent:@""];
        entry.target = self;
        entry.representedObject = @"proactive";
        [app.submenu insertItem:entry atIndex:2];
    }
    NSMenuItem *edit = [NSMenuItem new];
    [main addItem:edit];
    edit.submenu = [[NSMenu alloc] initWithTitle:@"编辑"];
    for (NSArray *item in @[@[@"剪切", @"cut:", @"x"], @[@"复制", @"copy:", @"c"],
                            @[@"粘贴", @"paste:", @"v"], @[@"全选", @"selectAll:", @"a"]]) {
        [edit.submenu addItemWithTitle:item[0] action:NSSelectorFromString(item[1]) keyEquivalent:item[2]];
    }
    NSApp.mainMenu = main;
    __weak PetController *weak = self;
    _restoreKeyMonitor = [NSEvent
        addLocalMonitorForEventsMatchingMask:NSEventMaskKeyDown
                                     handler:^NSEvent *(NSEvent *event) {
                                         if (event.keyCode == kVK_ANSI_R &&
                                             (event.modifierFlags &
                                              (NSEventModifierFlagCommand | NSEventModifierFlagShift |
                                               NSEventModifierFlagControl | NSEventModifierFlagOption)) ==
                                                 NSEventModifierFlagCommand) {
                                             [weak restoreInteraction:nil];
                                             return nil;
                                         }
                                         return event;
                                     }];
    EventTypeSpec type = {kEventClassKeyboard, kEventHotKeyPressed};
    InstallApplicationEventHandler(&restoreKey, 1, &type, (__bridge void *)self, NULL);
    EventHotKeyID hot = {'UAEP', 1};
    if (![config[@"probe"] boolValue])
        RegisterEventHotKey(kVK_ANSI_R, cmdKey | optionKey, hot, GetApplicationEventTarget(),
                            kEventHotKeyExclusive, &_hotkey);
}
- (BOOL)gazeAvailable {
    return _surface.web && [config[@"model_order"] count] && !_outfits.ownsPresentation && [_avatar isEqual:@"ready"];
}
- (BOOL)automaticPresentation {
    if (_outfits.ownsPresentation) return [self automaticForActiveOutfit];
    if ([self gazeAvailable]) return [config[@"core_link"] boolValue];
    return _follower && !_manualWorkshop;
}
- (BOOL)canResume {
    return _follower && _binding.count && !_bindingArchived && ![_appearanceIdentity[@"archived"] boolValue] &&
        (_outfits.ownsPresentation ? (![self automaticForActiveOutfit] && [_outfits automaticScope]) : _manualWorkshop);
}
- (void)menuNeedsUpdate:(NSMenu *)menu {
    [menu removeAllItems];
    menu.autoenablesItems = NO;
    NSArray *rows = @[
        @[ @"显示并恢复交互", @"restore" ], @[ @"轻触角色", @"gesture" ], @[ @"快捷聊天…", @"chat" ],
        @[ @"暂停动作", @"still" ], @[ @"减少动态", @"reduce" ], @[ @"自动表情", @"expressions" ],
        @[ @"轻触反馈", @"touch_feedback" ], @[ @"注视", @"gaze" ], @[ @"点击穿透", @"pass" ], @[ @"置顶", @"top" ], @[ @"锁定位置", @"position_locked" ],
        @[ @"放大", @"larger" ], @[ @"缩小", @"smaller" ], @[ @"移至下一显示器", @"move" ], @[ @"最小化", @"minimize" ],
        @[ @"隐藏角色", @"hide" ], @[ @"关闭角色窗口", @"close" ], @[ @"状态与设置…", @"settings" ],
        @[ @"退出应用", @"quit" ]
    ];
    if (_desktopUntil) {
        rows = @[@[@"快捷聊天…", @"chat"], @[@"状态与设置…", @"settings"],
                 @[@"关闭 Metal 预览并恢复原桌宠", @"end_preview"], @[@"退出应用", @"quit"]];
    }
    if (_desktopUntil) {
        rows = @[@[@"快捷聊天…", @"chat"], @[@"状态与设置…", @"settings"],
                 @[@"关闭 Metal 预览并恢复原桌宠", @"end_preview"], @[@"退出应用", @"quit"]];
    }
    if (_companion) rows = [rows arrayByAddingObject:@[@"主动陪伴…", @"proactive"]];
    if ([config[@"perception_preview"] boolValue])
        rows = [rows arrayByAddingObjectsFromArray:@[@[@"本机感知设置…",@"perception_settings"],@[@"暂停全部感知",@"perception_pause"]]];
    if ([NSUserDefaults.standardUserDefaults stringForKey:@"petChatApp"])
        rows = [rows arrayByAddingObject:@[@"打开外部聊天应用", @"external_chat"]];
    if ([self canResume])
        rows = [rows arrayByAddingObject:@[@"恢复自动表现", @"workshop_resume"]];
    for (NSArray *row in rows) {
        NSMenuItem *i = [menu addItemWithTitle:row[0] action:@selector(menuAction:) keyEquivalent:@""];
        i.target = self;
        i.representedObject = row[1];
        if ([row[1] isEqual:@"still"] && [self flag:@"still"])
            i.title = @"恢复动作";
        if ([row[1] isEqual:@"gaze"]) i.enabled = [self gazeAvailable];
        if ([row[1] isEqual:@"expressions"]) i.enabled = _follower || [self gazeAvailable];
        if ([row[1] isEqual:@"move"])
            i.enabled = NSScreen.screens.count > 1;
        if ([row[1] isEqual:@"gesture"])
            i.enabled = [self liveTapAvailable] || ([self touchScope] && (_touch.active || !_touch.loading));
        i.state = [self flag:row[1]] ? NSControlStateValueOn : NSControlStateValueOff;
    }
    if (_saveFailed) [menu addItemWithTitle:@"偏好保存失败" action:nil keyEquivalent:@""].enabled = NO;
    [_outfits addMenu:menu];
    if (!_outfits || _outfits.defaultPresented) [_workshop addMenusTo:menu target:self action:@selector(menuAction:) motionAllowed:([self canShow] && [self motionAllowed])];
    NSArray *outfits = config[@"model_order"];
    if (_surface.web && outfits.count) {
        NSMenuItem *i = [[NSMenuItem alloc] initWithTitle:@"衣装" action:nil keyEquivalent:@""];
        NSMenu *sub = [NSMenu new];
        i.submenu = sub;
        for (NSString *name in outfits) {
            NSMenuItem *o = [sub addItemWithTitle:name action:@selector(selectOutfit:) keyEquivalent:@""];
            o.target = self;
            o.representedObject = name;
        }
        [menu insertItem:i atIndex:2];
    }
}
- (BOOL)flag:(NSString *)key {
    if (!_preferences[key])
        return [@[ @"expressions", @"gaze", @"touch_feedback" ] containsObject:key];
    return [_preferences[key] boolValue];
}
- (void)save {
    _saveFailed = ![_preferences writeToURL:_preferencesURL atomically:YES];
    [self updateStatus];
}
- (void)savePlacement {
    if (_relocating || !_panel.screen) return;
    [self rememberPlacement];
    [self save];
}
- (void)rememberPlacement {
    if (_relocating || !_panel.screen) return;
    auto a = Pet::remember(rect(_panel.frame), rect(_panel.screen.visibleFrame));
    _preferences[@"placement"] =
        @{@"screen" : screenID(_panel.screen), @"x" : @(a.x), @"y" : @(a.y), @"width" : @(a.width)};
}
- (NSScreen *)preferredScreen:(NSString *)identifier {
    for (NSScreen *screen in NSScreen.screens)
        if ([screenID(screen) isEqual:identifier]) return screen;
    return NSScreen.screens.firstObject;
}
- (void)restorePlacement {
    NSDictionary *saved = _preferences[@"placement"];
    if (![saved isKindOfClass:NSDictionary.class] ||
        ![saved[@"width"] isKindOfClass:NSNumber.class] ||
        ![saved[@"x"] isKindOfClass:NSNumber.class] || ![saved[@"y"] isKindOfClass:NSNumber.class] ||
        !std::isfinite([saved[@"x"] doubleValue]) || !std::isfinite([saved[@"y"] doubleValue]) ||
        !std::isfinite([saved[@"width"] doubleValue]) || [saved[@"width"] doubleValue] <= 0)
        saved = nil;
    NSScreen *screen = [self preferredScreen:saved[@"screen"]];
    if (!screen)
        return;
    Pet::Anchor anchor = Pet::defaultPlacement;
    if (saved)
        anchor = {[saved[@"x"] doubleValue], [saved[@"y"] doubleValue], [saved[@"width"] doubleValue]};
    else if ([config[@"probe"] boolValue] && [config[@"backend"] isEqual:@"metal"])
        anchor.x = Pet::metalComparisonX;
    [self place:anchor onScreen:screen];
}
- (void)place:(Pet::Anchor)anchor onScreen:(NSScreen *)screen {
    auto r = Pet::place(anchor, rect(screen.visibleFrame));
    _relocating = YES;
    [_panel setFrame:NSMakeRect(r.x, r.y, r.w, r.h) display:YES];
    _relocating = NO;
}
- (void)applicationDidChangeScreenParameters:(NSNotification *)n {
    [self restorePlacement];
    [self updateStatus];
    [self reportWindow:@"screens_changed"];
}
- (void)windowDidChangeBackingProperties:(NSNotification *)n {
    if (n.object != _panel || !_ready)
        return;
    NSNumber *old = n.userInfo[NSBackingPropertyOldScaleFactorKey];
    if (old && old.doubleValue == _panel.backingScaleFactor)
        return;
    if (_surface.web) {
        if (_showing)
            [_surface show:YES];
    } else {
        [_surface show:NO];
        _showing = NO;
        [self updateVisibility];
    }
    [self reportWindow:@"backing_changed"];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)appearanceResources {
    NSMutableDictionary *counts = [[AppearanceWindow liveResources] mutableCopy];
    NSUInteger settingsWindows = 0;
    for (NSWindow *window in NSApp.windows)
        if ([window isKindOfClass:PetSettingsWindow.class]) ++settingsWindows;
    counts[@"settings_windows"] = @(settingsWindows);
    counts[@"settings_visible"] = @(_settings.visible);
    counts[@"change_listener"] = @(_outfits.changed != nil);
    counts[@"cached_thumbnails"] = @(_thumbnailCache.count);
    return counts;
}
#endif
- (void)reportWindow:(NSString *)event {
    NSRect f = _panel.frame;
    evidence(@{
        @"kind" : @"window",
        @"event" : event,
        @"scale" : @(_panel.backingScaleFactor),
        @"screens" : @(NSScreen.screens.count),
        @"inside_work_area" : @(_panel.screen && NSContainsRect(_panel.screen.visibleFrame, f)),
        @"visible" : @(_panel.visible),
        @"click_through" : @(_panel.ignoresMouseEvents),
        @"floating" : @(_panel.level == NSFloatingWindowLevel),
        @"on_space" : @(_panel.onActiveSpace),
        @"occluded" : @(!(_panel.occlusionState & NSWindowOcclusionStateVisible)),
        @"workshop" : [_workshop state] ?: @{},
        @"ambient":@{@"timers":@(_ambient.pendingTimers), @"cached":@(_blinkFrames.count),
                     @"portrait_draws":@(_outfits.portraitDraws), @"diagnostic":_blinkDiagnostic ?: @""},
#ifdef PET_INSTRUMENTATION
        @"ambient_wait_deadline_ms":@(_ambient.testWaitDeadlineMs),
        @"touch":[_touch metrics] ?: @{}, @"appearance_resources":[self appearanceResources], @"window_preview":[_appearance previewMetrics] ?: @{},
        @"appearance":_appearance.window ? [self appearanceState] : @{},
        @"position_locked":@(_panel.positionLocked), @"save_failed":@(_saveFailed),
        @"motion_allowed" : @([self motionAllowed]),
        @"system_reduce_motion" : @(NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion),
        @"effective_system_reduce_motion" : @([self systemReducedMotion]),
        @"system_motion_input" : [self fixtureSystemReducedMotion] ? @"fixture" : @"workspace",
        @"user_reduce_motion" : @([self flag:@"reduce"]),
        @"paused" : @([self flag:@"still"]),
#endif
        @"image_digest" : _follower && [config[@"probe"] boolValue] ? ([_workshop imageDigest] ?: @"") : @"",
        @"native_portrait" : @(_hasPortrait && !_portrait.hidden),
        @"asset" : _asset ?: @"loading",
        @"avatar" : _avatar ?: @"loading",
        @"web_hidden" : @(_timedOut || _surface.web.hidden),
        @"screen_width" : @(_panel.screen.frame.size.width),
        @"static_outfit" : [_outfits metrics] ?: @{},
        @"window_number" : @(_panel.windowNumber),
        @"hotkey_registered" : @(_hotkey != NULL),
        @"width" : @(f.size.width),
        @"height" : @(f.size.height),
        @"x" : @(f.origin.x),
        @"y" : @(f.origin.y),
        @"transparent" : @(!_panel.opaque && _panel.backgroundColor.alphaComponent == 0),
        @"renderer_pid" : @(NSProcessInfo.processInfo.processIdentifier),
        @"generation" : @(_generation)
    });
}
- (void)js:(NSString *)action value:(id)arg {
    [_surface.web evaluateJavaScript:[NSString stringWithFormat:@"window.petCommand?.(%@,%@)", json(action),
                                                                json(arg ?: NSNull.null)]
                   completionHandler:nil];
}
- (void)retireTouch:(NSString *)reason { [_touch retire:reason]; }
- (BOOL)liveTapAvailable {
    return [_avatar isEqual:@"ready"] && _surface.web && !_outfits.ownsPresentation &&
        [self canShow] && [self flag:@"touch_feedback"] && ![self flag:@"still"];
}
- (PortraitView *)staticPortrait {
    if (_outfits) return _outfits.touchPortrait;
    return [_portrait isKindOfClass:PortraitView.class] ? (PortraitView *)_portrait : nil;
}
- (NSDictionary *)touchScope {
    if (_finishing || _outfits.returningDefault || ![self flag:@"touch_feedback"] || [self flag:@"still"] ||
        ![self canShow] || _follower.switching || _bindingArchived ||
        (_binding.count && ![_health[@"core"] isEqual:@"online"])) return nil;
    PortraitView *source = [self staticPortrait];
    if (!source.image || source.window != _panel || source.isHiddenOrHasHiddenAncestor ||
        (source.alphaValue != 1 && !_touch.visiblePortrait)) return nil;
    BOOL outfit = source != _portrait;
    NSDictionary *lease = [_outfits automaticScope];
    if (outfit && !lease) return nil;
    NSDictionary *state = [_workshop state];
    if (!outfit && ([state[@"playing"] boolValue] ||
        ![config[@"workshop"][@"expressions"] containsObject:@"自然微笑"])) return nil;
    BOOL automatic = _binding.count && _follower && (outfit ? [self automaticForActiveOutfit] : !_manualWorkshop);
    NSDictionary *idle = automatic ? _follower.completedIdle : nil;
    if (automatic && !idle && [self flag:@"natural_idle"] && _blinkFrames &&
        [_outfits.activeOutfit isEqual:@"base"] && [_outfits.staticSelection isEqual:@"E02"])
        idle = _follower.ambientIdle;
    if (automatic && !idle) return nil;
    return @{@"window":@(_panel.windowNumber), @"binding":_binding ?: @{}, @"session":@(_bindingGeneration),
             @"character":_binding[@"character_id"] ?: config[@"character_id"] ?: @"",
             @"outfit":outfit ? _outfits.activeOutfit : @"default", @"lease":lease ?: _outfits.staticOwnership ?: @{},
             @"selection":outfit ? _outfits.staticSelection : state[@"selection"],
             @"generation":@(_generation), @"idle":idle ?: @{}};
}
- (void)requestTouch:(NSValue *)point {
    if (point && _panel.ignoresMouseEvents) return;
    [self interruptCompanion];
    if ([self liveTapAvailable]) {
        if (point) {
            NSPoint p = point.pointValue;
            NSSize size = _panel.contentView.bounds.size;
            [self js:@"tap" value:@{@"x":@(p.x/size.width), @"y":@(1.-p.y/size.height)}];
        } else [self js:@"gesture" value:nil];
        return;
    }
    PortraitView *source = [self staticPortrait];
    NSDictionary *scope = [self touchScope];
    if (!scope) { [_touch skip:@"unavailable"]; return; }
    PortraitView *displayed = _touch.visiblePortrait ?: source;
    if (point && ![displayed containsArtworkAtWindowPoint:point.pointValue]) { [_touch skip:@"transparent"]; return; }
    if (_touch.active) { [_touch skip:@"coalesced"]; return; }
    BOOL outfit = source != _portrait;
    if ([scope[@"selection"] isEqual:outfit ? @"E01" : @"自然微笑"]) { [_touch skip:@"already_smiling"]; return; }
    __weak PetController *weak = self;
    [self retireAmbient:@"touch"];
    [_touch request:scope source:source load:^NSImage *{ return [weak smileForScope:scope]; }];
}
- (NSDictionary *)companionImage:(NSDictionary *)scope state:(NSString *)state {
    NSString *outfit = scope[@"outfit"];
    BOOL workshop = [outfit isEqual:@"default"];
    NSString *name = [state isEqual:@"engaged"] ? @"认真" : [state isEqual:@"settled"] ? @"平静" : @"自然微笑";
    NSString *route = workshop ? name : [name isEqual:@"认真"] ? @"E07" :
        [name isEqual:@"平静"] ? ([outfit isEqual:@"work"] ? @"W01" : @"E02") : @"E01";
    NSImage *image = [self expressionForScope:scope route:route];
    BOOL fallback = NO;
    if (!image && [scope[@"neutral"] length] && (workshop || [post(@"expression_check",scope[@"lease"])[@"valid"] boolValue])) {
        route = scope[@"neutral"];
        image = scope[@"original"];
        fallback = YES;
    }
    return image ? @{@"image":image, @"resource":[outfit stringByAppendingPathComponent:route],
                     @"fallback":@(fallback)} : nil;
}
- (NSImage *)smileForScope:(NSDictionary *)scope {
    return [self expressionForScope:scope route:[scope[@"outfit"] isEqual:@"default"] ? @"自然微笑" : @"E01"];
}
- (NSImage *)expressionForScope:(NSDictionary *)scope route:(NSString *)route {
    NSString *key = scope[@"outfit"];
    if ([key isEqual:@"default"]) return [_workshop staticExpression:route];
    NSDictionary *lease = scope[@"lease"];
    if (![post(@"expression_check",lease)[@"valid"] boolValue]) return nil;
    for (NSDictionary *entry in expressionDescriptor(key)[@"entries"]) {
        if (![entry[@"id"] isEqual:route]) continue;
        NSImage *image = readOutfitImage(expressionImagePath(key, route), entry[@"sha256"]);
        return image && [post(@"expression_check",lease)[@"valid"] boolValue] ? image : nil;
    }
    return nil;
}
- (PortraitView *)companionPortrait {
    return _outfits ? _outfits.companionPortrait : [self staticPortrait];
}
- (NSDictionary *)companionScope {
    if (!_companion || _finishing || _touch.active || _touch.loading ||
        _chat.occupiesPresentation || _bindingArchived || ![self flag:@"expressions"] || [self flag:@"still"] ||
        ![self canShow] || !_panel.isOnActiveSpace || _panel.hasDisplacedGesture ||
        ![_health[@"core"] isEqual:@"online"]) return nil;
    PortraitView *source = [self companionPortrait];
    if (!source.image || source.window != _panel || source.isHiddenOrHasHiddenAncestor) return nil;
    NSDictionary *idle = _follower.companionIdle;
    if (!idle) return nil;
    BOOL outfit = source != _portrait;
    NSDictionary *lease = outfit ? [_outfits automaticScope] : nil;
    if (outfit ? (!lease || ![self automaticForActiveOutfit]) : _manualWorkshop) return nil;
    NSString *neutral = outfit ? ([_outfits.activeOutfit isEqual:@"work"] ? @"W01" : @"E02") : @"待机";
    NSString *selection = outfit ? _outfits.staticSelection : [_workshop state][@"selection"];
    return @{@"neutral": [selection isEqual:neutral] ? neutral : @"", @"original":source.image,
             @"idle":idle, @"binding":_binding, @"window":@(_panel.windowNumber),
             @"outfit":outfit ? _outfits.activeOutfit : @"default", @"lease":lease ?: @{}};
}
- (void)interruptCompanion { [_companion interrupt]; }
- (void)tap:(NSPoint)p {
    [self requestTouch:[NSValue valueWithPoint:p]];
    [self stage:@"click_finished"];
}
#ifdef PET_INSTRUMENTATION
- (NSNumber *)fixtureSystemReducedMotion {
    if (![config[@"probe"] boolValue]) return nil;
    if (_testReduced) return _testReduced;
    // Explicit per-process synthetic input; never changes the workspace preference.
    NSString *value = NSProcessInfo.processInfo.environment[@"AETHERIA_TEST_SYSTEM_REDUCE_MOTION"];
    if ([value isEqual:@"0"]) return @NO;
    if ([value isEqual:@"1"]) return @YES;
    return nil;
}
#endif
- (BOOL)systemReducedMotion {
#ifdef PET_INSTRUMENTATION
    NSNumber *fixture = [self fixtureSystemReducedMotion];
    if (fixture) return fixture.boolValue;
#endif
    return NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
}
- (BOOL)motionAllowed {
    return ![self flag:@"still"] && ![self flag:@"reduce"] &&
           ![self systemReducedMotion];
}
- (BOOL)automaticForActiveOutfit {
    NSString *owner = _preferences[@"qiguang_automatic_outfit"] ?: @"base";
    return [_preferences[@"qiguang_automatic"] boolValue] && [owner isEqual:_outfits.activeOutfit];
}
- (void)retireAmbient:(NSString *)reason { [_ambient retire:reason]; }
- (NSDictionary *)ambientScope {
    if (_finishing || _idleStopped || ![self flag:@"natural_idle"] || !_blinkFrames || _blinkInstalling ||
        ![self motionAllowed] || ![self canShow] || !_panel.isOnActiveSpace ||
        ![self automaticForActiveOutfit] || ![self flag:@"expressions"] || !_binding.count || _bindingArchived ||
        [_appearanceIdentity[@"archived"] boolValue] || ![_health[@"core"] isEqual:@"online"] ||
        _touch.active || _touch.loading || _companion.ownsPresentation || _chat.occupiesPresentation ||
        !_outfits.ambientOwnsOrCanAcquire) return nil;
    NSDictionary *idle = _follower.ambientIdle;
    double period = _panel.screen.minimumRefreshInterval * 1000;
    if (!idle || period <= 0) return nil;
    return @{@"projection":idle, @"outfit":_outfits.staticOwnership, @"session":@(_bindingGeneration),
             @"binding":_binding, @"window":@(_panel.windowNumber), @"resource":_blinkRevision, @"period_ms":@(period)};
}
- (void)observeBlink:(NSString *)revision {
    if (!revision || [_blinkRevision isEqual:revision]) return;
    [self retireAmbient:@"resource"];
    _blinkFrames = nil;
    _blinkRevision = [revision copy];
    if ([revision isEqual:@"missing"]) { _blinkDiagnostic = @"未安装眨眼原画"; return; }
    if (_blinkLoading) return;
    _blinkDiagnostic = @"正在校验眨眼原画";
    _blinkLoading = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSDictionary *images = readNaturalIdleImages();
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_blinkLoading = NO;
            if (self->_finishing) return;
            if (![revision isEqual:self->_blinkRevision]) {
                NSString *latest = self->_blinkRevision;
                self->_blinkRevision = nil;
                [self observeBlink:latest];
                return;
            }
            self->_blinkFrames = images;
            self->_blinkDiagnostic = images ? @"眨眼原画已校验" : @"眨眼原画损坏或身份不匹配，请修复";
            [self->_ambient reconcile];
            [self updateStatus];
        });
    });
}
- (void)installNaturalIdle {
    if (!_ambient || _blinkInstalling) return;
    NSOpenPanel *picker = NSOpenPanel.openPanel;
    picker.message = @"选择栖光基础装 R03 冻结 ZIP 或已校验的 natural-idle-r01.plist";
    if ([picker runModal] != NSModalResponseOK) return;
    NSString *path = picker.URL.path;
    _blinkInstalling = YES;
    [self retireAmbient:@"install"];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSDictionary *reply = post(@"natural_idle_install", @{@"sample":path});
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_blinkInstalling = NO;
            if (self->_finishing) return;
            if (reply[@"revision"]) [self observeBlink:reply[@"revision"]];
            else self->_blinkDiagnostic = reply[@"error"] ?: @"眨眼资源安装失败";
            [self updateStatus];
        });
    });
}
- (void)configureWorkshop {
    BOOL outfit = _outfits.ownsPresentation;
    BOOL automatic = outfit ? [self automaticForActiveOutfit] : !_manualWorkshop;
    _outfits.watchStaticBinding = outfit && automatic;
    NSDictionary *scope = _outfits.watchStaticBinding ? [_outfits automaticScope] : nil;
    [_follower setStaticTarget:outfit ? _outfits : nil scope:scope];
    [_follower configureVisible:[self canShow]
                      automatic:(automatic && (!outfit || scope) && _binding.count && !_bindingArchived && ![self flag:@"still"])
                         motion:(!outfit && [self motionAllowed]) expressions:[self flag:@"expressions"]];
    [_ambient reconcile];
}
- (void)pollWorkshop {
    [self configureWorkshop];
    [_follower poll];
    [_companion poll];
}
- (void)applyPreferences {
    [self refreshAppearance];
    [_outfits setAllowsMotion:[self motionAllowed]];
    [self configureWorkshop];
    if (![self motionAllowed])
        [_workshop cancelMotion];
    [_surface.metal setStill:[self flag:@"still"] || [self flag:@"reduce"] || [self systemReducedMotion]];
    [self js:@"preferences"
        value:@{
            @"still" : @([self flag:@"still"]),
            @"reduce" : @([self flag:@"reduce"]),
            @"expressions" : @([self flag:@"expressions"]),
            @"gaze" : @([self flag:@"gaze"])
        }];
}
- (void)systemPreferences:(NSNotification *)n {
    [self applyPreferences];
}
- (void)selectOutfit:(NSMenuItem *)item {
    [self retireTouch:@"binding"];
    [self armDeadline];
    [self js:@"select" value:item.representedObject];
}
- (void)adoptChatBinding:(NSDictionary *)binding {
    if ([_binding isEqual:binding]) return;
    [self retireTouch:@"binding"];
    [_follower restoreBinding:binding];
    _binding = binding;
    _companion.binding = binding;
    _appearanceIdentity = nil;
    _manualWorkshop = NO;
    [_preferences removeObjectForKey:@"workshop_manual"];
    [_preferences removeObjectForKey:@"default_selection"];
    _outfits.sessionGeneration = ++_bindingGeneration;
    [_outfits bindCharacter:binding[@"character_id"]];
    _bindingArchived = NO;
    [self refreshAppearance];
    [self save];
}

- (NSArray<NSString *> *)preferenceKeys {
    return @[@"top", @"pass", @"position_locked", @"still", @"reduce", @"expressions", @"gaze", @"touch_feedback", @"natural_idle"];
}
- (void)setPreference:(NSString *)key enabled:(BOOL)enabled {
    if ([self flag:key] == enabled) return;
    _preferences[key] = @(enabled);
    if ([key isEqual:@"natural_idle"]) _idleStopped = NO;
    if ([key isEqual:@"position_locked"]) {
        if (_panel.hasDisplacedGesture) [self rememberPlacement];
        _panel.positionLocked = enabled;
    } else if ([key isEqual:@"top"]) _panel.level = enabled ? NSFloatingWindowLevel : NSNormalWindowLevel;
    else if ([key isEqual:@"pass"]) _panel.ignoresMouseEvents = enabled;
    else {
        if ([key isEqual:@"still"] || [key isEqual:@"touch_feedback"]) [self retireTouch:key];
        if (![key isEqual:@"touch_feedback"]) [self applyPreferences];
    }
    [self save];
}
- (void)adjustLayout:(NSString *)command width:(CGFloat)width {
    NSArray<NSScreen *> *screens = NSScreen.screens;
    NSDictionary *saved = _preferences[@"placement"];
    NSScreen *screen = _panel.screen ?: [self preferredScreen:[saved isKindOfClass:NSDictionary.class] ? saved[@"screen"] : nil];
    if (!screen) return;
    Pet::Anchor anchor = Pet::remember(rect(_panel.frame), rect(screen.visibleFrame));
    if ([command isEqual:@"move"]) {
        if (screens.count < 2) return;
        screen = screens[([screens indexOfObject:screen] + 1) % screens.count];
    } else if ([command isEqual:@"reset_layout"]) anchor = Pet::defaultPlacement;
    else anchor.width = width;
    [self place:anchor onScreen:screen];
    [self savePlacement];
}
- (void)menuAction:(NSMenuItem *)item {
    [self action:item.representedObject];
    [self updateStatus];
}
- (void)action:(NSString *)name {
    if ([name isEqual:@"chat"]) [self retireAmbient:@"chat"];
    if ([name isEqual:@"install_natural_idle"]) { [self installNaturalIdle]; return; }
    if ([name isEqual:@"proactive"]) { [_companion openSettings]; return; }
    if ([name hasPrefix:@"outfit/"]) { [self interruptCompanion]; [_outfits action:name]; [self configureWorkshop]; return; }
    if ([name isEqual:@"workshop_resume"]) {
        _idleStopped = NO;
        [self retireAmbient:@"resume"];
        [self retireTouch:@"resume"];
        if (_outfits.ownsPresentation) {
            if (![_outfits automaticScope]) return;
            [_outfits prepareAutomatic];
            [_follower setStaticTarget:nil scope:nil];
            _preferences[@"qiguang_automatic"] = @YES;
            _preferences[@"qiguang_automatic_outfit"] = _outfits.activeOutfit;
            [self save];
            [self pollWorkshop];
            return;
        }
        [_preferences removeObjectForKey:@"workshop_manual"];
        [self save];
        _manualWorkshop = NO;
        [self pollWorkshop];
        return;
    }
    if ([name hasPrefix:@"workshop/"]) {
        if ((_outfits && !_outfits.defaultPresented) || ![self canShow]) return;
        [self retireTouch:@"selection"];
        [self interruptCompanion];
        BOOL wasManual = _manualWorkshop;
        if (_follower) {
            _manualWorkshop = YES;
            [self configureWorkshop];
        }
        NSString *selection = [name substringFromIndex:9];
        if ([_workshop select:selection motionAllowed:([self canShow] && [self motionAllowed])]) {
            if (_follower && [_binding[@"conversation_id"] isKindOfClass:NSString.class]) {
                _preferences[@"workshop_manual"] = @{@"selection": selection, @"character": _binding[@"character_id"],
                                                      @"conversation": _binding[@"conversation_id"]};
                [self save];
            }
            [self reportWindow:@"workshop_selected"];
        } else {
            _manualWorkshop = wasManual;
            [self configureWorkshop];
        }
        return;
    }
    if ([name isEqual:@"perception_settings"] || [name isEqual:@"perception_pause"]) {
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{post(name,@{});});
        return;
    }
    if ([name isEqual:@"end_preview"] && _desktop) {
        notify_post([_desktop stringByAppendingString:@".close"].UTF8String);
        [self unpairDesktop];
        [self restoreInteraction:nil];
        return;
    }
    if ([name isEqual:@"end_preview"] && _desktop) {
        notify_post([_desktop stringByAppendingString:@".close"].UTF8String);
        [self unpairDesktop];
        [self restoreInteraction:nil];
        return;
    }
    if ([name isEqual:@"restore"]) {
        [self restoreInteraction:nil];
        return;
    }
    if ([name isEqual:@"quit"]) {
        [self quit:nil];
        return;
    }
    if ([name isEqual:@"close"]) {
        [_panel close];
        return;
    }
    if ([name isEqual:@"settings"]) {
        [self settings:nil];
        return;
    }
    if ([name isEqual:@"hide"]) {
        _hidden = YES;
        [_panel orderOut:nil];
        [self updateVisibility];
    } else if ([name isEqual:@"minimize"]) {
        [_panel miniaturize:nil];
    } else if ([name isEqual:@"chat"]) {
        [self interruptCompanion];
        if (!_chat) {
            __weak PetController *weak = self;
            _chat = [[QuickChat alloc] initWithBind:^(NSDictionary *body, ChatBindingCompletion done) {
                PetController *owner = weak;
                ChatBindingCompletion finish = ^(NSDictionary *result) {
                    if (result[@"binding"]) [owner adoptChatBinding:result[@"binding"]];
                    if (owner->_manualWorkshop)
                        [owner->_workshop select:owner->_preferences[@"workshop_manual"][@"selection"] motionAllowed:NO];
                    done(result);
                };
                if (owner->_follower) [owner->_follower bind:body completion:finish];
                else dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
                    NSDictionary *result = post(@"chat_bind", body);
                    dispatch_async(dispatch_get_main_queue(), ^{ finish(result ?: @{@"error":@"unavailable"}); });
                });
            }];
            _chat.bindingArchived = ^(NSDictionary *binding, BOOL archived) {
                PetController *owner = weak;
                if (owner && [owner->_binding isEqual:binding] && owner->_bindingArchived != archived) {
                    [owner retireTouch:@"archive"];
                    [owner interruptCompanion];
                    owner->_bindingArchived = archived;
                    [owner configureWorkshop];
                }
            };
            _chat.openCompanionSettings = ^{ [weak action:@"proactive"]; };
            _chat.validatedBinding = ^(NSDictionary *binding) { [weak adoptChatBinding:binding]; };
        }
        [_chat open];
    } else if ([name isEqual:@"external_chat"]) {
        NSString *app = [NSUserDefaults.standardUserDefaults stringForKey:@"petChatApp"];
        if (app)
            [NSWorkspace.sharedWorkspace
                openApplicationAtURL:[NSURL fileURLWithPath:app]
                       configuration:[NSWorkspaceOpenConfiguration configuration]
                   completionHandler:^(NSRunningApplication *client, NSError *error) {
                       dispatch_async(dispatch_get_main_queue(), ^{
                           evidence(
                               @{@"kind" : @"chat_handoff",
                                 @"opened" : @(client != nil && error == nil)});
                           if (error) {
                               NSAlert *alert = [NSAlert new];
                               alert.messageText = @"聊天窗口暂时无法打开";
                               alert.informativeText = @"请检查已配置的本机聊天应用。";
                               [alert beginSheetModalForWindow:self->_panel completionHandler:nil];
                           }
                       });
                   }];
    } else if ([name isEqual:@"larger"] || [name isEqual:@"smaller"]) {
        [self adjustLayout:@"width" width:_panel.frame.size.width * ([name isEqual:@"larger"] ? 1.2 : 1./1.2)];
    } else if ([name isEqual:@"move"] || [name isEqual:@"reset_layout"]) {
        [self adjustLayout:name width:0];
    } else if ([[self preferenceKeys] containsObject:name]) {
        [self setPreference:name enabled:![self flag:name]];
    } else if ([name isEqual:@"gesture"])
        [self requestTouch:nil];
    [self reportWindow:name];
    [self updateStatus];
}
- (void)closeKeyWindow:(id)sender {
    if (NSApp.keyWindow && NSApp.keyWindow != _panel)
        [NSApp.keyWindow performClose:sender];
    else if (_appearance.window.visible)
        [_appearance.window performClose:sender];
    else
        [_panel close];
}
- (void)restoreInteraction:(id)sender {
    if (_desktopUntil) return;
    if (_desktopUntil) return;
    _hidden = NO;
    [self setPreference:@"pass" enabled:NO];
    if (_panel.miniaturized)
        [_panel deminiaturize:nil];
    [NSApp unhide:nil];
    [_panel orderFrontRegardless];
    [self updateVisibility];
    if (_timedOut) {
        _timedOut = NO;
        _ready = NO;
        _showing = NO;
        _asset = @"loading";
        _surface = [Surface new];
        _surface.view.frame = _panel.contentView.bounds;
        _surface.view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [_panel.contentView addSubview:_surface.view positioned:NSWindowBelow relativeTo:_portrait];
        [self armDeadline];
    }
    [self reportWindow:@"restored"];
}
- (void)retireWeb {
    if (!_surface.web)
        return;
    NSNumber *floor = post(@"retire_window", @{@"generation" : @(_generation)});
    if ([floor isKindOfClass:NSNumber.class])
        _generation = MAX(_generation, floor.integerValue);
    [_surface show:NO];
}
- (void)armDeadline {
    [_deadline invalidate];
    if (!_surface.web || ![config[@"model_order"] count] || ![self canShow])
        return;
    __weak PetController *weak = self;
    _deadline = [NSTimer scheduledTimerWithTimeInterval:8
                                                repeats:NO
                                                  block:^(NSTimer *timer) {
                                                      PetController *s = weak;
                                                      if (!s || ![s canShow])
                                                          return;
                                                      s->_timedOut = YES;
                                                      s->_avatar = @"static";
                                                      s->_asset = @"timeout";
                                                      s->_portrait.hidden = NO;
                                                      [s retireWeb];
                                                      [s->_surface releaseWeb];
                                                      s->_showing = NO;
                                                      s->_ready = NO;
                                                      [s stage:@"frame_deadline"];
                                                      [s updateStatus];
                                                  }];
    [NSRunLoop.mainRunLoop addTimer:_deadline forMode:NSRunLoopCommonModes];
}
- (BOOL)canShow {
    return !_hidden && !_sleeping && !NSApp.hidden && !_panel.miniaturized && _panel.visible &&
           (_panel.occlusionState & NSWindowOcclusionStateVisible);
}
- (void)updateVisibility {
    if (![self canShow]) { [self retireTouch:@"visibility"]; [self interruptCompanion]; }
    [_outfits visibilityChanged:[self canShow]];
    [self configureWorkshop];
    if (![self canShow])
        [_workshop cancelMotion];
    if (!_surface)
        return;
    if (!_ready && _surface.web) {
        if (![self canShow]) {
            [_deadline invalidate];
            _deadline = nil;
        } else if (!_deadline.valid && !_timedOut)
            [self armDeadline];
        return;
    }
    BOOL now = [self canShow] && !_timedOut;
    if (now == _showing)
        return;
    _showing = now;
    if (now && _surface.web) {
        NSString *script = [NSString stringWithFormat:@"window.avatarVisibility?.(true,%g,%ld)",
                                                      _panel.backingScaleFactor, (long)_generation];
        [_surface.web evaluateJavaScript:script completionHandler:nil];
    } else if (_surface.web)
        [self retireWeb];
    else
        [_surface show:now];
    if (now) {
        if (![config[@"model_order"] count])
            _avatar = @"static";
        _surface.web.hidden = NO;
        [self armDeadline];
    } else {
        [_deadline invalidate];
        _avatar = @"suspended";
    }
}
- (void)received:(NSNotification *)n {
    NSDictionary *r = n.object;
    NSString *kind = r[@"kind"];
#ifdef PET_INSTRUMENTATION
    if ([kind isEqual:@"pet_touch"] && [@[@"failed", @"cancelled"] containsObject:r[@"event"][@"phase"]])
        _testAfterTouch = nil;
    if ([kind isEqual:@"pet_touch"] && _testAfterTouch && [r[@"event"][@"phase"] isEqual:@"visible"]) {
        NSString *action = _testAfterTouch;
        _testAfterTouch = nil;
        dispatch_async(dispatch_get_main_queue(), ^{ [self action:action]; });
    }
#endif
    if ([kind isEqual:@"pet_ready"]) {
        _ready = YES;
        _timedOut = NO;
        _showing = NO;
        _surface.web.hidden = NO;
        _asset = [r[@"has_model"] boolValue] ? @"loading" : (_hasPortrait ? @"loaded" : @"missing");
        _avatar = @"static";
        [self applyPreferences];
        [self updateVisibility];
    } else if ([kind isEqual:@"receipt"] && [r[@"command_id"] hasPrefix:@"bind-"] &&
               [r[@"status"] isEqual:@"accepted"]) {
        [self retireTouch:@"generation"];
        _generation = [r[@"presentation_generation"] integerValue];
        _asset = @"loading";
        [self armDeadline];
    } else if ([kind isEqual:@"binding"]) {
        if (r[@"generation"] && [r[@"generation"] integerValue] < _generation)
            return;
        [_deadline invalidate];
        BOOL ok = [r[@"status"] isEqual:@"completed"] && !_timedOut;
        BOOL hasPrevious = [r[@"has_model"] boolValue] && !_timedOut;
        _liveOutfit = [r[@"outfit"] isKindOfClass:NSString.class] ? r[@"outfit"] : nil;
        _avatar = ok || hasPrevious ? @"ready" : @"static";
        _asset = ok ? @"loaded" : r[@"status"];
        _portrait.hidden = ok || hasPrevious;
    } else if ([kind isEqual:@"metal_frame"]) {
        _generation = [r[@"generation"] integerValue];
        _avatar = @"ready";
        _asset = @"loaded";
        _portrait.hidden = YES;
    } else if ([kind isEqual:@"suspended"] && !_timedOut && !_showing) {
        _avatar = @"suspended";
        if ([config[@"model_order"] count])
            _asset = @"released";
    } else if ([kind isEqual:@"web_process_exit"]) {
        _ready = NO;
        _showing = NO;
        _portrait.hidden = NO;
        [self armDeadline];
    }
    [self updateStatus];
}
- (void)sleep:(NSNotification *)n {
    _sleeping = YES;
    [self updateVisibility];
    [self reportWindow:@"system_sleep"];
}
- (void)wake:(NSNotification *)n {
    _sleeping = NO;
    [self restorePlacement];
    [self updateVisibility];
    [self reportWindow:@"system_wake"];
}
- (void)space:(NSNotification *)n {
    [self updateVisibility];
    [self reportWindow:@"space_changed"];
}
- (void)windowDidChangeOcclusionState:(NSNotification *)n {
    if (n.object == _panel)
        [self updateVisibility];
}
- (void)windowDidMiniaturize:(NSNotification *)n {
    [self updateVisibility];
    [self reportWindow:@"miniaturized"];
}
- (void)windowDidDeminiaturize:(NSNotification *)n {
    [self updateVisibility];
}
- (void)applicationDidHide:(NSNotification *)n {
    [self updateVisibility];
}
- (void)applicationDidUnhide:(NSNotification *)n {
    [self updateVisibility];
}
- (void)windowWillClose:(NSNotification *)note {
    if (note.object == _panel) {
        _hidden = YES;
        [self updateVisibility];
        [self reportWindow:@"closed"];
    }
}
- (BOOL)windowShouldClose:(NSWindow *)sender {
    if (sender == _panel) {
        [self action:@"hide"];
        return NO;
    }
    return YES;
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)a hasVisibleWindows:(BOOL)visible {
    [self restoreInteraction:nil];
    return YES;
}
- (void)quit:(id)sender {
    evidence(@{@"kind" : @"quit_requested"});
    [NSApp terminate:nil];
}
- (void)applicationWillTerminate:(NSNotification *)n {
    [self unpairDesktop];
    [self unpairDesktop];
    _finishing = YES;
    [self retireAmbient:@"exit"];
    [_settings close];
    _settings = nil;
    [_touch finish];
    [_workshop cancelMotion];
    [_chat stop];
    @autoreleasepool {
        [_appearance.window close];
        _thumbnailCache = nil;
    }
    [_followTimer invalidate];
    [_companion finish];
    [_follower finish];
    [_outfits finish];
    if (_blinkRevision) { _blinkFrames = nil; [self reportWindow:@"ambient_shutdown"]; }
    if (_outfits && [config[@"probe"] boolValue]) evidence(@{@"kind":@"outfit_cleanup", @"state":[_outfits metrics]});
    [_timer invalidate];
    [_deadline invalidate];
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue])
        evidence(@{@"kind": @"workshop_shutdown", @"appearance_resources":[self appearanceResources], @"timer_count": @(_followTimer.valid + _timer.valid + _deadline.valid + [_chat timerActive]),
                   @"snapshot": [_workshop drainTrace] ?: @{}, @"poll": [_follower pollMetrics] ?: @{},
                   @"proactive": [_companion metrics] ?: @{}});
#endif
    if (_hotkey)
        UnregisterEventHotKey(_hotkey);
    if (_restoreKeyMonitor)
        [NSEvent removeMonitor:_restoreKeyMonitor];
}
- (void)settings:(id)sender {
    if (!_settings) {
        _settings = [[PetSettingsWindow alloc] initWithPerception:[config[@"perception_preview"] boolValue]
                                                       appearance:_outfits != nil];
        __weak PetController *weak = self;
        _settings.perform = ^(NSString *key, NSNumber *value) {
            PetController *owner = weak;
            if ([[owner preferenceKeys] containsObject:key]) [owner setPreference:key enabled:value.boolValue];
            else if ([key isEqual:@"width"]) [owner adjustLayout:key width:value.doubleValue];
            else if ([key isEqual:@"refresh"]) { [owner updateStatus]; return; }
            else if ([key isEqual:@"appearance"]) [owner openAppearance];
            else if (![key isEqual:@"workshop_resume"] || [owner canResume]) [owner action:key];
            [owner updateStatus];
        };
        NSScreen *screen = _panel.screen ?: NSScreen.mainScreen;
        NSRect work = screen.visibleFrame, pet = _panel.frame, frame = _settings.frame;
        CGFloat x = NSMinX(pet) - frame.size.width - 12;
        if (x < NSMinX(work)) x = NSMaxX(pet) + 12;
        frame.size.height = MIN(frame.size.height, work.size.height);
        x = MAX(NSMinX(work), MIN(x, NSMaxX(work) - frame.size.width));
        frame.origin = NSMakePoint(x, NSMidY(work) - frame.size.height/2);
        [_settings setFrame:[_settings constrainFrameRect:frame toScreen:screen] display:NO];
    }
    [_settings makeKeyAndOrderFront:nil];
    [self updateStatus];
    [NSApp activateIgnoringOtherApps:YES];
}
- (NSString *)perceptionLabel {
    NSDictionary *summary = _health[@"perception"];
    if (!summary) return @"连接受限";
    NSDictionary *states = @{@"active":@"采集中", @"sensitive_context_suppressed":@"敏感范围已抑制",
        @"permission_denied":@"系统权限拒绝", @"provider_unavailable":@"采集方不可用",
        @"degraded":@"连接受限", @"starting":@"检查中", @"suspended":@"会话暂停",
        @"paused":@"已暂停", @"revoked":@"已撤权", @"expired":@"已到期", @"off":@"关闭"};
    NSMutableArray *parts = [NSMutableArray new];
    for (NSString *key in @[@"active",@"permission_denied",@"sensitive_context_suppressed",@"provider_unavailable",@"degraded",
                              @"starting",@"suspended",@"paused",@"revoked",@"expired"])
        if ([summary.allValues containsObject:key]) [parts addObject:states[key]];
    return parts.count ? [parts componentsJoinedByString:@" / "] : @"关闭";
}
- (void)updateStatus {
    if ([config[@"perception_preview"] boolValue]) {
        NSString *label = [self perceptionLabel];
        _tray.length = NSVariableStatusItemLength;
        _tray.button.title = [@" 感知·" stringByAppendingString:label];
        _tray.button.imagePosition = NSImageLeft;
    }
    if (!_settings.visible) return;
    NSMutableDictionary *flags = [NSMutableDictionary new];
    for (NSString *key in [self preferenceKeys]) flags[key] = @([self flag:key]);
    BOOL live = [self gazeAvailable];
    NSString *name = live ? (_liveOutfit ?: @"Live2D") : (_outfits.appearanceLabel ?: config[@"appearance"]);
    BOOL automatic = [self automaticPresentation];
    NSString *status = [NSString stringWithFormat:@"当前形象　%@\n表现模式　%@\nHost  %@　·　Core  %@\nRenderer  %@　·　角色  %@　·　资源  %@",
        name ?: @"未知", automatic ? @"自动" : @"手动", _health[@"host"] ?: @"unavailable", _health[@"core"] ?: @"unavailable",
        [_asset isEqual:@"timeout"] ? @"Web · 静态降级" : (_surface.web ? (_ready ? @"Web · online" : @"Web · loading") : @"Metal"),
        _avatar, _asset];
    if ([config[@"perception_preview"] boolValue]) status = [status stringByAppendingFormat:@"\n感知  %@", [self perceptionLabel]];
    NSString *motion = [NSString stringWithFormat:@"系统减少动态　%@（只读）\n有效动态状态　%@%@",
        [self systemReducedMotion] ? @"开" : @"关", [self flag:@"still"] ? @"动作已暂停" :
        ([self motionAllowed] ? @"允许动态" : @"已减少动态"), live ? @"" : @"\n注视需要已就绪的 Live2D 模型"];
    if (_ambient) motion = [motion stringByAppendingFormat:@"\n自然待机　%@", _blinkDiagnostic ?: @"等候资源检查"];
    [_settings displayFlags:flags size:_panel.frame.size screen:_panel.screen.localizedName ?: @"暂无显示器"
                   canMove:NSScreen.screens.count > 1 gaze:live expressions:(_follower || live) resume:[self canResume]
                    motion:motion status:status saveFailed:_saveFailed];
}
- (void)poll:(NSTimer *)timer {
    // Failure, lost binding or child exit must leave the old pet usable.
    if (_desktopUntil && NSProcessInfo.processInfo.systemUptime > _desktopUntil) {
        _desktopUntil = 0;
        _hidden = NO;
        [_panel orderFrontRegardless];
        [self updateVisibility];
    }
    // Failure, lost binding or child exit must leave the old pet usable.
    if (_desktopUntil && NSProcessInfo.processInfo.systemUptime > _desktopUntil) {
        _desktopUntil = 0;
        _desktopConfirmed = NO;
        _hidden = NO;
        [_panel orderFrontRegardless];
        [self updateVisibility];
        [self reportWindow:@"metal_fallback"];
    }
    if (_polling)
        return;
    _polling = YES;
    NSDictionary *watch = [_outfits expressionWatch];
    NSDictionary *scope = [_outfits observation];
    if (!_appearance.window && (![config[@"outfit_core_configured"] boolValue] ||
                                [scope[@"character_id"] isEqual:@"local-avatar"])) scope = nil;
    NSMutableDictionary *fields = [NSMutableDictionary new];
    if (_ambient && ([self flag:@"natural_idle"] || _settings.visible)) fields[@"natural_idle_status"] = @YES;
    if (watch) fields[@"expression_scope"] = watch;
    NSString *observingOwner = _appearanceOwner;
    if (scope) {
        if (_appearance.window && _binding.count && (!_appearanceIdentity || nowMs() >= _nextIdentityRead)) {
            fields[@"identity"] = _binding ?: @{};
            _nextIdentityRead = nowMs() + 5000;
        }
        fields[@"appearance_scope"] = @{@"character_id":scope[@"character_id"], @"window_session":scope[@"session"],
                                        @"selection_id":scope[@"active"][@"ticket"][@"selection_id"] ?: NSNull.null};
    }
    if (_appearance.window) fields[@"check_packages"] = @YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSDictionary *r = post(@"pet_control", fields);
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_polling = NO;
            if (self->_finishing) return;
            if (observingOwner == self->_appearanceOwner || [observingOwner isEqual:self->_appearanceOwner] || self->_outfits.reconciling) {
                if (self->_appearance.window && [observingOwner isEqual:self->_appearanceOwner]) {
                    self->_defaultDisk = r[@"default_disk"];
                    [self observeImport:r[@"import_task"]];
                }
                if (r[@"appearance"][@"identity"] && [scope isEqual:[self->_outfits observation]])
                    self->_appearanceIdentity = r[@"appearance"][@"identity"];
                [self->_outfits observed:r[@"appearance"] forScope:scope];
            }
            [self->_outfits checkedWatch:watch reply:r[@"expression_scope"]];
            self->_health = r[@"health"] ?: @{};
            [self observeBlink:r[@"natural_idle_revision"]];
            if (self->_touch.active && ![self touchScope]) [self retireTouch:@"scope"];
            NSNumber *pid = self->_health[@"core_pid"];
            if (![pid isKindOfClass:NSNumber.class]) [self->_outfits stopMotion];
            if ([pid isKindOfClass:NSNumber.class]) {
                if (![self->_lastCorePID isEqual:pid] || self->_outfits.awaitingCore) {
                    if (self->_lastCorePID && ![self->_lastCorePID isEqual:pid]) {
                        [self->_chat coreRestarted];
                        [self interruptCompanion];
                    }
                    if (self->_outfits.awaitingCore) [self->_outfits restore];
                }
                self->_lastCorePID = pid;
            }
            [self updateStatus];
            [self refreshAppearance];
#ifdef PET_INSTRUMENTATION
            if ([config[@"probe"] boolValue] && [r[@"action"] isKindOfClass:NSDictionary.class]) {
                NSDictionary *command = r[@"action"];
                if (command[@"ambient_at"]) {
                    NSString *action = command[@"action"];
                    [self->_ambient atPhase:[command[@"ambient_at"] unsignedIntegerValue] once:^(dispatch_block_t replay) {
                        if ([action isEqual:@"stall_clock"]) [NSThread sleepForTimeInterval:.19];
                        else if ([action isEqual:@"system_reduce"]) {
                            self->_testReduced = @YES; [self systemPreferences:nil];
                        } else if ([action isEqual:@"signal"]) {
                            // Let the harness release a real external event.
                        } else [self action:action];
                        NSUInteger before = self->_outfits.portraitDraws;
                        if ([command[@"replay_retired"] boolValue]) replay();
                        evidence(@{@"kind":@"ambient_interleave", @"action":action, @"phase":command[@"ambient_at"],
                                   @"stale_draws":@(self->_outfits.portraitDraws-before)});
                    }];
                } else if ([command[@"proactive"] isKindOfClass:NSString.class]) {
                    if ([command[@"proactive"] isEqual:@"open"]) {
                        [self menuNeedsUpdate:self->_menu];
                        NSInteger index = [self->_menu indexOfItemWithTitle:@"主动陪伴…"];
                        if (index >= 0) [self->_menu performActionForItemAtIndex:index];
                    } else {
                        NSMutableDictionary *item = [command mutableCopy];
                        item[@"action"] = command[@"proactive"];
                        [self->_companion probe:item];
                    }
                } else if (!command[@"chat"] && [command[@"manager"] isKindOfClass:NSString.class]) {
                    self->_outfits.testRepairSample = command[@"sample"];
                    self->_outfits.testLateDraw = [command[@"late_draw"] boolValue];
                    if (command[@"bind_during_picker"]) {
                        __weak PetController *weak = self;
                        self->_outfits.testPickerReturn = ^{
                            NSDictionary *r = post(@"chat_bind",command[@"bind_during_picker"]);
                            if (r[@"binding"]) [weak adoptChatBinding:r[@"binding"]];
                        };
                    }
                    NSString *action = command[@"manager"];
                    if ([action isEqual:@"open"]) [self openAppearance];
                    else if ([action isEqual:@"close"]) [self->_appearance.window performClose:nil];
                    else [self->_appearance press:action];
                    [self reportWindow:@"appearance_action"];
                } else if (command[@"touch_then"]) {
                    self->_testAfterTouch = command[@"touch_then"];
                    [self requestTouch:nil];
                    if (!self->_touch.active) self->_testAfterTouch = nil;
                } else if (command[@"touch_draw"]) {
                    self->_touch.drawFixture = command[@"touch_draw"];
                    [self requestTouch:nil];
                } else if (command[@"test_reduced"]) {
                    self->_testReduced = command[@"test_reduced"];
                    [self systemPreferences:nil];
                    [self reportWindow:@"fixture_preferences"];
                } else if (command[@"next_expression_draw"]) {
                    self->_outfits.testExpressionDraw = command[@"next_expression_draw"];
                    [self reportWindow:@"draw_fixture"];
                } else if ([command[@"expression_sequence"] isKindOfClass:NSArray.class]) {
                    for (NSString *code in command[@"expression_sequence"])
                        [self->_outfits action:[@"outfit/expression/" stringByAppendingString:code]];
                    [self reportWindow:@"expression_sequence"];
                } else if ([command[@"static_menu"] isKindOfClass:NSString.class]) {
                    self->_outfits.testExpressionDraw = command[@"expression_draw"];
                    self->_outfits.testRepairSample = command[@"repair_sample"];
                    self->_outfits.testStopRoute = command[@"stop_route"];
                    self->_outfits.testStopIndex = command[@"stop_index"];
                    [self menuNeedsUpdate:self->_menu];
                    NSMenu *sub = [self->_menu itemWithTitle:@"栖光外观"].submenu;
                    NSString *requested = command[@"static_menu"];
                    NSArray *parts = [requested componentsSeparatedByString:@"/"];
                    NSString *outfit = self->_outfits.activeOutfit;
                    if (outfit && [requested hasPrefix:@"outfit/expression/"] && parts.count == 3)
                        requested = [NSString stringWithFormat:@"outfit/expression/%@/%@", outfit, parts.lastObject];
                    else if (outfit && ([@[@"outfit/neutral", @"outfit/expression-install"] containsObject:requested]))
                        requested = [requested stringByAppendingPathComponent:outfit];
                    NSInteger index = [sub indexOfItemWithRepresentedObject:requested];
                    if (sub && index >= 0) [sub performActionForItemAtIndex:index];
                } else if ([command[@"chat"] isEqual:@"open"]) {
                    [self menuNeedsUpdate:self->_menu];
                    [self->_menu performActionForItemAtIndex:[self->_menu indexOfItemWithTitle:@"快捷聊天…"]];
                } else [self->_chat probe:command];
            }
#endif
            if ([r[@"action"] isEqual:@"local_chat"]) [self action:@"chat"];
            NSString *action = r[@"action"];
            if ([config[@"probe"] boolValue] && [action isKindOfClass:NSString.class])
                [self probe:action];
            if ([r[@"sample"] boolValue])
                [self sample];
        });
    });
}
- (void)sample {
    if (_sampling)
        return;
#ifdef PET_INSTRUMENTATION
    if (_surface.web) {
        // Test build only. Attribute WebKit service RSS to this view, even while other apps run.
        NSMutableDictionary *pids = [NSMutableDictionary new];
        for (NSString *service in @[ @"web", @"gpu", @"network" ]) {
            SEL selector = NSSelectorFromString([NSString stringWithFormat:@"_%@ProcessIdentifier", service]);
            if ([_surface.web respondsToSelector:selector]) {
                pid_t pid = ((pid_t (*)(id, SEL))objc_msgSend)(_surface.web, selector);
                if (pid > 0)
                    pids[service] = @(pid);
            }
        }
        evidence(@{@"kind" : @"webkit_processes", @"services" : pids});
    }
#endif
    if (_surface.metal) {
        [_surface.metal sample];
        return;
    }
    if (!_showing) {
        evidence(@{
            @"kind" : @"sampling",
            @"visible" : @NO,
            @"generation" : @(_generation),
            @"native_hidden" : @YES
        });
        return;
    }
    _sampling = YES;
    [_surface.web evaluateJavaScript:@"window.petMetrics?.()"
                   completionHandler:^(id r, NSError *e) {
                       self->_sampling = NO;
                       if ([r isKindOfClass:NSDictionary.class])
                           evidence(r);
                   }];
}
- (void)probe:(NSString *)action {
    if ([action hasPrefix:@"select/"])
        [self js:@"select" value:[action substringFromIndex:7]];
    else if ([action isEqual:@"burst"])
        [self js:@"test_burst" value:nil];
    else if ([action isEqual:@"detach_web"]) {
        [self armDeadline];
        [_surface.web removeFromSuperview];
        [self js:@"select" value:config[@"model_order"][0]];
    } else if ([action isEqual:@"reattach_web"]) {
        if (_surface.web) {
            _surface.web.frame = _panel.contentView.bounds;
            [_panel.contentView addSubview:_surface.web positioned:NSWindowBelow relativeTo:_portrait];
            [self retireWeb];
            _showing = NO;
        }
        [self restoreInteraction:nil];
    } else if ([action isEqual:@"stall"])
        [self js:@"test_stall" value:nil];
    else if ([action isEqual:@"close"])
        [_panel close];
    else if ([action isEqual:@"inspect"])
        [self reportWindow:@"inspect"];
#ifdef PET_INSTRUMENTATION
    else if ([action isEqual:@"inspect_workshop_trace"]) {
        NSMutableDictionary *snapshot = [[_workshop drainTrace] mutableCopy] ?: [NSMutableDictionary new];
        snapshot[@"poll"] = [_follower pollMetrics];
        NSUInteger panels = 0;
        for (NSWindow *window in NSApp.windows)
            if ([window isKindOfClass:PetPanel.class]) ++panels;
        snapshot[@"pet_panels"] = @(panels);
        snapshot[@"follow_timer"] = @(_followTimer.valid);
        evidence(@{@"kind": @"workshop_trace", @"snapshot": snapshot ?: @{}});
    } else if ([action isEqual:@"inspect_workshop_menu"]) {
        [self menuNeedsUpdate:_menu];
        NSMutableDictionary *items = [NSMutableDictionary new];
        for (NSString *group in @[@"角色动作", @"角色表情"]) {
            NSMenu *submenu = [_menu itemWithTitle:group].submenu;
            if (!submenu)
                continue;
            NSMutableDictionary *enabled = [NSMutableDictionary new];
            for (NSMenuItem *item in submenu.itemArray)
                enabled[item.title] = @(item.enabled);
            items[group] = enabled;
        }
        evidence(@{@"kind": @"workshop_menu", @"items": items});
    } else if ([action isEqual:@"notify_sleep"] || [action isEqual:@"notify_wake"]) {
        NSString *name = [action isEqual:@"notify_sleep"] ? NSWorkspaceWillSleepNotification : NSWorkspaceDidWakeNotification;
        [NSWorkspace.sharedWorkspace.notificationCenter postNotificationName:name object:nil];
    }
#endif
    else
        [self action:action];
}
@end
id<NSApplicationDelegate> petDelegate(void) { return [PetController new]; }
