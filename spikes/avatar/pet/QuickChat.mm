#import "QuickChat.h"
#import "MemoryWindow.h"
#import "../apple/Spike.h"

static NSString *failure(NSString *code) {
    NSDictionary *messages = @{
        @"archived": @"角色或会话已归档，请重新选择",
        @"not_found": @"绑定已失效，请重新选择",
        @"stale_binding": @"绑定已更改，请重新连接",
        @"no_core": @"未配置 Core，请用 --core-state 指定已配置的 Host 后重开桌宠",
        @"invalid_request": @"提交未获接受，请检查输入（最多 4000 字）后重试",
        @"queue_full": @"队列已满，请稍后重试"
    };
    return messages[code] ?: @"连接或请求失败，请确认 Host 已启动后重试";
}

@implementation QuickChat {
    NSWindow *_window;
    MemoryWindow *_memory;
    NSButton *_memoryButton;
    NSPopUpButton *_characters, *_conversations;
    NSButton *_bindButton, *_create, *_retry, *_send, *_cancel;
    NSTextField *_heading, *_status, *_notice;
    NSTextView *_history, *_input;
    NSTimer *_timer;
    dispatch_queue_t _io;
    ChatBind _bind;
    NSDictionary *_scope;
    NSMutableDictionary *_drafts;
    NSMutableString *_delta;
    NSUInteger _committedLength;
    NSString *_operation, *_epoch, *_turnState, *_sendID, *_sendText;
    NSNumber *_seq, *_offset;
    NSUInteger _revision;
    BOOL _busy, _polling, _online;
}

- (instancetype)initWithBind:(ChatBind)bind {
    if ((self = [super init])) {
        _bind = [bind copy];
        _memory = [MemoryWindow new];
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
    if (editable) _input = view;
    else _history = view;
    [view setAccessibilityLabel:editable ? @"消息输入" : @"聊天历史"];
    return scroll;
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
    _memoryButton = [self button:@"角色记忆" action:@selector(openMemory:)];
    NSStackView *buttons = [NSStackView stackViewWithViews:@[_send,_cancel,_retry,_memoryButton]];
    NSScrollView *history = [self editor:NO], *input = [self editor:YES];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,choices,_status,history,input,buttons,_notice]];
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
    [_memory connectionLost:@"unavailable"];
    [self resetHistory];
    [self controls];
    [self refresh];
}
- (void)openMemory:(id)sender { [_memory open]; }
- (void)stop { [_memory close]; [_timer invalidate]; _timer = nil; }
- (void)windowWillClose:(NSNotification *)note { [self stop]; }

- (void)controls {
    _bindButton.enabled = !_busy && _conversations.selectedItem.representedObject != nil;
    _create.enabled = !_busy && _characters.selectedItem.representedObject != nil;
    _retry.enabled = _characters.enabled = _conversations.enabled = !_busy;
    _memoryButton.enabled = !_busy && _online;
    _send.enabled = !_busy && _online;
    _input.editable = !_busy && _scope.count;
    _cancel.enabled = !_busy && _online && [_turnState isEqual:@"running"];
}

- (void)resetHistory {
    [_memory clearSources];
    ++_revision;
    _operation = _epoch = _turnState = nil;
    _seq = _offset = @0;
    _committedLength = 0;
    _delta = [NSMutableString new];
    _history.string = @"";
    _online = NO;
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
    }
    [self resetHistory];
}

- (void)fill:(NSPopUpButton *)popup items:(NSArray *)items selected:(NSString *)selected {
    [popup removeAllItems];
    for (NSDictionary *row in items) {
        // NSMenu accepts duplicate display names; each item retains its own scoped identifier.
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:row[@"name"] action:nil keyEquivalent:@""];
        item.representedObject = row[@"id"];
        [popup.menu addItem:item];
    }
    NSInteger index = selected ? [popup indexOfItemWithRepresentedObject:selected] : -1;
    if (index >= 0) [popup selectItemAtIndex:index];
    else if (popup.numberOfItems) [popup selectItemAtIndex:0];
}

- (void)reload:(id)sender { [self choices:nil]; }
- (void)characterChanged:(id)sender { [self choices:_characters.selectedItem.representedObject]; }
- (void)choices:(NSString *)candidate {
    if (_busy) return;
    _busy = YES;
    ++_revision;
    _status.stringValue = @"正在连接…";
    [self controls];
    [self rpc:@"chat_choices" body:candidate ? @{@"character_id":candidate} : @{} done:^(NSDictionary *r){
        self->_busy = NO;
        if (r[@"error"]) {
            self->_online = NO;
            [self->_memory connectionLost:r[@"error"]];
            self->_status.stringValue = failure(r[@"error"]);
        } else {
            NSDictionary *binding = r[@"binding"];
            if (!candidate) [self takeScope:binding];
            [self fill:self->_characters items:r[@"characters"] selected:r[@"character"]];
            [self fill:self->_conversations items:r[@"conversations"] selected:binding[@"conversation_id"]];
            if (!candidate && binding[@"conversation_id"]) {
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
    if (_busy || !_characters.selectedItem.representedObject) return;
    NSMutableDictionary *body = [@{@"character_id":_characters.selectedItem.representedObject} mutableCopy];
    if (sender == _create) body[@"create"] = @YES;
    else if (_conversations.selectedItem.representedObject) body[@"conversation_id"] = _conversations.selectedItem.representedObject;
    else return;
    [_memory bind:@{} title:@"正在切换会话"];
    _busy = YES;
    ++_revision;
    [self controls];
    _bind(body, ^(NSDictionary *reply){
        self->_busy = NO;
        if (!reply[@"binding"]) {
            self->_notice.stringValue = failure(reply[@"error"] ?: @"unavailable");
            [self reload:nil];
            return;
        }
        [self takeScope:reply[@"binding"]];
        [self reload:nil];
    });
}

- (void)refresh {
    if (!_window.visible || !_scope.count || _busy || _polling) return;
    _polling = YES;
    NSUInteger revision = _revision;
    NSMutableDictionary *body = [_scope mutableCopy];
    [body addEntriesFromDictionary:@{@"seq":_seq, @"operation":_operation ?: @"",
        @"offset":_offset, @"epoch":_epoch ?: @""}];
    [self rpc:@"chat_snapshot" body:body done:^(NSDictionary *r){
        self->_polling = NO;
        if (revision != self->_revision || !self->_window.visible) return;
        self->_online = r[@"error"] == nil;
        if (!self->_online) {
            [self->_memory connectionLost:r[@"error"]];
            if ([r[@"error"] isEqual:@"archived"] || [r[@"error"] isEqual:@"not_found"])
                [self resetHistory];
            self->_status.stringValue = failure(r[@"error"]);
            [self controls];
            return;
        }
        if (self.validatedBinding) self.validatedBinding(self->_scope);
        [self render:r];
        [self controls];
        if ([r[@"more"] boolValue]) [self refresh];
    }];
}

- (void)render:(NSDictionary *)r {
    NSMutableString *added = [NSMutableString new];
    NSMutableDictionary *binding = [_scope mutableCopy];
    binding[@"binding_generation"] = r[@"binding_generation"];
    [_memory bind:binding title:_heading.stringValue];
    if ([r[@"reset"] boolValue]) { _committedLength = 0; [_memory clearSources]; }
    for (NSDictionary *row in r[@"rows"]) {
        NSString *kind = row[@"kind"], *content = row[@"content"];
        if ([kind isEqual:@"user"] && [row[@"source_event_id"] isKindOfClass:NSString.class])
            [_memory addSource:row];
        if ([kind isEqual:@"user"] || [kind isEqual:@"assistant"])
            [added appendFormat:@"%@　%@\n\n", [kind isEqual:@"user"] ? @"我" : @"回复", content];
        else if ([kind isEqual:@"terminal"] && ![row[@"state"] isEqual:@"completed"])
            [added appendFormat:@"〔%@〕\n", [row[@"state"] isEqual:@"cancelled"] ? @"已取消回复" :
                [row[@"state"] isEqual:@"unknown"] ? @"回复结果未知" : @"回复失败"];
    }
    _seq = r[@"seq"];
    NSDictionary *current = [r[@"current"] isKindOfClass:NSDictionary.class] ? r[@"current"] : nil;
    NSDictionary *stream = r[@"stream"];
    NSString *op = current[@"operation"];
    BOOL changed = _operation != op && ![_operation isEqual:op];
    BOOL resetStream = changed || (_epoch && ![_epoch isEqual:stream[@"generation"]]);
    if (resetStream) [_delta setString:@""];
    if ([stream[@"omitted"] boolValue]) [_delta setString:@"…"];
    for (NSDictionary *chunk in stream[@"deltas"]) [_delta appendString:chunk[@"text"]];
    _operation = op;
    _turnState = current[@"state"];
    _offset = stream[@"cursor"] ?: @0;
    _epoch = stream[@"generation"];
    NSDictionary *states = @{@"queued":@"已排队", @"dispatching":@"正在准备回复", @"running":@"正在回复",
                              @"cancelling":@"正在取消回复"};
    _status.stringValue = op ? states[_turnState] ?: @"正在同步" : @"已连接";
    if (!added.length && !resetStream && ![stream[@"deltas"] count] && ![r[@"reset"] boolValue]) return;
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
    if (atEnd) [_history scrollRangeToVisible:NSMakeRange(storage.length,0)];
}

- (void)send:(id)sender {
    if (_busy || !_online || _input.hasMarkedText || !_input.string.length) return;
    NSString *text = [_input.string copy];
    if (!_sendID || ![_sendText isEqual:text]) _sendID = NSUUID.UUID.UUIDString;
    _sendText = text;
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
        } else {
            self->_notice.stringValue = [failure(r[@"error"] ?: @"unavailable") stringByAppendingString:@"。草稿已保留，可再次发送。"];
        }
        [self controls];
        [self refresh];
    }];
}

- (void)cancel:(id)sender {
    if (!_cancel.enabled || !_operation) return;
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
    if ([action isEqual:@"memory"]) {
        if ([command[@"memory"] isEqual:@"open"] && _memoryButton.enabled) [_memoryButton performClick:nil];
        evidence(@{@"kind":@"chat_probe", @"action":action, @"memory":[_memory probe:command]});
        return;
    }
    if ([action isEqual:@"character"] || [action isEqual:@"conversation"]) {
        NSPopUpButton *popup = [action isEqual:@"character"] ? _characters : _conversations;
        [popup selectItemWithTitle:command[@"title"]];
        if (popup.action) [NSApp sendAction:popup.action to:popup.target from:popup];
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
        @"history":_history.string, @"draft":_input.string, @"operation":_operation ?: @"",
        @"scope":_scope ?: @{}, @"seq":_seq ?: @0, @"send_enabled":@(_send.enabled),
        @"cancel_enabled":@(_cancel.enabled), @"timer":@(_timer.valid),
        @"character":_characters.titleOfSelectedItem ?: @"", @"conversations":_conversations.itemTitles});
}
#endif
@end
