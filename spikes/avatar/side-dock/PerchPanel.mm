#import "DockRuntimeServices.h"
#import "DockSound.h"
#import "DockFeed.h"
#import "DockHaptics.h"
#import "DockHotKey.h"
#import "DockProactiveService.h"
#import "DockWhisperPanel.h"
#import <QuartzCore/QuartzCore.h>
#import "DockChatView.h"
#import "PerchPanel.h"
#import "PerchView.h"
#import "PerchGeometry.h"

static NSRect safeArea(NSScreen *screen) {
    NSEdgeInsets insets = NSEdgeInsetsZero;
    if (@available(macOS 12.0, *)) insets = screen.safeAreaInsets;
    return perch::safeFrame(screen.frame, screen.visibleFrame, insets);
}

@interface PerchPanel () <NSDraggingDestination>
@end

@implementation PerchPanel {
    DockRuntimeServices *_services;
    id<DockAudioOutput> _audio;
    NSInteger _scene, _volume, _favorite;
    BOOL _autoSound, _automatic, _chime;
    NSInteger _limit, _focusDuration;
    NSDate *_focusDeadline;
    NSTimer *_focusTimer;
    DockWhisperItem *_completion;
    BOOL _outsidePress;
    PerchView *_perch;
    NSTimer *_transition, *_discard;
    DockHotKey *_hotKey;
    id<DockChatService> _service;
    id<DockProactiveService> _proactive;
    DockWhisperPanel *_pill, *_fading;
    DockWhisperItem *_item, *_fadingItem;
    DockWhisperReceipt _fadeReceipt;
    NSUInteger _proactiveGeneration;
    NSTimer *_expiry;
    CFTimeInterval _deadline, _remaining;
    BOOL _openingMemory;
    BOOL _locked, _screenAsleep, _systemAsleep, _inactive;
    NSRect _restFrame, _openFrame;
    id _globalMonitor, _buttonMonitor, _localMonitor;
    NSUserDefaults *_preferences;
    BOOL _pressed, _dragging, _sleeping, _accepting, _focusOnOpen;
    NSPoint _pressPoint;
    NSRect _frameCache, _visibleCache;
    CGFloat _ratio;
    CGFloat _grabY, _extension, _targetLift;
    NSPoint _lastPointer;
    NSTimer *_motion, *_tracking, *_proximity;
    NSPoint _lastFarPoint;
    CFTimeInterval _lastFarMove;
    NSNumber *_screenID;
}

- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences
                       services:(DockRuntimeServices *)services {
    if (!services || !(self = [self initWithPerch:view preferences:preferences])) return nil;
    _services = services;
    [self connectChat:services.chat];
    [self connectProactive:services.proactive];
    return self;
}

- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences {
    if (!(self = [super initWithContentRect:view.bounds
                                 styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                                   backing:NSBackingStoreBuffered defer:NO])) return nil;
    self.opaque = NO;
    self.backgroundColor = NSColor.clearColor;
    self.hasShadow = NO;
    self.level = NSFloatingWindowLevel;
    self.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                              NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.hidesOnDeactivate = NO;
    self.movable = NO;
    self.releasedWhenClosed = NO;
    self.acceptsMouseMovedEvents = YES;
    self.ignoresMouseEvents = YES;
    self.contentView = _perch = view;
    _preferences = preferences;
    _audio = [DockSound new];
    _favorite = std::clamp<NSInteger>([preferences integerForKey:@"scene"],1,3);
    _volume = std::clamp<NSInteger>([preferences integerForKey:@"volume"],0,2);
    _autoSound = [preferences boolForKey:@"focusSound"];
    _chime = [preferences boolForKey:@"focusChime"];
    _haptics = [DockHaptics new];
    _haptics.enabled = ![preferences objectForKey:@"haptics"] || [preferences boolForKey:@"haptics"];
    _perch.auraEnabled = ![preferences objectForKey:@"moodAura"] || [preferences boolForKey:@"moodAura"];
    _perch.dockSide = [preferences integerForKey:@"dockSide"] == PerchLeft ? PerchLeft : PerchRight;
    NSNumber *saved = [preferences objectForKey:@"yRatio"];
    _ratio = [saved isKindOfClass:NSNumber.class] && std::isfinite(saved.doubleValue)
        ? std::clamp(saved.doubleValue, 0., 1.) : .5;
    NSInteger mode = [preferences objectForKey:@"appearance"] ? [preferences integerForKey:@"appearance"] : PerchDark;
    _perch.materialMode = mode >= PerchFollowSystem && mode <= PerchLight ? (PerchAppearance)mode : PerchDark;
    return self;
}

- (BOOL)canBecomeKeyWindow { return _expanded; }
- (BOOL)canBecomeMainWindow { return NO; }

- (void)connectChat:(id<DockChatService>)service {
    _service = service;
    if ([service respondsToSelector:@selector(replyTo:attachments:update:)]) {
        _perch.feedTarget = self;
        [_perch registerForDraggedTypes:DockFeedTypes()];
    }
    [self syncSuppression];
    __weak PerchPanel *weak = self;
    self.onExpandRequested = ^(PerchDockAnchor anchor) {
        [weak expandFrom:anchor];
    };
}

- (void)sound:(NSInteger)scene chime:(BOOL)chime {
    if (![_audio play:scene volume:_volume chime:chime]) scene = 0;
    _scene = scene;
    if (scene) {
        _favorite = scene;
        [_preferences setInteger:scene forKey:@"scene"];
    }
    _perch.soundName = scene ? @[@"静夜细雨",@"轻风拂林",@"暖炉余温"][scene-1] : nil;
}
- (void)soundChoice:(NSMenuItem *)item {
    if (item.tag==7) {
        _autoSound = !_autoSound;
        [_preferences setBool:_autoSound forKey:@"focusSound"];
        if (_automatic && !_autoSound) { _automatic = NO; [self sound:0 chime:NO]; }
    } else if (item.tag==8) {
        _chime = !_chime;
        [_preferences setBool:_chime forKey:@"focusChime"];
    } else if (item.tag>=4) {
        _volume = item.tag-4;
        [_preferences setInteger:_volume forKey:@"volume"];
        if (_scene) [self sound:_scene chime:NO];
    } else {
        _automatic = NO;
        [self sound:item.tag chime:NO];
    }
}
- (NSMenu *)soundMenu {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"伴随白噪"];
    NSArray *names = @[@"静音 / 停止",@"静夜细雨",@"轻风拂林",@"暖炉余温",@"轻",@"中",@"柔",@"专注时自动伴随",@"专注完成星铃"];
    for (NSInteger i=0;i<9;++i) {
        if (i==4 || i==7) [menu addItem:NSMenuItem.separatorItem];
        NSMenuItem *item = [menu addItemWithTitle:names[i] action:@selector(soundChoice:) keyEquivalent:@""];
        item.target = self;
        item.tag = i;
        item.state = (i==_scene || i==4+_volume || (i==7 && _autoSound) || (i==8 && _chime))
            ? NSControlStateValueOn : NSControlStateValueOff;
    }
    return menu;
}
- (void)startFocus:(NSInteger)seconds {
    if (seconds <= 0) return;
    if (_autoSound && !_scene) {
        [self sound:_favorite chime:NO];
        _automatic = _scene != 0;
    }
    _focusDuration = seconds;
    _focusDeadline = [NSDate dateWithTimeIntervalSinceNow:seconds];
    [self dismiss:DockWhisperSuppressed];
    [self finishFade];
    [self syncSuppression];
    [_haptics play:NSHapticFeedbackPatternLevelChange];
    if (_focusChanged) _focusChanged(YES, NO);
    [self refreshFocus];
}

- (void)endFocus { [self finishFocus:NO]; }

- (void)finishFocus:(BOOL)completed {
    if (_focusDeadline && _focusChanged) _focusChanged(NO, completed);
    if (_automatic) { _automatic = NO; [self sound:0 chime:NO]; }
    [_focusTimer invalidate];
    _focusTimer = nil;
    _focusDeadline = nil;
    _focusDuration = 0;
    [_perch focusRemaining:0 total:0 hover:NO];
    _perch.chat.focusSeconds = 0;
    [self syncSuppression];
}

- (void)refreshFocus {
    [_focusTimer invalidate];
    _focusTimer = nil;
    if (!_focusDeadline || _sleeping) return;
    NSTimeInterval left = _focusDeadline.timeIntervalSinceNow;
    if (left <= 0) {
        NSString *span = _focusDuration < 60 ? [NSString stringWithFormat:@"%ld 秒",_focusDuration]
            : [NSString stringWithFormat:@"%ld 分钟",_focusDuration/60];
        [self finishFocus:YES];
        if (_chime) [self sound:_scene chime:YES];
        _completion = [[DockWhisperItem alloc] initWithText:[span stringByAppendingString:@"专注完成，要不要起身喝口水？"] memory:nil];
        [self showWhisper:_completion];
        [_perch celebrateFocus];
        [_haptics play:NSHapticFeedbackPatternLevelChange];
        return;
    }
    NSInteger seconds = ceil(left);
    [_perch focusRemaining:seconds total:_focusDuration hover:_hovering && !_expanded];
    if (_expanded) _perch.chat.focusSeconds = seconds;
    // Align the next wakeup with the deadline, even after a delayed tick or wake.
    BOOL precise = _expanded || _hovering || _focusDuration < 60;
    NSTimeInterval delay = precise ? left-(seconds-1) : MIN(25.,left);
    __weak PerchPanel *weak = self;
    _focusTimer = [NSTimer timerWithTimeInterval:MAX(.005,delay) repeats:NO block:^(NSTimer *) {
        [weak refreshFocus];
    }];
    [NSRunLoop.mainRunLoop addTimer:_focusTimer forMode:NSRunLoopCommonModes];
}

- (void)focusChoice:(NSMenuItem *)item {
    if (item.tag) [self startFocus:item.tag];
    else [self endFocus];
}

- (void)toggleHaptics:(id)sender {
    _haptics.enabled = !_haptics.enabled;
    [_preferences setBool:_haptics.enabled forKey:@"haptics"];
}

- (void)syncSuppression {
    _proactive.suppressed = _perch.chat.ephemeral || _focusDeadline || _perch.feeding || _sleeping || _expanded || _transition || _item || _fading || !_service;
}

- (void)retireProactive:(BOOL)invalidate {
    id<DockProactiveService> origin = _proactive;
    ++_proactiveGeneration;
    _proactive = nil;
    origin.deliver = nil;
    origin.revoked = nil;
    [self dismiss:DockWhisperSuppressed];
    _fadeReceipt = DockWhisperSuppressed;
    [self finishFade];
    [_perch.chat revokeAccess];
    if (invalidate) [origin invalidate];
}

- (void)connectProactive:(id<DockProactiveService>)service {
    if (_proactive) [self retireProactive:YES];
    _proactive = service;
    NSUInteger generation = ++_proactiveGeneration;
    __weak PerchPanel *weak = self;
    __weak id<DockProactiveService> source = service;
    service.revoked = ^{
        PerchPanel *panel = weak;
        if (panel && panel->_proactiveGeneration == generation && panel->_proactive == source)
            [panel retireProactive:NO];
    };
    service.deliver = ^(DockWhisperItem *item) {
        id<DockProactiveService> origin = source;
        if (![item claimFrom:origin generation:generation]) return;
        PerchPanel *panel = weak;
        if (!panel || panel->_proactiveGeneration != generation || panel->_proactive != origin) {
            [item settle:DockWhisperSuppressed];
            return;
        }
        [panel showWhisper:item];
    };
    id until = [_preferences objectForKey:@"mutedUntil"];
    service.mutedUntil = [until isKindOfClass:NSDate.class] ? until : nil;
    [self syncSuppression];
    service.demoEnabled = [_preferences boolForKey:@"demoEnabled"];
}

- (void)updateCountdown:(BOOL)paused {
    if (paused && _expiry) {
        _remaining = MAX(2.5, _deadline - CACurrentMediaTime());
        [_expiry invalidate];
        _expiry = nil;
    } else if (!paused && !_expiry && _item) {
        _deadline = CACurrentMediaTime() + _remaining;
        __weak PerchPanel *weak = self;
        _expiry = [NSTimer scheduledTimerWithTimeInterval:_remaining repeats:NO block:^(NSTimer *) {
            [weak dismiss:DockWhisperTimedOut];
        }];
    }
}

- (void)finishFade {
    if (!_fading) return;
    [_fading close];
    _fading = nil;
    DockWhisperItem *pending = _fadingItem;
    _fadingItem = nil;
    [pending settle:_fadeReceipt];
    [self syncSuppression];
}

- (void)dismiss:(DockWhisperReceipt)receipt {
    if (!_item) return;
    DockWhisperItem *item = _item;
    _item = nil;
    _perch.whispering = NO;
    [_expiry invalidate];
    _expiry = nil;
    DockWhisperPanel *pill = _pill;
    _pill = nil;
    pill.ignoresMouseEvents = YES;
    pill.choose = nil;
    pill.contextMenu = nil;
    if (_sleeping || _perch.motionPaused || receipt == DockWhisperAccepted || (receipt == DockWhisperSuppressed && !_perch.feeding)) {
        [pill close];
    } else {
        _fading = pill;
        _fadingItem = item;
        _fadeReceipt = receipt;
        __weak PerchPanel *weak = self;
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
            context.duration = .24;
            pill.animator.alphaValue = 0;
        } completionHandler:^{
            PerchPanel *panel = weak;
            if (panel && panel->_fading == pill) [panel finishFade];
        }];
    }
    if (item == _completion) _completion = nil;
    else if (!_fading || receipt == DockWhisperSuppressed) [item settle:receipt];
    if (receipt != DockWhisperAccepted) {
        [self syncSuppression];
        [self updatePointer:NSEvent.mouseLocation];
    }
}

- (void)showWhisper:(DockWhisperItem *)item {
    NSRect frame = [DockWhisperPanel frameForText:item.opening.text safe:_visibleCache perch:_frameCache side:_perch.dockSide];
    BOOL completion = item == _completion;
    if (!_service || _perch.feeding || _sleeping || _item || _fading || !self.visible ||
        (!completion && (_expanded || _transition || _pressed || _focusDeadline || _proactive.mutedUntil.timeIntervalSinceNow > 0))
        || !item.opening.text.length || NSIsEmptyRect(frame)) {
        if (completion) { _completion = nil; return; }
        [item settle:DockWhisperSuppressed];
        return;
    }
    _item = item;
    _perch.whispering = YES;
    [self syncSuppression];
    [_proximity invalidate];
    _proximity = nil;
    [self monitorPointer];
    _pill = [DockWhisperPanel new];
    [_pill setFrame:frame display:NO];
    _pill.text = item.opening.text;
    _pill.mode = _perch.materialMode;
    __weak PerchPanel *weak = self;
    _pill.choose = ^(BOOL close) {
        PerchPanel *panel = weak;
        if (!panel || panel->_item != item) return;
        if (completion && weak.expanded && !close) {
            [weak dismiss:DockWhisperClosed];
            if (weak.blade) [weak toggleBlade];
        } else if (close) [weak dismiss:DockWhisperClosed];
        else [weak toggleChat:nil];
    };
    _pill.contextMenu = ^(NSEvent *event) { [weak showMenu:event]; };
    _pill.alphaValue = _perch.motionPaused ? 1 : 0;
    [_pill orderFrontRegardless];
    if (!_perch.motionPaused) {
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
            context.duration = .18;
            self->_pill.animator.alphaValue = 1;
        } completionHandler:nil];
    }
    _remaining = 7.5;
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)openChat {
    if (!_expanded) [self toggleChat:nil];
    else [self makeKeyAndOrderFront:nil];
}

- (void)withdrawWhisper {
    if (!_completion) [self dismiss:DockWhisperSuppressed];
    _fadeReceipt = DockWhisperSuppressed;
    [self finishFade];
}

- (BOOL)witnessedText:(NSString *)text screen:(NSScreen *)screen {
    DockWhisperPanel *pill = _pill ?: _fading;
    return pill.visible && pill.onActiveSpace && pill.screen == screen && pill.alphaValue > 0 &&
        (pill.occlusionState & NSWindowOcclusionStateVisible) && [pill.drawnText isEqual:text];
}

- (void)previewWhisper:(id)sender { [_proactive preview]; }

- (void)toggleMute:(id)sender {
    NSDate *until = _proactive.mutedUntil.timeIntervalSinceNow > 0 ? nil : [NSDate dateWithTimeIntervalSinceNow:3600];
    _proactive.mutedUntil = until;
    if (until) {
        [_preferences setObject:until forKey:@"mutedUntil"];
        [self dismiss:DockWhisperClosed];
    } else [_preferences removeObjectForKey:@"mutedUntil"];
}

- (void)toggleDemo:(id)sender {
    _proactive.demoEnabled = !_proactive.demoEnabled;
    [_preferences setBool:_proactive.demoEnabled forKey:@"demoEnabled"];
    if (!_proactive.demoEnabled) [self dismiss:DockWhisperClosed];
}

- (void)command:(NSString *)command {
    if ([command hasPrefix:@"/白噪"]) {
        _automatic = NO;
        NSInteger choice = [@[@"/白噪",@"/白噪 雨",@"/白噪 风",@"/白噪 炉"] indexOfObject:command];
        [self sound:choice ? choice : (_scene ? 0 : _favorite) chime:NO];
        return;
    }
    if ([command isEqual:@"/专注 25"]) [self startFocus:1500];
    if ([command isEqual:@"/专注 45"]) [self startFocus:2700];
    if ([command isEqual:@"/结束专注"]) [self endFocus];
    NSMenuItem *item = [NSMenuItem new];
    if ([command isEqual:@"/换边"]) {
        item.tag = _perch.dockSide == PerchRight ? PerchLeft : PerchRight;
        [self selectSide:item];
    }
    if ([command isEqual:@"/深浅"]) {
        item.tag = _perch.chat.light ? PerchDark : PerchLight;
        [self selectAppearance:item];
    }
}

- (void)expandFrom:(PerchDockAnchor)anchor {
    if (_expanded || _sleeping || !_service) return;
    if (!_perch.chat) {
        _perch.chat = [[DockChatView alloc] initWithServices:_services];
        __weak PerchPanel *weak = self;
        _perch.chat.preferences = _preferences;
        _perch.chat.soundName = _perch.soundName;
        _perch.chat.haptics = _haptics;
        _perch.chat.command = ^(NSString *command) { [weak command:command]; };
        _perch.chat.endFocus = ^{ [weak endFocus]; };
        _perch.chat.toggleBlade = ^{ [weak toggleBlade]; };
        _perch.chat.collapse = ^{ [weak collapse]; };
    }
    [_discard invalidate];
    _discard = nil;
    [_perch.chat restoreExpandedViews];
    if (!_transition) _restFrame = self.frame;
    anchor.peakCenter.y = NSMidY(_restFrame);
    _openFrame = perch::expandedFrame(anchor, _perch.dualPose);
    _perch.chat.blade = NO;
    DockMessage *opening = _item.opening;
    _openingMemory = opening.memory != nil;
    if (opening) {
        [_perch.chat receiveOpening:opening];
        [self dismiss:DockWhisperAccepted];
    }
    _expanded = YES;
    [_haptics play:NSHapticFeedbackPatternLevelChange];
    [self finishFade];
    [self syncSuppression];
    _focusOnOpen = YES;
    _hovering = _perch.hoveringPerch = NO;
    [self refreshFocus];
    [_motion invalidate];
    _motion = nil;
    [_proximity invalidate];
    _proximity = nil;
    [self monitorPointer];
    [self animateExpansion];
}

- (void)toggleBlade {
    if (!_expanded || _sleeping) return;
    if (_completion) [self dismiss:DockWhisperClosed];
    [_haptics play:NSHapticFeedbackPatternLevelChange];
    _blade = !_blade;
    _openFrame = _blade ? perch::bladeFrame(_visibleCache, _perch.dockSide)
        : perch::expandedFrame({_perch.dockSide, _visibleCache, {0,NSMidY(_restFrame)}, _perch.materialMode}, _perch.dualPose);
    _perch.chat.blade = _blade;
    // The archive field editor disappears when narrowing. Route typing to the
    // composer immediately, without waiting for the frame animation to finish.
    if (!_blade && self.isKeyWindow) [self makeFirstResponder:_perch.chat.editor];
    [self animateExpansion];
}

- (void)collapse {
    [self endFeed];
    if (!_expanded) return;
    if (_completion) [self dismiss:DockWhisperClosed];
    [_haptics play:NSHapticFeedbackPatternLevelChange];
    _expanded = _blade = _focusOnOpen = NO;
    [self refreshFocus];
    _perch.hoveringRest = NO;
    [_perch.chat stop];
    [self makeFirstResponder:nil];
    if (self.isKeyWindow) {
        // Ordering out releases a nonactivating panel's keyboard focus to
        // the previous app. Bring the same surface back without taking key.
        [self orderOut:nil];
        [self orderFrontRegardless];
    }
    [self animateExpansion];
}

- (void)lostFocus {
    _focusOnOpen = NO;
    if (!_perch.chat.pinned) [self collapse];
}

- (void)resignKeyWindow {
    [super resignKeyWindow];
    if (_perch.feeding) return;
    if (NSEvent.pressedMouseButtons & 1) _outsidePress = YES;
    else [self lostFocus];
}

- (void)drawExpansion:(CGFloat)t frame:(NSRect)frame {
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    [self setFrame:frame display:NO];
    _frameCache = self.frame;
    [_perch displayExpansion:t extension:_extension];
    [CATransaction commit];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)finishExpansion {
    [_transition invalidate];
    _transition = nil;
    _extension = 0;
    [self drawExpansion:_expanded ? 1 : 0 frame:_expanded ? _openFrame : _restFrame];
    if (_expanded && _openingMemory) _perch.chat.feedback(DockRemembered);
    _openingMemory = NO;
    if (!_expanded) {
        _perch.chat.blade = NO;
        [_discard invalidate];
        __weak PerchPanel *weak = self;
        _discard = [NSTimer scheduledTimerWithTimeInterval:.35 repeats:NO block:^(NSTimer *timer) {
            PerchPanel *panel = weak;
            if (!panel || panel->_discard != timer) return;
            panel->_discard = nil;
            if (!panel->_expanded) [panel->_perch.chat discardExpandedViews];
        }];
    }
    [self syncSuppression];
    // A side change or display reflow also finishes geometry. Only an actual
    // open should take key focus from another app or replace a field editor.
    if (_focusOnOpen) {
        _focusOnOpen = NO;
        [self makeKeyAndOrderFront:nil];
        [self makeFirstResponder:_perch.chat.editor];
    }
}

- (void)animateExpansion {
    [_transition invalidate];
    CGFloat start = _perch.expansion, end = _expanded ? 1 : 0;
    // Release the hover depth continuously even if the opening was interrupted.
    CGFloat initialLift = _extension;
    // Start at the actual frame, even if a hotkey interrupts another morph.
    NSRect from = self.frame, to = _expanded ? _openFrame : _restFrame;
    if (_perch.motionPaused || (start == end && NSEqualRects(from,to))) {
        [self finishExpansion];
        return;
    }
    NSRect whisper = perch::expandedFrame({_perch.dockSide,_visibleCache,{0,NSMidY(_restFrame)},
                                           _perch.materialMode},_perch.dualPose);
    NSRect blade = perch::bladeFrame(_visibleCache,_perch.dockSide);
    CFTimeInterval began = CACurrentMediaTime();
    CGFloat duration = perch::morphDuration(from,to,start,end,whisper,blade);
    __weak PerchPanel *weak = self;
    _transition = [NSTimer scheduledTimerWithTimeInterval:1./60 repeats:YES block:^(NSTimer *timer) {
        PerchPanel *panel = weak;
        if (!panel) { [timer invalidate]; return; }
        CGFloat u = (CACurrentMediaTime() - began) / duration;
        if (u >= 1) { [panel finishExpansion]; return; }
        CGFloat t = (1 - (1 + 7*u) * exp(-7*u)) / (1 - 8 * exp(-7));
        auto lerp = [t](CGFloat a, CGFloat b) { return round(perch::mix(a,b,t)); };
        CGFloat w = lerp(NSWidth(from),NSWidth(to)), h = lerp(NSHeight(from),NSHeight(to));
        NSRect safe = panel->_visibleCache;
        CGFloat x = panel->_perch.dockSide == PerchLeft ? NSMinX(safe) : NSMaxX(safe)-w;
        CGFloat y = std::clamp(lerp(NSMinY(from),NSMinY(to)), NSMinY(safe), MAX(NSMinY(safe), NSMaxY(safe)-h));
        panel->_extension = initialLift*(1-t);
        [panel drawExpansion:perch::mix(start,end,t) frame:NSMakeRect(x,y,w,h)];
    }];
}

- (NSScreen *)targetScreen {
    for (NSScreen *screen in NSScreen.screens) {
        if ([_screenID isEqual:screen.deviceDescription[@"NSScreenNumber"]]) return screen;
    }
    for (NSScreen *screen in NSScreen.screens) {
        if (NSPointInRect(NSEvent.mouseLocation, screen.frame)) return screen;
    }
    return NSScreen.mainScreen;
}

- (void)placeOn:(NSScreen *)screen centerY:(CGFloat)y {
    if (!screen) return;
    _screenID = screen.deviceDescription[@"NSScreenNumber"];
    _visibleCache = safeArea(screen);
    NSPoint origin = perch::origin(_visibleCache, y, _perch.dockSide);
    if (!NSEqualPoints(origin, self.frame.origin)) [self setFrameOrigin:origin];
    _frameCache = self.frame;
    if (_pill) {
        NSRect frame = [DockWhisperPanel frameForText:_pill.text safe:_visibleCache perch:_frameCache side:_perch.dockSide];
        if (NSIsEmptyRect(frame)) [self dismiss:DockWhisperSuppressed];
        else [_pill setFrame:frame display:YES];
    }
}

- (void)restorePosition {
    [self endFeed];
    NSScreen *screen = self.targetScreen;
    if (_expanded || _transition) {
        _screenID = screen.deviceDescription[@"NSScreenNumber"];
        _visibleCache = safeArea(screen);
        CGFloat y = perch::centerY(_visibleCache, _ratio);
        _restFrame.origin = perch::origin(_visibleCache, y, _perch.dockSide);
        _openFrame = _blade ? perch::bladeFrame(_visibleCache, _perch.dockSide)
            : perch::expandedFrame({_perch.dockSide, _visibleCache, {0,y}, _perch.materialMode}, _perch.dualPose);
        [self finishExpansion];
    } else {
        [self placeOn:screen centerY:perch::centerY(safeArea(screen), _ratio)];
    }
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)resetPosition:(id)sender {
    _ratio = .5;
    [_preferences setDouble:_ratio forKey:@"yRatio"];
    [self restorePosition];
}

- (void)screensChanged:(NSNotification *)note {
    // AppKit also sends this for display changes that leave the usable bounds
    // untouched. Avoid moving the window or interrupting an in-flight gesture.
    NSScreen *screen = self.targetScreen;
    if ([_screenID isEqual:screen.deviceDescription[@"NSScreenNumber"]] &&
        NSEqualRects(safeArea(screen), _visibleCache) && NSEqualRects(self.frame, _frameCache)) return;
    _pressed = _dragging = NO;
    [self restorePosition];
}

- (void)motionChanged:(NSNotification *)note {
    [self endFeed];
    _outsidePress = NO;
    NSString *name = note.name;
    if ([name isEqual:NSWorkspaceScreensDidSleepNotification]) _screenAsleep = YES;
    if ([name isEqual:NSWorkspaceScreensDidWakeNotification]) _screenAsleep = NO;
    if ([name isEqual:NSWorkspaceWillSleepNotification]) _systemAsleep = YES;
    if ([name isEqual:NSWorkspaceDidWakeNotification]) _systemAsleep = NO;
    if ([name isEqual:NSWorkspaceSessionDidResignActiveNotification]) _inactive = YES;
    if ([name isEqual:NSWorkspaceSessionDidBecomeActiveNotification]) _inactive = NO;
    if ([name isEqual:@"com.apple.screenIsLocked"]) _locked = YES;
    if ([name isEqual:@"com.apple.screenIsUnlocked"]) _locked = NO;
    _sleeping = _screenAsleep || _systemAsleep || _inactive || _locked;
    [self syncSuppression];
    if (_sleeping) { [self finishFade]; [self dismiss:DockWhisperSuppressed]; }
    BOOL pause = _sleeping || NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
    [_motion invalidate];
    _motion = nil;
    [_tracking invalidate];
    _tracking = nil;
    [_proximity invalidate];
    _proximity = nil;
    if (_sleeping) [self stopGlobalMonitors];
    else [self monitorPointer];
    _perch.motionPaused = pause;
    if (_sleeping) {
        _automatic = NO;
        _scene = 0;
        _perch.soundName = nil;
        [_audio shutdown];
        [self collapse];
    }
    if (_transition && pause) [self finishExpansion];
    if (_sleeping) {
        _perch.hoveringPerch = NO;
        _pressed = _dragging = _hovering = _accepting = NO;
        self.ignoresMouseEvents = YES;
    }
    _extension = _hovering ? perch::lift : 0;
    [_perch displayExtension:_extension];
    if (!_sleeping) [self updatePointer:NSEvent.mouseLocation];
    [self refreshFocus];
}

- (BOOL)hotKeyEnabled {
    return ![_preferences objectForKey:@"hotKeyEnabled"] || [_preferences boolForKey:@"hotKeyEnabled"];
}

- (void)toggleChat:(id)sender {
    if (_pressed || _sleeping || _perch.feeding) return;
    if (_expanded) [self collapse];
    else [self expandFrom:self.dockAnchor];
}

- (void)configureHotKey {
    [_hotKey invalidate];
    _hotKey = nil;
    if (!_service || !self.hotKeyEnabled) return;
    __weak PerchPanel *weak = self;
    _hotKey = [[DockHotKey alloc] initWithPreferences:_preferences
                                     action:^{ [weak toggleChat:nil]; }];
}

- (void)toggleShift:(id)sender {
    [_preferences setBool:NO forKey:@"hotKeyAutomatic"];
    [_preferences setBool:![_preferences boolForKey:@"hotKeyShift"] forKey:@"hotKeyShift"];
    [self configureHotKey];
}

- (void)toggleHotKey:(id)sender {
    [_preferences setBool:!self.hotKeyEnabled forKey:@"hotKeyEnabled"];
    [self configureHotKey];
}

- (void)present {
    [self configureHotKey];
    NSNotificationCenter *workspace = NSWorkspace.sharedWorkspace.notificationCenter;
    for (NSString *name in @[@"com.apple.screenIsLocked", @"com.apple.screenIsUnlocked"]) {
        [NSDistributedNotificationCenter.defaultCenter addObserver:self selector:@selector(motionChanged:)
            name:name object:nil suspensionBehavior:NSNotificationSuspensionBehaviorDeliverImmediately];
    }
    for (NSString *name in @[NSWorkspaceWillSleepNotification, NSWorkspaceDidWakeNotification,
                             NSWorkspaceSessionDidResignActiveNotification, NSWorkspaceSessionDidBecomeActiveNotification,
                             NSWorkspaceScreensDidSleepNotification, NSWorkspaceScreensDidWakeNotification,
                             NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification]) {
        [workspace addObserver:self selector:@selector(motionChanged:) name:name object:nil];
    }
    [self restorePosition];
    [self orderFrontRegardless];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(screensChanged:)
        name:NSApplicationDidChangeScreenParametersNotification object:nil];

    // hitTest:nil alone can't redirect an event to another process. Keep the
    // WindowServer gate in sync even while the panel itself is mouse-transparent.
    __weak PerchPanel *panel = self;
    NSEventMask motion = NSEventMaskMouseMoved | NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp;
    [self monitorPointer];
    _localMonitor = [NSEvent addLocalMonitorForEventsMatchingMask:motion
        handler:^NSEvent *(NSEvent *event) {
            [panel finishPointerEvent:event point:NSEvent.mouseLocation];
            return event;
        }];
}

- (void)stopGlobalMonitors {
    if (_globalMonitor) [NSEvent removeMonitor:_globalMonitor];
    if (_buttonMonitor) [NSEvent removeMonitor:_buttonMonitor];
    _globalMonitor = _buttonMonitor = nil;
}

- (void)monitorPointer {
    if (_globalMonitor || _sleeping) return;
    __weak PerchPanel *panel = self;
    // Keep the AppKit event connection alive when pausing motion delivery.
    // Short pauses between distant movements must not rebuild every handler.
    if (!_buttonMonitor) {
        _buttonMonitor = [NSEvent addGlobalMonitorForEventsMatchingMask:
            NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown | NSEventMaskOtherMouseDown
            handler:^(NSEvent *event) {
                PerchPanel *owner = panel;
                if (!owner) return;
                [owner endFeed];
                // Another app can be starting a drag. Delay click-away until release.
                if (event.type == NSEventTypeLeftMouseDown && owner.expanded) owner->_outsidePress = YES;
                else [owner lostFocus];
            }];
    }
    _globalMonitor = [NSEvent addGlobalMonitorForEventsMatchingMask:
        NSEventMaskMouseMoved | NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp | NSEventMaskRightMouseUp
        handler:^(NSEvent *event) {
            NSPoint point = event.window ? NSEvent.mouseLocation : event.locationInWindow;
            [panel finishPointerEvent:event point:point];
        }];
}

// Only the near-edge branch may consult the drag pasteboard. Never read a
// representation until AppKit commits the drop.
- (BOOL)inFeedBand:(NSPoint)point {
    if (_pressed || _sleeping || _transition || !_perch.feedTarget) return NO;
    if (!_expanded) {
        NSRect band = NSInsetRect(_frameCache,0,16);
        if (_perch.dockSide == PerchRight) band.origin.x -= 12;
        band.size.width += 12;
        return NSPointInRect(point,band);
    }
    if (!NSPointInRect(point,_frameCache)) return NO;
    return [_perch coversPoint:NSMakePoint(point.x-_frameCache.origin.x,point.y-_frameCache.origin.y)];
}

- (void)endFeed {
    if (!_perch.feeding) return;
    _perch.feeding = NO;
    _accepting = NO;
    self.ignoresMouseEvents = YES;
    [self syncSuppression];
    if (!_expanded) {
        _lastPointer = NSMakePoint(NSMinX(_frameCache)-32,NSMinY(_frameCache)-32);
        [self animateLift:0];
    }
}

- (BOOL)armFeed:(NSPoint)point pasteboard:(NSPasteboard *)board {
    if (![self inFeedBand:point] || ![board availableTypeFromArray:DockFeedTypes()]) {
        [self endFeed];
        return NO;
    }
    if (_perch.feeding) return YES;
    _perch.feeding = YES;
    [_haptics play:NSHapticFeedbackPatternAlignment];
    [self dismiss:DockWhisperSuppressed];
    [self syncSuppression];
    [_tracking invalidate];
    _tracking = nil;
    _hovering = _perch.hoveringPerch = _perch.hoveringRest = NO;
    [self refreshFocus];
    self.ignoresMouseEvents = NO;
    if (!_expanded) [self animateLift:perch::pocket];
    return YES;
}

- (void)observeDrag:(NSPoint)point {
    if (![self inFeedBand:point]) {
        [self endFeed];
        if (_accepting && !_pressed) [self updatePointer:point];
        if (!_expanded && !perch::nearWindow(_frameCache,point,320)) [self observeMovement:point];
        return;
    }
    if (!_perch.feeding) [self armFeed:point pasteboard:[NSPasteboard pasteboardWithName:NSPasteboardNameDrag]];
}

- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)sender {
    NSDragOperation mask = sender.draggingSourceOperationMask;
    NSDragOperation op = (mask & NSDragOperationCopy) ? NSDragOperationCopy : mask & NSDragOperationLink;
    if (!op || ![self armFeed:[self convertPointToScreen:sender.draggingLocation] pasteboard:sender.draggingPasteboard]) {
        [self endFeed];
        return NSDragOperationNone;
    }
    return op;
}

- (void)draggingExited:(id<NSDraggingInfo>)sender { [self endFeed]; }
- (void)draggingEnded:(id<NSDraggingInfo>)sender { [self endFeed]; }

- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    if (![self draggingUpdated:sender]) return NO;
    NSUInteger capacity = DockMaxAttachments - _perch.chat.draftAttachments.count;
    NSArray *items = DockReadFeed(sender.draggingPasteboard,capacity);
    _outsidePress = NO;
    [self endFeed];
    if (!items.count && capacity) return NO;
    if (!_expanded) [self expandFrom:self.dockAnchor];
    BOOL accepted = [_perch.chat attach:items];
    if (accepted) {
        [_haptics play:NSHapticFeedbackPatternGeneric];
        [_perch pulse];
        _perch.chat.feedback(DockReplied);
    }
    if (!_transition) {
        [self makeKeyAndOrderFront:nil];
        [self makeFirstResponder:_perch.chat.editor];
    }
    return accepted;
}

- (void)finishPointerEvent:(NSEvent *)event point:(NSPoint)point {
    if (event.type == NSEventTypeLeftMouseDragged) { [self observeDrag:point]; return; }
    if (event.type == NSEventTypeLeftMouseUp && _outsidePress) {
        _outsidePress = NO;
        if (!_perch.feeding) [self lostFocus];
    }
    if (_perch.feeding) { [self endFeed]; return; }
    [self observeMovement:point];
}

// Delivering every global mouse event costs CPU even when the hit test exits
// immediately. While moving far away, sample the pointer instead. Restore
// event delivery before reaching the panel, or when the pointer settles.
- (void)observeMovement:(NSPoint)point {
    [self updatePointer:point];
    if (_item || _expanded || _transition || _sleeping || _pressed || _proximity || !_globalMonitor ||
        perch::nearWindow(_frameCache, point, 320)) return;
    CFTimeInterval now = CACurrentMediaTime();
    BOOL continuous = _lastFarMove > 0 && now - _lastFarMove < .1;
    _lastFarMove = now;
    if (!continuous) return;
    [NSEvent removeMonitor:_globalMonitor];
    _globalMonitor = nil;
    _lastFarPoint = point;
    __weak PerchPanel *panel = self;
    _proximity = [NSTimer scheduledTimerWithTimeInterval:1./24 repeats:YES block:^(NSTimer *timer) {
        PerchPanel *owner = panel;
        if (!owner) { [timer invalidate]; return; }
        [owner sampleProximity:NSEvent.mouseLocation at:CACurrentMediaTime()];
    }];
}

- (void)sampleProximity:(NSPoint)current at:(CFTimeInterval)now {
    if (!_proximity) return;
    if (!NSEqualPoints(current, _lastFarPoint)) {
        _lastFarMove = now;
        _lastFarPoint = current;
    }
    if (now - _lastFarMove < .9 && !perch::nearWindow(_frameCache, current, 260)) return;
    [_proximity invalidate];
    _proximity = nil;
    [self monitorPointer];
    if (NSEvent.pressedMouseButtons & 1) [self observeDrag:current];
    else [self updatePointer:current];
}

- (void)close {
    [self endFocus];
    [_audio shutdown];
    [self endFeed];
    [_perch unregisterDraggedTypes];
    _perch.feedTarget = nil;
    [NSDistributedNotificationCenter.defaultCenter removeObserver:self];
    [self retireProactive:YES];
    [_hotKey invalidate];
    _hotKey = nil;
    _expanded = _blade = _focusOnOpen = NO;
    [_transition invalidate];
    _transition = nil;
    _perch.hoveringRest = NO;
    [_perch.chat stop];
    [_proximity invalidate];
    _proximity = nil;
    [self stopGlobalMonitors];
    if (_localMonitor) [NSEvent removeMonitor:_localMonitor];
    _localMonitor = nil;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    [NSWorkspace.sharedWorkspace.notificationCenter removeObserver:self];
    [_tracking invalidate];
    _tracking = nil;
    _perch.motionPaused = YES;
    [_discard invalidate];
    _discard = nil;
    _perch.chat = nil;
    _service = nil;
    _services = nil;
    [_motion invalidate];
    _motion = nil;
    [super close];
}

- (void)updatePointer:(NSPoint)point {
    if (_pressed || _sleeping || _perch.feeding) return;
    BOOL near = perch::nearWindow(_frameCache, point);
    if (!near && !_item && !_targetLift && !_accepting && !_hovering && !_tracking) {
        if (_motion) _lastPointer = point;
        return;
    }
    _lastPointer = point;
    NSPoint local = NSMakePoint(point.x - _frameCache.origin.x, point.y - _frameCache.origin.y);
    BOOL hit = near && NSPointInRect(point, _frameCache) && [_perch coversPoint:local];
    if (_pill) {
        BOOL overPill = [_pill trackScreenPoint:point];
        [self updateCountdown:hit || overPill];
    }
    if (_expanded && _perch.dualPose) {
        _perch.hoveringRest = !_transition && hit && [_perch avatarAt:local];
    }
    // Hysteresis affects visuals only. Even a one-pixel gap must pass clicks through.
    if (hit != _accepting) {
        _accepting = hit;
        self.ignoresMouseEvents = !hit;
    }
    BOOL inside = hit || (near && _hovering && [_perch retainsHoverAt:local]);

    // A stationary cursor can cross a moving silhouette. Resample only in the
    // portrait's vicinity, and only while the compositor is animating it.
    BOOL track = near && !_perch.motionPaused && [_perch needsBreathingCheck:local];
    if (track && !_tracking) {
        __weak PerchPanel *panel = self;
        _tracking = [NSTimer scheduledTimerWithTimeInterval:1./12 repeats:YES block:^(NSTimer *timer) {
            PerchPanel *owner = panel;
            if (!owner) { [timer invalidate]; return; }
            [owner updatePointer:owner->_lastPointer];
        }];
    } else if (!track && _tracking) {
        [_tracking invalidate];
        _tracking = nil;
    }
    if (_expanded || _transition) return;
    if (_hovering != inside) {
        _hovering = inside;
        [self refreshFocus];
    }
    _perch.hoveringPerch = inside;
    CGFloat target = inside ? perch::lift : _item ? perch::lift*.63 : 0;
    [self animateLift:target];
}

- (void)animateLift:(CGFloat)target {
    if (target == _targetLift && (_motion || target == _extension)) return;
    _targetLift = target;
    [_motion invalidate];
    _motion = nil;
    CGFloat start = _extension, end = target;
    if (_perch.motionPaused || fabs(end-start)<.01) {
        [_perch displayExtension:(_extension = end)];
        return;
    }
    // Update material mask, rim and hit path together during a short damped spring.
    CFTimeInterval began = CACurrentMediaTime();
    __weak PerchPanel *panel = self;
    BOOL pocket = start > perch::lift || end > perch::lift || _perch.feeding;
    CGFloat duration = pocket ? .32 : .14 + .28*sqrt(fabs(end-start)/perch::lift);
    _motion = [NSTimer timerWithTimeInterval:1.0/60 repeats:YES block:^(NSTimer *timer) {
        PerchPanel *owner = panel;
        if (!owner) { [timer invalidate]; return; }
        CGFloat t = (CACurrentMediaTime() - began) / duration;
        CGFloat progress = t >= 1 ? 1 : 1 - exp(-9*t) * (1 + 9*t);
        owner->_extension = start + (end - start) * progress;
        [owner->_perch displayExtension:owner->_extension];
        if (t >= 1) {
            [timer invalidate];
            owner->_motion = nil;
        }
        if (!pocket) [owner updatePointer:owner->_lastPointer];
    }];
    [NSRunLoop.mainRunLoop addTimer:_motion forMode:NSRunLoopCommonModes];
}

- (PerchDockAnchor)dockAnchor {
    NSPoint peak = perch::peak(_extension, _perch.dockSide);
    return {_perch.dockSide, _visibleCache, [self convertPointToScreen:peak], _perch.materialMode};
}

- (void)selectSide:(NSMenuItem *)item {
    if (item.tag == _perch.dockSide) return;
    [_motion invalidate];
    _motion = nil;
    _perch.hoveringPerch = NO;
    _hovering = _pressed = _dragging = _accepting = NO;
    self.ignoresMouseEvents = YES;
    _perch.dockSide = (PerchDockSide)item.tag;
    [_perch displayExtension:(_extension = 0)];
    [_preferences setInteger:item.tag forKey:@"dockSide"];
    [self restorePosition];
    [self refreshFocus];
}

- (void)selectAppearance:(NSMenuItem *)item {
    _perch.materialMode = (PerchAppearance)item.tag;
    _pill.mode = _perch.materialMode;
    [self refreshFocus];
    [_preferences setInteger:item.tag forKey:@"appearance"];
}

- (void)toggleAura:(id)sender {
    _perch.auraEnabled = !_perch.auraEnabled;
    [_preferences setBool:_perch.auraEnabled forKey:@"moodAura"];
}

- (void)textService:(id)sender { if (_openTextService) _openTextService(); }

- (NSMenu *)perchMenu {
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@""];
    BOOL shift = [_preferences boolForKey:@"hotKeyShift"];
    NSString *action = [NSString stringWithFormat:@"%@（%@）", _expanded ? @"收起对话" : @"展开对话",
                        shift ? @"⌃⌥⇧Space" : @"⌃⌥Space"];
    [menu addItemWithTitle:action action:@selector(toggleChat:) keyEquivalent:@""].target = self;
    if (_openTextService)
        [menu addItemWithTitle:@"文字服务设置…" action:@selector(textService:) keyEquivalent:@""].target = self;
    NSString *status = _hotKey ? @"已启用" : self.hotKeyEnabled ? @"被占用或不可用" : @"已关闭";
    NSMenuItem *item = [menu addItemWithTitle:[@"全局快捷键 · " stringByAppendingString:status]
        action:@selector(toggleHotKey:) keyEquivalent:@""];
    item.target = self;
    item.state = self.hotKeyEnabled ? NSControlStateValueOn : NSControlStateValueOff;
    [menu addItemWithTitle:shift ? @"恢复默认键 ⌃⌥Space" : @"改用 ⌃⌥⇧Space"
        action:@selector(toggleShift:) keyEquivalent:@""].target = self;
    [menu addItem:NSMenuItem.separatorItem];
    if (_expanded) {
        NSMenuItem *pin = [menu addItemWithTitle:@"固定展开" action:@selector(togglePin:) keyEquivalent:@""];
        pin.target = self;
        pin.state = _perch.chat.pinned ? NSControlStateValueOn : NSControlStateValueOff;
    }
    NSMenu *focus = [[NSMenu alloc] initWithTitle:@"专注陪伴"];
    focus.autoenablesItems = NO;
    [menu addItemWithTitle:focus.title action:NULL keyEquivalent:@""].submenu = focus;
    for (NSString *title in @[@"开始 25 分钟",@"开始 45 分钟",@"演示 15 秒",@"提前结束专注"]) {
        NSMenuItem *choice = [focus addItemWithTitle:title action:@selector(focusChoice:) keyEquivalent:@""];
        choice.tag = [@[@1500,@2700,@15,@0][focus.numberOfItems-1] integerValue];
        choice.target = self;
        choice.enabled = choice.tag || _focusDeadline;
    }
    NSMenu *keys = [[NSMenu alloc] initWithTitle:@"面板快捷键"];
    [menu addItemWithTitle:keys.title action:NULL keyEquivalent:@""].submenu = keys;
    for (NSString *hint in @[@"对话   ⌘1", @"记忆星匣   ⌘2", @"搜索记忆   ⌘F", @"新建会话   ⌘N",
                             @"静音或恢复   ⌥M", @"停止回复   ⌘.", @"模拟口述   ⌥V"])
        [keys addItemWithTitle:hint action:NULL keyEquivalent:@""];
    [menu addItemWithTitle:@"伴随白噪" action:NULL keyEquivalent:@""].submenu = self.soundMenu;
    NSMenuItem *touch = [menu addItemWithTitle:@"触感反馈" action:@selector(toggleHaptics:) keyEquivalent:@""];
    touch.target = self;
    touch.state = _haptics.enabled ? NSControlStateValueOn : NSControlStateValueOff;
    if (_proactive) {
        NSMenu *actions = [[NSMenu alloc] initWithTitle:@"主动搭话"];
        actions.autoenablesItems = NO;
        [menu addItemWithTitle:actions.title action:NULL keyEquivalent:@""].submenu = actions;
        BOOL muted = _proactive.mutedUntil.timeIntervalSinceNow > 0;
        NSMenuItem *preview = [actions addItemWithTitle:@"立即预览一条搭话" action:@selector(previewWhisper:) keyEquivalent:@""];
        preview.target = self;
        preview.enabled = !muted && !_proactive.suppressed;
        [actions addItemWithTitle:muted ? @"恢复主动搭话" : @"暂停搭话 1 小时"
            action:@selector(toggleMute:) keyEquivalent:@""].target = self;
        [actions addItemWithTitle:_proactive.demoEnabled ? @"关闭本地演示搭话" : @"开启本地演示搭话"
            action:@selector(toggleDemo:) keyEquivalent:@""].target = self;
    }
    NSMenu *side = [[NSMenu alloc] initWithTitle:@"停靠侧"];
    [menu addItemWithTitle:@"停靠侧" action:NULL keyEquivalent:@""].submenu = side;
    for (NSString *title in @[@"右侧（默认）", @"左侧"]) {
        NSMenuItem *item = [side addItemWithTitle:title action:@selector(selectSide:) keyEquivalent:@""];
        item.target = self;
        item.tag = side.numberOfItems - 1;
        item.state = item.tag == _perch.dockSide ? NSControlStateValueOn : NSControlStateValueOff;
    }
    NSMenu *appearance = [[NSMenu alloc] initWithTitle:@"外观"];
    [menu addItemWithTitle:@"外观" action:NULL keyEquivalent:@""].submenu = appearance;
    for (NSString *title in @[@"跟随系统", @"深色星雾", @"浅色柔雾"]) {
        NSMenuItem *item = [appearance addItemWithTitle:title action:@selector(selectAppearance:) keyEquivalent:@""];
        item.target = self;
        item.tag = appearance.numberOfItems - 1;
        item.state = item.tag == _perch.materialMode ? NSControlStateValueOn : NSControlStateValueOff;
    }
    [appearance addItem:NSMenuItem.separatorItem];
    NSMenuItem *aura = [appearance addItemWithTitle:@"情绪氛围光影" action:@selector(toggleAura:) keyEquivalent:@""];
    aura.target = self;
    aura.state = _perch.auraEnabled ? NSControlStateValueOn : NSControlStateValueOff;
    [menu addItemWithTitle:@"重置位置" action:@selector(resetPosition:) keyEquivalent:@""].target = self;
    [menu addItem:NSMenuItem.separatorItem];
    [menu addItemWithTitle:@"退出" action:@selector(terminate:) keyEquivalent:@""].target = NSApp;
    return menu;
}

- (void)showMenu:(NSEvent *)event {
    [NSMenu popUpContextMenu:self.perchMenu withEvent:event forView:event.window.contentView];
    [self updatePointer:NSEvent.mouseLocation];
}

- (void)togglePin:(id)sender { _perch.chat.pinned = !_perch.chat.pinned; }

- (BOOL)composing {
    return [self.firstResponder isKindOfClass:NSTextView.class] && [(NSTextView *)self.firstResponder hasMarkedText];
}

- (BOOL)handlePanelKey:(NSEvent *)event {
    if (!_expanded || !self.isKeyWindow || self.composing) return NO;
    NSEventModifierFlags flags = event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagShift |
        NSEventModifierFlagControl | NSEventModifierFlagOption);
    NSString *key = event.charactersIgnoringModifiers.lowercaseString;
    if (flags == (NSEventModifierFlagCommand | NSEventModifierFlagShift) && [key isEqual:@"e"]) {
        if (!event.isARepeat) [self toggleBlade];
        return YES;
    }
    if (flags == NSEventModifierFlagOption) {
        if ([key isEqual:@"m"]) {
            if (!event.isARepeat) [self command:@"/白噪"];
        } else if (event.keyCode==9) {
            if (!event.isARepeat) [_perch.chat toggleVoice:nil];
        } else return NO;
        return YES;
    }
    if (flags != NSEventModifierFlagCommand) return NO;
    return [_perch.chat handleShortcut:key repeated:event.isARepeat];
}

- (BOOL)performKeyEquivalent:(NSEvent *)event {
    if ([self handlePanelKey:event]) return YES;
    if (_expanded && (event.modifierFlags & NSEventModifierFlagDeviceIndependentFlagsMask) == NSEventModifierFlagCommand) {
        NSDictionary *commands = @{@"a": @"selectAll:", @"c": @"copy:", @"v": @"paste:", @"x": @"cut:", @"z": @"undo:"};
        NSString *command = commands[event.charactersIgnoringModifiers];
        if (command && [self.firstResponder tryToPerform:NSSelectorFromString(command) with:self]) return YES;
    }
    return [super performKeyEquivalent:event];
}

- (void)sendEvent:(NSEvent *)event {
    if (_expanded || _transition) {
        if (event.type == NSEventTypeKeyDown && [self handlePanelKey:event]) return;
        BOOL composing = self.composing;
        if (event.type == NSEventTypeKeyDown && !composing && (_perch.chat.listening || self.firstResponder == _perch.chat.editor) &&
            [_perch.chat handleCommandKey:event.keyCode]) return;
        if (event.type == NSEventTypeKeyDown && event.keyCode == 53 && !composing) {
            [self collapse];
            return;
        }
        if (event.type == NSEventTypeLeftMouseDown || event.type == NSEventTypeRightMouseDown) {
            if (![_perch coversPoint:event.locationInWindow] || _transition) return;
            if (event.type == NSEventTypeRightMouseDown) { [self showMenu:event]; return; }
            if ([_perch avatarAt:event.locationInWindow]) { [self collapse]; return; }
            if (!self.isKeyWindow) [self makeKeyWindow];
        }
        // Moving mouse targets stay gated. An already active text responder
        // can keep editing throughout a whisper ↔ blade resize.
        BOOL keyboard = event.type == NSEventTypeKeyDown || event.type == NSEventTypeKeyUp ||
                        event.type == NSEventTypeFlagsChanged;
        if (!_transition || (keyboard && _expanded && self.isKeyWindow)) [super sendEvent:event];
        return;
    }
    switch (event.type) {
        case NSEventTypeLeftMouseDown:
        case NSEventTypeRightMouseDown:
            if (![_perch coversPoint:event.locationInWindow]) return;
            if (event.type == NSEventTypeRightMouseDown) {
                [self showMenu:event];
            } else if ([_perch muteAt:event.locationInWindow]) {
                _automatic = NO;
                [self sound:0 chime:NO];
            } else {
                _pressPoint = [self convertPointToScreen:event.locationInWindow];
                _grabY = event.locationInWindow.y;
                _pressed = YES;
                _limit = 0;
                _dragging = NO;
            }
            return;
        case NSEventTypeLeftMouseDragged:
        case NSEventTypeLeftMouseUp: {
            if (!_pressed) return;
            NSPoint point = [self convertPointToScreen:event.locationInWindow];
            _dragging |= perch::crossedThreshold(_pressPoint, point);
            if (_dragging) {
                [self placeOn:self.targetScreen centerY:point.y - _grabY + perch::height / 2];
                NSInteger limit = NSMinY(self.frame) <= NSMinY(_visibleCache) ? -1 :
                    NSMaxY(self.frame) >= NSMaxY(_visibleCache) ? 1 : 0;
                if (limit && limit != _limit) [_haptics play:NSHapticFeedbackPatternAlignment];
                _limit = limit;
            }
            if (event.type == NSEventTypeLeftMouseUp) {
                _pressed = NO;
                if (_dragging) {
                    _ratio = perch::ratio(_visibleCache, NSMinY(self.frame));
                    [_preferences setDouble:_ratio forKey:@"yRatio"];
                } else {
                    [_perch pulse];
                    if (self.onExpandRequested) self.onExpandRequested(self.dockAnchor);
                }
                _dragging = NO;
                [self updatePointer:point];
            }
            return;
        }
        default:
            [super sendEvent:event];
    }
}
@end
