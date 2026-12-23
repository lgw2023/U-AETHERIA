#import "ProactiveCompanion.h"
#import "PetTouch.h"
#import <notify.h>
#import <signal.h>
#import "WorkshopPlayer.h"
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>

static NSArray *stages(void) { return @[@"accepted", @"started", @"visual_committed", @"completed"]; }
static NSArray *frequencies(void) { return @[@"hourly", @"occasional", @"rare"]; }
static NSString *reasonText(void) { return @"已达到该角色的搭话间隔，当前桌宠可见且空闲，未处于勿扰或暂停时段。"; }

static NSTextField *multiline(NSString *text) {
    NSTextField *field = [NSTextField wrappingLabelWithString:text];
    field.selectable = NO;
    return field;
}

static NSNumber *minuteOfDay(NSString *text) {
    if (![text rangeOfString:@"^[0-9]{2}:[0-9]{2}$" options:NSRegularExpressionSearch].length) return nil;
    NSArray *parts = [text componentsSeparatedByString:@":"];
    NSInteger hour = [parts[0] integerValue], minute = [parts[1] integerValue];
    return hour < 24 && minute < 60 ? @(hour * 60 + minute) : nil;
}

static NSString *clockText(id number) {
    if (![number isKindOfClass:NSNumber.class]) return @"";
    NSInteger minute = [number integerValue];
    return [NSString stringWithFormat:@"%02ld:%02ld", (long)(minute/60), (long)(minute%60)];
}

@interface CompanionLabel : NSTextField
@property BOOL presented;
@end
@implementation CompanionLabel
- (void)drawRect:(NSRect)dirty {
    [super drawRect:dirty];
    if (NSGraphicsContext.currentContext.isDrawingToScreen &&
        !NSIsEmptyRect(NSIntersectionRect(dirty, self.visibleRect))) self.presented = YES;
}
@end

@interface CompanionPanel : NSPanel
@end
@implementation CompanionPanel
- (BOOL)canBecomeKeyWindow { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }
@end

@implementation ProactiveCompanion {
    __weak NSPanel *_pet;
    NSURL *_directory;
    dispatch_queue_t _io;
    PetTouch *_expression;
    CompanionPanel *_tip;
    CompanionLabel *_message;
    NSButton *_whyButton, *_closeButton, *_continueButton, *_tipPause;
    NSStackView *_tipActions, *_careActions;
    NSButton *_careToggle, *_later, *_stopCare, *_pauseCare;
    BOOL _careArmed;
    double _pauseNoticeUntil;
    NSTextField *_tipReason;
    NSWindow *_settingsWindow;
    NSButton *_enable, *_adaptive, *_save, *_pause, *_pauseLong, *_resume, *_refresh;
    NSPopUpButton *_frequency, *_mode, *_budget;
    NSButton *_style, *_preference;
    NSTextField *_sourceLabel, *_contextLabel;
    NSButton *_cancelFollowup;
    NSTextField *_followupStatus;
    NSButton *_contextEnable, *_contextPause, *_contextRevoke, *_captureRevoke, *_contextOff;
    NSPopUpButton *_hours;
    NSTimeInterval _contextDeadline;
    NSTextField *_start, *_end, *_status, *_latest, *_scopeLabel;
    NSAlert *_consent;
    NSDictionary *_settings, *_event, *_visual, *_metal;
    NSTimer *_guard;
#ifdef AETHERIA_SIDE_DOCK
    BOOL _usingDock;
#endif
    double _contact, _claimDeadline;
    int _drawToken;
    BOOL _registered;
    double _nextPulse, _until, _drawTime, _leaseUntil;
    NSNumber *_lastCognitionIdle;
    BOOL _available, _inFlight, _ended, _handling, _settingsBusy, _displayed;
    NSUInteger _revision;
#ifdef PET_INSTRUMENTATION
    NSUInteger _requests, _peakRequests, _assignments;
    BOOL _skipNextDraw;
#endif
}

@synthesize binding = _binding;

- (instancetype)initWithPet:(NSPanel *)pet journalDirectory:(NSURL *)directory {
    if ((self = [super init])) {
        _pet = pet;
        _directory = directory;
        _io = dispatch_queue_create("org.uaetheria.pet.proactive", DISPATCH_QUEUE_SERIAL);
#ifndef NATIVE_DESKTOP
        _expression = [[PetTouch alloc] initWithStage:pet.contentView log:nil];
        __weak ProactiveCompanion *weak = self;
        _expression.currentScope = ^NSDictionary *{ return weak.presentationScope ? weak.presentationScope() : nil; };
        _expression.validateDraw = ^(void (^reply)(BOOL)) { [weak validateDraw:reply]; };
        _expression.didPresent = ^(NSImage *image, double at) { [weak presentTip:image at:at]; };
        _expression.didEnd = ^(NSString *phase, NSString *reason) {
            ProactiveCompanion *s = weak;
            if (s && s->_event && !s->_drawTime) [s failedPresentation:reason];
        };
#endif
    }
    return self;
}

- (void)setBinding:(NSDictionary *)binding {
    if ([_binding isEqual:binding]) return;
    [self interrupt];
    _binding = [binding copy];
    _careArmed = NO;
    _settings = nil;
#ifdef NATIVE_DESKTOP
    if (self.statusChanged) self.statusChanged(nil);
#endif
    if (_consent) [_settingsWindow endSheet:_consent.window returnCode:NSModalResponseCancel];
    if (_settingsWindow.visible) [self readSettings];
}

- (void)desktopLost {
    if (_desktop && _event) [self interrupt];
}

- (void)setDesktop:(BOOL)desktop {
    if (_desktop == desktop) return;
    [self interrupt];
    _desktop = desktop;
}

- (BOOL)eligible {
    return !_ended && !_handling && _binding.count && !_settingsWindow.visible &&
        self.presentationScope && self.presentationScope() != nil;
}

- (NSScreen *)metalScreen {
    NSArray *anchor = _metal[@"anchor"];
    if (anchor.count == 5)
        for (NSScreen *screen in NSScreen.screens)
            if ([screen.deviceDescription[@"NSScreenNumber"] isEqual:anchor[4]]) return screen;
    return nil;
}

- (BOOL)tipVisible {
#ifdef AETHERIA_SIDE_DOCK
    if (_usingDock) return _dockVisible && _dockVisible(_event[@"message"],self.metalScreen);
#endif
    return _tip.visible && !_tip.miniaturized && _tip.onActiveSpace &&
        (_tip.occlusionState & NSWindowOcclusionStateVisible) &&
        (!_desktop || ([_tip.screen.deviceDescription[@"NSScreenNumber"] isEqual:self.metalScreen.deviceDescription[@"NSScreenNumber"]] && !_message.isHiddenOrHasHiddenAncestor &&
                       !NSIsEmptyRect(_message.visibleRect)));
}

// Revoke synchronously before ordering out. Even a settle already in flight
// must find a live main-thread witness for this exact pixel digest.
- (BOOL)renewDraw {
    if (!self.tipVisible) return NO;
#ifdef AETHERIA_SIDE_DOCK
    if (!_usingDock)
#endif
    if (!_message.presented || ![_message.stringValue isEqual:_event[@"message"]]) return NO;
    if (!_registered) {
        NSString *token = _desktopToken ?: NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
        NSString *name = [NSString stringWithFormat:@"org.uaetheria.dev.%@.draw.%@", token, _visual[@"digest"]];
        if (notify_register_check(name.UTF8String, &_drawToken) != NOTIFY_STATUS_OK) return NO;
        _registered = YES;
    }
    uint64_t now = (uint64_t)(NSDate.date.timeIntervalSince1970 * 1000);
    return notify_set_state(_drawToken, ((uint64_t)getpid() << 32) | (now & UINT32_MAX)) == NOTIFY_STATUS_OK;
}

- (BOOL)careReady {
    // Only an authorized yes/no availability bit leaves this process. Never sample input contents.
    if (!_careArmed) return NO;
    NSDictionary *session = CFBridgingRelease(CGSessionCopyCurrentDictionary());
    if (![session[(__bridge NSString *)kCGSessionOnConsoleKey] boolValue] ||
        [session[@"CGSSessionScreenIsLocked"] boolValue]) return NO;
    double seconds = CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kCGAnyInputEventType);
    return isfinite(seconds) && seconds >= 6 && seconds < 300;
}

- (void)poll {
    if (_ended || !_binding.count) return;
    BOOL desktop = _desktop, available = [self eligible];
    NSNumber *idle = self.cognitionIdle ? self.cognitionIdle() : nil;
    if (idle && (_settingsWindow.visible || _handling || _ended)) idle = @NO;
    double now = nowMs();
    if (_desktop && _event && (!available || (_registered && !_displayed && ![self renewDraw]) ||
        now >= _contact || (!_displayed && now >= _claimDeadline) ||
        (_metal && (kill([_metal[@"pid"] intValue], 0) || (_drawTime && now > _drawTime + 150 && !self.tipVisible))))) {
        [self interrupt];
        return;
    }
    if (_pauseNoticeUntil && (!available || now >= _pauseNoticeUntil)) [self clearTip];
    if (_event && (!available || (_contextDeadline && NSDate.date.timeIntervalSince1970 * 1000 >= _contextDeadline) || (([_event[@"content_mode"] isEqual:@"model"] || _event[@"auto_followup"] || [_event[@"social"] count]) && now >= _leaseUntil) || now >= _until || [_event[@"expires_at"] doubleValue] <=
                  NSDate.date.timeIntervalSince1970 * 1000)) [self clearTip];
    if (_handling || _inFlight || (available == _available && (idle == _lastCognitionIdle || [idle isEqual:_lastCognitionIdle]) && now < _nextPulse)) return;

    _available = available;
    _lastCognitionIdle = idle;
    BOOL careArmed = _careArmed;
    BOOL careReady = available && [self careReady];
    _nextPulse = now + (desktop && _event ? 100 : 2000);
    _inFlight = YES;
    NSUInteger revision = _revision;
    NSDictionary *binding = _binding;
#ifdef PET_INSTRUMENTATION
    ++_requests;
    _peakRequests = MAX(_peakRequests, 1u);
#endif
    dispatch_async(_io, ^{
        NSMutableDictionary *presence = [@{@"binding":binding, @"available":@(available), @"auto_followup":@YES} mutableCopy];
        if (desktop) presence[@"desktop"] = @YES;
        if (idle) presence[@"cognition_idle"] = idle;
        if (careArmed) presence[@"care_ready"] = @(careReady);
        NSDictionary *state = post(@"proactive_presence", presence);
        NSDictionary *claim = nil;
        if (available && [state[@"status"] isEqual:@"pending"])
            claim = post(@"proactive_claim", @{@"binding":binding, @"event_id":state[@"event_id"]});
        if (desktop && [claim[@"status"] isEqual:@"claimed"]) {
            NSDictionary *key = @{@"binding":binding, @"event_id":claim[@"event_id"]};
            if (![post(@"proactive_validate", key)[@"valid"] boolValue]) {
                post(@"proactive_settle", @{@"binding":binding, @"event_id":claim[@"event_id"],
                                              @"action":@"failed", @"stages":@[]});
                claim = nil;
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_inFlight = NO;
            if (self->_ended || revision != self->_revision) return;
            self->_careArmed = [state[@"care_armed"] boolValue];
            self->_contextDeadline = [state[@"valid_until"] doubleValue];
            if (self->_settingsWindow.visible && state[@"context_state"] && self->_settings)
                [self showContext:state[@"context_state"]];
            if (available && state[@"event_id"]) self->_leaseUntil = now + 8000;
            if (self->_event && ![self->_event[@"event_id"] isEqual:state[@"event_id"]]) [self clearTip];
            if ([claim[@"status"] isEqual:@"claimed"] && [self eligible]) [self prepare:claim];
            if (desktop && self->_event) [self receiveMetal:state[@"desktop"] sent:now];
        });
    });
}

- (void)receiveMetal:(NSDictionary *)metal sent:(double)sent {
    _contact = sent + 550;
    if (!_metal && !metal) return;
    if (nowMs() >= _contact || ![self eligible] || (_metal && ![_metal isEqual:metal])) {
        [self interrupt];
        return;
    }
    if (_metal) return;
    _metal = metal;
    _visual = metal[@"visual"];
    if (!self.metalScreen || !_visual || [metal[@"pid"] intValue] <= 1) {
        [self failedPresentation:@"stale_window"];
        return;
    }
    [self presentTip:nil at:nowMs()];
}

- (BOOL)ownsPresentation { return _event || _handling || _expression.active || _expression.loading; }
- (void)prepare:(NSDictionary *)claim {
    if (_pauseNoticeUntil) [self clearTip];
    if (self.willPresent) self.willPresent();
    NSDictionary *scope = self.presentationScope();
    PortraitView *source = self.portrait ? self.portrait() : nil;
    if (!scope || (!_desktop && (!source || !self.loadExpression))) return;
    _event = claim;
    NSTimeInterval remaining = [claim[@"expires_at"] doubleValue] - NSDate.date.timeIntervalSince1970 * 1000;
    _until = nowMs() + MIN(remaining, 90000);
    if (_desktop) {
        _claimDeadline = nowMs() + 1800;
        _nextPulse = 0;
        __weak ProactiveCompanion *weak = self;
        _guard = [NSTimer timerWithTimeInterval:.04 repeats:YES block:^(NSTimer *t) { [weak poll]; }];
        [NSRunLoop.mainRunLoop addTimer:_guard forMode:NSRunLoopCommonModes];
        return;
    }
#ifndef NATIVE_DESKTOP
    NSDictionary *(^load)(NSDictionary *, NSString *) = self.loadExpression;
    NSString *state = claim[@"social"][@"expression"][@"state"];
    // Explicitly reviewed expression takes precedence over the invitation's tone.
    if (!state && [claim[@"presentation"] isEqual:@"reflective"]) state = @"settled";
    // PetTouch joins the background load before the main-thread draw callback.
    __block NSDictionary *asset;
    __weak ProactiveCompanion *weak = self;
    _expression.didPresent = ^(NSImage *image, double at) {
        ProactiveCompanion *s = weak;
        if (!s || s->_event != claim) return;
        NSString *digest = workshopImageDigest(image);
        if (!digest) { [s failedPresentation:@"image_digest"]; return; }
        s->_visual = @{@"resource":asset[@"resource"], @"fallback":asset[@"fallback"], @"digest":digest};
        [s presentTip:image at:at];
    };
    [_expression request:scope source:source load:^NSImage *{
        asset = load(scope, state);
        return asset[@"image"];
    }];
#endif
}

- (void)validateDraw:(void (^)(BOOL))reply {
    NSDictionary *event = _event;
    NSDictionary *binding = _binding;
    if (!event || ![self eligible]) { reply(NO); return; }
    dispatch_async(_io, ^{
        NSDictionary *check = post(@"proactive_validate", @{@"binding":binding, @"event_id":event[@"event_id"]});
        dispatch_async(dispatch_get_main_queue(), ^{
            BOOL leased = (![event[@"content_mode"] isEqual:@"model"] && ![event[@"social"] count]) || nowMs() < self->_leaseUntil;
            double deadline = [check[@"valid_until"] doubleValue];
            reply((!deadline || NSDate.date.timeIntervalSince1970 * 1000 < deadline) && leased && self->_event == event && [self eligible] && nowMs() < self->_until && [check[@"valid"] boolValue]);
        });
    });
}

- (void)buildTip {
    _tip = [[CompanionPanel alloc] initWithContentRect:NSMakeRect(0,0,370,230)
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    _tip.releasedWhenClosed = NO;
    _tip.hidesOnDeactivate = NO;
    _tip.hasShadow = YES;
    _tip.title = @"本机主动陪伴";
    NSStackView *stack = [[NSStackView alloc] initWithFrame:NSMakeRect(14,8,342,214)];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 7;
    _sourceLabel = [NSTextField labelWithString:@""];
    _sourceLabel.textColor = NSColor.secondaryLabelColor;
    _message = [CompanionLabel wrappingLabelWithString:@""];
    _message.maximumNumberOfLines = 3;
    _whyButton = [NSButton buttonWithTitle:@"查看原因" target:self action:@selector(why:)];
    _closeButton = [NSButton buttonWithTitle:@"关闭" target:self action:@selector(dismiss:)];
    _continueButton = [NSButton buttonWithTitle:@"继续聊天" target:self action:@selector(continueChat:)];
    _tipPause = [NSButton buttonWithTitle:@"暂停此角色搭话 1 小时" target:self action:@selector(pauseFromTip:)];
    _tipPause.accessibilityLabel = _tipPause.title;
    _tipActions = [NSStackView stackViewWithViews:@[_whyButton, _continueButton, _closeButton]];
    [stack addArrangedSubview:_sourceLabel];
    [stack addArrangedSubview:_message];
    [stack addArrangedSubview:_tipActions];
    [stack addArrangedSubview:_tipPause];
    _later = [NSButton buttonWithTitle:@"稍后" target:self action:@selector(careAction:)];
    _stopCare = [NSButton buttonWithTitle:@"这件事不再问" target:self action:@selector(careAction:)];
    _pauseCare = [NSButton buttonWithTitle:@"暂停全部" target:self action:@selector(careAction:)];
    _careActions = [NSStackView stackViewWithViews:@[_later, _stopCare, _pauseCare]];
    [stack addArrangedSubview:_careActions];
    _tipReason = multiline(reasonText());
    _tipReason.textColor = NSColor.secondaryLabelColor;
    [stack addArrangedSubview:_tipReason];
    [_tipReason.widthAnchor constraintLessThanOrEqualToConstant:342].active = YES;
    [_tip.contentView addSubview:stack];
    [_message.widthAnchor constraintLessThanOrEqualToConstant:342].active = YES;
}

- (void)presentTip:(NSImage *)image at:(double)when {
    if (!_event || ![self eligible] || nowMs() >= _until) { [self failedPresentation:@"ineligible"]; return; }
    NSPanel *pet = _pet;
#ifdef AETHERIA_SIDE_DOCK
    // Only short, fixed invitations can use the two-line pill. Richer events
    // keep the original explanation, consent and care controls.
    if (_dockPresent && ![_event[@"care"] boolValue] && !_event[@"auto_followup"] &&
        ![_event[@"content_mode"] isEqual:@"model"] && ![_event[@"social"] count] &&
        [_event[@"message"] length] <= 24) {
        NSDictionary *event = _event;
        __weak ProactiveCompanion *weak = self;
        _usingDock = YES;
        _drawTime = nowMs();
        BOOL shown = _dockPresent(event[@"message"], ^(NSString *action) {
            ProactiveCompanion *owner = weak;
            if (!owner || owner->_event != event || !owner->_usingDock) return;
            if ([action isEqual:@"suppressed"] || !owner->_displayed) [owner interrupt];
            else [owner endTip:action then:nil];
        });
        if (!shown) {
            if (_event == event) [self failedPresentation:@"dock_busy"];
            return;
        }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,150*NSEC_PER_MSEC),dispatch_get_main_queue(), ^{
            if (self->_event != event || !self->_usingDock) return;
            if (![self eligible] || nowMs() >= self->_contact || ![self renewDraw]) {
                [self failedPresentation:@"dock_undrawn"];
                return;
            }
            [self settle:@"displayed" completion:^(BOOL ok, NSDictionary *receipt) {
                if (self->_event != event) return;
                if (!ok) { [self clearTip]; return; }
                self->_displayed = YES;
                if (self.invitationDisplayed) self.invitationDisplayed();
            }];
        });
        return;
    }
#endif
    if (!_tip) [self buildTip];
    BOOL generated = [_event[@"content_mode"] isEqual:@"model"];
    _sourceLabel.stringValue = generated ? @"模型生成短句" : @"本机固定短句";
    NSString *source = _sourceLabel.stringValue;
    if (generated) {
        NSArray *fields = _event[@"categories"];
        source = [NSString stringWithFormat:@"已用角色名称和语言%@%@。",
            [fields containsObject:@"expression_style"] ? @"、表达风格" : @"",
            [fields containsObject:@"interaction_preference"] ? @"、互动偏好" : @""];
    }
    _tipReason.stringValue = [NSString stringWithFormat:@"%@ · %@ %@", _sourceLabel.stringValue, reasonText(), generated ? source : @""];
    if ([_event[@"reason"] isEqual:@"resumed_interaction"])
        _tipReason.stringValue = @"已达到搭话间隔。电脑恢复互动，当前可显示本机问候。";
    if ([_event[@"reason"] isEqual:@"memory_followup"])
        _tipReason.stringValue = @"本机续聊 · 使用你为此会话确认的一次记忆主题邀请。";
    NSDictionary *automatic = _event[@"auto_followup"];
    if (automatic) {
        NSString *topic = (@{@"preference.drink":@"饮品", @"preference.food":@"饮食",
                             @"interest.reading":@"阅读"})[automatic[@"topic"]] ?: @"记忆";
        NSDate *until = [NSDate dateWithTimeIntervalSince1970:[automatic[@"plan_expires_at"] doubleValue]/1000];
        _tipReason.stringValue = [NSString stringWithFormat:@"本机自动续聊 · 获准主题：%@ v%@ · 计划有效至 %@",
            topic, automatic[@"memory_version"],
            [NSDateFormatter localizedStringFromDate:until dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle]];
    }
    NSString *local = _event[@"social"][@"wording"] ? @" · 已确认的共同经历用于本机措辞" : @"";
    NSString *affect = _event[@"social"][@"expression"] ? @" · 已确认的角色情绪用于本机表情" : @"";
    _tipReason.stringValue = [_tipReason.stringValue stringByAppendingFormat:@"%@%@ · %@%@",
        local, affect, _visual[@"resource"], [_visual[@"fallback"] boolValue] ? @"（回退）" : @""];
    if (!generated) _tipReason.stringValue = [_tipReason.stringValue stringByAppendingString:@" · 模型出站：无"];
    _drawTime = when;
    _message.stringValue = _event[@"message"];
    _message.presented = NO;
#ifdef PET_INSTRUMENTATION
    _message.hidden = _skipNextDraw;
    _skipNextDraw = NO;
#endif
    _tipReason.hidden = YES;
    _tipActions.hidden = NO;
    BOOL care = [_event[@"care"] boolValue];
    _careActions.hidden = !care;
    _later.enabled = _stopCare.enabled = _pauseCare.enabled = NO;
    if (care) {
        _sourceLabel.stringValue = @"日程关怀";
        _tipReason.stringValue = @"来自已确认的本人日程。近期经历与相处习惯只辅助措辞。稍后仍遵守冷却与勿扰，过点不补提醒。";
    }
    _tipPause.hidden = care || ![_event[@"pause_hour_supported"] boolValue];
    _tipPause.enabled = _whyButton.enabled = _closeButton.enabled = _continueButton.enabled = NO;
    NSRect work = pet.screen.visibleFrame, frame = _tip.frame, anchor = pet.frame;
    if (_desktop) {
        NSArray *a = _metal[@"anchor"];
        anchor = NSMakeRect([a[0] doubleValue], [a[1] doubleValue], [a[2] doubleValue], [a[3] doubleValue]);
        work = self.metalScreen.visibleFrame;
        if (!NSIntersectsRect(work, anchor) || work.size.width < frame.size.width || work.size.height < frame.size.height) {
            [self failedPresentation:@"offscreen"];
            return;
        }
    }
    [_tip setFrameOrigin:companionOrigin(work, anchor, frame.size)];
    _tip.level = _desktop ? NSFloatingWindowLevel : pet.level;
    if (!_desktop) [pet addChildWindow:_tip ordered:NSWindowAbove];
    if (_desktop) {
        [_tip orderFrontRegardless];
        _drawTime = nowMs();
    } else [_tip orderFront:nil];
    NSDictionary *event = _event;
    NSUInteger revision = _revision;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (self->_event != event || revision != self->_revision) return;
        [self->_message setNeedsDisplay:YES];
        [self->_tip displayIfNeeded];
        [CATransaction flush];
        if (![self eligible] || !self->_message.presented || !self.tipVisible ||
            (self->_desktop ? (nowMs() >= self->_contact || ![self renewDraw]) : !self->_expression.visiblePortrait)) {
            NSString *reason = ![self eligible] ? @"ineligible" : !self->_message.presented ? @"bubble_undrawn" :
                !self->_tip.visible ? @"bubble_hidden" : !self->_desktop && !self->_expression.visiblePortrait ? @"portrait_retired" :
                !self->_tip.isOnActiveSpace ? @"space_changed" : @"bubble_occluded";
            [self failedPresentation:reason];
            return;
        }
#ifdef PET_INSTRUMENTATION
        ++self->_assignments;
        if ([config[@"probe"] boolValue]) evidence(@{@"kind":@"proactive_native", @"event_id":event[@"event_id"],
            @"message":self->_message.stringValue, @"pet_window":self->_metal[@"window"] ?: @(pet.windowNumber),
            @"tip_origin":@[@(self->_tip.frame.origin.x), @(self->_tip.frame.origin.y)],
            @"anchor":self->_metal[@"anchor"] ?: @[], @"tip_window":@(self->_tip.windowNumber),
            @"expression":[self->_visual[@"resource"] lastPathComponent], @"visual":self->_visual, @"draw_ms":@(when), @"digest":
#ifndef NATIVE_DESKTOP
            image ? (workshopImageDigest(image) ?: @"") :
#endif
            self->_visual[@"digest"],
            @"stages":stages(), @"became_key":@(self->_tip.keyWindow)});
#endif
        [self settle:@"displayed" completion:^(BOOL ok, NSDictionary *receipt) {
            if (self->_event != event) return;
            if (!ok) { [self clearTip]; return; }
            self->_displayed = YES;
            if (self.invitationDisplayed) self.invitationDisplayed();
            self->_later.enabled = self->_stopCare.enabled = self->_pauseCare.enabled = !self->_careActions.hidden;
            self->_tipPause.enabled = !self->_tipPause.hidden;
            self->_whyButton.enabled = self->_closeButton.enabled = self->_continueButton.enabled = YES;
        }];
    });
}

- (BOOL)receipt:(NSDictionary *)receipt confirms:(NSString *)action event:(NSString *)eventID {
    if ([action hasPrefix:@"care_"])
        return [receipt[@"event_id"] isEqual:eventID] && [receipt[@"status"] isEqual:@"closed"] &&
            [receipt[@"outcome"] isEqual:action];
    if ([action isEqual:@"pause_hour"])
        return [receipt[@"event_id"] isEqual:eventID] && [receipt[@"status"] isEqual:@"closed"] &&
            [receipt[@"outcome"] isEqual:@"paused_hour"] && [receipt[@"paused_until"] isKindOfClass:NSNumber.class];
    if ([action isEqual:@"displayed"] && [receipt[@"reason"] isEqual:@"memory_auto_followup"] &&
        !receipt[@"auto_followup"]) return NO;
    if ([action isEqual:@"closed"] && [receipt[@"outcome"] isEqual:@"paused_hour"]) return NO;
    return [receipt[@"status"] isEqual:action];
}

- (void)settle:(NSString *)action completion:(void (^)(BOOL, NSDictionary *))completion {
    NSDictionary *event = _event, *binding = _binding;
    if (!event) { if (completion) completion(NO, nil); return; }
    NSDictionary *key = @{@"binding":binding, @"event_id":event[@"event_id"]};
    NSMutableDictionary *body = [key mutableCopy];
    body[@"action"] = action;
    if ([action isEqual:@"displayed"] && _visual && _event[@"social_visual_receipt"])
        body[@"visual"] = _visual;
    body[@"stages"] = [action isEqual:@"displayed"] ? stages() : @[];
    dispatch_async(_io, ^{
        NSDictionary *result = post(@"proactive_settle", body);
        BOOL pauseNeedsReceipt = [action isEqual:@"pause_hour"] && ![self receipt:result confirms:action event:event[@"event_id"]];
        if (!result || [result[@"error"] isEqual:@"unavailable"] || pauseNeedsReceipt) {
            // Read the original event once. Never replay a write to infer its outcome.
            result = post(@"proactive_event", key);
        }
        BOOL ok = [self receipt:result confirms:action event:event[@"event_id"]];
        if (body[@"visual"] && [action isEqual:@"displayed"])
            ok = ok && [result[@"event_id"] isEqual:event[@"event_id"]] && [result[@"visual"] isEqual:body[@"visual"]];
#ifdef PET_INSTRUMENTATION
        if ([config[@"probe"] boolValue]) evidence(@{@"kind":@"proactive_receipt", @"event_id":event[@"event_id"],
            @"action":action, @"ok":@(ok), @"result":result ?: @{}});
#endif
        if (completion) dispatch_async(dispatch_get_main_queue(), ^{ completion(ok && [binding isEqual:self->_binding], result); });
    });
}

- (void)clearTip {
#ifdef AETHERIA_SIDE_DOCK
    if (_usingDock) {
        _usingDock = NO;
        if (_dockWithdraw) _dockWithdraw();
    }
#endif
    if (_registered) {
        notify_set_state(_drawToken, 0);
        notify_cancel(_drawToken);
        _registered = NO;
    }
    [_guard invalidate];
    _guard = nil;
    if (_desktop && _event && !_handling) {
        NSString *token = _desktopToken ?: NSProcessInfo.processInfo.environment[@"AETHERIA_DEV_METAL_DESKTOP"];
        if (_cancelPulse) { _event = nil; _cancelPulse(); }
        else notify_post([NSString stringWithFormat:@"org.uaetheria.dev.%@.abort",token].UTF8String);
    }
#ifdef PET_INSTRUMENTATION
    if (_desktop && _event && [config[@"probe"] boolValue])
        evidence(@{@"kind":@"metal_tip_retired", @"event_id":_event[@"event_id"]});
#endif
    _metal = nil;
    _event = nil;
    _pauseNoticeUntil = 0;
    _drawTime = 0;
    _visual = nil;
    _expression.didPresent = nil;
    _displayed = NO;
    [_tip orderOut:nil];
    if (_tip.parentWindow) [_pet removeChildWindow:_tip];
    [_expression retire:@"proactive"];
}

- (void)failedPresentation:(NSString *)reason {
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue]) evidence(@{@"kind":@"proactive_native_failed",
        @"reason":reason ?: @"unknown", @"event_id":_event[@"event_id"] ?: @""});
#else
    (void)reason;
#endif
    [self settle:@"failed" completion:nil];
    [self clearTip];
}

- (void)interrupt {
    // Publish busy even when a brief interaction ends between heartbeats.
    // The serial queue orders this fence before the next availability declaration.
    NSDictionary *binding = _binding;
    if (!_ended && (_available || _lastCognitionIdle.boolValue) && binding.count) {
        _lastCognitionIdle = _lastCognitionIdle ? @NO : nil;
        _available = NO;
        BOOL desktop = _desktop;
        dispatch_async(_io, ^{
            post(@"proactive_presence", @{@"binding":binding, @"available":@NO, @"desktop":@(desktop)});
        });
    }
    ++_revision;
    [self clearTip];
    _nextPulse = 0;
}

- (void)endTip:(NSString *)action then:(void (^)(void))then {
    if (!_event || !_displayed || _handling) return;
    _handling = YES;
    NSUInteger revision = _revision;
    NSString *eventID = _event[@"event_id"];
    [self settle:action completion:^(BOOL ok, NSDictionary *receipt) {
        self->_handling = NO;
        if (revision != self->_revision || self->_ended) return;
        // clearTip already revoked the draw witness. Let the terminal write
        // reach Core before retiring the pulse, or the next frame can suppress
        // the displayed event as unavailable before the user's close arrives.
        if (self->_cancelPulse) self->_cancelPulse();
        if ([action isEqual:@"pause_hour"] && !self->_event && [self eligible]) {
            BOOL expired = [receipt[@"event_id"] isEqual:eventID] && [receipt[@"outcome"] isEqual:@"ttl"];
            [self showPauseNotice:ok ? receipt[@"paused_until"] : nil expired:expired];
        }
        if (ok && then) then();
    }];
    [self clearTip];
}

- (void)showPauseNotice:(NSNumber *)deadline expired:(BOOL)expired {
    _careActions.hidden = _tipActions.hidden = _tipPause.hidden = _tipReason.hidden = YES;
    _sourceLabel.stringValue = @"主动陪伴";
    if (deadline) {
        NSDate *date = [NSDate dateWithTimeIntervalSince1970:deadline.doubleValue / 1000];
        NSString *time = [NSDateFormatter localizedStringFromDate:date dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle];
        _message.stringValue = [@"此角色已暂停搭话至 " stringByAppendingString:time];
    } else if (expired) {
        _message.stringValue = @"本次搭话已过期。";
    } else {
        _message.stringValue = @"未取得暂停回执，可在「主动陪伴…」核对当前状态。";
    }
    _pauseNoticeUntil = nowMs() + 3000;
    if (!_desktop) [_pet addChildWindow:_tip ordered:NSWindowAbove];
    if (_desktop) [_tip orderFrontRegardless];
    else [_tip orderFront:nil];
}

- (void)careAction:(NSButton *)sender {
    if (_careActions.hidden || !sender.enabled || ![_event[@"care"] boolValue]) return;
    [self endTip:sender == _later ? @"care_later" : sender == _stopCare ? @"care_stop" : @"care_pause" then:nil];
}

- (void)pauseFromTip:(NSButton *)sender {
    if (sender.enabled && !sender.hidden && [_event[@"pause_hour_supported"] boolValue])
        [self endTip:@"pause_hour" then:nil];
}

- (void)dismiss:(id)sender { [self endTip:@"closed" then:nil]; }
- (void)why:(id)sender {
    if (!_displayed) return;
    if (_event[@"auto_followup"] && _tipReason.hidden) {
        NSDictionary *event = _event, *binding = _binding;
        _whyButton.enabled = NO;
        dispatch_async(_io, ^{
            NSDictionary *current = post(@"proactive_event", @{@"binding":binding, @"event_id":event[@"event_id"]});
            dispatch_async(dispatch_get_main_queue(), ^{
                if (event != self->_event) return;
                if (![current[@"status"] isEqual:@"displayed"] || !current[@"auto_followup"]) {
                    [self clearTip];
                    return;
                }
                self->_whyButton.enabled = YES;
                self->_tipReason.hidden = NO;
            });
        });
        return;
    }
    _tipReason.hidden = !_tipReason.hidden;
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue] && !_tipReason.hidden)
        evidence(@{@"kind":@"proactive_reason", @"event_id":_event[@"event_id"], @"reason":_tipReason.stringValue});
#endif
}
- (void)continueChat:(id)sender { [self endTip:@"continued" then:self.openChat]; }

- (void)buildSettings {
    _settingsWindow = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,590,660)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable backing:NSBackingStoreBuffered defer:NO];
    _settingsWindow.releasedWhenClosed = NO;
    _settingsWindow.title = @"主动陪伴 · 本机实验";
    _scopeLabel = multiline(@""); _status = multiline(@""); _latest = multiline(@"");
    _enable = [NSButton checkboxWithTitle:@"对此角色启用主动陪伴" target:nil action:nil];
    _frequency = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    [_frequency addItemsWithTitles:@[@"较常 · 每小时", @"适中 · 每 3 小时", @"较少 · 每 6 小时"]];
    _adaptive = [NSButton checkboxWithTitle:@"连续两次关闭气泡后，延长下次搭话间隔" target:nil action:nil];
    _adaptive.accessibilityLabel = _adaptive.title;
    _adaptive.toolTip = @"仅使用本机已展示气泡的关闭反馈，下次最早间隔为所选间隔的两倍；不会自动提高频率。";
    _mode = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    [_mode addItemsWithTitles:@[@"本机固定短句", @"模型生成短句"]];
    _mode.accessibilityLabel = @"内容模式";
    _mode.target = self; _mode.action = @selector(modeChanged:);
    _budget = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    [_budget addItemsWithTitles:@[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8"]];
    _style = [NSButton checkboxWithTitle:@"表达风格" target:nil action:nil];
    _preference = [NSButton checkboxWithTitle:@"互动偏好" target:nil action:nil];
    _start = [NSTextField textFieldWithString:@""]; _end = [NSTextField textFieldWithString:@""];
    _start.placeholderString = _end.placeholderString = @"HH:mm";
    [_start.widthAnchor constraintEqualToConstant:70].active = YES;
    [_end.widthAnchor constraintEqualToConstant:70].active = YES;
    NSStackView *quiet = [NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"勿扰时段"], _start,
        [NSTextField labelWithString:@"至"], _end, [NSTextField labelWithString:@"本机时间，留空取消"]]];
    _save = [NSButton buttonWithTitle:@"保存" target:self action:@selector(save:)];
    _refresh = [NSButton buttonWithTitle:@"刷新" target:self action:@selector(reload:)];
    _pause = [NSButton buttonWithTitle:@"暂停 1 小时" target:self action:@selector(pause:)];
    _pauseLong = [NSButton buttonWithTitle:@"暂停 4 小时" target:self action:@selector(pause:)];
    _resume = [NSButton buttonWithTitle:@"恢复搭话" target:self action:@selector(pause:)];
    _contextEnable = [NSButton buttonWithTitle:@"根据电脑互动状态调整搭话" target:self action:@selector(contextAction:)];
    _hours = [[NSPopUpButton alloc] initWithFrame:NSZeroRect pullsDown:NO];
    [_hours addItemsWithTitles:@[@"1 小时", @"4 小时", @"8 小时"]];
    _contextPause = [NSButton buttonWithTitle:@"暂停感知" target:self action:@selector(contextAction:)];
    _contextRevoke = [NSButton buttonWithTitle:@"撤销用途授权" target:self action:@selector(contextAction:)];
    _captureRevoke = [NSButton buttonWithTitle:@"撤销空闲采集" target:self action:@selector(contextAction:)];
    _contextOff = [NSButton buttonWithTitle:@"关闭情境模式" target:self action:@selector(contextAction:)];
    _contextLabel = multiline(@"");
    _followupStatus = multiline(@"");
    _cancelFollowup = [NSButton buttonWithTitle:@"撤销续聊使用" target:self action:@selector(cancelFollowup:)];
    NSStackView *followup = [NSStackView stackViewWithViews:@[_followupStatus,_cancelFollowup]];
    NSStackView *context = [NSStackView stackViewWithViews:@[_contextEnable,_hours]];
    _careToggle = [NSButton buttonWithTitle:@"开启日程关怀" target:self action:@selector(toggleCare:)];
    NSStackView *root = [NSStackView stackViewWithViews:@[_scopeLabel, _status, _enable,
        [NSStackView stackViewWithViews:@[_careToggle,[NSTextField labelWithString:@"08:30–22:30 · 开窗顺带关心或空闲时轻提醒"]]],
        [NSStackView stackViewWithViews:@[_mode, [NSTextField labelWithString:@"主动总额度"], _budget, _style, _preference]],
        [NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"频率"], _frequency]],
        _adaptive, quiet, [NSStackView stackViewWithViews:@[_save, _refresh, _pause, _pauseLong, _resume]], context, [NSStackView stackViewWithViews:@[_contextPause,_contextRevoke,_captureRevoke,_contextOff]], _contextLabel, followup, _latest]];
    root.orientation = NSUserInterfaceLayoutOrientationVertical;
    root.alignment = NSLayoutAttributeLeading;
    root.spacing = 12;
    root.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *content = _settingsWindow.contentView;
    [content addSubview:root];
    [NSLayoutConstraint activateConstraints:@[
        [root.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:18],
        [root.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-18],
        [root.topAnchor constraintEqualToAnchor:content.topAnchor constant:18],
        [root.bottomAnchor constraintLessThanOrEqualToAnchor:content.bottomAnchor constant:-14],
        [_status.widthAnchor constraintLessThanOrEqualToAnchor:root.widthAnchor],
        [_latest.widthAnchor constraintLessThanOrEqualToAnchor:root.widthAnchor],
        [_scopeLabel.widthAnchor constraintLessThanOrEqualToAnchor:root.widthAnchor]
    ]];
    [_settingsWindow center];
}

- (void)openSettings {
    [self interrupt];
    if (!_settingsWindow) [self buildSettings];
    [_settingsWindow makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    [self readSettings];
}

- (NSURL *)journal:(NSDictionary *)binding {
    return [_directory URLByAppendingPathComponent:[NSString stringWithFormat:@"proactive-%@.%@.plist",
        binding[@"character_id"], binding[@"conversation_id"]]];
}

- (void)modeChanged:(id)sender {
    [self controls];
}
- (void)toggleCare:(NSButton *)sender {
    NSDictionary *care = _settings[@"care"];
    if ([care[@"enabled"] boolValue] && ![care[@"paused"] boolValue]) {
        [self commit:@{@"care":@NO}];
        return;
    }
    if (![care[@"review"] isKindOfClass:NSString.class]) return;
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"开启日程关怀？";
    alert.informativeText = @"本机只判断是否在场、空闲，不读取屏幕。DeepSeek V4.1 Flash 1214 使用已确认的本人日程、后续原话及近期摘要和语气。对应回复只供核对是否已回应。与持续记忆共用每日额度。";
    [alert addButtonWithTitle:@"开启"]; [alert addButtonWithTitle:@"取消"];
    NSDictionary *prior = _settings;
    [alert beginSheetModalForWindow:_settingsWindow completionHandler:^(NSModalResponse result) {
        if (result == NSAlertFirstButtonReturn && prior == self->_settings)
            [self commit:@{@"care":@YES, @"review":care[@"review"]}];
    }];
}

- (void)controls {
    NSDictionary *settings = _settings[@"settings"];
    BOOL active = [_settings[@"active"] boolValue] && !_settingsBusy;
    BOOL enabled = [settings[@"enabled"] boolValue];
    NSDictionary *care = _settings[@"care"];
    _careToggle.enabled = active && [care[@"review"] isKindOfClass:NSString.class];
    _careToggle.title = ![care[@"enabled"] boolValue] ? @"开启日程关怀" :
        [care[@"paused"] boolValue] ? @"恢复日程关怀" : @"关闭日程关怀";
    _enable.enabled = _frequency.enabled = _start.enabled = _end.enabled = _save.enabled = active;
    _adaptive.enabled = active && !_adaptive.hidden;
    _mode.enabled = active && _settings[@"model"] != nil;
    BOOL model = _mode.indexOfSelectedItem == 1;
    _budget.enabled = active && model;
    _style.enabled = _preference.enabled = active && model && [_settings[@"model"][@"persona_allowed"] boolValue];
    _pause.enabled = _pauseLong.enabled = active && enabled;
    id paused = settings[@"paused_until"];
    _resume.enabled = active && enabled && [paused isKindOfClass:NSNumber.class] &&
        [paused doubleValue] > NSDate.date.timeIntervalSince1970 * 1000;
    _contextEnable.enabled = _hours.enabled = active && [_settings[@"context"][@"supported"] boolValue];
    _captureRevoke.enabled = _contextOff.enabled = _contextRevoke.enabled = _contextPause.enabled = active && [_settings[@"context"][@"enabled"] boolValue];
    _cancelFollowup.enabled = active && !_cancelFollowup.hidden;
    _refresh.enabled = !_settingsBusy;
}

- (void)updateSettings:(NSDictionary *)response notice:(NSString *)notice {
    _settings = response[@"settings"] ? response : nil;
#ifdef NATIVE_DESKTOP
    if (self.statusChanged) self.statusChanged(_settings);
    if (!_settingsWindow) return;
#endif
    NSDictionary *row = _settings[@"settings"];
    BOOL enabled = [row[@"enabled"] boolValue];
    _scopeLabel.stringValue = _settings ? [NSString stringWithFormat:@"%@ · %@", response[@"character"], response[@"conversation"]] :
        @"请选择有效的角色与会话";
    _enable.state = enabled ? NSControlStateValueOn : NSControlStateValueOff;
    _adaptive.hidden = ![row[@"adaptive_pacing"] isKindOfClass:NSNumber.class];
    _adaptive.state = [row[@"adaptive_pacing"] isKindOfClass:NSNumber.class] && [row[@"adaptive_pacing"] boolValue]
        ? NSControlStateValueOn : NSControlStateValueOff;
    [_mode selectItemAtIndex:[row[@"content_mode"] isEqual:@"model"] ? 1 : 0];
    NSDictionary *model = response[@"model"];
    [_budget selectItemAtIndex:MAX(0, MIN(7, [model[@"max_calls"] integerValue] - 1))];
    _style.state = [model[@"fields"] containsObject:@"expression_style"];
    _preference.state = [model[@"fields"] containsObject:@"interaction_preference"];
    NSUInteger index = [frequencies() indexOfObject:row[@"frequency"] ?: @""];
    [_frequency selectItemAtIndex:index == NSNotFound ? 1 : index];
    _start.stringValue = clockText(row[@"quiet_start"]);
    _end.stringValue = clockText(row[@"quiet_end"]);
    _status.stringValue = notice ?: (!row ? @"当前无法读取主动陪伴设置。" : (enabled ? @"已启用" : @"已关闭"));
    if (!notice && enabled && [row[@"content_mode"] isEqual:@"model"]) {
        if (![model[@"available"] boolValue]) _status.stringValue = @"模型生成已暂停 · 请核对文字服务和凭据后刷新。";
        else if (![model[@"authorized"] boolValue]) _status.stringValue = @"需要重新核对模型主动陪伴授权。";
        else if ([model[@"used"] integerValue] >= [model[@"max_calls"] integerValue])
            _status.stringValue = @"主动额度已用尽 · 可在此核对并增加总额度，或切回本机短句。";
    }
    if (row && !response[@"model"] && !notice)
        _status.stringValue = @"当前 Core 支持本机短句；使用模型模式需更新 Core。";
    id followup = response[@"followup"];
    BOOL hasFollowup = [followup isKindOfClass:NSDictionary.class];
    _followupStatus.hidden = followup == nil;
    _cancelFollowup.hidden = !hasFollowup;
    NSDate *deadline = hasFollowup ? [NSDate dateWithTimeIntervalSince1970:[followup[@"expires_at"] doubleValue]/1000] : nil;
    _followupStatus.stringValue = !hasFollowup ? @"本机续聊 · 可从「有效记忆」安排" :
        [followup[@"state"] isEqual:@"offered"] ? @"本机续聊 · 本次机会已使用" :
        [@"本机续聊 · 等待机会，有效至 " stringByAppendingString:
            [NSDateFormatter localizedStringFromDate:deadline dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle]];
    [self controls];
    [self showContext:_settings[@"context"][@"state"]];
    if (!notice && _resume.enabled) {
        NSDate *until = [NSDate dateWithTimeIntervalSince1970:[row[@"paused_until"] doubleValue]/1000];
        _status.stringValue = [@"已暂停至 " stringByAppendingString:
            [NSDateFormatter localizedStringFromDate:until dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle]];
    }
    // The saved deadline remains in force even when adaptation is disabled.
    if (enabled && [row[@"adaptive_pacing"] isKindOfClass:NSNumber.class] &&
        [row[@"next_due"] isKindOfClass:NSNumber.class]) {
        NSDate *next = [NSDate dateWithTimeIntervalSince1970:[row[@"next_due"] doubleValue]/1000];
        _status.stringValue = [_status.stringValue stringByAppendingFormat:@"\n下次搭话机会不早于 %@",
            [NSDateFormatter localizedStringFromDate:next dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle]];
    }
    id last = response[@"last"];
    _latest.stringValue = [last isKindOfClass:NSDictionary.class] ?
        [NSString stringWithFormat:@"最近一次搭话 · %@\n%@", [last[@"message"] isKindOfClass:NSString.class] ?
            last[@"message"] : @"原内容已不可用", reasonText()] : @"尚无搭话记录。";
    if ([last isKindOfClass:NSDictionary.class] && last[@"visual"]) {
        NSDictionary *basis = last[@"social"];
        NSString *outgoing = [last[@"content_mode"] isEqual:@"model"] ? @"模型出站：角色名、语言和获准字段" : @"模型出站：无";
        _latest.stringValue = [_latest.stringValue stringByAppendingFormat:@"\n%@%@%@ · %@%@",
            basis[@"wording"] ? @"已审核关系措辞 · " : @"", basis[@"expression"] ? @"有效角色情绪 · " : @"",
            last[@"visual"][@"resource"], outgoing, [last[@"visual"][@"fallback"] boolValue] ? @" · 表情已回退" : @""];
    }
    NSDictionary *latest = response[@"latest"];
    if ([latest isKindOfClass:NSDictionary.class] && [latest[@"content_mode"] isEqual:@"model"]) {
        NSDictionary *labels = @{@"budget_exhausted":@"额度已用尽", @"silent":@"模型选择静默", @"timeout":@"生成超时",
            @"invalid_output":@"输出格式无效", @"generation_failed":@"生成失败", @"unknown":@"结果未知",
            @"paused":@"暂停", @"quiet_hours":@"勿扰", @"ttl":@"已过期", @"busy":@"正在交互",
            @"surface_unavailable":@"桌宠窗口暂不可用",
            @"authorization_changed":@"需要重新核对授权", @"live_unavailable":@"文字服务不可用",
            @"user_interaction":@"用户已开始聊天", @"pending":@"已生成，等待展示", @"claimed":@"已领取", @"displayed":@"已实际展示",
            @"paused_hour":@"已从搭话提示暂停 1 小时", @"closed":@"已展示并关闭", @"continued":@"已继续聊天", @"suppressed":@"本次已抑制"};
        NSString *state = labels[[latest[@"outcome"] description]] ?: labels[latest[@"status"]] ?: @"已结束";
        if ([@[@"admitted", @"generating"] containsObject:latest[@"generation"] ?: @""]) state = @"已准入，正在生成";
        _latest.stringValue = [NSString stringWithFormat:@"模型生成短句 · %@\n%@", state, _latest.stringValue];
    }
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue]) evidence(@{@"kind":@"proactive_settings", @"notice":_status.stringValue,
        @"latest":_latest.stringValue, @"context_enabled":response[@"context"][@"enabled"] ?: @NO,
        @"context_revoked":@([response[@"context"][@"state"] isEqual:@"revoked"]), @"settings":row ?: @{}, @"window":@(_settingsWindow.windowNumber)});
#endif
}

- (void)showContext:(NSString *)state {
    NSDictionary *labels = @{@"off":@"未开启", @"active":@"电脑近期有互动", @"idle":@"当前持续无输入",
        @"resumed":@"恢复互动", @"paused":@"已暂停", @"expired":@"授权到期", @"revoked":@"用途授权已撤销",
        @"waiting":@"已授权，等待新鲜状态", @"capture_changed":@"采集授权已变化，需重新核对",
        @"guard_suppressed":@"敏感应用排除已抑制采集", @"session_inactive":@"登录会话暂不可用",
        @"guard_missing":@"敏感应用排除需要独立的前台应用授权", @"binding_changed":@"角色或会话已变化，需重新授权"};
    NSDictionary *context = _settings[@"context"];
    if (![context[@"supported"] boolValue]) { _contextLabel.stringValue = @"当前 Host 未提供受限感知，请连接支持此功能的 Host。"; return; }
    NSString *label = labels[state ?: @""] ?: @"感知暂不可用";
    if ([context[@"enabled"] boolValue]) {
        NSDate *date = [NSDate dateWithTimeIntervalSince1970:[context[@"expires_at"] doubleValue] / 1000];
        label = [NSString stringWithFormat:@"%@ · 有效至 %@", label,
            [NSDateFormatter localizedStringFromDate:date dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle]];
    }
    _contextLabel.stringValue = label;
}

- (void)contextAction:(NSButton *)sender {
    if (!sender.enabled || _settingsBusy) return;
    NSDictionary *context = _settings[@"context"];
    BOOL grant = sender == _contextEnable;
    NSString *action = grant ? @"grant" : sender == _contextPause ? @"pause" : sender == _contextOff ? @"off" : sender == _captureRevoke ? @"revoke_capture" : @"revoke";
    NSNumber *hours = grant ? @[@1,@4,@8][_hours.indexOfSelectedItem] : @0;
    NSDictionary *change = @{@"context_action":action, @"hours":hours, @"installation_id":context[@"installation_id"],
                             @"capture_version":context[@"capture_version"]};
    if (!grant && sender != _captureRevoke) { [self commit:change]; return; }
    NSDictionary *binding = _binding, *settings = _settings;
    _consent = [NSAlert new];
    _consent.messageText = [NSString stringWithFormat:@"授权本机情境陪伴 · %@", settings[@"character"]];
    _consent.informativeText = [NSString stringWithFormat:
        @"当前本机资料 %@ · %@。允许采集本登录会话距最近输入的粗粒度状态，并授权此角色仅在本机决定何时搭话。"
         @"持续无输入时暂停普通提示。不会读取按键内容、屏幕、窗口标题、文件或剪贴板，也不会向 Provider 发送活动数据。"
         @"授权最多 %@ 小时，已有采集授权若更早到期则以其为准，不自动续期。可在「主动陪伴…」暂停、撤销或关闭。", context[@"installation_id"], settings[@"conversation"], hours];
    if (sender == _captureRevoke) {
        _consent.messageText = @"撤销本机资料的空闲采集授权？";
        _consent.informativeText = @"使用同一资料的其他角色和感知预览也会停止使用空闲状态。";
    }
    [_consent addButtonWithTitle:grant ? @"同意采集并授权本机用途" : @"撤销采集"]; [_consent addButtonWithTitle:@"取消"];
    [_consent beginSheetModalForWindow:_settingsWindow completionHandler:^(NSModalResponse response) {
        self->_consent = nil;
        if (response == NSAlertFirstButtonReturn && [binding isEqual:self->_binding] && settings == self->_settings)
            [self commit:change];
    }];
}

- (void)reload:(id)sender { [self readSettings]; }
- (void)readSettings {
    if (_settingsBusy) return;
    NSDictionary *binding = _binding;
    if (!binding.count) { [self updateSettings:@{} notice:@"请先在快捷聊天中选择角色与会话。"]; return; }
    _settingsBusy = YES;
    [self controls];
    NSURL *journal = [self journal:binding];
    dispatch_async(_io, ^{
        NSDictionary *saved = [NSDictionary dictionaryWithContentsOfURL:journal error:nil];
        NSString *notice = nil;
        if (saved[@"request_key"]) {
            NSDictionary *receipt = post(@"proactive_receipt", @{@"binding":binding, @"request_key":saved[@"request_key"]});
            if (receipt[@"version"] || [receipt[@"error"] isEqual:@"not_found"]) {
                [NSFileManager.defaultManager removeItemAtURL:journal error:nil];
                notice = receipt[@"version"] ? @"已恢复原操作结果。" : @"原操作尚未提交，请重新检查并保存。";
            } else notice = @"设置结果待核对，请刷新。";
        }
        NSDictionary *response = post(@"proactive_status", @{@"binding":binding});
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_settingsBusy = NO;
            if (self->_ended) return;
            if (![binding isEqual:self->_binding]) { [self readSettings]; return; }
            [self updateSettings:response notice:notice];
            if ([notice isEqual:@"设置结果待核对，请刷新。"]) {
                self->_contextEnable.enabled = self->_contextOff.enabled = self->_contextPause.enabled =
                    self->_contextRevoke.enabled = self->_captureRevoke.enabled = self->_save.enabled =
                    self->_pause.enabled = self->_pauseLong.enabled = self->_resume.enabled = self->_cancelFollowup.enabled = NO;
            }
        });
    });
}

- (void)save:(id)sender {
    if (!_save.enabled) return;
    BOOL enabled = _enable.state == NSControlStateValueOn;
    NSNumber *start = minuteOfDay(_start.stringValue), *end = minuteOfDay(_end.stringValue);
    if ((_start.stringValue.length || _end.stringValue.length) && (!start || !end || [start isEqual:end])) {
        _status.stringValue = @"请输入不同的起止时间，例如 22:00 至 07:00，或将两栏留空。";
        return;
    }
    NSMutableDictionary *change = [@{@"enabled":@(enabled), @"frequency":frequencies()[_frequency.indexOfSelectedItem]} mutableCopy];
    if (!_adaptive.hidden) change[@"adaptive_pacing"] = @(_adaptive.state == NSControlStateValueOn);
    if (start) { change[@"quiet_start"] = start; change[@"quiet_end"] = end; }
    BOOL model = _mode.indexOfSelectedItem == 1;
    if (model) change[@"content_mode"] = @"model";
    if (model && enabled) {
        NSDictionary *review = _settings[@"model"];
        if (![review[@"available"] boolValue]) {
            _status.stringValue = [NSString stringWithFormat:@"%@ · %@\n%@\n%@。请在「文字服务设置」核对并启用，再刷新。",
                review[@"provider"] ?: @"尚未配置文字服务", review[@"model"] ?: @"", review[@"messages_url"] ?: @"",
                [review[@"credential_available"] boolValue] ? @"文字服务未就绪" : @"凭据不可用"];
            return;
        }
        NSMutableArray *fields = [NSMutableArray array];
        if (_style.enabled && _style.state) [fields addObject:@"expression_style"];
        if (_preference.enabled && _preference.state) [fields addObject:@"interaction_preference"];
        NSInteger total = _budget.indexOfSelectedItem + 1, used = [review[@"used"] integerValue];
        if (total < used) { _status.stringValue = @"总额度不能低于已用次数。"; return; }
        change[@"authorization"] = @{@"review":review[@"review"], @"max_calls":@(total), @"fields":fields};
        NSString *frequency = _frequency.titleOfSelectedItem;
        NSString *quiet = start ? [NSString stringWithFormat:@"%@ 至 %@", _start.stringValue, _end.stringValue] : @"未设置";
        _consent = [NSAlert new];
        _consent.messageText = [@"核对模型主动陪伴 · " stringByAppendingString:_settings[@"character"]];
        _consent.informativeText = [NSString stringWithFormat:
            @"%@ · %@\n%@\n凭据来自%@，当前可用。\n\n发送固定指令、scheduled_check_in、角色名称和语言。%@%@"
             "\n额外主动调用共 %ld 次，已用 %ld，剩余 %ld。每次最多 %@ 输出 tokens。"
             "\n%@；勿扰 %@。可在此暂停、关闭或切回本机短句。已发送的数据由接收方处理。",
             review[@"provider"], review[@"model"], review[@"messages_url"],
             [review[@"credential_source"] isEqual:@"keychain"] ? @"钥匙串" : @"环境变量",
             [fields containsObject:@"expression_style"] ? @"允许发送当前有效的表达风格。" : @"",
             [fields containsObject:@"interaction_preference"] ? @"允许发送当前有效的互动偏好。" : @"",
             (long)total, (long)used, (long)(total-used), review[@"max_tokens"], frequency, quiet];
        [_consent addButtonWithTitle:@"授权并启用"]; [_consent addButtonWithTitle:@"取消"];
        NSDictionary *scope = _binding;
        [_consent beginSheetModalForWindow:_settingsWindow completionHandler:^(NSModalResponse response) {
            self->_consent = nil;
            if (response == NSAlertFirstButtonReturn && [scope isEqual:self->_binding]) [self commit:change];
        }];
        return;
    }
    if (!enabled || [_settings[@"settings"][@"enabled"] boolValue]) { [self commit:change]; return; }

    _consent = [NSAlert new];
    _consent.messageText = [@"启用主动陪伴 · " stringByAppendingString:_settings[@"character"]];
    _consent.informativeText = @"桌宠按本机时间、搭话间隔和当前聊天及桌宠状态决定是否显示短句。"
        @"搭话文案固定在本机，不读取屏幕、输入或剪贴板。可在桌宠菜单的「主动陪伴…」中暂停或关闭。";
    [_consent addButtonWithTitle:@"启用"];
    [_consent addButtonWithTitle:@"取消"];
    NSDictionary *scope = _binding;
    [_consent beginSheetModalForWindow:_settingsWindow completionHandler:^(NSModalResponse response) {
        self->_consent = nil;
        if (response == NSAlertFirstButtonReturn && [scope isEqual:self->_binding]) [self commit:change];
    }];
}

- (void)cancelFollowup:(NSButton *)sender {
    if (sender.enabled) [self commit:@{@"cancel_followup":_settings[@"followup"][@"key"]}];
}

- (void)pause:(NSButton *)sender {
    if (!sender.enabled) return;
    [self commit:@{@"pause_minutes":@(sender == _resume ? 0 : (sender == _pause ? 60 : 240))}];
}

#ifdef NATIVE_DESKTOP
- (void)shortcutPause:(BOOL)pause status:(NSDictionary *)status {
    if (_settingsBusy || _settingsWindow.visible || ![status[@"active"] boolValue] ||
        ![status[@"settings"][@"enabled"] boolValue]) { [self openSettings]; return; }
    // Keep the version, stamp, durable request key and recovery path of Settings.
    _settings = status;
    [self commit:@{@"pause_minutes":@(pause ? 60 : 0)}];
}
#endif
- (void)commit:(NSDictionary *)change {
    NSDictionary *binding = _binding, *settings = _settings;
    if (_settingsBusy || !settings || !binding.count) return;
    _settingsBusy = YES;
    [self controls];
    NSURL *journal = [self journal:binding];
    NSString *key = NSUUID.UUID.UUIDString;
    NSMutableDictionary *complete = [change mutableCopy];
    complete[@"stamp"] = settings[@"stamp"];
    if (complete[@"enabled"] && !complete[@"quiet_start"]) complete[@"quiet_start"] = complete[@"quiet_end"] = NSNull.null;
    NSDictionary *body = @{@"binding":binding, @"request_key":key, @"expected_version":settings[@"settings"][@"version"], @"change":complete};
    dispatch_async(_io, ^{
        NSString *notice = nil;
        if ([NSFileManager.defaultManager fileExistsAtPath:journal.path]) notice = @"设置结果待核对，请刷新。";
        else if (![@{@"request_key":key} writeToURL:journal error:nil]) notice = @"设置未保存，无法记录原操作。";
        else {
            NSDictionary *reply = post(@"proactive_configure", body);
            NSString *error = reply[@"error"];
            if (reply[@"version"] || [@[@"version_conflict", @"stale_binding", @"stale_owner", @"archived",
                @"invalid_request", @"id_conflict", @"not_found"] containsObject:error ?: @""]) {
                [NSFileManager.defaultManager removeItemAtURL:journal error:nil];
                notice = reply[@"version"] ? nil : @"设置或绑定已变更，请检查后重新保存。";
            } else notice = @"设置结果待核对，请刷新。";
        }
        NSDictionary *response = post(@"proactive_status", @{@"binding":binding});
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_settingsBusy = NO;
            if (self->_ended) return;
            if (![binding isEqual:self->_binding]) { [self readSettings]; return; }
            [self updateSettings:response notice:notice];
            if ([notice isEqual:@"设置结果待核对，请刷新。"])
                self->_contextEnable.enabled = self->_contextOff.enabled = self->_contextPause.enabled =
                    self->_contextRevoke.enabled = self->_captureRevoke.enabled = self->_save.enabled =
                    self->_pause.enabled = self->_pauseLong.enabled = self->_resume.enabled = self->_cancelFollowup.enabled = NO;
            [self interrupt];
        });
    });
}

- (void)finish {
    _ended = YES;
    [self interrupt];
    [_settingsWindow close];
    [_expression finish];
    NSDictionary *binding = _binding;
    if (binding.count) dispatch_async(_io, ^{ post(@"proactive_retire", @{@"binding":binding}); });
    dispatch_sync(_io, ^{});
    _inFlight = NO;
}

#ifdef PET_INSTRUMENTATION
- (void)probe:(NSDictionary *)command {
    NSString *action = command[@"action"];
    if ([action isEqual:@"skip_draw"]) _skipNextDraw = YES;
    else if ([action isEqual:@"open"]) [self openSettings];
    else if ([action isEqual:@"context_grant"]) [_contextEnable performClick:nil];
    else if ([action isEqual:@"context_revoke"]) [_contextRevoke performClick:nil];
    else if ([action isEqual:@"save"]) {
        _enable.state = [command[@"enabled"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
        [_frequency selectItemAtIndex:[command[@"frequency"] integerValue]];
        _start.stringValue = command[@"start"] ?: @"";
        _end.stringValue = command[@"end"] ?: @"";
        if (command[@"model"]) [_mode selectItemAtIndex:[command[@"model"] boolValue] ? 1 : 0];
        if (command[@"budget"]) [_budget selectItemAtIndex:[command[@"budget"] integerValue]-1];
        [self modeChanged:nil];
        [_save performClick:nil];
    } else if ([action isEqual:@"consent"]) [_consent.buttons.firstObject performClick:nil];
    else if ([action isEqual:@"pause"]) [_pause performClick:nil];
    else if ([action isEqual:@"resume"]) [_resume performClick:nil];
    else if ([action isEqual:@"refresh"]) [_refresh performClick:nil];
    else if ([action isEqual:@"hide_settings"]) [_settingsWindow close];
    else if ([action isEqual:@"why"]) [_whyButton performClick:nil];
    else if ([action isEqual:@"care_later"]) [_later performClick:nil];
    else if ([action isEqual:@"care_stop"]) [_stopCare performClick:nil];
    else if ([action isEqual:@"care_pause"]) [_pauseCare performClick:nil];
    else if ([action isEqual:@"pause_hour"]) [_tipPause performClick:nil];
    else if ([action isEqual:@"close"]) [_closeButton performClick:nil];
    else if ([action isEqual:@"continue"]) [_continueButton performClick:nil];
    else if ([action isEqual:@"inspect"]) evidence(@{@"kind":@"proactive_metrics", @"metrics":[self metrics]});
}

- (NSDictionary *)metrics {
    return @{@"requests":@(_requests), @"peak_in_flight":@(_peakRequests), @"in_flight":@(_inFlight),
        @"assignments":@(_assignments), @"event_id":_event[@"event_id"] ?: @"",
        @"tip_visible":@(_tip.visible), @"tip_window":@(_tip.windowNumber), @"event_displayed":@(_displayed), @"expression":[_expression metrics] ?: @{}};
}
#endif
@end
