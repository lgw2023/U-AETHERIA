#import "QuickChat.h"
#import "MemoryWindow.h"
#import "ProfileWindow.h"
#import "ServiceWindow.h"
#import "LifecycleWindow.h"
#import "ConversationWindow.h"
#import "PersonaWindow.h"
#import "../apple/Spike.h"

static NSString *failure(NSString *code) {
    NSDictionary *messages = @{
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

@implementation QuickChat {
    NSWindow *_window;
    MemoryWindow *_memory;
    ProfileWindow *_profile;
    ServiceWindow *_service;
    NSButton *_serviceButton;
    LifecycleWindow *_manager;
    NSButton *_manage;
    NSString *_managerOwner, *_conversationOwner;
    ConversationWindow *_conversationManager;
    NSButton *_manageConversations;
    NSDictionary *_choiceStates;
    NSNumber *_conversationVersion;
    BOOL _archived;
    NSNumber *_permission;
    PersonaWindow *_persona;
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
    NSNumber *_bindingGeneration;
    NSUInteger _basisRevision, _sourceRevision;
    NSPopUpButton *_characters, *_conversations;
    NSButton *_bindButton, *_create, *_retry, *_send, *_cancel;
    NSTextField *_heading, *_status, *_notice;
    NSTextView *_history, *_input;
    NSTimer *_timer;
    dispatch_queue_t _io;
    ChatBind _bind;
    NSDictionary *_scope;
    NSMutableDictionary *_drafts;
    NSURL *_draftFile;
    NSMutableString *_delta;
    NSUInteger _committedLength;
    NSString *_operation, *_epoch, *_turnState, *_sendID, *_sendText;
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
        _profile = [ProfileWindow new];
        _service = [ServiceWindow new];
        _manager = [LifecycleWindow new];
        _conversationManager = [ConversationWindow new];
        __weak QuickChat *weak = self;
        _service.routeChanged = ^{ [weak invalidateReplyProjection]; };
        _manager.changed = ^(NSDictionary *current, NSString *method) {
            [weak lifecycleChanged:current method:method];
        };
        _conversationManager.bindSelection = ^(NSDictionary *selection) { [weak bindSelection:selection acknowledge:nil]; };
        _conversationManager.changed = ^(NSDictionary *current) { [weak conversationChanged:current]; };
        _manager.inspectProfile = ^(NSString *character) {
            QuickChat *chat = weak;
            if (chat) [chat->_profile openForOwner:chat->_managerOwner character:character];
        };
        _memory.changed = ^(NSString *character) { [weak memoryChanged:character]; };
        _profile.saved = ^(NSString *character, BOOL created) {
            QuickChat *chat = weak;
            if (!chat) return;
            NSString *candidate = created ? character : chat->_characters.selectedItem.representedObject;
            if (chat->_busy) chat->_refreshCandidate = candidate;
            else [chat choices:candidate];
        };
        _io = dispatch_queue_create("org.uaetheria.pet.chat", DISPATCH_QUEUE_SERIAL);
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
    NSTextView *view = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 480, 80)];
    view.editable = editable;
    view.richText = NO;
    view.font = [NSFont systemFontOfSize:14];
    view.autoresizingMask = NSViewWidthSizable;
    view.textContainer.widthTracksTextView = YES;
    view.textContainerInset = NSMakeSize(6, 6);
    scroll.documentView = view;
    if (editable) {
        _input = view;
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(inputChanged:)
            name:NSTextDidChangeNotification object:view];
    }
    else _history = view;
    [view setAccessibilityLabel:editable ? @"消息输入" : @"聊天历史"];
    return scroll;
}

- (void)clearBasis {
    _basisExpires = nil;
    ++_basisRevision;
    [_basis close];
    _basisText.string = @"";
}

- (void)turnChanged:(id)sender { [self clearBasis]; }

- (void)setMode:(NSString *)mode {
    _mode.toolTip = nil;
    _mode.stringValue = [mode isEqual:@"cognitive_preview"] ? @"当前连接 · 本机认知预览" :
        [mode isEqual:@"live_persona"] ? @"当前连接 · 角色人格路由" :
        [mode isEqual:@"live_memory"] ? @"当前连接 · 角色记忆路由" :
        [mode isEqual:@"live"] ? @"当前连接 · 文字路由" :
        [mode isEqual:@"ordinary"] ? @"当前连接 · 普通模式" : @"当前连接 · 模式待确认";
}

- (void)showRoute:(NSDictionary *)reply {
    [self setMode:reply[@"context_mode"]];
    NSDictionary *route = reply[@"route"];
    if (![route isKindOfClass:NSDictionary.class]) return;
    if ([route[@"mode"] isEqual:@"synthetic"]) {
        _mode.stringValue = [NSString stringWithFormat:@"%@ · 合成 %@ / %@ · %@", _mode.stringValue, route[@"service"], route[@"model"],
            [route[@"status"] isEqual:@"ready"] ? @"可用" : @"正在连接或不可用"];
        return;
    }
    BOOL personaConfigured = [route[@"persona_enabled"] boolValue];
    NSDictionary *states = @{@"disabled":@"已配置，未启用", @"unconfigured":@"未配置",
        @"invalid_configuration":@"配置无效", @"approval_required":@"需重新确认接收范围",
        @"credential_missing":@"缺少凭据", @"credential_source_mismatch":@"凭据来源不匹配",
        @"enabled":@"正在连接", @"sdk_ready":@"可发送，服务待验证", @"authenticating":@"正在连接或鉴权",
        @"streaming":@"服务已连接，正在回复", @"completed":@"已完成文字回合",
        @"context_invalidated":personaConfigured ? @"上下文依据已变更，原回复已撤回" : @"记忆已变更，原回复已撤回",
        @"authentication":@"鉴权失败", @"model_unavailable":@"模型不可用",
        @"rate_limit":@"服务限流", @"timeout":@"超时", @"disconnected":@"连接中断",
        @"route_disabled_or_changed":@"路由已停用或更改", @"user":@"已取消"};
    NSString *status = route[@"status"];
    NSArray *categories = [route[@"data_categories"] isKindOfClass:NSArray.class] ? route[@"data_categories"] : @[];
    BOOL memoryConfigured = [route[@"memory_enabled"] boolValue] || [categories containsObject:@"approved_character_memory"];
    NSString *personaStatus = !personaConfigured ? @"角色人格未启用" :
        ([route[@"persona_available"] boolValue] ? @"角色人格已启用" : @"角色人格待启用");
    NSString *memoryStatus = !memoryConfigured ? @"角色记忆未启用" :
        ([route[@"memory_available"] boolValue] ? @"角色记忆已启用" : @"角色记忆待启用");
    _mode.stringValue = [NSString stringWithFormat:@"%@ · %@ · %@ / %@ · %@ · %@ · %@",
        _mode.stringValue,
        [route[@"mode"] isEqual:@"local_fixture"] ? @"本机合成服务" : @"真实文字",
        route[@"service"] ?: @"待选服务", route[@"model"] ?: @"待选模型",
        memoryStatus, personaStatus, states[status] ?: @"连接失败或结果未知"];
    if (route[@"remaining_calls"] && [route[@"remaining_calls"] integerValue] == 0 && route[@"model"])
        _mode.stringValue = [_mode.stringValue stringByAppendingString:@" · 本次额度已用完"];
    NSString *disclosure = memoryConfigured
        ? @"发送当前输入、角色名称/描述/语言、本会话同授权近期问答及最多五条相关已审核角色记忆；接受记忆为本机审核，外发由当前路由显式授权控制。将本机配置 enabled 改为 false 可停用。"
        : @"发送当前输入、角色名称/描述/语言及本会话近期问答；本机已接受记忆不会外发。将本机配置 enabled 改为 false 可停用。";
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
            return [heading stringByAppendingString:@"本回合未启用角色记忆，未纳入长期记忆"];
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
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,590,500)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.minSize = NSMakeSize(555,430);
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
    _send = [self button:@"发送" action:@selector(send:)];
    _cancel = [self button:@"取消回复" action:@selector(cancel:)];
    _heading = [NSTextField labelWithString:@"尚未绑定会话"];
    _heading.font = [NSFont boldSystemFontOfSize:16];
    _status = [NSTextField wrappingLabelWithString:@""];
    _notice = [NSTextField wrappingLabelWithString:@""];
    NSStackView *choices = [NSStackView stackViewWithViews:@[_characters,_conversations,_bindButton,_create]];
    _conversations.translatesAutoresizingMaskIntoConstraints = NO;
    [_conversations.widthAnchor constraintLessThanOrEqualToConstant:220].active = YES;
    [_conversations setContentCompressionResistancePriority:NSLayoutPriorityDefaultLow forOrientation:NSLayoutConstraintOrientationHorizontal];
    _newCharacter = [self button:@"新建角色…" action:@selector(openProfile:)];
    _editProfile = [self button:@"编辑资料…" action:@selector(openProfile:)];
    _openPersona = [self button:@"角色人格…" action:@selector(openPersona:)];
    _manage = [self button:@"管理角色…" action:@selector(openManager:)];
    _manageConversations = [self button:@"管理会话…" action:@selector(openConversationManager:)];
    NSStackView *profiles = [NSStackView stackViewWithViews:@[_newCharacter,_editProfile,_openPersona,_manage,_manageConversations]];
    _memoryButton = [self button:@"角色记忆" action:@selector(openMemory:)];
    _serviceButton = [self button:@"文字服务…" action:@selector(openService:)];
    NSStackView *buttons = [NSStackView stackViewWithViews:@[_send,_cancel,_retry,_memoryButton,_serviceButton]];
    _mode = [NSTextField wrappingLabelWithString:@"当前连接 · 模式待确认"];
    _turns = [NSPopUpButton new];
    _turns.target = self;
    _turns.action = @selector(turnChanged:);
    [_turns setAccessibilityLabel:@"选择要核对的回合"];
    _basisButton = [self button:@"查看回合记忆依据" action:@selector(showBasis:)];
    _personaBasisButton = [self button:@"查看回合人格依据" action:@selector(showBasis:)];
    NSStackView *basisRow = [NSStackView stackViewWithViews:@[_turns,_basisButton,_personaBasisButton]];
    NSScrollView *history = [self editor:NO], *input = [self editor:YES];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,choices,profiles,_mode,_status,history,basisRow,input,buttons,_notice]];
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

- (void)open {
    if (!_window) [self buildWindow];
    BOOL opening = !_window.visible;
    [NSApp activateIgnoringOtherApps:YES];
    [_window makeKeyAndOrderFront:nil];
    if (opening) [self reload:nil];
    if (!_timer.valid) {
        __weak QuickChat *weak = self;
        _timer = [NSTimer scheduledTimerWithTimeInterval:.35 repeats:YES block:^(NSTimer *t){ [weak refresh]; }];
        _timer.tolerance = .05;
    }
}

- (void)coreRestarted {
    [_service coreRestarted];
    [_memory connectionLost:@"unavailable"];
    [self resetHistory];
    [self controls];
    [self refresh];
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

- (void)openPersona:(id)sender {
    [_persona openForOwner:_personaOwner character:_characters.selectedItem.representedObject name:_characters.selectedItem.title];
}
- (void)openProfile:(id)sender {
    [_profile openForOwner:_ownerID character:sender == _editProfile ? _characters.selectedItem.representedObject : nil];
}
- (void)openMemory:(id)sender { [self clearBasis]; [_memory open]; }
- (void)stop { [_conversationManager close]; [_service close]; [_manager close]; [_persona close]; [_profile close]; [self clearBasis]; [_memory close]; [_timer invalidate]; _timer = nil; }
- (void)windowWillClose:(NSNotification *)note { ++_revision; [self stop]; }

- (void)controls {
    if (!_busy && _refreshCandidate) {
        NSString *candidate = _refreshCandidate;
        _refreshCandidate = nil;
        [self choices:candidate];
        return;
    }
    _manage.enabled = !_busy && _managerOwner != nil;
    _newCharacter.enabled = !_busy && _ownerID != nil;
    _openPersona.enabled = !_busy && _personaOwner && _characters.selectedItem.representedObject;
    _editProfile.enabled = _newCharacter.enabled && _managerOwner && _characters.selectedItem.representedObject != nil;
    NSString *candidate = _conversations.selectedItem.representedObject;
    _bindButton.enabled = !_busy && candidate && ![_choiceStates[candidate] isEqual:@"archived"];
    _manageConversations.enabled = !_busy && _characters.selectedItem.representedObject != nil;
    _create.enabled = _manageConversations.enabled && _conversationOwner;
    _retry.enabled = _characters.enabled = _conversations.enabled = !_busy;
    _turns.enabled = _personaBasisButton.enabled = _basisButton.enabled = !_busy && _online && _turns.numberOfItems > 0;
    _memoryButton.enabled = !_busy && _online;
    _send.enabled = !_busy && _online;
    _input.editable = !_busy && _scope.count;
    _cancel.enabled = !_busy && _online && [_turnState isEqual:@"running"];
}

- (void)resetHistory {
    [self clearBasis];
    [_turns removeAllItems];
    _bindingGeneration = _permission = _conversationVersion = nil;
    [self setMode:nil];
    [_memory clearSources];
    ++_revision;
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
    if (![NSUserDefaults.standardUserDefaults boolForKey:@"parentPipe"]) return nil;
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
        NSDictionary *draft = @{@"text":[_input.string copy], @"operation":_sendID ?: @"", @"submitted_text":_sendText ?: @""};
        if ([draft writeToURL:_draftFile error:&error]) return YES;
    } else if ([NSFileManager.defaultManager removeItemAtURL:_draftFile error:&error] || error.code == NSFileNoSuchFileError)
        return YES;
    _notice.stringValue = @"草稿保存失败，请检查本机资料目录";
    return NO;
}
- (void)inputChanged:(NSNotification *)note {
    if (!_input.hasMarkedText) [self persistInput];
}

- (void)takeScope:(NSDictionary *)scope {
    if (![_scope isEqual:scope]) {
        [_memory bind:@{} title:@"正在校验角色与会话"];
        NSString *old = _scope[@"conversation_id"];
        if (old && _input.string.length)
            _drafts[old] = @[[_input.string copy], _sendID ?: @"", _sendText ?: @""];
        else if (old) [_drafts removeObjectForKey:old];
        NSArray *draft = scope[@"conversation_id"] ? _drafts[scope[@"conversation_id"]] : nil;
        _input.string = draft ? draft[0] : @"";
        _sendID = draft && [draft[1] length] ? draft[1] : nil;
        _sendText = draft ? draft[2] : nil;
        _scope = scope;
        _notice.stringValue = @"";
        _draftFile = [self draftFileFor:scope];
        if (_draftFile) {
            NSDictionary *record = [NSDictionary dictionaryWithContentsOfURL:_draftFile error:nil];
            if ([record[@"text"] isKindOfClass:NSString.class] &&
                [record[@"operation"] isKindOfClass:NSString.class] && [record[@"submitted_text"] isKindOfClass:NSString.class]) {
                _input.string = record[@"text"];
                _sendID = [record[@"operation"] length] ? record[@"operation"] : nil;
                _sendText = _sendID ? record[@"submitted_text"] : nil;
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

- (void)reload:(id)sender { [self choices:nil]; }
- (void)conversationCandidateChanged:(id)sender { [self controls]; }
- (void)characterChanged:(id)sender {
    [_conversationManager close];
    [_persona close];
    [_profile close];
    [self choices:_characters.selectedItem.representedObject];
}
- (void)choices:(NSString *)candidate {
    if (_busy) return;
    [self clearBasis];
    _busy = YES;
    NSUInteger revision = ++_revision;
    _status.stringValue = @"正在连接…";
    [self controls];
    [self rpc:@"chat_choices" body:candidate ? @{@"character_id":candidate} : @{} done:^(NSDictionary *r){
        self->_busy = NO;
        if (!self->_window.visible || revision != self->_revision) {
            if (self->_window.visible) [self reload:nil];
            return;
        }
        if (r[@"error"]) {
            [self->_manager close];
            self->_managerOwner = nil;
            self->_conversationOwner = nil;
            [self->_conversationManager close];
            self->_personaOwner = nil;
            [self->_persona close];
            self->_ownerID = nil;
            self->_online = NO;
            [self setMode:nil];
            [self->_memory connectionLost:r[@"error"]];
            self->_status.stringValue = failure(r[@"error"]);
        } else {
            if ((self->_ownerID && ![self->_ownerID isEqual:r[@"owner_id"]]) ||
                (self->_characters.selectedItem && ![self->_characters.selectedItem.representedObject isEqual:r[@"character"]])) {
                [self->_profile close];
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
            self->_openPersona.toolTip = self->_personaOwner ? nil : @"本机 Core 未提供人格审核能力";
            self->_ownerID = [r[@"profile_receipts"] integerValue] == 1 ? r[@"owner_id"] : nil;
            self->_newCharacter.toolTip = self->_ownerID ? nil : @"请升级本机 Core 以保存角色资料";
            self->_editProfile.toolTip = managerOwner ? nil : @"请升级本机 Core 以校验编辑时的角色状态";
            NSDictionary *binding = r[@"binding"];
            if (!candidate) [self takeScope:binding];
            [self showRoute:r];
            [self fill:self->_characters items:r[@"characters"] selected:r[@"character"]];
            NSMutableDictionary *states = [NSMutableDictionary new];
            for (NSDictionary *choice in r[@"conversations"]) states[choice[@"id"]] = choice[@"state"];
            self->_choiceStates = states;
            [self fill:self->_conversations items:r[@"conversations"] selected:binding[@"conversation_id"]];
            if (!binding.count) self->_heading.stringValue = @"尚未绑定会话";
            if (binding[@"conversation_id"] && [binding[@"character_id"] isEqual:r[@"character"]]) {
                NSInteger i = [self->_characters indexOfItemWithRepresentedObject:binding[@"character_id"]];
                NSString *name = i >= 0 ? [self->_characters itemAtIndex:i].title : @"已失效角色";
                self->_heading.stringValue = [NSString stringWithFormat:@"%@ · %@", name,
                    [self->_conversations.selectedItem.representedObject isEqual:binding[@"conversation_id"]]
                      ? self->_conversations.titleOfSelectedItem : @"已失效会话"];
            }
            self->_status.stringValue = binding.count ? @"正在校验绑定…" : @"已连接，请选择并绑定会话";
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

- (void)bindSelection:(NSDictionary *)body acknowledge:(NSDictionary *)acknowledge {
    if (_busy || !_window.visible) return;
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
#ifdef PET_INSTRUMENTATION
    if (_pauseStream) return;
#endif
    if (!_window.visible || !_scope.count || _busy || _polling) return;
    _polling = YES;
    NSUInteger revision = _revision;
    NSMutableDictionary *body = [_scope mutableCopy];
    NSUInteger sourceRevision = _sourceRevision;
    body[@"seq"] = _seq;
    [self rpc:@"chat_snapshot" body:body done:^(NSDictionary *r){
        self->_polling = NO;
        if (revision != self->_revision || sourceRevision != self->_sourceRevision || !self->_window.visible) {
#ifdef PET_INSTRUMENTATION
            if (self->_traceStream) evidence(@{@"kind":@"chat_prefix_retired", @"request_revision":@(revision),
                                                @"window_revision":@(self->_revision)});
#endif
            return;
        }
        self->_online = r[@"error"] == nil;
        if (!self->_online) {
            [self clearBasis];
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
            [self->_persona closeForCharacter:self->_scope[@"character_id"]];
        }
        if (rotated) {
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
        [self render:r];
        if (archived) {
            self->_online = NO;
            [self clearBasis];
            [self->_memory connectionLost:@"archived"];
            self->_status.stringValue = @"角色或会话已归档，已保留历史与草稿";
        }
        [self controls];
        if ([r[@"more"] boolValue]) [self refresh];
    }];
}

- (void)render:(NSDictionary *)r {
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
    if (!_archived) [_memory bind:binding title:_heading.stringValue];
    if ([r[@"reset"] boolValue]) { _committedLength = 0; [_memory clearSources]; [self clearBasis]; [_turns removeAllItems]; }
    for (NSDictionary *row in r[@"rows"]) {
        NSString *kind = row[@"kind"], *content = row[@"content"];
        if ([kind isEqual:@"user"] && row[@"turn_id"] && row[@"operation"]) {
            if (_draftFile && [_sendID isEqual:row[@"operation"]]) {
                // A lost send receipt can be reconciled by the original operation in Core history.
                if ([_input.string isEqual:_sendText]) _input.string = @"";
                _sendID = _sendText = nil;
                [self persistInput];
            }
            NSString *snippet = [content substringWithRange:[content rangeOfComposedCharacterSequencesForRange:
                NSMakeRange(0,MIN(content.length,18u))]];
            NSString *label = [NSString stringWithFormat:@"#%@　%@",row[@"seq"],snippet];
            NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:label action:nil keyEquivalent:@""];
            item.representedObject = @{@"operation":row[@"operation"], @"turn_id":row[@"turn_id"]};
            [_turns.menu addItem:item];
            if (!_basis.shown) [_turns selectItem:item];
        }
        if ([kind isEqual:@"user"] && [row[@"source_event_id"] isKindOfClass:NSString.class])
            [_memory addSource:row];
        if ([kind isEqual:@"user"] || [kind isEqual:@"assistant"])
            [added appendFormat:@"%@　%@\n\n", [kind isEqual:@"user"] ? @"我" : @"回复", content];
        else if ([kind isEqual:@"terminal"] && ![row[@"state"] isEqual:@"completed"])
            [added appendFormat:@"〔%@〕\n", [row[@"state"] isEqual:@"cancelled"] ? @"已取消回复" :
                [row[@"state"] isEqual:@"unknown"] ? @"回复结果未知" :
                (@{@"authentication":@"回复失败 · 鉴权失败", @"model_unavailable":@"回复失败 · 模型不可用",
                   @"rate_limit":@"回复失败 · 服务限流", @"timeout":@"回复失败 · 超时",
                   @"disconnected":@"回复失败 · 断连", @"connection_failed":@"回复失败 · 连接失败",
                   @"quota":@"回复失败 · 额度不足", @"server_error":@"回复失败 · 服务错误",
                   @"unknown_service_error":@"回复失败 · 原因未知"}[content ?: @""] ?: @"回复失败")];
    }
    _seq = r[@"seq"];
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
    _status.stringValue = op ? states[_turnState] ?: @"正在同步" : @"已连接";
    if (!added.length && !resetStream && !advances && ![r[@"reset"] boolValue]) return;
    NSTextStorage *storage = _history.textStorage;
    BOOL atEnd = NSMaxY(_history.visibleRect) >= NSMaxY(_history.bounds) - 2;
    [storage beginEditing];
    [storage replaceCharactersInRange:NSMakeRange(_committedLength, storage.length - _committedLength)
                           withString:added];
    _committedLength = storage.length;
    if (_delta.length)
        [storage replaceCharactersInRange:NSMakeRange(storage.length,0)
                               withString:[@"回复　" stringByAppendingString:_delta]];
    [storage endEditing];
#ifdef PET_INSTRUMENTATION
    if (_traceStream && _window.visible && op && _delta.length)
        evidence(@{@"kind":@"chat_prefix_probe", @"operation":op, @"cursor":_offset,
                   @"visible_text":[storage.string substringFromIndex:_committedLength + [@"回复　" length]]});
    if (_window.visible && op && _delta.length && advances)
        evidence(@{@"kind":@"chat_stream_rendered", @"operation":op, @"cursor":_offset,
                   @"utf16_length":@(_delta.length)});
#endif
    if (atEnd) [_history scrollRangeToVisible:NSMakeRange(storage.length,0)];
}

- (void)send:(id)sender {
    if (_busy || !_online || _input.hasMarkedText || !_input.string.length) return;
    NSString *text = [_input.string copy];
    if (!_sendID || ![_sendText isEqual:text]) _sendID = NSUUID.UUID.UUIDString;
    _sendText = text;
    if (![self persistInput]) return;
    [self clearBasis];
    _busy = YES;
    ++_revision;
    [self controls];
    NSMutableDictionary *body = [_scope mutableCopy];
    [body addEntriesFromDictionary:@{@"operation":_sendID, @"text":text}];
    [self rpc:@"chat_submit" body:body done:^(NSDictionary *r){
        self->_busy = NO;
        if ([r[@"submitted"] isEqual:self->_sendID]) {
            self->_input.string = @"";
            self->_sendText = self->_sendID = nil;
            self->_notice.stringValue = @"";
            [self persistInput];
        } else {
            self->_notice.stringValue = [failure(r[@"error"] ?: @"unavailable") stringByAppendingString:@"。草稿已保留，可再次发送。"];
        }
        [self controls];
        [self refresh];
    }];
}

- (void)cancel:(id)sender {
    if (!_cancel.enabled || !_operation) return;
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
- (void)probe:(NSDictionary *)command {
    NSString *action = command[@"chat"];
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
        if ([command[@"memory"] isEqual:@"open"] && _memoryButton.enabled) [_memoryButton performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"memory":[_memory probe:command]});
        return;
    }
    if ([action isEqual:@"traceStream"]) _traceStream = YES;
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
        NSDictionary *buttons = @{@"bind":_bindButton, @"create":_create, @"send":_send,
                                  @"doubleSend":_send, @"cancel":_cancel, @"retry":_retry};
        NSButton *button = buttons[action];
        if (button.enabled) [button performClick:nil];
        if ([action isEqual:@"doubleSend"]) [_send performClick:nil];
    }
    NSUInteger count = 0;
    for (NSWindow *w in NSApp.windows) if ([w.title isEqual:@"快捷聊天"]) ++count;
    evidence(@{@"kind":@"chat_probe", @"action":action, @"visible":@(_window.visible),
        @"windows":@(count), @"window":@(_window.windowNumber), @"busy":@(_busy),
        @"heading":_heading.stringValue, @"status":_status.stringValue, @"notice":_notice.stringValue,
        @"mode":_mode.stringValue, @"turns":_turns.itemTitles, @"selected_turn":_turns.selectedItem.representedObject ?: @{},
        @"basis":_basis.shown ? _basisText.string : @"",
        @"history":_history.string, @"draft":_input.string, @"operation":_operation ?: @"",
        @"scope":_scope ?: @{}, @"seq":_seq ?: @0, @"send_enabled":@(_send.enabled),
        @"cancel_enabled":@(_cancel.enabled), @"timer":@(_timer.valid),
        @"character_id":_characters.selectedItem.representedObject ?: @"",
        @"character":_characters.titleOfSelectedItem ?: @"", @"conversations":_conversations.itemTitles,
        @"conversation_capability":@(_conversationOwner != nil),@"create_title":_create.title});
}
#endif
@end
