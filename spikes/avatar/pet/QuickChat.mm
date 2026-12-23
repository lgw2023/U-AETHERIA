#import "QuickChat.h"
#ifdef NATIVE_DESKTOP
#import <ImageIO/ImageIO.h>
#endif
#import "MemoryWindow.h"
#import "ProfileWindow.h"
#import "ServiceWindow.h"
#import "LifecycleWindow.h"
#import "ConversationWindow.h"
#import "PersonaWindow.h"
#import "SocialWindow.h"
#import "../apple/Spike.h"
#import "GuidanceCapture.h"

static const NSUInteger HistoryPageLimit = 2;
static const NSUInteger HistoryRowsPerPage = 20;
static const NSUInteger HistoryPageBytes = 120 * 1024;
static const NSUInteger HistoryTextBytes = 256 * 1024;

static NSString *failure(NSString *code) {
    NSDictionary *messages = @{
        @"reset_unavailable": @"请升级本机 Core 以重新开始上下文，草稿已保留",
        @"history_unavailable": @"请升级本机 Core 以浏览历史，当前绑定和草稿已保留",
        @"invalid_cursor": @"阅读快照已失效，请回到最新",
        @"archived": @"角色或会话已归档，请重新选择",
        @"not_found": @"绑定已失效，请重新选择",
        @"stale_binding": @"绑定已更改，请重新连接",
        @"no_core": @"未配置 Core，请用 --core-state 指定已配置的 Host 后重开桌宠",
        @"invalid_request": @"提交未获接受，请检查输入（最多 4000 字）后重试",
        @"live_budget_exhausted": @"本次试运行额度已用完",
        @"live_unavailable": @"文字路由未就绪，请检查上方连接状态",
        @"conversation_unavailable": @"请升级本机 Core 以使用会话管理和可靠新建",
        @"version_conflict": @"角色资料状态已更新，请重新连接后重试",
        @"queue_full": @"队列已满，请稍后重试"
    };
    return messages[code] ?: @"连接或请求失败，请确认 Host 已启动后重试";
}

// Keep Return for multiline drafts. A window-wide key equivalent could send
// a draft while the user is selecting a different character or reading history.
@interface ChatComposer : NSTextView
@property(nonatomic,weak) NSButton *sendButton;
@end
@implementation ChatComposer
- (BOOL)performKeyEquivalent:(NSEvent *)event {
    NSEventModifierFlags flags = event.modifierFlags & NSEventModifierFlagDeviceIndependentFlagsMask;
    if (event.type == NSEventTypeKeyDown && self.window.firstResponder == self && flags == NSEventModifierFlagCommand &&
        [event.charactersIgnoringModifiers isEqual:@"\r"]) {
        if (self.hasMarkedText) return NO;
        if (!event.isARepeat && self.editable && self.sendButton.enabled)
            [self.sendButton performClick:nil];
        return YES;
    }
    return [super performKeyEquivalent:event];
}
@end

@interface QuickChat () <NSTextViewDelegate>
@end

@implementation QuickChat {
    NSWindow *_window;
#ifdef NATIVE_DESKTOP
    NSDictionary *_inboxScope;
    NSStackView *_preview;
    NSImageView *_thumbnail;
    NSTextField *_fileLabel;
    NSButton *_insertFile;
    NSString *_fileText;
#endif
    MemoryWindow *_memory;
    ProfileWindow *_profile;
    ServiceWindow *_service;
    NSButton *_serviceButton, *_guideAction, *_guideTarget;
    NSTextField *_guideText;
    NSStackView *_guide;
    NSDictionary *_route, *_unboundChoices;
    NSTimeInterval _nextChoicesRead, _nextServiceRead;
    LifecycleWindow *_manager;
    NSButton *_manage;
    NSString *_managerOwner, *_conversationOwner;
    ConversationWindow *_conversationManager;
    NSDictionary *_locateTarget;
    NSButton *_manageConversations, *_resetContext;
    NSAlert *_resetSheet;
    NSDictionary *_pendingReset;
    NSString *_boundOwner;
    NSNumber *_contextGeneration;
    BOOL _resetBusy, _resetConflict;
    NSUInteger _resetBindingRevision;
    NSDictionary *_choiceStates;
    NSNumber *_conversationVersion;
    BOOL _archived;
    NSNumber *_permission;
    PersonaWindow *_persona;
    SocialWindow *_social;
    NSButton *_openSocial;
    NSString *_socialOwner;
    NSString *_personaOwner;
    NSButton *_openPersona;
    NSString *_ownerID, *_refreshCandidate;
    NSButton *_newCharacter, *_editProfile;
    NSButton *_memoryButton, *_basisButton, *_personaBasisButton;
    NSArray *_basisEligibility;
    NSNumber *_basisExpires;
    BOOL _personaBasis;
    NSPopUpButton *_turns;
    NSTextField *_mode;
    NSPopover *_basis;
    NSTextView *_basisText;
    NSNumber *_bindingGeneration, *_cognitionCapability, *_assistedCapability, *_observationCapability, *_followupCapability, *_autoFollowupCapability;
    NSNumber *_overviewCapability, *_companionCapability;
    NSUInteger _basisRevision, _sourceRevision;
    NSPopUpButton *_characters, *_conversations;
    NSButton *_bindButton, *_create, *_retry, *_send, *_onlyCurrent, *_cancel;
    NSTextField *_heading, *_status, *_notice;
    NSTextView *_history, *_input;
    NSMutableArray<NSDictionary *> *_pages;
    NSDictionary<NSNumber *, NSValue *> *_ranges;
    NSDictionary *_focus, *_memoryReceipts;
    NSString *_pendingReceipt;
    NSDictionary<NSValue *, NSDictionary *> *_receiptLinks;
    BOOL _separatedPages;
    NSNumber *_readingRecord;
    NSUInteger _recordOffset;
    CGFloat _restoredY;
    NSArray *_scopeVersion;
    NSButton *_older, *_newer, *_latest, *_retryPage;
    NSTextField *_pageStatus;
    NSString *_read, *_readError, *_sendOwner;
    NSDictionary *_readCursor;
    BOOL _browsing, _turnPinned, _receiptChecked, _editedSinceSend;
    NSUInteger _readingGeneration;
#ifdef PET_INSTRUMENTATION
    NSUInteger _pageReads;
    double _pageMS;
#endif
    NSTimer *_timer;
    dispatch_queue_t _io;
    ChatBind _bind;
    NSDictionary *_scope;
    NSMutableDictionary *_drafts;
    NSURL *_draftFile;
    NSMutableString *_delta;
    NSUInteger _committedLength;
    NSString *_replyToRead;
    NSString *_operation, *_epoch, *_turnState, *_sendID, *_sendText;
    NSString *_acceptedID, *_verifyID;
    id _attempt;
    NSNumber *_seq, *_offset;
    NSUInteger _revision;
#ifdef PET_INSTRUMENTATION
    BOOL _traceStream, _pauseStream;
#endif
    BOOL _busy, _polling, _online;
}

- (instancetype)initWithBind:(ChatBind)bind {
    if ((self = [super init])) {
        _bind = [bind copy];
        _memory = [MemoryWindow new];
        _persona = [PersonaWindow new];
        _social = [SocialWindow new];
        _profile = [ProfileWindow new];
        _service = [ServiceWindow new];
        _manager = [LifecycleWindow new];
        _conversationManager = [ConversationWindow new];
        __weak QuickChat *weak = self;
        _memory.openTextSettings = ^{ [weak openService:nil]; };
        _memory.openCompanionSettings = ^{ if (weak.openCompanionSettings) weak.openCompanionSettings(); };
        _service.routeChanged = ^{ [weak serviceChanged]; };
        _manager.changed = ^(NSDictionary *current, NSString *method) {
            [weak lifecycleChanged:current method:method];
        };
        _conversationManager.bindSelection = ^(NSDictionary *selection) { [weak bindSelection:selection acknowledge:nil]; };
        _conversationManager.isBound = ^BOOL(NSDictionary *target) { return [weak boundToTarget:target]; };
        _conversationManager.continueChat = ^(NSDictionary *target) { [weak continueAtTarget:target]; };
        _conversationManager.changed = ^(NSDictionary *current) { [weak conversationChanged:current]; };
        _manager.inspectProfile = ^(NSString *character) {
            QuickChat *chat = weak;
            if (chat) [chat->_profile openForOwner:chat->_managerOwner character:character];
        };
        _memory.changed = ^(NSString *character) { [weak memoryChanged:character]; };
        _profile.saved = ^(NSString *character, BOOL created) {
            QuickChat *chat = weak;
            if (!chat) return;
            [chat->_conversationManager invalidateSearch];
            NSString *candidate = created ? character : chat->_characters.selectedItem.representedObject;
            if (chat->_busy) chat->_refreshCandidate = candidate;
            else [chat choices:candidate];
        };
        _io = dispatch_queue_create("org.uaetheria.pet.chat", DISPATCH_QUEUE_SERIAL);
        _pages = [NSMutableArray new];
        _drafts = [NSMutableDictionary new];
    }
    return self;
}

- (void)rpc:(NSString *)method body:(NSDictionary *)body done:(ChatBindingCompletion)done {
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, body);
        dispatch_async(dispatch_get_main_queue(), ^{ done(reply ?: @{@"error": @"unavailable"}); });
    });
}

- (NSButton *)button:(NSString *)title action:(SEL)action {
    return [NSButton buttonWithTitle:title target:self action:action];
}

- (NSScrollView *)editor:(BOOL)editable {
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    NSTextView *view = [[(editable ? ChatComposer.class : NSTextView.class) alloc] initWithFrame:NSMakeRect(0, 0, 480, 80)];
    view.editable = editable;
    view.richText = NO;
    view.font = [NSFont systemFontOfSize:14];
    view.autoresizingMask = NSViewWidthSizable;
    view.textContainer.widthTracksTextView = YES;
    view.textContainerInset = NSMakeSize(6, 6);
    scroll.documentView = view;
    if (editable) {
        _input = view;
        ((ChatComposer *)view).sendButton = _send;
        view.toolTip = @"回车换行，⌘ 回车发送";
        view.enclosingScrollView.borderType = NSBezelBorder;
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(inputChanged:)
            name:NSTextDidChangeNotification object:view];
    }
    else {
        _history = view;
        view.richText = YES;
        view.delegate = self;
    }
    [view setAccessibilityLabel:editable ? @"消息输入" : @"聊天历史"];
    return scroll;
}

- (void)clearBasis {
    _basisExpires = nil;
    ++_basisRevision;
    [_basis close];
    _basisText.string = @"";
}

- (void)turnChanged:(id)sender { _turnPinned = YES; [self clearBasis]; }

- (void)setMode:(NSString *)mode {
    if (!mode) _route = nil;
    _mode.toolTip = nil;
    _mode.stringValue = [mode isEqual:@"cognitive_preview"] ? @"当前连接 · 本机认知预览" :
        [mode isEqual:@"live_persona"] ? @"当前连接 · 角色人格路由" :
        [mode isEqual:@"live_memory"] ? @"当前连接 · 角色记忆路由" :
        [mode isEqual:@"live"] ? @"在线聊天" :
        [mode isEqual:@"ordinary"] ? @"当前连接 · 普通模式" : @"当前连接 · 模式待确认";
}

- (BOOL)quotaExhausted {
    NSNumber *remaining = _route[@"remaining_calls"];
    return _route[@"model"] && [remaining isKindOfClass:NSNumber.class] && remaining.integerValue == 0;
}

- (void)showRoute:(NSDictionary *)reply {
    [self setMode:reply[@"context_mode"]];
    NSDictionary *route = reply[@"route"];
    _route = [route isKindOfClass:NSDictionary.class] ? route : nil;
    if (!_route) return;
    if ([route[@"mode"] isEqual:@"synthetic"]) {
        _mode.stringValue = [NSString stringWithFormat:@"%@ · 合成 %@ / %@ · %@", _mode.stringValue, route[@"service"], route[@"model"],
            [route[@"status"] isEqual:@"ready"] ? @"可用" : @"正在连接或不可用"];
        return;
    }
    BOOL personaConfigured = [route[@"persona_enabled"] boolValue];
    NSDictionary *states = @{@"disabled":@"已配置，未启用", @"unconfigured":@"未配置",
        @"invalid_configuration":@"配置无效", @"approval_required":@"需重新确认接收范围",
        @"credential_missing":@"缺少凭据", @"credential_source_mismatch":@"凭据来源不匹配",
        @"configuration_changed":@"配置已变更，需重新核对", @"enabled":@"正在连接", @"route_ready":@"可发送，首次发送时验证服务", @"sdk_ready":@"可发送，首次发送时验证服务", @"authenticating":@"正在连接服务",
        @"streaming":@"服务已连接，正在回复", @"completed":@"上次回复完成",
        @"context_invalidated":personaConfigured ? @"上下文依据已变更，原回复已撤回" : @"记忆已变更，原回复已撤回",
        @"authentication":@"密钥未通过验证，请在「状态与设置」清除后重新输入", @"model_unavailable":@"模型不可用",
        @"rate_limit":@"服务限流", @"timeout":@"超时", @"disconnected":@"连接中断，请检查网络后重试",
        @"route_disabled_or_changed":@"路由已停用或更改", @"user":@"已取消"};
    NSString *status = route[@"status"];
    NSArray *categories = [route[@"data_categories"] isKindOfClass:NSArray.class] ? route[@"data_categories"] : @[];
    BOOL memoryConfigured = [route[@"memory_enabled"] boolValue] || [categories containsObject:@"approved_character_memory"];
    NSString *personaStatus = !personaConfigured ? @"角色人格未启用" :
        ([route[@"persona_available"] boolValue] ? @"角色人格已启用" : @"角色人格待启用");
    NSString *memoryStatus = !memoryConfigured ? @"角色记忆未启用" :
        ([route[@"memory_available"] boolValue] ? @"角色记忆已启用" : @"角色记忆待启用");
    if (!memoryConfigured && !personaConfigured && [reply[@"context_mode"] isEqual:@"live"])
        memoryStatus = @"角色记忆未启用 · 新会话不带入旧对话";
    NSString *serviceStatus = states[status] ?: @"连接失败或结果未知";
    if ([self quotaExhausted] && [@[@"route_ready", @"sdk_ready", @"completed", @"enabled", @"authenticating", @"streaming"] containsObject:status])
        serviceStatus = @"本次额度已用完";
    _mode.stringValue = [NSString stringWithFormat:@"%@ · %@ · %@ / %@ · %@ · %@ · %@",
        _mode.stringValue,
        [route[@"mode"] isEqual:@"local_fixture"] ? @"本机合成服务" : @"文字服务",
        route[@"service"] ?: @"待选服务", route[@"model"] ?: @"待选模型",
        memoryStatus, personaStatus, serviceStatus];
    NSString *disclosure = memoryConfigured
        ? @"发送当前输入、角色名称/描述/语言、本会话同授权近期问答及最多五条相关已审核角色记忆；接受记忆为本机审核，外发由当前路由显式授权控制。可在「文字服务」中停用。"
        : @"发送当前输入、角色名称/描述/语言及本会话近期问答；本机已接受记忆不会外发。可在「文字服务」中停用。";
    if (personaConfigured) disclosure = [disclosure stringByAppendingString:@" 人格范围包含最多八个有效字段的值和场景。"];
    _mode.toolTip = [NSString stringWithFormat:@"%@ · %@", route[@"endpoint"] ?: @"", disclosure];
    if ([status isEqual:@"disabled"] || [status isEqual:@"approval_required"])
        _mode.stringValue = [_mode.stringValue stringByAppendingFormat:@"\n%@", disclosure];
}

- (void)showBasis:(id)sender {
    NSDictionary *turn = _turns.selectedItem.representedObject;
    if (!turn || !_online || !_bindingGeneration) return;
    BOOL closing = _basis.shown && _personaBasis && sender == _personaBasisButton;
    [self clearBasis];
    if (closing) return;
    if (!_basis) {
        _basis = [NSPopover new];
        NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(0,0,380,190)];
        scroll.hasVerticalScroller = YES;
        _basisText = [[NSTextView alloc] initWithFrame:scroll.bounds];
        _basisText.editable = NO;
        _basisText.font = [NSFont systemFontOfSize:14];
        _basisText.textContainerInset = NSMakeSize(10,8);
        _basisText.autoresizingMask = NSViewWidthSizable;
        _basisText.textContainer.widthTracksTextView = YES;
        scroll.documentView = _basisText;
        _basis.contentViewController = [NSViewController new];
        _basis.contentViewController.view = scroll;
        _basis.contentSize = scroll.frame.size;
    }
    _basisText.string = @"正在核对本回合的上下文…";
    _turnPinned = YES;
    _personaBasis = sender == _personaBasisButton;
    _basis.behavior = _personaBasis ? NSPopoverBehaviorApplicationDefined : NSPopoverBehaviorTransient;
    NSButton *anchor = _personaBasis ? _personaBasisButton : _basisButton;
    NSString *method = _personaBasis ? @"turn_persona_context" : @"turn_memory_context";
    [_basis showRelativeToRect:anchor.bounds ofView:anchor preferredEdge:NSRectEdgeMaxY];
    NSUInteger revision = _basisRevision;
    NSMutableDictionary *body = [_scope mutableCopy];
    [body addEntriesFromDictionary:turn];
    body[@"binding_generation"] = _bindingGeneration;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        NSDictionary *reply = post(method, body);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (revision != self->_basisRevision || !self->_basis.shown || !self->_window.visible ||
                ![turn isEqual:self->_turns.selectedItem.representedObject]) {
#ifdef PET_INSTRUMENTATION
                if ([method isEqual:@"turn_persona_context"])
                    evidence(@{@"kind":@"persona_basis_retired", @"received":@(reply[@"items"] != nil)});
#endif
                return;
            }
            if (self->_personaBasis && !reply[@"error"]) {
                if (![self->_basisEligibility isEqual:reply[@"basis_revision"]]) { [self clearBasis]; return; }
                self->_basisExpires = [reply[@"expires_at"] isKindOfClass:NSNumber.class] ? reply[@"expires_at"] : nil;
                self->_basisText.string = [self personaBasisDescription:reply];
            } else self->_basisText.string = [self basisDescription:reply];
        });
    });
}

- (NSString *)personaBasisDescription:(NSDictionary *)reply {
    NSDictionary *route = reply[@"route"];
    NSMutableArray *lines = [NSMutableArray array];
    if (route[@"model"]) [lines addObject:[NSString stringWithFormat:@"本回合接收方 %@ · %@\n%@",
        route[@"service"], route[@"model"], route[@"endpoint"]]];
    if (![reply[@"persona_enabled"] boolValue]) [lines addObject:@"本回合未启用角色人格"];
    else if (!reply[@"version"]) [lines addObject:@"本回合已启用角色人格，尚无已绑定的上下文"];
    else {
        [lines addObject:[NSString stringWithFormat:@"当时人格 v%@", reply[@"version"]]];
        if (![reply[@"items"] count]) [lines addObject:@"本回合未纳入人格字段"];
        for (NSDictionary *item in reply[@"items"]) {
            if ([item[@"status"] isEqual:@"current"])
                [lines addObject:[NSString stringWithFormat:@"%@ · %@ · 当前有效\n%@（%@）", item[@"field"],
                    [item[@"origin"] isEqual:@"manual"] ? @"手动" : @"人工接受成长", item[@"value"], item[@"scene"]]];
            else [lines addObject:[NSString stringWithFormat:@"%@ · %@", item[@"field"],
                [item[@"status"] isEqual:@"invalid"] ? @"来源已失效" : @"当前无权查看"]];
            for (NSDictionary *source in item[@"sources"])
                [lines addObject:[NSString stringWithFormat:@"来源 · 会话 %@，消息 #%@", source[@"conversation"], source[@"message"]]];
        }
        for (NSString *field in [reply[@"ineligible"] allKeys])
            [lines addObject:[NSString stringWithFormat:@"%@ · 当时未纳入（来源未获准或已失效）", field]];
        if ([reply[@"trimmed"] count]) [lines addObject:[NSString stringWithFormat:@"字节预算裁剪 · %@",
            [reply[@"trimmed"] componentsJoinedByString:@"、"]]];
    }
    return [lines componentsJoinedByString:@"\n"];
}

- (NSString *)basisDescription:(NSDictionary *)r {
    if (!r || r[@"error"]) return @"无法读取此回合，请重新选择或连接";
    NSDictionary *states = @{@"queued":@"已排队", @"dispatching":@"正在准备", @"running":@"正在回复",
        @"cancelling":@"正在取消", @"completed":@"已完成", @"cancelled":@"已取消", @"failed":@"失败", @"unknown":@"结果未知"};
    NSString *heading = [NSString stringWithFormat:@"所选回合 · %@\n", states[r[@"turn_state"]] ?: @"状态待确认"];
    NSDictionary *route = [r[@"route"] isKindOfClass:NSDictionary.class] ? r[@"route"] : nil;
    BOOL hasLiveRoute = [route[@"model"] isKindOfClass:NSString.class];
    NSArray *categories = [route[@"data_categories"] isKindOfClass:NSArray.class] ? route[@"data_categories"] : @[];
    BOOL liveMemory = [r[@"turn_mode"] isEqual:@"live_memory"] || [r[@"memory_enabled"] boolValue] ||
        [categories containsObject:@"approved_character_memory"];
    if (hasLiveRoute) {
        heading = [heading stringByAppendingFormat:@"本回合接收方 %@ · %@\n%@\n",
                   route[@"service"], route[@"model"], route[@"endpoint"]];
        if (!liveMemory)
            return [heading stringByAppendingString:@"本回合未启用角色记忆，未纳入长期记忆。\n"
                @"在原会话里接得上话，可能是因为用了近期聊天记录。要核对保存了什么，请打开「角色记忆」里的「有效记忆」。"];
        if (![r[@"bound"] boolValue])
            return [heading stringByAppendingString:@"本回合已启用角色记忆，尚无已绑定的上下文"];
        if (![r[@"items"] count])
            return [heading stringByAppendingString:@"本回合已启用角色记忆，未纳入记忆"];
    } else {
        if (![r[@"bound"] boolValue]) return [heading stringByAppendingString:@"本回合尚无已绑定的上下文"];
        if ([r[@"turn_mode"] isEqual:@"ordinary"]) return [heading stringByAppendingString:@"本回合使用普通模式，未纳入长期记忆"];
        if (![r[@"items"] count]) return [heading stringByAppendingString:@"本回合使用本机认知预览，未纳入记忆"];
    }
    NSString *modeLabel = hasLiveRoute ? @"已审核角色记忆" : @"本机认知预览";
    NSMutableArray *lines = [NSMutableArray arrayWithObject:[heading stringByAppendingFormat:@"本回合上下文纳入的记忆（%@）", modeLabel]];
    for (NSDictionary *row in r[@"items"]) {
        NSString *status = row[@"status"];
        if (![status isEqual:@"current"]) {
            NSString *reason = [status isEqual:@"updated"] ? @"已更新，此版本已失效" :
                [status isEqual:@"forgotten"] ? @"已在本机停止使用" : @"当前无权查看内容或来源";
            [lines addObject:[NSString stringWithFormat:@"当时 v%@ · %@",row[@"version"],reason]];
            continue;
        }
        [lines addObject:[NSString stringWithFormat:@"%@ · v%@ · 当前有效\n%@",
            [row[@"type"] isEqual:@"fact"] ? @"事实" : @"摘要", row[@"version"], row[@"content"]]];
        for (NSDictionary *source in row[@"sources"])
            [lines addObject:[NSString stringWithFormat:@"来源 · 会话 %@，消息 #%@",source[@"conversation"],source[@"message"]]];
        if ([row[@"more_sources"] boolValue]) [lines addObject:@"另有来源，可在角色记忆中查看"];
    }
    return [lines componentsJoinedByString:@"\n"];
}

- (void)buildWindow {
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,680,580)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.minSize = NSMakeSize(600,500);
    _window.title = @"快捷聊天";
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    [_window center];
    _characters = [NSPopUpButton new];
    _characters.target = self;
    _characters.action = @selector(characterChanged:);
    [_characters setAccessibilityLabel:@"选择角色"];
    _conversations = [NSPopUpButton new];
    [_conversations setAccessibilityLabel:@"选择会话"];
    _conversations.target = self;
    _conversations.action = @selector(conversationCandidateChanged:);
    _bindButton = [self button:@"绑定" action:@selector(selectBinding:)];
    _create = [self button:@"新建会话" action:@selector(selectBinding:)];
    _retry = [self button:@"重新连接" action:@selector(reload:)];
    _send = [self button:@"发送 ⌘↩" action:@selector(send:)];
    _send.toolTip = @"回车换行，⌘ 回车发送";
    _onlyCurrent = [self button:@"只看本条" action:@selector(onlyCurrent:)];
    _onlyCurrent.toolTip = @"「只看本条。」本轮不附历史、记忆或人格，也不自动提取记忆。若也不希望本轮问答进入后续聊天，在正文前写「只聊一次。」。若只留本机，请写「这条别上云。」。三种方式均保留本机聊天记录。";
    _cancel = [self button:@"取消回复" action:@selector(cancel:)];
    _heading = [NSTextField labelWithString:@"尚未绑定会话"];
    _heading.font = [NSFont boldSystemFontOfSize:16];
    _status = [NSTextField wrappingLabelWithString:@""];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _guideText = [NSTextField wrappingLabelWithString:@""];
    _guideAction = [self button:@"" action:@selector(followGuide:)];
    _guide = [NSStackView stackViewWithViews:@[_guideText,_guideAction]];
    _guide.hidden = YES;
    NSStackView *choices = [NSStackView stackViewWithViews:@[_characters,_conversations,_bindButton,_create]];
    _conversations.translatesAutoresizingMaskIntoConstraints = NO;
    [_conversations.widthAnchor constraintLessThanOrEqualToConstant:220].active = YES;
    [_conversations setContentCompressionResistancePriority:NSLayoutPriorityDefaultLow forOrientation:NSLayoutConstraintOrientationHorizontal];
    _newCharacter = [self button:@"新建角色…" action:@selector(openProfile:)];
    _editProfile = [self button:@"编辑资料…" action:@selector(openProfile:)];
    _openSocial = [self button:@"关系与情绪…" action:@selector(openSocial:)];
    _openPersona = [self button:@"角色人格…" action:@selector(openPersona:)];
    _manage = [self button:@"管理角色…" action:@selector(openManager:)];
    _manageConversations = [self button:@"管理会话…" action:@selector(openConversationManager:)];
    NSStackView *profiles = [NSStackView stackViewWithViews:@[_newCharacter,_editProfile,_openPersona,_openSocial,_manage,_manageConversations]];
    _memoryButton = [self button:@"角色记忆" action:@selector(openMemory:)];
    _serviceButton = [self button:@"文字服务…" action:@selector(openService:)];
    _resetContext = [self button:@"重新开始上下文…" action:@selector(resetContext:)];
    NSStackView *buttons = [NSStackView stackViewWithViews:@[_send,_onlyCurrent,_cancel,_retry,_memoryButton,_serviceButton,_resetContext]];
    _mode = [NSTextField wrappingLabelWithString:@"当前连接 · 模式待确认"];
    _turns = [NSPopUpButton new];
    _turns.target = self;
    _turns.action = @selector(turnChanged:);
    [_turns setAccessibilityLabel:@"选择要核对的回合"];
    _basisButton = [self button:@"查看回合记忆依据" action:@selector(showBasis:)];
    _personaBasisButton = [self button:@"查看回合人格依据" action:@selector(showBasis:)];
    NSStackView *basisRow = [NSStackView stackViewWithViews:@[_turns,_basisButton,_personaBasisButton]];
    NSScrollView *history = [self editor:NO], *input = [self editor:YES];
    _turns.toolTip = @"阅读窗口内的回合。已选回合可在翻页后继续查看依据。";
    _older = [self button:@"更早消息" action:@selector(navigate:)];
    _newer = [self button:@"较新消息" action:@selector(navigate:)];
    _latest = [self button:@"回到最新" action:@selector(navigate:)];
    _retryPage = [self button:@"重试读取" action:@selector(navigate:)];
    _pageStatus = [NSTextField wrappingLabelWithString:@""];
    NSStackView *navigation = [NSStackView stackViewWithViews:@[_older,_newer,_latest,_retryPage,_pageStatus]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,_guide,choices,profiles,_mode,_status,navigation,history,basisRow,input,buttons,_notice]];
#ifdef NATIVE_DESKTOP
    _thumbnail = [NSImageView new];
    _thumbnail.imageScaling = NSImageScaleProportionallyUpOrDown;
    [_thumbnail.widthAnchor constraintEqualToConstant:52].active = YES;
    [_thumbnail.heightAnchor constraintEqualToConstant:48].active = YES;
    _fileLabel = [NSTextField labelWithString:@""];
    _fileLabel.maximumNumberOfLines = 2;
    _fileLabel.lineBreakMode = NSLineBreakByTruncatingTail;
    [_fileLabel.widthAnchor constraintEqualToConstant:320].active = YES;
    _insertFile = [self button:@"加入草稿" action:@selector(insertFile:)];
    _preview = [NSStackView stackViewWithViews:@[_thumbnail,_fileLabel,_insertFile,
        [self button:@"移除" action:@selector(clearPreview:)]]];
    [stack insertArrangedSubview:_preview atIndex:[stack.arrangedSubviews indexOfObject:input]];
    _preview.hidden = YES;
#endif
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 8;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-14],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14],
        [_mode.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [history.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [input.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [input.heightAnchor constraintEqualToConstant:80],
        [_characters.widthAnchor constraintLessThanOrEqualToConstant:190]
    ]];
}

#ifdef NATIVE_DESKTOP
- (void)openInbox:(NSDictionary *)scope {
    [self open];
    _inboxScope = scope.count ? [scope copy] : nil;
    if (!_inboxScope) _notice.stringValue = @"请先绑定角色和会话，再查看反思待审。";
    else [self refresh];
}
- (void)clearPreview:(id)sender {
    _preview.hidden = YES;
    _fileText = nil;
    _fileLabel.stringValue = @"";
    _thumbnail.image = nil;
}
- (void)insertFile:(id)sender {
    if (!_fileText || !_input.editable || _input.hasMarkedText || _busy || !_online) return;
    NSString *text = _input.string.length ? [@"\n" stringByAppendingString:_fileText] : _fileText;
    if (text.length + _input.string.length > 4000) {
        _notice.stringValue = @"加入后超过 4000 字，请精简草稿或文件后重试。";
        return;
    }
    [_window makeFirstResponder:_input];
    [_input insertText:text replacementRange:NSMakeRange(_input.string.length,0)];
    [self clearPreview:nil];
}
// Preview stays out of drafts and RPCs until the user explicitly inserts text.
- (BOOL)previewFile:(NSString *)name bytes:(NSData *)bytes image:(BOOL)image {
    NSImage *thumb = nil;
    NSString *text = nil;
    if (image) {
        CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)bytes,nil);
        if (!source) return NO;
        NSDictionary *properties = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source,0,nil));
        double pixels = [properties[(__bridge id)kCGImagePropertyPixelWidth] doubleValue] *
                        [properties[(__bridge id)kCGImagePropertyPixelHeight] doubleValue];
        NSDictionary *options = @{(__bridge id)kCGImageSourceCreateThumbnailFromImageAlways:@YES,
            (__bridge id)kCGImageSourceCreateThumbnailWithTransform:@YES,
            (__bridge id)kCGImageSourceThumbnailMaxPixelSize:@160};
        CGImageRef small = pixels > 0 && pixels <= 40000000 ?
            CGImageSourceCreateThumbnailAtIndex(source,0,(__bridge CFDictionaryRef)options) : nullptr;
        CFRelease(source);
        if (!small) return NO;
        thumb = [[NSImage alloc] initWithCGImage:small size:NSZeroSize];
        CGImageRelease(small);
    } else {
        if (memchr(bytes.bytes,0,bytes.length)) return NO;
        text = [[NSString alloc] initWithData:bytes encoding:NSUTF8StringEncoding];
        if (!text.length) return NO;
    }
    [self open];
    _fileText = text;
    _thumbnail.image = thumb;
    _thumbnail.hidden = !thumb;
    _insertFile.hidden = !text;
    NSString *summary = text ? [[text substringWithRange:[text rangeOfComposedCharacterSequencesForRange:
        NSMakeRange(0,MIN(96,text.length))]] componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet].firstObject :
        @"这里只能发送文字，图片不会加入消息";
    _fileLabel.stringValue = [NSString stringWithFormat:@"仅本机预览，未发送 · %@\n%@",name,summary];
    _preview.hidden = NO;
    [self controls];
    return YES;
}
#endif
- (NSNumber *)cognitionIdle {
    if (![_cognitionCapability boolValue]) return nil;
    return @(_online && !_archived && !_busy && !_operation.length && !_resetBusy && !_input.hasMarkedText && !_input.string.length);
}
- (BOOL)occupiesPresentation { return _window.visible || _busy; }
- (void)open {
    if (!_window) [self buildWindow];
    BOOL opening = !_window.visible;
    [NSApp activateIgnoringOtherApps:YES];
    [_window makeKeyAndOrderFront:nil];
    if (opening) { [self resetHistory]; [self reload:nil]; }
    if (!_timer.valid) {
        __weak QuickChat *weak = self;
        _timer = [NSTimer scheduledTimerWithTimeInterval:.35 repeats:YES block:^(NSTimer *t){ [weak refresh]; }];
        _timer.tolerance = .05;
    }
}

- (void)coreRestarted {
    [_social close];
    ++_resetBindingRevision;
    [_conversationManager invalidateSearch];
    [_service coreRestarted];
    [_memory connectionLost:@"unavailable"];
    [self resetHistory];
    if (_window.visible && !_busy) [self reload:nil];
    else [self controls];
}
- (void)invalidateReplyProjection {
    ++_sourceRevision;
    [self clearBasis];
    if (_delta.length && _history.string.length >= _committedLength) {
        [_history.textStorage deleteCharactersInRange:NSMakeRange(_committedLength, _history.string.length - _committedLength)];
        [_delta setString:@""];
        _offset = @0;
    }
}

- (void)memoryChanged:(NSString *)character {
    if ([_scope[@"character_id"] isEqual:character]) {
        [self invalidateReplyProjection];
        [self refresh];
    }
    [_social invalidate];
    [_persona memoryChanged:character];
}
- (void)openService:(id)sender { [_service open]; }
- (void)openManager:(id)sender { [_manager openForOwner:_managerOwner]; }
- (void)openConversationManager:(id)sender {
    if (!_conversationOwner) {
        _notice.stringValue = failure(@"conversation_unavailable");
        return;
    }
    [_conversationManager openForOwner:_conversationOwner character:_characters.selectedItem.representedObject select:nil];
}

- (void)conversationChanged:(NSDictionary *)current {
    if (![_scope[@"conversation_id"] isEqual:current[@"conversation_id"]] ||
        ![_scope[@"character_id"] isEqual:current[@"character_id"]]) return;
    BOOL archived = [current[@"state"] isEqual:@"archived"] || [current[@"character_state"] isEqual:@"archived"];
    if (![_conversationVersion isEqual:current[@"version"]] || archived != _archived) {
        [self invalidateReplyProjection];
        if (archived) {
            _archived = YES;
            _online = NO;
            _status.stringValue = @"角色或会话已归档，已保留历史与草稿";
            if (self.bindingArchived) self.bindingArchived(_scope, YES);
        }
        [self controls];
    }
    [self refresh];
}


- (void)lifecycleChanged:(NSDictionary *)current method:(NSString *)method {
    NSString *character = current[@"character_id"];
    if (![method isEqual:@"manage_copy"]) {
        [_conversationManager close];
        [_profile invalidateCharacter:character];
        [_social close];
        [_persona closeForCharacter:character];
        if ([_scope[@"character_id"] isEqual:character]) {
            ++_sourceRevision;
            [self clearBasis];
            [_memory connectionLost:@"archived"];
            if (_history.string.length > _committedLength)
                [_history.textStorage deleteCharactersInRange:NSMakeRange(_committedLength, _history.string.length - _committedLength)];
            [_delta setString:@""];
            _offset = @0;
            _online = NO;
            _archived = [current[@"state"] isEqual:@"archived"];
            if (self.bindingArchived) self.bindingArchived(_scope, _archived);
        }
    }
    BOOL selectCopy = [method isEqual:@"manage_copy"] && [current[@"state"] isEqual:@"active"];
    NSString *candidate = selectCopy ? character : _characters.selectedItem.representedObject;
    if (_busy) _refreshCandidate = candidate ?: @"";
    else [self choices:candidate ?: @""];
}

- (void)openSocial:(id)sender {
    [_social openForOwner:_socialOwner character:_characters.selectedItem.representedObject name:_characters.selectedItem.title];
}
- (void)openPersona:(id)sender {
    [_persona openForOwner:_personaOwner character:_characters.selectedItem.representedObject name:_characters.selectedItem.title];
}
- (void)openProfile:(id)sender {
    [_profile openForOwner:_ownerID character:sender == _editProfile ? _characters.selectedItem.representedObject : nil];
}
- (void)retryUnknown:(NSString *)original {
    if (_busy || !_online || _archived || !_boundOwner || !_contextGeneration || !_bindingGeneration ||
        _sendID || _verifyID || _operation || [self quotaExhausted]) {
        _notice.stringValue = @"请先核对连接、当前发送和可用额度，尚未重发。";
        return;
    }
    NSMutableDictionary *body = [_scope mutableCopy];
    [body addEntriesFromDictionary:@{@"retry_of":original, @"owner_id":_boundOwner,
        @"binding_generation":_bindingGeneration, @"context_generation":_contextGeneration}];
    _busy = YES;
    NSUInteger revision = ++_revision;
    [self controls];
    [self rpc:@"chat_submit" body:body done:^(NSDictionary *r) {
        self->_busy = NO;
        if (revision != self->_revision || !self->_window.visible) { [self controls]; return; }
        self->_verifyID = r[@"verify"] ?: r[@"submitted"];
        self->_notice.stringValue = self->_verifyID ? @"正在核对重发结果…" :
            ([r[@"settled"] isEqual:@"completed"] ? @"原回复已送达，无需重发。" : @"未能确认可以重发，请重新连接核对。");
        [self controls];
        [self refresh];
    }];
}

- (BOOL)textView:(NSTextView *)view clickedOnLink:(id)link atIndex:(NSUInteger)index {
    // Only links installed on a local receipt are actionable. Never open chat text as a URL.
    if (view != _history || index >= view.string.length) return YES;
    NSRange range;
    id token = [view.textStorage attribute:NSLinkAttributeName atIndex:index effectiveRange:&range];
    NSDictionary *action = _receiptLinks[[NSValue valueWithRange:range]];
    if (!action || ![token isEqual:link] || !_memoryButton.enabled) return YES;
    if (action[@"retry"]) {
        [self retryUnknown:action[@"operation"]];
        return YES;
    }
    id current = _memoryReceipts[action[@"operation"]];
    NSDictionary *receipt = action[@"receipt"];
    if ([current isKindOfClass:NSArray.class] ? ![current containsObject:receipt] : ![current isEqual:receipt]) return YES;
    [self clearBasis];
    if ([receipt[@"status"] isEqual:@"conflict"] || [receipt[@"status"] isEqual:@"plan_updated"]) {
        NSMutableDictionary *body = [_scope mutableCopy];
        body[@"binding_generation"] = _bindingGeneration;
        body[@"operation"] = action[@"operation"];
        body[@"candidate_id"] = receipt[@"candidate_id"];
        body[@"token"] = receipt[@"token"];
        body[@"choice"] = action[@"choice"];
        NSUInteger revision = _revision;
        [self rpc:@"cognition_resolve" body:body done:^(NSDictionary *r) {
            if (revision != self->_revision) return;
            self->_notice.stringValue = r[@"error"] ? @"更新已变化，请在角色记忆中核对。" :
                ([action[@"choice"] isEqual:@"restore"] ? @"已还原原日程。" : [action[@"choice"] isEqual:@"ignore"] ? @"已忽略这次更新。" : @"已确认更新。");
        }];
        return YES;
    }
    if (![_memory openReceipt:receipt withdraw:[action[@"withdraw"] boolValue]])
        _notice.stringValue = @"请先完成角色记忆窗口中的操作。";
    return YES;
}

- (void)openMemory:(id)sender { [self clearBasis]; [_memory open]; }
- (void)interruptAudio {
    _replyToRead = nil;
    if (_stopAudio) _stopAudio();
}
- (void)stop { [self interruptAudio]; [_conversationManager close]; [_service close]; [_manager close]; [_persona close]; [_social close]; [_profile close]; [self clearBasis]; [_memory close]; [_timer invalidate]; _timer = nil; }
- (void)windowWillClose:(NSNotification *)note {
#ifdef NATIVE_DESKTOP
    [self clearPreview:nil];
    _inboxScope = nil;
#endif
    ++_revision; ++_resetBindingRevision; [self stop];
}

- (NSURL *)resetJournal {
    return [_draftFile URLByAppendingPathExtension:@"context-reset"];
}

- (void)commitReset:(NSDictionary *)request {
    NSUInteger revision = _resetBindingRevision;
    _resetBusy = YES;
    [self controls];
    [self rpc:@"conversation_reset_context" body:request done:^(NSDictionary *reply) {
        self->_resetBusy = NO;
        if (revision != self->_resetBindingRevision || ![self->_pendingReset isEqual:request]) {
            [self controls];
            return;
        }
        NSString *error = reply[@"error"];
        if (error || ![reply[@"receipt"][@"context_generation"] isKindOfClass:NSNumber.class]) {
            self->_resetConflict = [error isEqual:@"version_conflict"] || [error isEqual:@"archived"];
            self->_notice.stringValue = self->_resetConflict ? @"会话已变化，请重新预览并确认。草稿已保留。" :
                [error isEqual:@"reset_unavailable"] ? failure(error) : @"重置结果待核对，请恢复原操作。草稿已保留。";
        } else {
            NSURL *journal = [self resetJournal];
            if (journal) [NSFileManager.defaultManager removeItemAtURL:journal error:nil];
            self->_pendingReset = nil;
            self->_resetConflict = NO;
            [self resetHistory];
            self->_notice.stringValue = @"Core 已确认重置，正在读取当前上下文。";
            [self refresh];
        }
        [self controls];
    }];
}

- (void)resetContext:(id)sender {
    if (_resetBusy || !_online || !_boundOwner || _archived || _input.hasMarkedText) return;
    if (_pendingReset && ![_pendingReset[@"owner_id"] isEqual:_boundOwner]) {
        _notice.stringValue = @"待核对操作属于原 Owner，请恢复原连接。";
        return;
    }
    if (_pendingReset && !_resetConflict) {
        [self commitReset:_pendingReset];
        return;
    }
    NSMutableDictionary *target = [_scope mutableCopy];
    target[@"owner_id"] = _boundOwner;
    NSUInteger revision = _resetBindingRevision;
    _resetBusy = YES;
    [self controls];
    [self rpc:@"conversation_reset_preview" body:target done:^(NSDictionary *preview) {
        self->_resetBusy = NO;
        [self controls];
        if (revision != self->_resetBindingRevision || !self->_window.visible) return;
        if (preview[@"error"]) {
            self->_notice.stringValue = failure(preview[@"error"]);
            return;
        }
        NSMutableDictionary *request = [target mutableCopy];
        for (NSString *key in @[@"expected_version", @"expected_permission_version", @"expected_context_generation", @"expected_user_seq"]) {
            if (![preview[key] isKindOfClass:NSNumber.class]) {
                self->_notice.stringValue = failure(@"reset_unavailable");
                return;
            }
            request[key] = preview[key];
        }
        request[@"request_key"] = self->_pendingReset[@"request_key"] ?: NSUUID.UUID.UUIDString;
        NSDictionary *pending = preview[@"pending"];
        NSString *name = [preview[@"title"] isKindOfClass:NSString.class] ?
            [NSString stringWithFormat:@"%@（会话 %@）", preview[@"title"], preview[@"number"]] :
            [NSString stringWithFormat:@"会话 %@", preview[@"number"]];
        NSAlert *sheet = [NSAlert new];
        sheet.messageText = [NSString stringWithFormat:@"为「%@ · %@」重新开始上下文？",preview[@"character_name"],name];
        sheet.informativeText = [NSString stringWithFormat:
            @"旧回复中有 %ld 个排队、%ld 个执行中、%ld 个结果待核对。确认后这些回复将结束投递。下次发送从新边界开始。历史、未发送草稿、获准记忆与人格、已用额度均保留。",
            (long)[pending[@"queued"] integerValue], (long)([pending[@"running"] integerValue]+
            [pending[@"dispatching"] integerValue]+[pending[@"cancelling"] integerValue]), (long)[pending[@"unknown"] integerValue]];
        [sheet addButtonWithTitle:@"取消"];
        [sheet addButtonWithTitle:@"重新开始"];
        self->_resetSheet = sheet;
        [sheet beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse answer) {
            self->_resetSheet = nil;
            if (answer != NSAlertSecondButtonReturn || revision != self->_resetBindingRevision || !self->_window.visible) return;
            NSURL *journal = [self resetJournal];
            if (journal && ![request writeToURL:journal error:nil]) {
                self->_notice.stringValue = @"原请求未能保存，请检查本机资料目录。";
                return;
            }
            self->_resetConflict = NO;
            self->_pendingReset = [request copy];
            [self commitReset:self->_pendingReset];
        }];
    }];
}

- (void)serviceChanged {
    [self invalidateReplyProjection];
    [_memory serviceChanged];
    [_memory refreshOverview];
    if (!_window.visible) return;
    if (_busy) _refreshCandidate = _characters.selectedItem.representedObject ?: @"";
    else [self choices:_characters.selectedItem.representedObject];
}

- (void)followGuide:(id)sender {
    if (!_guide.hidden && _guideTarget.enabled) [_guideTarget performClick:nil];
}

- (void)updateGuide {
    NSString *text = nil;
    NSButton *target = nil;
    NSString *character = _characters.selectedItem.representedObject;
    NSString *state = _route[@"status"];
    if (_route && [_create.title isEqual:@"继续新建"] && character && _conversationOwner) {
        text = @"上次新建的结果待核对。";
        target = _create;
    } else if (_route && !character && _ownerID) {
        text = @"桌宠外观和聊天角色分开设置。先给聊天角色取个名字。";
        target = _newCharacter;
    } else if (_route && character && _conversationOwner &&
               (![_scope[@"character_id"] isEqual:character] || _archived ||
                ![_scope[@"conversation_id"] isEqual:_conversations.selectedItem.representedObject])) {
        BOOL existing = _conversations.selectedItem.representedObject &&
            ![_choiceStates[_conversations.selectedItem.representedObject] isEqual:@"archived"];
        text = existing ? @"选择要聊天的会话并绑定，也可以新建。" : @"点「新建会话」选定聊天对象。文字服务可以稍后设置。";
        target = existing ? _bindButton : _create;
    } else if ([@[@"credential_missing",@"credential_source_mismatch"] containsObject:state ?: @""]) {
        text = @"本机连接缺少可用密钥，请核对文字服务设置后重新打开应用。";
    } else if ([@[@"unconfigured",@"disabled",@"configuration_changed",@"invalid_configuration",
                  @"approval_required",@"route_disabled_or_changed",@"model_unavailable"] containsObject:state ?: @""]) {
        text = [state isEqual:@"unconfigured"] ? @"发送前请设置文字服务。也可稍后设置，继续管理角色和会话。" :
            [state isEqual:@"disabled"] ? @"文字服务已停用，可核对后启用。" : @"请重新核对文字服务并应用配置。";
        target = _serviceButton;
    } else if ([self quotaExhausted]) {
        text = @"可在文字服务中调整额度。";
        target = _serviceButton;
    }
    _guideTarget = target;
    _guide.hidden = !text;
    _guideText.stringValue = text ?: @"";
    _guideAction.hidden = !target;
    // Show each action only once while the guide provides the same button.
    _newCharacter.hidden = target == _newCharacter;
    _create.hidden = target == _create;
    _bindButton.hidden = target == _bindButton;
    _guideAction.title = target.title ?: @"";
    _guideAction.enabled = !_busy && target.enabled;
}

- (void)controls {
    if (!_busy && _refreshCandidate) {
        NSString *candidate = _refreshCandidate;
        _refreshCandidate = nil;
        [self choices:candidate];
        return;
    }
    BOOL canRead = !_busy && (!_read || _readError) && (_online || _archived);
    BOOL fullHistory = [_contextGeneration integerValue] > 1 && _focus[@"context_generation"] &&
        ![_focus[@"older"] isKindOfClass:NSDictionary.class];
    _older.title = fullHistory ? @"浏览完整历史" : @"更早消息";
    _older.enabled = canRead && (fullHistory || [_focus[@"older"] isKindOfClass:NSDictionary.class]);
    _resetContext.enabled = !_busy && !_resetBusy && _scope.count && _boundOwner && _online && !_archived;
    _resetContext.title = _pendingReset ? (_resetConflict ? @"重新核对上下文…" : @"恢复上下文重置") : @"重新开始上下文…";
    _newer.enabled = canRead && [_focus[@"newer"] isKindOfClass:NSDictionary.class];
    _latest.enabled = canRead && (_browsing || _readError || _history.string.length);
    _retryPage.hidden = !_readError || [_readError isEqual:@"history_unavailable"];
    _retryPage.enabled = canRead;
    _manage.enabled = !_busy && _managerOwner != nil;
    _newCharacter.enabled = !_busy && _ownerID != nil;
    _openSocial.enabled = !_busy && _socialOwner && _characters.selectedItem.representedObject;
    _openPersona.enabled = !_busy && _personaOwner && _characters.selectedItem.representedObject;
    _editProfile.enabled = _newCharacter.enabled && _managerOwner && _characters.selectedItem.representedObject != nil;
    NSString *candidate = _conversations.selectedItem.representedObject;
    _bindButton.enabled = !_busy && candidate && ![_choiceStates[candidate] isEqual:@"archived"];
    _manageConversations.enabled = !_busy && _characters.selectedItem.representedObject != nil;
    _create.enabled = _manageConversations.enabled && _conversationOwner;
    _retry.enabled = _characters.enabled = _conversations.enabled = !_busy;
    _turns.enabled = _personaBasisButton.enabled = _basisButton.enabled = !_busy && _online && _turns.numberOfItems > 0;
    _memoryButton.enabled = !_busy && _online;
#ifdef NATIVE_DESKTOP
    _insertFile.enabled = !_busy && _online && _scope.count;
#endif
    _send.enabled = !_busy && _online && ![self quotaExhausted];
    _onlyCurrent.enabled = _send.enabled && _scope.count;
    _input.editable = !_busy && _scope.count;
    _cancel.enabled = !_busy && _online && [_turnState isEqual:@"running"];
    [self updateGuide];
}

- (BOOL)atHistoryEnd {
    return NSMaxY(_history.visibleRect) >= NSMaxY(_history.bounds) - 2;
}

- (void)scrollToLatest {
    // The quota guide changes the clip height. Finish both layouts before
    // scrolling, including the trailing inset below the final text glyph.
    [_window.contentView layoutSubtreeIfNeeded];
    [_history.layoutManager ensureLayoutForTextContainer:_history.textContainer];
    [_history scrollPoint:NSMakePoint(0, MAX(0, NSMaxY(_history.bounds) - NSHeight(_history.visibleRect)))];
}

- (void)navigate:(NSButton *)sender {
    if (sender == _latest && !_browsing && !_readError) {
        [self scrollToLatest];
        return;
    }
    if (sender != _retryPage) {
        _locateTarget = nil;
        _read = sender == _older ? @"older" : sender == _newer ? @"newer" : @"latest";
        if (sender == _older && ![_focus[@"older"] isKindOfClass:NSDictionary.class]) _read = @"all";
        _readCursor = sender == _older ? _focus[@"older"] :
            sender == _newer ? _focus[@"newer"] : nil;
    }
    _readError = nil;
    ++_readingGeneration;
    _pageStatus.stringValue = @"正在读取…";
    [self controls];
    [self refresh];
}

- (void)resetHistory {
    [self interruptAudio];
    ++_readingGeneration;
    _read = @"latest";
    _locateTarget = nil;
    _readCursor = nil;
    _scopeVersion = nil;
    _contextGeneration = nil;
    _readError = nil;
    _browsing = _turnPinned = _receiptChecked = NO;
    [_pages removeAllObjects];
    _ranges = nil;
    _readingRecord = nil;
    _pendingReceipt = nil;
    _focus = _memoryReceipts = _receiptLinks = nil;
    _pageStatus.stringValue = @"正在读取…";
    [self clearBasis];
    [_turns removeAllItems];
    [_persona bindReflection:nil];
    _bindingGeneration = _permission = _conversationVersion = nil;
    [self setMode:nil];
    [_memory clearSources];
    ++_revision;
    _acceptedID = _verifyID = nil;
    _operation = _epoch = _turnState = nil;
    _attempt = nil;
    _seq = _offset = @0;
    _committedLength = 0;
    _delta = [NSMutableString new];
    _history.string = @"";
    _online = NO;
}

// The installed app gives each canonical Core its own private UI directory.
- (NSURL *)draftFileFor:(NSDictionary *)scope {
    if (![[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] isAbsolutePath]) return nil;
    for (NSString *key in @[@"character_id", @"conversation_id"]) {
        NSString *value = scope[key];
        if (![value isKindOfClass:NSString.class] || !value.length || value.length > 64 ||
            [value rangeOfString:@"^[a-zA-Z0-9_-]+$" options:NSRegularExpressionSearch].length != value.length) return nil;
    }
    NSString *name = [NSString stringWithFormat:@"draft-%@.%@.plist", scope[@"character_id"],scope[@"conversation_id"]];
    NSString *prefs = [NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"];
    return [[[NSURL fileURLWithPath:prefs] URLByDeletingLastPathComponent] URLByAppendingPathComponent:name];
}

- (BOOL)persistInput {
    if (!_draftFile) return YES;
    NSError *error = nil;
    if (_input.string.length || _sendID) {
        NSDictionary *draft = @{@"text":[_input.string copy], @"operation":_sendID ?: @"", @"submitted_text":_sendText ?: @"", @"owner":_sendOwner ?: @"", @"edited_since_send":@(_editedSinceSend)};
        if ([draft writeToURL:_draftFile error:&error]) return YES;
    } else if ([NSFileManager.defaultManager removeItemAtURL:_draftFile error:&error] || error.code == NSFileNoSuchFileError)
        return YES;
    _notice.stringValue = @"草稿保存失败，请检查本机资料目录";
    return NO;
}
- (void)inputChanged:(NSNotification *)note {
    [self interruptAudio];
    if (!_input.hasMarkedText) {
        if (_sendID) _editedSinceSend = YES;
        [self persistInput];
    }
}

- (void)takeScope:(NSDictionary *)scope {
    if (![_scope isEqual:scope]) {
        [_social close];
        ++_resetBindingRevision;
        [_memory bind:@{} title:@"正在校验角色与会话"];
        NSString *old = _scope[@"conversation_id"];
        if (old && (_input.string.length || _sendID))
            _drafts[old] = @[[_input.string copy], _sendID ?: @"", _sendText ?: @"", _sendOwner ?: @"", @(_editedSinceSend)];
        else if (old) [_drafts removeObjectForKey:old];
        NSArray *draft = scope[@"conversation_id"] ? _drafts[scope[@"conversation_id"]] : nil;
        _input.string = draft ? draft[0] : @"";
        _sendID = draft && [draft[1] length] ? draft[1] : nil;
        _sendText = draft ? draft[2] : nil;
        _sendOwner = draft && [draft[3] length] ? draft[3] : nil;
        _editedSinceSend = draft && [draft[4] boolValue];
        _scope = scope;
        _notice.stringValue = @"";
        _draftFile = [self draftFileFor:scope];
        NSURL *journal = [self resetJournal];
        _pendingReset = journal ? [NSDictionary dictionaryWithContentsOfURL:journal error:nil] : nil;
        _resetConflict = NO;
        _boundOwner = nil;
        if (_draftFile) {
            NSDictionary *record = [NSDictionary dictionaryWithContentsOfURL:_draftFile error:nil];
            if ([record[@"text"] isKindOfClass:NSString.class] &&
                [record[@"operation"] isKindOfClass:NSString.class] && [record[@"submitted_text"] isKindOfClass:NSString.class]) {
                _input.string = record[@"text"];
                _sendID = [record[@"operation"] length] ? record[@"operation"] : nil;
                _sendText = _sendID ? record[@"submitted_text"] : nil;
                _editedSinceSend = [record[@"edited_since_send"] boolValue];
                _sendOwner = [record[@"owner"] length] ? record[@"owner"] : nil;
            }
        }
    }
    [self resetHistory];
}

- (void)fill:(NSPopUpButton *)popup items:(NSArray *)items selected:(NSString *)selected {
    [popup removeAllItems];
    NSCountedSet *names = [[NSCountedSet alloc] initWithArray:[items valueForKey:@"name"]];
    for (NSDictionary *row in items) {
        // NSMenu accepts duplicate display names; each item retains its own scoped identifier.
        NSString *title = row[@"name"];
        if ([names countForObject:title] > 1)
            title = [NSString stringWithFormat:@"%@ · %@", title, row[@"id"]];
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
        item.representedObject = row[@"id"];
        [popup.menu addItem:item];
    }
    NSInteger index = selected ? [popup indexOfItemWithRepresentedObject:selected] : -1;
    if (index >= 0) [popup selectItemAtIndex:index];
    else if (popup.numberOfItems) [popup selectItemAtIndex:0];
}

- (void)reload:(id)sender { _receiptChecked = NO; [self choices:nil]; }
- (void)conversationCandidateChanged:(id)sender { [self controls]; }
- (void)characterChanged:(id)sender {
    [_memory close];
    [_conversationManager close];
    [_persona close]; [_social close];
    [_profile close];
    [self choices:_characters.selectedItem.representedObject];
}
- (void)choices:(NSString *)candidate {
    if (_busy) return;
    [self clearBasis];
    _busy = YES;
    NSUInteger revision = ++_revision;
    _route = nil;
    _status.stringValue = @"正在连接…";
    [self controls];
    [self rpc:@"chat_choices" body:candidate ? @{@"character_id":candidate} : @{} done:^(NSDictionary *r){
        self->_busy = NO;
        if (!self->_window.visible || revision != self->_revision) {
            if (self->_window.visible) [self reload:nil];
            return;
        }
        self->_unboundChoices = !self->_scope.count ? r : nil;
        self->_nextChoicesRead = NSProcessInfo.processInfo.systemUptime + 3;
        if (r[@"error"]) {
            [self->_manager close];
            self->_managerOwner = nil;
            self->_conversationOwner = nil;
            [self->_conversationManager close];
            [self->_social close]; self->_socialOwner = nil;
            self->_personaOwner = nil;
            [self->_persona close];
            self->_ownerID = nil;
            self->_online = NO;
            [self invalidateReplyProjection];
            [self setMode:nil];
            [self->_memory connectionLost:r[@"error"]];
            self->_status.stringValue = failure(r[@"error"]);
        } else {
            if ((self->_ownerID && ![self->_ownerID isEqual:r[@"owner_id"]]) ||
                (self->_characters.selectedItem && ![self->_characters.selectedItem.representedObject isEqual:r[@"character"]])) {
                [self->_profile close];
                [self->_memory close];
                [self->_conversationManager close];
            }
            if (![self->_personaOwner isEqual:r[@"owner_id"]] || [r[@"persona_review"] integerValue] != 1 ||
                ![self->_characters.selectedItem.representedObject isEqual:r[@"character"]]) [self->_persona close];
            NSString *managerOwner = [r[@"lifecycle_receipts"] integerValue] == 1 ? r[@"owner_id"] : nil;
            if (![self->_managerOwner isEqual:managerOwner]) [self->_manager close];
            self->_managerOwner = managerOwner;
            NSString *conversationOwner = [r[@"conversation_manager"] integerValue] == 1 ? r[@"owner_id"] : nil;
            if (![self->_conversationOwner isEqual:conversationOwner]) [self->_conversationManager close];
            self->_conversationOwner = conversationOwner;
            self->_manageConversations.toolTip = self->_create.toolTip = conversationOwner ?
                nil : failure(@"conversation_unavailable");
            self->_create.title = [r[@"pending_create"] boolValue] ? @"继续新建" : @"新建会话";
            self->_manage.toolTip = managerOwner ? nil : @"本机 Core 未提供角色生命周期回执";
            self->_personaOwner = [r[@"persona_review"] integerValue] == 1 ? r[@"owner_id"] : nil;
            NSString *socialOwner = [r[@"social_companion"] integerValue] == 1 ? r[@"owner_id"] : nil;
            if (![self->_socialOwner isEqual:socialOwner] || ![self->_characters.selectedItem.representedObject isEqual:r[@"character"]])
                [self->_social close];
            self->_socialOwner = socialOwner;
            self->_openSocial.toolTip = socialOwner ? nil : @"请升级本机 Core 以审核关系与角色情绪";
            self->_openPersona.toolTip = self->_personaOwner ? nil : @"本机 Core 未提供人格审核能力";
            self->_observationCapability = r[@"role_observation"];
            self->_cognitionCapability = r[@"continuous_memory"];
            self->_followupCapability = r[@"proactive_followup"];
            self->_autoFollowupCapability = r[@"proactive_auto_followup"];
            self->_overviewCapability = r[@"memory_overview"];
            self->_companionCapability = r[@"proactive_companion"];
            self->_assistedCapability = r[@"assisted_memory"];
            self->_ownerID = [r[@"profile_receipts"] integerValue] == 1 ? r[@"owner_id"] : nil;
            self->_newCharacter.toolTip = self->_ownerID ? nil : @"请升级本机 Core 以保存角色资料";
            self->_editProfile.toolTip = managerOwner ? nil : @"请升级本机 Core 以校验编辑时的角色状态";
            NSDictionary *binding = r[@"binding"];
            if (!candidate && ![self->_scope isEqual:binding]) [self takeScope:binding];
            [self showRoute:r];
            [self fill:self->_characters items:r[@"characters"] selected:r[@"character"]];
            NSMutableDictionary *states = [NSMutableDictionary new];
            for (NSDictionary *choice in r[@"conversations"]) states[choice[@"id"]] = choice[@"state"];
            self->_choiceStates = states;
            [self fill:self->_conversations items:r[@"conversations"] selected:binding[@"conversation_id"]];
            if (!binding.count) {
                self->_heading.stringValue = @"还没开始聊天";
                self->_pageStatus.stringValue = @"选好会话后，这里会显示聊天记录";
            }
            if (binding[@"conversation_id"] && [binding[@"character_id"] isEqual:r[@"character"]]) {
                NSInteger i = [self->_characters indexOfItemWithRepresentedObject:binding[@"character_id"]];
                NSString *name = i >= 0 ? [self->_characters itemAtIndex:i].title : @"已失效角色";
                self->_heading.stringValue = [NSString stringWithFormat:@"%@ · %@", name,
                    [self->_conversations.selectedItem.representedObject isEqual:binding[@"conversation_id"]]
                      ? self->_conversations.titleOfSelectedItem : @"已失效会话"];
            }
            self->_status.stringValue = binding.count ? @"正在校验绑定…" : @"本机服务已连接";
        }
        [self controls];
        if (!r[@"error"]) [self refresh];
    }];
}

- (void)selectBinding:(id)sender {
    NSString *character = _characters.selectedItem.representedObject;
    if (_busy || !character) return;
    if (sender != _create) {
        NSString *conversation = _conversations.selectedItem.representedObject;
        if (_bindButton.enabled && conversation)
            [self bindSelection:@{@"character_id":character,@"conversation_id":conversation} acknowledge:nil];
        return;
    }
    if (!_conversationOwner) return;
    NSDictionary *target = @{@"owner_id":_conversationOwner,@"character_id":character};
    _busy = YES;
    NSUInteger revision = ++_revision;
    [self controls];
    [self rpc:@"chat_prepare_create" body:target done:^(NSDictionary *reply) {
        self->_busy = NO;
        if (self->_refreshCandidate && ![character isEqual:self->_refreshCandidate]) {
            [self controls];
            return;
        }
        if (!self->_window.visible || revision != self->_revision ||
            ![character isEqual:self->_characters.selectedItem.representedObject]) {
            if (self->_window.visible) [self choices:self->_characters.selectedItem.representedObject];
            else [self controls];
            return;
        }
        NSDictionary *current = reply[@"current"];
        if (!current) {
            self->_notice.stringValue = [failure(reply[@"error"] ?: @"unavailable")
                stringByAppendingString:@"。可通过「继续新建」核对原请求。"];
            [self choices:character];
            return;
        }
        if (![current[@"state"] isEqual:@"active"] || ![current[@"character_state"] isEqual:@"active"]) {
            self->_notice.stringValue = @"原会话已创建并归档。恢复原会话后可继续绑定。";
            [self->_conversationManager openForOwner:target[@"owner_id"] character:character select:current];
            [self controls];
            return;
        }
        NSMutableDictionary *selection = [target mutableCopy];
        selection[@"conversation_id"] = current[@"conversation_id"];
        NSMutableDictionary *acknowledge = [target mutableCopy];
        acknowledge[@"request_key"] = reply[@"request_key"];
        [self bindSelection:selection acknowledge:acknowledge];
    }];
}

- (BOOL)boundToTarget:(NSDictionary *)target {
    return [_scope[@"character_id"] isEqual:target[@"character_id"]] &&
           [_scope[@"conversation_id"] isEqual:target[@"conversation_id"]] &&
           [_conversationOwner isEqual:target[@"owner_id"]];
}

- (void)prepareLocation:(NSDictionary *)target {
    ++_readingGeneration;
    _locateTarget = target;
    _read = @"locate";
    _readCursor = nil;
    _readError = nil;
    [_window makeKeyAndOrderFront:nil];
}

- (void)continueAtTarget:(NSDictionary *)target {
    if (_busy || !_window.visible || ![_conversationOwner isEqual:target[@"owner_id"]]) return;
    if ([self boundToTarget:target]) {
        [self prepareLocation:target];
        [self refresh];
    } else {
        [self bindSelection:@{@"owner_id":target[@"owner_id"], @"character_id":target[@"character_id"],
                              @"conversation_id":target[@"conversation_id"], @"target":target} acknowledge:nil];
    }
}

- (void)bindSelection:(NSDictionary *)body acknowledge:(NSDictionary *)acknowledge {
    if (_busy || !_window.visible) return;
    ++_resetBindingRevision;
    [self clearBasis];
    _busy = YES;
    ++_revision;
    [self controls];
    _bind(body, ^(NSDictionary *reply){
        if (!reply[@"binding"]) {
            self->_busy = NO;
            self->_notice.stringValue = failure(reply[@"error"] ?: @"unavailable");
            if (acknowledge) self->_create.title = @"继续新建";
            [self controls];
            [self refresh];
            return;
        }
        [self takeScope:reply[@"binding"]];
        if (body[@"target"]) [self prepareLocation:body[@"target"]];
        if (acknowledge) {
            [self rpc:@"chat_ack_create" body:acknowledge done:^(NSDictionary *result) {
                self->_busy = NO;
                [self reload:nil];
            }];
        } else {
            self->_busy = NO;
            [self reload:nil];
        }
    });
}

- (void)refresh {
    [_social follow];
#ifdef PET_INSTRUMENTATION
    if (_pauseStream) return;
#endif
    if (!_window.visible || _busy || _polling) return;
    if (!_scope.count) {
        NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
        if (!_unboundChoices || now < _nextChoicesRead) return;
        _nextChoicesRead = now + 3;
        _polling = YES;
        NSUInteger revision = _revision;
        NSString *candidate = _characters.selectedItem.representedObject;
        [self rpc:@"chat_choices" body:candidate ? @{@"character_id":candidate} : @{} done:^(NSDictionary *r) {
            self->_polling = NO;
            if (!self->_window.visible || self->_busy || revision != self->_revision || [r isEqual:self->_unboundChoices]) return;
            [self choices:[r[@"binding"] count] ? nil : candidate];
        }];
        return;
    }
    _polling = YES;
    NSUInteger revision = _revision;
    NSMutableDictionary *body = [_scope mutableCopy];
    NSUInteger sourceRevision = _sourceRevision;
    NSUInteger reading = _readingGeneration;
    NSString *read = _readError ? @"hold" : (_read ?: (_browsing ? @"hold" : @"follow"));
    body[@"read"] = read;
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    if (_memory.watchingUse && now >= _nextServiceRead) {
        body[@"observe_service"] = @YES;
        _nextServiceRead = now + 2;
    }
    if ([read isEqual:@"locate"] && _locateTarget) body[@"target"] = _locateTarget;
    if (_scopeVersion) body[@"scope_version"] = _scopeVersion;
    if (_readCursor) body[@"cursor"] = _readCursor;
    if (_sendID && !_receiptChecked && (_sendOwner || _ownerID)) {
        body[@"pending_operation"] = _sendID;
        body[@"pending_owner"] = _sendOwner ?: _ownerID;
    } else if (_verifyID && _boundOwner) {
        body[@"pending_operation"] = _verifyID;
        body[@"pending_owner"] = _boundOwner;
    }
#ifdef PET_INSTRUMENTATION
    NSTimeInterval started = NSProcessInfo.processInfo.systemUptime;
#endif
    body[@"seq"] = _seq;
    [self rpc:@"chat_snapshot" body:body done:^(NSDictionary *r){
        self->_polling = NO;
        if (revision != self->_revision || sourceRevision != self->_sourceRevision || reading != self->_readingGeneration || !self->_window.visible) {
#ifdef PET_INSTRUMENTATION
            if (self->_traceStream) evidence(@{@"kind":@"chat_prefix_retired", @"request_revision":@(revision),
                                                @"window_revision":@(self->_revision)});
#endif
            return;
        }
        BOOL entering = !self->_online && !self->_locateTarget;
        self->_online = r[@"error"] == nil;
        if (!self->_online) {
            self->_receiptChecked = NO;
            if (!self->_verifyID) self->_verifyID = self->_acceptedID ?: self->_operation;
            if (self->_sendID || self->_verifyID) self->_notice.stringValue = @"连接中断，恢复后将核对原发送，不会自动重发。";
            [self clearBasis];
            [self invalidateReplyProjection];
            [self setMode:nil];
            [self->_memory connectionLost:r[@"error"]];
            if ([r[@"error"] isEqual:@"archived"] || [r[@"error"] isEqual:@"not_found"])
                [self resetHistory];
            self->_status.stringValue = failure(r[@"error"]);
            [self controls];
            return;
        }
        BOOL archived = [r[@"archived"] boolValue];
        NSNumber *permission = r[@"permission_version"];
        BOOL rotated = self->_permission && ![self->_permission isEqual:permission];
        if (rotated || (archived && !self->_archived && [r[@"character_state"] isEqual:@"archived"])) {
            [self->_profile invalidateCharacter:self->_scope[@"character_id"]];
            [self->_social close];
            [self->_persona closeForCharacter:self->_scope[@"character_id"]];
        }
        if (rotated) {
            [self->_conversationManager invalidateSearch];
            [self->_memory connectionLost:@"archived"];
            [self resetHistory];
            self->_permission = permission;
            self->_archived = archived;
            if (self.bindingArchived) self.bindingArchived(self->_scope, YES);
            [self controls];
            [self refresh];
            return;
        }
        self->_permission = permission;
        self->_conversationVersion = r[@"conversation_version"];
        self->_archived = archived;
        if (self.validatedBinding) self.validatedBinding(self->_scope);
        if (self.bindingArchived) self.bindingArchived(self->_scope, archived);
        BOOL rotatedWindow = self->_scopeVersion && ![self->_scopeVersion isEqual:r[@"scope_version"]];
        if (rotatedWindow) {
            [self resetHistory];
            [self->_memory clearSources];
            self->_online = !archived;
            self->_archived = archived;
            self->_permission = permission;
            self->_conversationVersion = r[@"conversation_version"];
        }
        self->_scopeVersion = r[@"scope_version"];
        self->_boundOwner = r[@"owner_id"];
        self->_contextGeneration = r[@"context_generation"];
        NSDictionary *page = [r[@"page"] isKindOfClass:NSDictionary.class] ? r[@"page"] : nil;
        if (page && ([page[@"items"] count] > HistoryRowsPerPage ||
            [NSJSONSerialization dataWithJSONObject:page options:NSJSONWritingWithoutEscapingSlashes error:nil].length > HistoryPageBytes)) {
            NSMutableDictionary *invalid = [r mutableCopy];
            invalid[@"page"] = NSNull.null;
            invalid[@"page_error"] = @"invalid_page";
            r = invalid;
        }
        if ([r[@"page_error"] isKindOfClass:NSString.class]) {
            self->_readError = r[@"page_error"];
            if (!self->_read) self->_read = @"latest";
        }
        NSDictionary *receipt = r[@"receipt"];
        if (!rotatedWindow && !archived && [receipt isKindOfClass:NSDictionary.class] &&
            [self->_sendID isEqual:receipt[@"operation"]]) {
            NSString *state = receipt[@"state"];
            self->_receiptChecked = ![state isEqual:@"pending"];
            if ([state isEqual:@"pending"] || [state isEqual:@"not_found"]) {
                self->_notice.stringValue = [state isEqual:@"pending"] ? @"发送结果待核对，连接恢复后自动查询" : @"未找到原发送记录，草稿已保留";
            } else {
                if (!self->_editedSinceSend && [self->_input.string isEqual:self->_sendText]) self->_input.string = @"";
                self->_sendID = self->_sendText = self->_sendOwner = nil;
                self->_verifyID = receipt[@"operation"];
                [self persistInput];
            }
        }
        if (!rotatedWindow && !archived && [receipt isKindOfClass:NSDictionary.class] &&
            [self->_verifyID isEqual:receipt[@"operation"]]) {
            NSString *state = receipt[@"state"];
            NSDictionary *labels = @{@"completed":@"原发送已结束 · 回复已保存", @"failed":@"原发送已结束 · 回复失败",
                @"cancelled":@"原发送已结束 · 已取消", @"unknown":@"原发送已结束 · 未确认回复，可在记录中手动重发。",
                @"not_found":@"未找到原发送记录，未自动重发。"};
            self->_notice.stringValue = labels[state] ?: ([state isEqual:@"pending"] ? @"发送结果待核对…" : @"原消息已受理，正在等待回复。");
            if (labels[state]) self->_verifyID = nil;
        }
        BOOL follow = [self render:r];
#ifdef PET_INSTRUMENTATION
        if ([r[@"page"] isKindOfClass:NSDictionary.class]) {
            ++self->_pageReads;
            self->_pageMS = (NSProcessInfo.processInfo.systemUptime - started) * 1000;
        }
#endif
        if (archived) {
            self->_online = NO;
            [self clearBasis];
            [self->_memory connectionLost:@"archived"];
            self->_status.stringValue = @"角色或会话已归档，已保留历史与草稿";
        }
        [self controls];
        if (follow) [self scrollToLatest];
        if (entering && self->_online && self->_input.editable &&
            self->_window.firstResponder == self->_history && !self->_history.selectedRange.length)
            [self->_window makeFirstResponder:self->_input];
    }];
}

- (NSUInteger)readingIndex {
    NSRect viewport = _history.visibleRect;
    NSValue *value = _readingRecord ? _ranges[_readingRecord] : nil;
    if (value && fabs(viewport.origin.y-_restoredY) < 0.5 && _recordOffset < value.rangeValue.length) {
        NSUInteger index = value.rangeValue.location + _recordOffset;
        NSLayoutManager *layout = _history.layoutManager;
        NSUInteger glyph = [layout glyphIndexForCharacterAtIndex:index];
        NSRect line = [layout lineFragmentRectForGlyphAtIndex:glyph effectiveRange:nil];
        line.origin.y += _history.textContainerOrigin.y;
        // After Unicode reflow the anchored character can move across the same
        // visible line. Keep its identity only while that line is actually visible.
        if (NSMaxY(line) > NSMinY(viewport) && NSMinY(line) < NSMaxY(viewport)) return index;
    }
    return [_history characterIndexForInsertionAtPoint:NSMakePoint(_history.textContainerOrigin.x,viewport.origin.y+1)];
}

- (BOOL)render:(NSDictionary *)r {
    BOOL atEnd = [self atHistoryEnd];
    BOOL exhausted = [self quotaExhausted];
    NSMutableString *added = [NSMutableString new];
    NSMutableDictionary *binding = [_scope mutableCopy];
    if (_personaBasis && _basis.shown && (![_basisEligibility isEqual:r[@"basis_revision"]] ||
        (_basisExpires && NSDate.date.timeIntervalSince1970 * 1000 >= _basisExpires.doubleValue))) [self clearBasis];
    _basisEligibility = r[@"basis_revision"];
    [self showRoute:r];
    NSInteger index = [_characters indexOfItemWithRepresentedObject:_scope[@"character_id"]];
    NSString *name = index >= 0 ? [_characters itemAtIndex:index].title : @"已归档角色";
    NSString *title = [r[@"title"] isKindOfClass:NSString.class] ? r[@"title"] :
        [NSString stringWithFormat:@"会话 %@",r[@"number"]];
    _heading.stringValue = [NSString stringWithFormat:@"%@ · %@",name,title];
    _bindingGeneration = r[@"binding_generation"];
    binding[@"binding_generation"] = _bindingGeneration;
    if ([r[@"owner_id"] isKindOfClass:NSString.class]) binding[@"owner_id"] = r[@"owner_id"];
    binding[@"continuous_memory"] = _cognitionCapability ?: @0;
    [_persona bindReflection:(!_archived && [_observationCapability boolValue]) ? binding : nil];
#ifdef NATIVE_DESKTOP
    if (_inboxScope) {
        BOOL valid = [_scope isEqual:_inboxScope] && !_archived && [_observationCapability boolValue] &&
            [_cognitionCapability boolValue] && [_personaOwner isEqual:binding[@"owner_id"]] && index >= 0;
        _inboxScope = nil;
        if (valid) {
            [_persona openForOwner:_personaOwner character:_scope[@"character_id"] name:name];
            [_persona showReflectionInbox];
        } else _notice.stringValue = @"当前绑定无法查看反思待审，请核对会话与记忆权限。";
    }
#endif
    if (!_archived) {
        NSMutableDictionary *memoryBinding = [binding mutableCopy];
        memoryBinding[@"role_observation"] = _observationCapability ?: @0;
        memoryBinding[@"assisted_memory"] = _assistedCapability ?: @0;
        memoryBinding[@"proactive_followup"] = _followupCapability ?: @0;
        memoryBinding[@"proactive_auto_followup"] = _autoFollowupCapability ?: @0;
        memoryBinding[@"proactive_companion"] = _companionCapability ?: @0;
        memoryBinding[@"memory_overview"] = _overviewCapability ?: @0;
        if ([_overviewCapability boolValue]) {
            memoryBinding[@"stamp"] = r[@"overview_stamp"];
            memoryBinding[@"core_generation"] = r[@"core_generation"];
        }
        [_memory bind:memoryBinding title:_heading.stringValue];
        [_memory observeBasis:r[@"basis_revision"] route:_route];
    }
    NSDictionary *page = [r[@"page"] isKindOfClass:NSDictionary.class] ? r[@"page"] : nil;
    NSDictionary *receipts = [r[@"memory_receipts"] isKindOfClass:NSDictionary.class] ? r[@"memory_receipts"] : @{};
    // Only a new committed row for our own send can start narration. Never
    // replay cached pages, history navigation, streamed deltas or restored drafts.
    if (_replyToRead && page && !_browsing && !_read && !_archived && _window.visible) {
        for (NSDictionary *row in page[@"items"]) {
            if ([_replyToRead isEqual:row[@"operation"]] && [row[@"kind"] isEqual:@"assistant"]) {
                _replyToRead = nil;
                if (_readReply && [row[@"content"] isKindOfClass:NSString.class]) _readReply(row[@"content"]);
                break;
            }
        }
    }
    BOOL refreshReceipts = !page && !_read && !_readError && (_browsing || [_seq isEqual:r[@"high"]])
        && ![_memoryReceipts isEqual:receipts];
    if (refreshReceipts) page = _focus;
    if (page) {
        _memoryReceipts = receipts;
        _pendingReceipt = [r[@"pending_receipt"] isKindOfClass:NSString.class] ? r[@"pending_receipt"] : nil;
    }
    CGFloat reserve = 0;
    NSMutableDictionary<NSValue *, NSDictionary *> *links = [NSMutableDictionary dictionary];
    NSMutableArray<NSValue *> *tags = [NSMutableArray array];
    NSDictionary *oldRanges = _ranges;
    NSRange selection = _history.selectedRange;
    NSString *selectedText = page && selection.length ? [_history.string substringWithRange:selection] : nil;
    BOOL jumpLatest = page && [_read isEqual:@"latest"];
    NSLayoutManager *layout = _history.layoutManager;
    NSPoint origin = _history.textContainerOrigin;
    NSPoint top = _history.visibleRect.origin;
    NSUInteger glyph = 0, visibleIndex = 0;
    CGFloat inset = 0;
    if (page && layout.numberOfGlyphs) {
        visibleIndex = [self readingIndex];
        visibleIndex = MIN(visibleIndex, _history.string.length-1);
        glyph = [layout glyphIndexForCharacterAtIndex:visibleIndex];
        // At the top edge the text container has padding, which is not part of the
        // first record. Carrying a negative offset into the middle reveals the prior line.
        inset = MAX(0, top.y - origin.y - [layout lineFragmentRectForGlyphAtIndex:glyph effectiveRange:nil].origin.y);
    }
    NSDictionary *located = page && [_read isEqual:@"locate"] ? _locateTarget : nil;
    NSRange locatedMatch = NSMakeRange(NSNotFound, 0);
    if (page) {
        BOOL older = [_read isEqual:@"older"], newer = [_read isEqual:@"newer"];
        if (!refreshReceipts) _browsing = older || newer || located || [_read isEqual:@"all"];
        NSDictionary *previous = _focus;
        NSSet *nextIDs = [NSSet setWithArray:[page[@"items"] valueForKey:@"seq"]];
        BOOL separated = refreshReceipts && _separatedPages;
        if (_browsing && !refreshReceipts) {
            NSNumber *anchor = nil;
            for (NSNumber *key in oldRanges) {
                if (NSLocationInRange(visibleIndex,[oldRanges[key] rangeValue])) { anchor = key; break; }
            }
            if (anchor && ![nextIDs containsObject:anchor]) {
                for (NSDictionary *part in _pages) {
                    if ([[part[@"items"] valueForKey:@"seq"] containsObject:anchor]) {
                        separated = part != _focus;
                        previous = part;
                        break;
                    }
                }
            }
        }
        _readingRecord = nil;
        _focus = page;
        if (!refreshReceipts) {
            [_pages removeAllObjects];
            [_pages addObject:page];
        }
        if (!refreshReceipts && _browsing && !located && ![_read isEqual:@"all"] && previous && _pages.count < HistoryPageLimit) {
            // A byte-limited page traversed in reverse may intersect the preserved
            // page without containing the reader's anchor. Keep its other records.
            NSMutableArray *remaining = [NSMutableArray array];
            for (NSDictionary *row in previous[@"items"]) {
                if ([nextIDs containsObject:row[@"seq"]]) separated = NO;
                else [remaining addObject:row];
            }
            if (remaining.count) [_pages addObject:@{@"items":remaining}];
        }
        NSMenuItem *pinned = _turnPinned && !located ? [_turns.selectedItem copy] : nil;
        [_turns removeAllItems];
        NSMutableArray *rows = [NSMutableArray array];
        for (NSDictionary *part in _pages) [rows addObjectsFromArray:part[@"items"]];
        [rows sortUsingDescriptors:@[[NSSortDescriptor sortDescriptorWithKey:@"seq" ascending:YES]]];
        NSNumber *divider = nil;
        _separatedPages = separated;
        if (separated && _pages.count == 2) {
            NSNumber *left = [_pages.firstObject[@"items"] firstObject][@"seq"];
            NSNumber *right = [_pages.lastObject[@"items"] firstObject][@"seq"];
            divider = [left compare:right] == NSOrderedAscending ? right : left;
        }
        [_memory replaceSources:rows];
        NSMutableDictionary *ranges = [NSMutableDictionary dictionary];
        for (NSDictionary *row in rows) {
            if ([divider isEqual:row[@"seq"]]) [added appendString:@"〔另一阅读页〕\n\n"];
            NSUInteger start = added.length;
            NSString *kind = row[@"kind"];
            NSString *content = [row[@"content"] isKindOfClass:NSString.class] ? row[@"content"] : @"〔正文已省略〕";
            if ([kind isEqual:@"user"]) {
                NSUInteger end = MIN(content.length,18u);
                if (end < content.length) end = [content rangeOfComposedCharacterSequenceAtIndex:end].location;
                NSString *snippet = [content substringToIndex:end];
                NSString *label = [NSString stringWithFormat:@"#%@　%@",row[@"seq"],snippet];
                NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:label action:nil keyEquivalent:@""];
                item.representedObject = @{@"operation":row[@"operation"], @"turn_id":row[@"turn_id"]};
                [_turns.menu addItem:item];
            }
            if ([kind isEqual:@"user"] || [kind isEqual:@"assistant"]) {
                reserve = 0;
                NSString *speaker = [kind isEqual:@"user"] ? @"我" : @"回复";
                if ([row[@"message_id"] isEqual:located[@"message_id"]] && [row[@"content"] isKindOfClass:NSString.class]) {
                    locatedMatch = [content rangeOfString:located[@"query"] options:NSLiteralSearch];
                    if (locatedMatch.location != NSNotFound) locatedMatch.location += start + speaker.length + 1;
                }
                [added appendFormat:@"%@　%@\n", speaker, content];
                if ([kind isEqual:@"assistant"] && row[@"operation"]) {
                    id group = receipts[row[@"operation"]];
                    // Reserve up to three pairs of lines on the *last* pending reply.
                    // Exchanging this space for receipts keeps a draft or a
                    // reading anchor stationary. Never add copyable filler.
                    if (!_browsing && [_pendingReceipt isEqual:row[@"operation"]]) {
                        NSUInteger count = [group isKindOfClass:NSArray.class] ? [group count] : (group ? 1 : 0);
                        reserve = 2 * (3 - MIN(count, 3u)) * [_history.layoutManager defaultLineHeightForFont:[NSFont systemFontOfSize:12]];
                    }
                    for (id entry in ([group isKindOfClass:NSArray.class] ? group : (group ? @[group] : @[]))) {
                        NSDictionary *detail = [entry isKindOfClass:NSDictionary.class] ? entry : nil;
                        NSString *code = detail ? detail[@"status"] : entry;
                        NSString *label = @{@"queued":@"等待提取，尚未写入", @"review":@"已进入待审",
                            @"saved":@"已保存至记忆", @"updated":@"已更新版本",
                            @"chat_revoked":@"已保存到本机 · 已撤销文字聊天用途",
                            @"plan_updated":@"日程已自动更新", @"auto_saved":@"已自动保存", @"conflict":@"待确认更新", @"not_saved":@"未写入长期记忆"}[code ?: @""];
                        if (label) {
                            NSUInteger at = added.length;
                            [added appendFormat:@"　　 记忆 · %@", label];
                            BOOL conflict = [code isEqual:@"conflict"];
                            BOOL restore = [code isEqual:@"plan_updated"];
                            if (detail && (restore || conflict || [code isEqual:@"auto_saved"])) {
                                [added appendFormat:@"　%@", detail[@"summary"]];
                                NSString *day = detail[@"plan_day"];
                                if (day.length == 10)
                                    [added appendFormat:@"（%@/%@）",[day substringWithRange:NSMakeRange(5,2)], [day substringFromIndex:8]];
                                if ([detail[@"chat_revoked"] boolValue]) [added appendString:@" · 已撤销文字聊天用途"];
                                if ([detail[@"local_only"] boolValue]) [added appendString:@" · 仅存本机"];
                                // A separate action row fits the minimum window width,
                                // regardless of CJK line breaks in the summary.
                                [added appendString:@"\n　　"];
                                for (NSString *action in (restore ? @[@"撤销并还原"] : conflict ? @[@"确认更新", @"忽略"] : @[@"查看", @"撤回"])) {
                                    [added appendString:@"　"];
                                    NSRange range = NSMakeRange(added.length, action.length);
                                    [added appendString:action];
                                    links[[NSValue valueWithRange:range]] = @{@"operation":row[@"operation"],
                                        @"receipt":detail, @"choice":restore ? @"restore" : [action isEqual:@"忽略"] ? @"ignore" : @"update", @"withdraw":@([action isEqual:@"撤回"])};
                                }
                            }
                            [added appendString:@"\n"];
                            [tags addObject:[NSValue valueWithRange:NSMakeRange(at, added.length-at)]];
                        }
                    }
                }
                [added appendString:@"\n"];
            } else if ([kind isEqual:@"terminal"] && ![row[@"state"] isEqual:@"completed"]) {
                [added appendFormat:@"〔%@〕\n", [row[@"state"] isEqual:@"cancelled"] ? @"已取消回复" :
                    [row[@"state"] isEqual:@"unknown"] ?
                    (@{@"response_size_limit":@"回复数据超过限制，未确认送达。如需继续，请手动新发。",
                       @"raw_input_limit":@"接收数据超过限制，未确认送达。如需继续，请手动新发。",
                       @"http_error_body_limit":@"服务错误信息超过限制，未确认送达。如需继续，请手动新发。"}[content ?: @""] ?: @"未确认收到回复，不会自动重发。") :
                    (@{@"authentication":@"回复失败 · 请核对密钥后重试", @"model_unavailable":@"回复失败 · 模型不可用",
                       @"rate_limit":@"回复失败 · 服务限流", @"timeout":@"回复失败 · 超时",
                       @"disconnected":@"回复失败 · 请检查网络后重试", @"connection_failed":@"回复失败 · 连接失败",
                       @"quota":@"回复失败 · 额度不足", @"server_error":@"回复失败 · 服务错误",
                       @"grounded_reply_rejected":@"回复未通过核验，可重新发送",
                       @"empty_reply":@"没有收到回复内容，可重新发送",
                       @"output_exhausted":@"回复生成达到上限，可重新发送",
                       @"unknown_service_error":@"回复失败 · 原因未知，可重新发送"}[content ?: @""] ?: @"回复失败")];
                if ([row[@"state"] isEqual:@"unknown"] && row[@"operation"] && !_archived) {
                    NSString *title = @"核对并重发原消息";
                    NSRange range = NSMakeRange(added.length, title.length);
                    [added appendFormat:@"%@\n", title];
                    links[[NSValue valueWithRange:range]] = @{@"operation":row[@"operation"], @"retry":@YES};
                }
            }
            if ([kind isEqual:@"terminal"] && [_acceptedID isEqual:row[@"operation"]]) _acceptedID = nil;
            if (added.length > start) ranges[row[@"seq"]] = [NSValue valueWithRange:NSMakeRange(start,added.length-start)];
        }
        _ranges = ranges;
        if (pinned && [_turns indexOfItemWithRepresentedObject:pinned.representedObject] < 0) {
            pinned.title = [pinned.title componentsSeparatedByString:@"　"].firstObject;
            [_turns.menu addItem:pinned];
        }
        if (pinned) [_turns selectItemAtIndex:[_turns indexOfItemWithRepresentedObject:pinned.representedObject]];
        else if (_turns.numberOfItems) [_turns selectItemAtIndex:_turns.numberOfItems-1];
        _seq = page[@"as_of"];
        _read = _readError = nil;
        _readCursor = nil;
    }
    if (_readError) _pageStatus.stringValue = failure(_readError);
    else if (_browsing && [r[@"high"] compare:_seq] == NSOrderedDescending) _pageStatus.stringValue = @"有新消息";
    else if (!_focus) _pageStatus.stringValue = @"正在读取…";
    else if (_focus[@"context_generation"] && ![_focus[@"items"] count]) _pageStatus.stringValue = @"新上下文 · 等待下一次发送";
    else if (![_focus[@"items"] count]) _pageStatus.stringValue = @"还没有消息，试着打个招呼吧";
    else if (!_browsing && _focus[@"context_generation"]) _pageStatus.stringValue =
        [NSString stringWithFormat:@"当前上下文 · 第 %@ 代", _focus[@"context_generation"]];
    else _pageStatus.stringValue = ![_focus[@"older"] isKindOfClass:NSDictionary.class] ?
        (_browsing ? @"已到最早消息" : @"已显示全部消息") : (_browsing ? ([_focus[@"newer"] isKindOfClass:NSDictionary.class] ? @"正在阅读历史快照" : @"已到本次快照末尾") : @"最新消息");
    NSDictionary *current = [r[@"current"] isKindOfClass:NSDictionary.class] ? r[@"current"] : nil;
    NSDictionary *stream = r[@"stream"];
    NSString *op = current[@"operation"];
    BOOL changed = _operation != op && ![_operation isEqual:op];
    id attempt = stream[@"attempt"];
    BOOL resetStream = changed || (_epoch && ![_epoch isEqual:stream[@"generation"]])
                               || (_attempt != attempt && ![_attempt isEqual:attempt]);
    if (resetStream) { [_delta setString:@""]; _offset = @0; }
    NSDictionary *prefix = [stream[@"prefix"] isKindOfClass:NSDictionary.class] ? stream[@"prefix"] : nil;
    NSString *text = prefix[@"text"];
    NSNumber *cursor = prefix[@"cursor"];
    BOOL advances = [op isEqual:stream[@"operation"]] && [current[@"turn_id"] isEqual:stream[@"turn_id"]]
        && text.length == cursor.unsignedIntegerValue && text.length > _offset.unsignedIntegerValue
        && (!_delta.length || [text hasPrefix:_delta]);
    if (advances) { [_delta setString:text]; _offset = cursor; }
    _operation = op;
    _turnState = current[@"state"];
    _attempt = attempt;
    _epoch = stream[@"generation"];
    NSDictionary *states = @{@"queued":@"已排队", @"dispatching":@"正在准备回复", @"running":@"正在回复",
                              @"cancelling":@"正在取消回复"};
    _status.stringValue = op ? states[_turnState] ?: @"正在同步" : [r[@"ending_reset_reply"] boolValue] ? @"新边界已生效，正在结束旧回复" : @"已连接";
    if (!page && (_browsing || (!resetStream && !advances)))
        return !_browsing && atEnd && exhausted != [self quotaExhausted];
    NSTextStorage *storage = _history.textStorage;
    NSAssert(!page || [added lengthOfBytesUsingEncoding:NSUTF8StringEncoding] <= HistoryTextBytes,
             @"Two bounded history pages must fit the display budget");
    if (page) _committedLength = 0;
    [storage beginEditing];
    NSDictionary *style = @{NSFontAttributeName:[NSFont systemFontOfSize:14],
                            NSForegroundColorAttributeName:NSColor.textColor};
    [storage replaceCharactersInRange:NSMakeRange(_committedLength, storage.length - _committedLength)
                withAttributedString:[[NSAttributedString alloc] initWithString:added attributes:style]];
    for (NSValue *tag in tags)
        [storage addAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:12],
            NSForegroundColorAttributeName:NSColor.secondaryLabelColor} range:tag.rangeValue];
    if (reserve > 0 && storage.length && !op) {
        NSMutableParagraphStyle *space = [NSMutableParagraphStyle new];
        space.paragraphSpacing = reserve;
        [storage addAttribute:NSParagraphStyleAttributeName value:space range:NSMakeRange(storage.length-1,1)];
    }
    // Keep local IDs and ledger metadata out of copied rich text.
    if (page) _receiptLinks = links;
    for (NSValue *key in links) {
        [storage addAttribute:NSLinkAttributeName value:NSUUID.UUID.UUIDString range:key.rangeValue];
        if ([links[key][@"withdraw"] boolValue])
            [storage addAttribute:NSToolTipAttributeName value:@"停止使用这条记忆，保留原始聊天" range:key.rangeValue];
    }
    _committedLength = storage.length;
    if (!_browsing && [_seq isEqual:r[@"high"]] && _delta.length)
        [storage replaceCharactersInRange:NSMakeRange(storage.length,0)
                               withString:[@"回复　" stringByAppendingString:_delta]];
    [storage endEditing];
#ifdef PET_INSTRUMENTATION
    if (!_browsing && [_seq isEqual:r[@"high"]] && _traceStream && _window.visible && op && _delta.length)
        evidence(@{@"kind":@"chat_prefix_probe", @"operation":op, @"cursor":_offset,
                   @"visible_text":[storage.string substringFromIndex:_committedLength + [@"回复　" length]]});
    if (!_browsing && [_seq isEqual:r[@"high"]] && _window.visible && op && _delta.length && advances)
        evidence(@{@"kind":@"chat_stream_rendered", @"operation":op, @"cursor":_offset,
                   @"utf16_length":@(_delta.length)});
#endif
    if (page && !jumpLatest) {
        [layout ensureLayoutForTextContainer:_history.textContainer];
        NSPoint restoredTop = NSZeroPoint;
        BOOL restoreTop = NO;
        for (NSNumber *key in oldRanges) {
            if (!_ranges[key]) continue;
            NSRange old = [oldRanges[key] rangeValue], now = [_ranges[key] rangeValue];
            if (selection.length && NSLocationInRange(selection.location,old)) {
                NSUInteger offset = now.location + selection.location - old.location;
                NSRange restored = NSMakeRange(offset,selection.length);
                if (NSMaxRange(restored) <= storage.length &&
                    [[storage.string substringWithRange:restored] isEqual:selectedText]) [_history setSelectedRange:restored];
            }
            if (NSLocationInRange(visibleIndex,old) && (_browsing || !atEnd)) {
                NSUInteger position = now.location + MIN(visibleIndex - old.location, now.length - 1);
                NSUInteger target = [layout glyphIndexForCharacterAtIndex:position];
                CGFloat y = [layout lineFragmentRectForGlyphAtIndex:target effectiveRange:nil].origin.y;
                CGFloat height = [layout lineFragmentRectForGlyphAtIndex:target effectiveRange:nil].size.height;
                restoredTop = NSMakePoint(0,_history.textContainerOrigin.y+y+MIN(inset,MAX(0,height-2)));
                _readingRecord = key;
                _recordOffset = position-now.location;
                restoreTop = YES;
            }
        }
        if (restoreTop) {
            [_history scrollPoint:restoredTop];
            _restoredY = _history.visibleRect.origin.y;
        }
    }
    if (located) {
        _locateTarget = nil;
        NSValue *range = _ranges[located[@"seq"]];
        if (range) {
            NSRange record = range.rangeValue;
            [_history setSelectedRange:locatedMatch.location == NSNotFound ? NSMakeRange(record.location, 0) : locatedMatch];
            [_history scrollRangeToVisible:_history.selectedRange];
        }
        NSDictionary *turn = @{@"operation":located[@"operation"], @"turn_id":located[@"turn_id"]};
        if ([_turns indexOfItemWithRepresentedObject:turn] < 0) {
            [_turns addItemWithTitle:[NSString stringWithFormat:@"#%@ 所属回合",located[@"seq"]]];
            _turns.lastItem.representedObject = turn;
        }
        [_turns selectItemAtIndex:[_turns indexOfItemWithRepresentedObject:turn]];
        [self turnChanged:nil];
        [_memory selectSourceAtSequence:located[@"seq"]];
    }
    return jumpLatest || (!_browsing && atEnd && !located);
}

- (void)onlyCurrent:(id)sender {
    if (_busy || !_online || !_scope.count || _input.hasMarkedText) return;
    [_window makeFirstResponder:_input];
    NSString *prefix = @"只看本条。";
    if (![_input.string hasPrefix:prefix])
        [_input insertText:prefix replacementRange:NSMakeRange(0,0)];
    [_input setSelectedRange:NSMakeRange(_input.string.length,0)];
    _notice.stringValue = @"保留「只看本条。」发送，本轮不附历史、记忆或人格。消息仍会保留在会话里。";
}

- (void)send:(id)sender {
    if (_busy || !_online || [self quotaExhausted] || _input.hasMarkedText || !_input.string.length) return;
    if (!_sendID && [_route[@"status"] isEqual:@"unconfigured"]) {
        if ([self persistInput]) _notice.stringValue = @"文字服务未配置，草稿已保留。打开「文字服务…」核对并启用后，再点发送。";
        return;
    }
    NSString *text = [_input.string copy];
    if (!_sendID || ![_sendText isEqual:text]) _sendID = NSUUID.UUID.UUIDString;
    _editedSinceSend = NO;
    _sendOwner = [_scopeVersion.firstObject isKindOfClass:NSString.class] ? _scopeVersion.firstObject : nil;
    _receiptChecked = NO;
    _sendText = text;
    if (![self persistInput]) return;
    [self clearBasis];
    _busy = YES;
    ++_revision;
    [self controls];
    NSMutableDictionary *body = [_scope mutableCopy];
    [body addEntriesFromDictionary:@{@"operation":_sendID, @"text":text}];
    NSUInteger revision = _revision;
    [self interruptAudio];
    if (_readReply) _replyToRead = [_sendID copy];
    [self rpc:@"chat_submit" body:body done:^(NSDictionary *r){
        self->_busy = NO;
        if (revision != self->_revision || !self->_window.visible) { [self controls]; return; }
        if ([r[@"submitted"] isEqual:self->_sendID]) {
            if (!self->_editedSinceSend && [self->_input.string isEqual:self->_sendText]) self->_input.string = @"";
            self->_acceptedID = self->_sendID;
            self->_sendText = self->_sendID = nil;
            self->_notice.stringValue = @"";
            [self persistInput];
        } else {
            self->_replyToRead = nil;
            self->_notice.stringValue = [failure(r[@"error"] ?: @"unavailable") stringByAppendingString:@"。草稿已保留，正在核对原发送。"];
        }
        [self controls];
        [self refresh];
    }];
}

- (void)cancel:(id)sender {
    if (!_cancel.enabled || !_operation) return;
    [self interruptAudio];
    [self clearBasis];
    _busy = YES;
    ++_revision;
    [self controls];
    NSMutableDictionary *body = [_scope mutableCopy];
    body[@"operation"] = _operation;
    [self rpc:@"chat_cancel" body:body done:^(NSDictionary *r){
        self->_busy = NO;
        self->_notice.stringValue = r[@"error"] ? failure(r[@"error"]) :
            [r[@"accepted"] boolValue] ? @"Core 已接受取消请求" : @"当前回合未接受取消，请查看最新状态";
        [self controls];
        [self refresh];
    }];
}
#ifdef PET_INSTRUMENTATION
- (BOOL)timerActive { return _timer.valid; }
- (void)windowDidChangeOcclusionState:(NSNotification *)note {
    evidence(@{@"kind":@"chat_visibility", @"window":@(_window.windowNumber),
               @"visible":@(_window.visible && (_window.occlusionState & NSWindowOcclusionStateVisible)),
               @"on_space":@(_window.onActiveSpace)});
}
- (void)probe:(NSDictionary *)command {
    NSString *action = command[@"chat"];
    if ([action isEqual:@"captureGuide"] && !_guide.hidden) captureGuidance(@[_guide], @"guide.png");
    if ([action isEqual:@"service"]) {
        if ([command[@"service"] isEqual:@"open"]) [_serviceButton performClick:nil];
        evidence(@{@"kind":@"chat_probe",@"action":action,@"service":[_service probe:command]});
        return;
    }
    if ([action isEqual:@"conversation_manager"]) {
        if ([command[@"conversation_manager"] isEqual:@"open"] && _manageConversations.enabled)
            [_manageConversations performClick:nil];
        evidence(@{@"kind":@"chat_probe",@"action":action,@"conversation_manager":[_conversationManager probe:command]});
        return;
    }
    if ([action isEqual:@"manager"]) {
        if ([command[@"manager"] isEqual:@"open"] && _manage.enabled) [_manage performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"manager":[_manager probe:command]});
        return;
    }
    if ([action isEqual:@"social"]) {
        if ([command[@"social"] isEqual:@"open"] && _openSocial.enabled) [_openSocial performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"social":[_social probe:command]});
        return;
    }
    if ([action isEqual:@"persona"]) {
        if ([command[@"persona"] isEqual:@"open"] && _openPersona.enabled) [_openPersona performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"persona":[_persona probe:command]});
        return;
    }
    if ([action isEqual:@"profile"]) {
        NSButton *entry = [command[@"profile"] isEqual:@"new"] ? _newCharacter :
            [command[@"profile"] isEqual:@"edit"] ? _editProfile : nil;
        if (entry.enabled) [entry performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"profile":[_profile probe:command]});
        return;
    }
    if ([action isEqual:@"memory"]) {
        if ([command[@"memory"] isEqual:@"receipt"]) {
            [_history.textStorage enumerateAttribute:NSLinkAttributeName inRange:NSMakeRange(0, _history.string.length)
                options:0 usingBlock:^(id link, NSRange range, BOOL *stop) {
                if (link && [[self->_history.string substringWithRange:range] isEqual:command[@"label"]]) {
                    *stop = YES;
                    [self->_history clickedOnLink:link atIndex:range.location];
                }
            }];
        }
        if ([command[@"memory"] isEqual:@"open"] && _memoryButton.enabled) [_memoryButton performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"memory":[_memory probe:command]});
        return;
    }
    NSString *copied = nil;
    if ([action isEqual:@"confirmReset"] || [action isEqual:@"dismissReset"]) {
        if (_resetSheet) [_window endSheet:_resetSheet.window returnCode:[action isEqual:@"confirmReset"] ?
            NSAlertSecondButtonReturn : NSAlertFirstButtonReturn];
    } else if ([action isEqual:@"measureReadingWindow"]) {
        NSUInteger index = [command[@"screen"] unsignedIntegerValue];
        if (index < NSScreen.screens.count) {
            NSRect area = NSScreen.screens[index].visibleFrame;
            [_window setFrameOrigin:NSMakePoint(NSMidX(area)-_window.frame.size.width/2,
                                                NSMidY(area)-_window.frame.size.height/2)];
            _window.level = NSFloatingWindowLevel;
            [_window makeKeyAndOrderFront:nil];
        }
    } else if ([action isEqual:@"readSelection"]) {
        NSValue *value = _ranges[command[@"seq"]];
        if (value) {
            NSRange record = value.rangeValue;
            NSRange match = [_history.string rangeOfString:command[@"text"] options:0 range:record];
            if (match.location != NSNotFound) {
                [_history setSelectedRange:match];
                [_history scrollRangeToVisible:match];
                NSPasteboard *pasteboard = [NSPasteboard pasteboardWithUniqueName];
                [_history writeSelectionToPasteboard:pasteboard types:_history.writablePasteboardTypes];
                copied = [pasteboard stringForType:NSPasteboardTypeString];
                [pasteboard releaseGlobally];
            }
        }
    } else if ([action isEqual:@"traceStream"]) _traceStream = YES;
    else if ([action isEqual:@"pauseStream"]) _pauseStream = YES;
    else if ([action isEqual:@"resumeStream"]) _pauseStream = NO;
    else if ([action isEqual:@"character"] || [action isEqual:@"conversation"]) {
        NSPopUpButton *popup = [action isEqual:@"character"] ? _characters : _conversations;
        if (command[@"id"]) [popup selectItemAtIndex:[popup indexOfItemWithRepresentedObject:command[@"id"]]];
        else [popup selectItemWithTitle:command[@"title"]];
        if (popup.action) [NSApp sendAction:popup.action to:popup.target from:popup];
    } else if ([action isEqual:@"turn"]) {
        NSInteger index = [command[@"index"] integerValue];
        if (index >= 0 && index < _turns.numberOfItems) [_turns selectItemAtIndex:index];
        [self turnChanged:nil];
    } else if ([action isEqual:@"persona_basis"]) {
        if (_personaBasisButton.enabled) [_personaBasisButton performClick:nil];
    } else if ([action isEqual:@"basis"]) {
        if (_basisButton.enabled) [_basisButton performClick:nil];
    } else if ([action isEqual:@"close"]) [_window performClose:nil];
    else if ([action isEqual:@"hide"]) [_window orderOut:nil];
    else if ([action isEqual:@"compose"]) {
        [_window makeFirstResponder:_input];
        [_input setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
        [_send performClick:nil];
        [_input insertText:@"你" replacementRange:NSMakeRange(NSNotFound,0)];
        [_input insertNewline:nil];
    } else if ([action isEqual:@"input"]) {
        [_window makeFirstResponder:_input];
        [_input selectAll:nil];
        [_input insertText:command[@"text"] replacementRange:NSMakeRange(NSNotFound,0)];
    } else {
        NSDictionary *buttons = @{@"guide":_guideAction, @"reset":_resetContext, @"bind":_bindButton, @"create":_create, @"send":_send, @"onlyCurrent":_onlyCurrent,
                                  @"older":_older, @"newer":_newer, @"latest":_latest, @"retryPage":_retryPage, @"doubleSend":_send, @"cancel":_cancel, @"retry":_retry};
        NSButton *button = buttons[action];
        if (button.enabled) [button performClick:nil];
        if ([action isEqual:@"doubleSend"]) [_send performClick:nil];
    }
    NSUInteger count = 0;
    for (NSWindow *w in NSApp.windows) if ([w.title isEqual:@"快捷聊天"]) ++count;
    NSPoint top = _history.visibleRect.origin;
    NSUInteger index = [self readingIndex];
    NSUInteger firstVisible = [_history characterIndexForInsertionAtPoint:NSMakePoint(_history.textContainerOrigin.x,top.y+1)];
    CGFloat anchorLineY = 0, anchorLineHeight = 0;
    if (index < _history.string.length) {
        NSLayoutManager *layout = _history.layoutManager;
        NSRect line = [layout lineFragmentRectForGlyphAtIndex:[layout glyphIndexForCharacterAtIndex:index] effectiveRange:nil];
        anchorLineY = line.origin.y+_history.textContainerOrigin.y-top.y;
        anchorLineHeight = NSHeight(line);
    }
    NSMutableDictionary *anchor = [NSMutableDictionary dictionary];
    for (NSNumber *key in _ranges) {
        NSRange range = _ranges[key].rangeValue;
        if (NSLocationInRange(index,range)) {
            anchor[@"seq"] = key;
            anchor[@"offset"] = @(index-range.location);
            break;
        }
    }
    NSMutableArray *pageSizes = [NSMutableArray array];
    for (NSDictionary *page in _pages) {
        NSData *encoded = [NSJSONSerialization dataWithJSONObject:page options:NSJSONWritingWithoutEscapingSlashes error:nil];
        [pageSizes addObject:@{@"rows":@([page[@"items"] count]), @"bytes":@(encoded.length)}];
    }
    NSString *probeText = _history.string ?: @"";
    if (probeText.length > 8000) {
        NSUInteger end = [probeText rangeOfComposedCharacterSequenceAtIndex:8000].location;
        probeText = [probeText substringToIndex:end];
    }
    evidence(@{@"kind":@"chat_probe", @"action":action, @"visible":@(_window.visible),
        @"displayed":[_ranges.allKeys sortedArrayUsingSelector:@selector(compare:)] ?: @[],
        @"page_sizes":pageSizes, @"text_bytes":@([_history.string lengthOfBytesUsingEncoding:NSUTF8StringEncoding]),
        @"on_space":@(_window.onActiveSpace), @"unoccluded":@((_window.occlusionState & NSWindowOcclusionStateVisible) != 0),
        @"on_screen":@(_window.screen && NSContainsRect(_window.screen.visibleFrame,_window.frame)),
        @"viewport_first":@(firstVisible), @"anchor_index":@(index), @"anchor_line_y":@(anchorLineY), @"anchor_line_height":@(anchorLineHeight), @"anchor":anchor, @"copied":copied ?: @"", @"selected_text":[_history.string substringWithRange:_history.selectedRange] ?: @"",

        @"windows":@(count), @"window":@(_window.windowNumber), @"busy":@(_busy),
        @"guide":_guide.hidden ? @"" : _guideText.stringValue, @"guide_action":_guideTarget.title ?: @"",
        @"reset_preview":_resetSheet.informativeText ?: @"", @"reset_title":_resetContext.title,
        @"context_generation":_contextGeneration ?: @0, @"heading":_heading.stringValue, @"status":_status.stringValue, @"notice":_notice.stringValue,
        @"mode":_mode.stringValue, @"turns":_turns.itemTitles, @"selected_turn":_turns.selectedItem.representedObject ?: @{},
        @"basis":_basis.shown ? _basisText.string : @"",
        @"pages":@(_pages.count), @"page_reads":@(_pageReads), @"page_ms":@(_pageMS),
        @"page_status":_pageStatus.stringValue, @"focus":[_focus[@"items"] valueForKey:@"seq"] ?: @[],
        @"turn_pins":@(_turnPinned ? 1 : 0), @"source_pins":@(_memory.hasSelectedSource ? 1 : 0),
        @"source_count":@(_memory.sourceCount), @"older":@(_older.enabled), @"newer":@(_newer.enabled),
        @"committed_bytes":@([[_history.string substringToIndex:_committedLength] lengthOfBytesUsingEncoding:NSUTF8StringEncoding]),
        @"limits":@[@(HistoryPageLimit),@(HistoryRowsPerPage),@(HistoryPageBytes),@(HistoryTextBytes)],
        @"history":probeText, @"draft":_input.string, @"operation":_operation ?: @"",
        @"scope":_scope ?: @{}, @"seq":_seq ?: @0, @"send_enabled":@(_send.enabled), @"at_bottom":@([self atHistoryEnd]),
        @"cancel_enabled":@(_cancel.enabled), @"timer":@(_timer.valid),
        @"character_id":_characters.selectedItem.representedObject ?: @"",
        @"character":_characters.titleOfSelectedItem ?: @"", @"conversations":_conversations.itemTitles,
        @"conversation_capability":@(_conversationOwner != nil),@"create_title":_create.title});
}
#endif
@end
