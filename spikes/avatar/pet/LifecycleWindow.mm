#import "LifecycleWindow.h"
#import "../apple/Spike.h"

@implementation LifecycleWindow {
    NSWindow *_window;
    NSPopUpButton *_filter, *_list;
    NSButton *_next, *_refresh, *_copyButton, *_stateButton, *_confirm, *_cancel, *_profile;
    NSTextField *_name, *_notice;
    NSTextView *_detail;
    NSURL *_file;
    NSString *_owner, *_cursor, *_method;
    NSDictionary *_preview, *_pending, *_conflict;
    dispatch_queue_t _io;
    NSUInteger _generation;
    BOOL _busy, _readFailed;
#ifdef PET_INSTRUMENTATION
    NSUInteger _calls;
#endif
}

- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.lifecycle", DISPATCH_QUEUE_SERIAL);
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,540,390)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"管理角色";
    _window.minSize = NSMakeSize(500,370);
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    [_window center];
    _filter = [NSPopUpButton new];
    [_filter addItemsWithTitles:@[@"在用",@"已归档"]];
    _filter.target = self;
    _filter.action = @selector(reload:);
    _list = [NSPopUpButton new];
    [_list setAccessibilityLabel:@"角色名称和 ID"];
    _list.target = self;
    _list.action = @selector(selected:);
    _refresh = [NSButton buttonWithTitle:@"刷新" target:self action:@selector(reload:)];
    _next = [NSButton buttonWithTitle:@"下一页" target:self action:@selector(reload:)];
    _copyButton = [NSButton buttonWithTitle:@"复制基本资料…" target:self action:@selector(begin:)];
    _stateButton = [NSButton buttonWithTitle:@"归档…" target:self action:@selector(begin:)];
    _profile = [NSButton buttonWithTitle:@"核对资料…" target:self action:@selector(inspectProfile:)];
    _name = [NSTextField textFieldWithString:@""];
    _name.placeholderString = @"新角色名称";
    [_name setAccessibilityLabel:@"新角色名称"];
    NSScrollView *preview = [NSTextView scrollableTextView];
    _detail = (NSTextView *)preview.documentView;
    _detail.richText = _detail.editable = NO;
    _detail.font = [NSFont systemFontOfSize:14];
    [_detail setAccessibilityLabel:@"角色资料与操作影响"];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _confirm = [NSButton buttonWithTitle:@"确认" target:self action:@selector(confirm:)];
    _confirm.keyEquivalent = @"\r";
    _cancel = [NSButton buttonWithTitle:@"取消" target:self action:@selector(cancel:)];
    _cancel.keyEquivalent = @"\033";
    NSStackView *bar = [NSStackView stackViewWithViews:@[_filter,_refresh,_next]];
    NSStackView *actions = [NSStackView stackViewWithViews:@[_copyButton,_stateButton,_profile,_confirm,_cancel]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[bar,_list,preview,_name,actions,_notice]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 10;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:16],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-16],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:16],
        [_list.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [preview.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [preview.heightAnchor constraintEqualToConstant:126],
        [_name.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_notice.widthAnchor constraintEqualToAnchor:stack.widthAnchor]]];
}

- (void)controls {
    BOOL idle = !_busy && !_readFailed;
    BOOL browsing = idle && !_method;
    NSDictionary *row = _list.selectedItem.representedObject;
    _filter.enabled = _list.enabled = _refresh.enabled = browsing;
    _next.enabled = browsing && _cursor.length;
    _copyButton.enabled = browsing && [row[@"state"] isEqual:@"active"];
    _stateButton.enabled = browsing && row;
    _stateButton.title = _filter.indexOfSelectedItem ? @"恢复…" : @"归档…";
    _confirm.hidden = _cancel.hidden = !_method;
    _profile.enabled = browsing && row;
    _profile.hidden = _method != nil;
    _copyButton.hidden = _stateButton.hidden = _method != nil;
    _confirm.enabled = idle && _method;
    _confirm.title = _pending ? @"核对原请求" : _conflict ? @"核对当前版本" : @"确认";
    _cancel.enabled = idle && !_pending;
    _name.hidden = ![_method isEqual:@"manage_copy"];
    _name.editable = idle && !_pending;
}

- (BOOL)persist {
    NSMutableDictionary *draft = [NSMutableDictionary new];
    if (_method) {
        draft[@"method"] = _method;
        draft[@"preview"] = _preview;
        draft[@"name"] = _name.stringValue;
        if (_pending) draft[@"pending"] = _pending;
    }
    NSError *error = nil;
    if (![[NSFileManager defaultManager] createDirectoryAtURL:_file.URLByDeletingLastPathComponent
        withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:&error]
        || ![draft writeToURL:_file error:&error]) {
        _notice.stringValue = @"无法保存本机操作记录，请检查状态目录";
        return NO;
    }
    return YES;
}

- (void)rpc:(NSString *)method body:(NSDictionary *)body done:(void (^)(NSDictionary *))done {
    _busy = YES;
    [self controls];
    NSUInteger generation = _generation;
#ifdef PET_INSTRUMENTATION
    ++_calls;
#endif
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, body) ?: @{};
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self->_generation || !self->_window.visible) return;
            self->_busy = NO;
            done(reply);
            [self controls];
        });
    });
}

- (void)describe {
    NSDictionary *card = _preview ?: _list.selectedItem.representedObject;
    if (!card) {
        _detail.string = _list.numberOfItems ? @"请选择角色" :
            (_filter.indexOfSelectedItem ? @"没有已归档角色" : @"没有在用角色，可切换到已归档列表或在聊天中新建角色");
        return;
    }
    NSString *identity = [NSString stringWithFormat:@"%@ · %@ · v%@",card[@"display_name"],card[@"character_id"],card[@"version"]];
    if ([_method isEqual:@"manage_copy"])
        _detail.string = [NSString stringWithFormat:@"%@\n简介　%@\n语言　%@\n新角色只继承名称、简介和语言。",identity,card[@"description"],card[@"language"]];
    else if ([_method isEqual:@"manage_archive"])
        _detail.string = [identity stringByAppendingString:@"\n归档将停止新回合与自动跟随，撤销排队操作，保留原会话、记录与草稿。"];
    else if ([_method isEqual:@"manage_restore"])
        _detail.string = [identity stringByAppendingString:@"\n恢复原身份。各会话保留各自状态，撤销的任务不会补发。手动人格继续按当前规则使用，旧许可记忆和派生人格保留记录，无法用于新回合。"];
    else _detail.string = identity;
}

- (void)pageAfter:(NSString *)after select:(NSString *)target {
    NSMutableDictionary *body = [@{@"owner_id":_owner, @"filter_state":_filter.indexOfSelectedItem ? @"archived" : @"active"} mutableCopy];
    if (after) body[@"after"] = after;
    if (target) body[@"start_at"] = target;
    [_list removeAllItems];
    _cursor = nil;
    [self rpc:@"manage_list" body:body done:^(NSDictionary *r) {
        if (![r[@"items"] isKindOfClass:NSArray.class]) {
            self->_notice.stringValue = @"角色列表读取失败，请刷新或重新连接支持角色管理的 Core";
        } else {
            for (NSDictionary *card in r[@"items"]) {
                NSString *label = [NSString stringWithFormat:@"%@ · %@",card[@"display_name"],card[@"character_id"]];
                [self->_list addItemWithTitle:label];
                self->_list.lastItem.representedObject = card;
            }
            if (target && ![target isEqual:self->_list.selectedItem.representedObject[@"character_id"]]) {
                [self->_list selectItem:nil];
                self->_notice.stringValue = @"目标状态已再次变化，请刷新对应列表";
            }
            self->_cursor = [r[@"next_cursor"] isKindOfClass:NSString.class] ? r[@"next_cursor"] : nil;
        }
        [self describe];
    }];
}

- (void)reload:(id)sender {
    if (_method || _busy) return;
    _notice.stringValue = @"";
    [self pageAfter:sender == _next ? _cursor : nil select:nil];
}
- (void)selected:(id)sender { [self describe]; [self controls]; }

- (void)openForOwner:(NSString *)owner {
    if (!owner.length) return;
    if (!_window) [self build];
    if (_window.visible && [_owner isEqual:owner]) { [_window makeKeyAndOrderFront:nil]; return; }
    [self close];
    ++_generation;
    _owner = [owner copy];
    NSString *root = [[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] stringByDeletingLastPathComponent];
    _file = [[[NSURL fileURLWithPath:root] URLByAppendingPathComponent:@"lifecycle-drafts"] URLByAppendingPathComponent:owner];
    NSError *error = nil;
    NSDictionary *record = [NSDictionary dictionaryWithContentsOfURL:_file error:&error];
    _readFailed = !record && !(error.code == NSFileReadNoSuchFileError && [error.domain isEqual:NSCocoaErrorDomain]);
    if (record.count && (![@[@"manage_archive",@"manage_restore",@"manage_copy"] containsObject:record[@"method"]]
            || ![record[@"preview"] isKindOfClass:NSDictionary.class]
            || ![record[@"preview"][@"character_id"] isKindOfClass:NSString.class]
            || ![record[@"preview"][@"version"] isKindOfClass:NSNumber.class]
            || ![record[@"name"] isKindOfClass:NSString.class]
            || (record[@"pending"] && ![record[@"pending"] isKindOfClass:NSDictionary.class]))) _readFailed = YES;
    if (_readFailed) record = nil;
    _busy = NO;
    _conflict = nil;
    _method = record[@"method"];
    _pending = record[@"pending"];
    _preview = record[@"preview"];
    _name.stringValue = record[@"name"] ?: @"";
    [_filter selectItemAtIndex:[_preview[@"state"] isEqual:@"archived"] ? 1 : 0];
    [_list removeAllItems];
    [_window makeKeyAndOrderFront:nil];
    _notice.stringValue = _readFailed ? @"无法读取本机操作记录，请检查状态目录" : @"";
    [self controls];
    if (_readFailed) return;
    if (_pending) [self submit];
    else if (_method) [self describe];
    else [self reload:nil];
}

- (void)inspectProfile:(id)sender {
    NSString *character = _list.selectedItem.representedObject[@"character_id"];
    if (character && self.inspectProfile) self.inspectProfile(character);
}

- (void)begin:(id)sender {
    if (_busy || _method || !_list.selectedItem.representedObject) return;
    _preview = _list.selectedItem.representedObject;
    _method = sender == _copyButton ? @"manage_copy" : _filter.indexOfSelectedItem ? @"manage_restore" : @"manage_archive";
    _name.stringValue = _preview[@"display_name"];
    _notice.stringValue = @"";
    [self describe];
    [self controls];
    [_window makeFirstResponder:_name.hidden ? (NSView *)_confirm : _name];
}

- (void)cancel:(id)sender {
    if (_pending || _busy) return;
    _method = nil;
    _preview = _conflict = nil;
    [self persist];
    [self reload:nil];
}

- (void)confirm:(id)sender {
    id responder = _window.firstResponder;
    if (_busy || !_method || ([responder respondsToSelector:@selector(hasMarkedText)] && [responder hasMarkedText])) return;
    if (_conflict) {
        if (![_preview[@"state"] isEqual:_conflict[@"state"]]) {
            _notice.stringValue = @"角色状态已变化，请取消并重新选择操作";
            return;
        }
        _preview = _conflict;
        _conflict = nil;
        [self describe];
        _notice.stringValue = @"请核对更新后的资料，再次确认";
        [self persist];
        [self controls];
        return;
    }
    if (!_pending) {
        NSMutableDictionary *body = [@{@"owner_id":_owner, @"character_id":_preview[@"character_id"],
            @"expected_version":_preview[@"version"], @"request_key":NSUUID.UUID.UUIDString} mutableCopy];
        if ([_method isEqual:@"manage_copy"]) body[@"display_name"] = _name.stringValue;
        _pending = [body copy];
        if (![self persist]) { _pending = nil; return; }
    }
    [self submit];
}

- (void)submit {
    NSString *method = _method;
    [self rpc:method body:_pending done:^(NSDictionary *reply) {
        NSDictionary *current = reply[@"current"];
        if (current && [reply[@"receipt"][@"character_id"] isEqual:current[@"character_id"]]) {
            self->_pending = self->_preview = self->_conflict = nil;
            self->_method = nil;
            [self persist];
            if (self.changed) self.changed(current, method);
            [self->_filter selectItemAtIndex:[current[@"state"] isEqual:@"archived"] ? 1 : 0];
            self->_notice.stringValue = [NSString stringWithFormat:@"已核对原操作。角色当前%@，资料 v%@",
                self->_filter.indexOfSelectedItem ? @"已归档" : @"在用",current[@"version"]];
            [self pageAfter:nil select:current[@"character_id"]];
        } else if (current && [current[@"character_id"] isEqual:self->_preview[@"character_id"]]) {
            self->_pending = nil;
            self->_conflict = current;
            self->_notice.stringValue = [NSString stringWithFormat:@"资料冲突，草稿已保留。当前 v%@ · %@ · %@ · %@ · %@",
                current[@"version"],[current[@"state"] isEqual:@"active"] ? @"在用" : @"已归档",current[@"display_name"],current[@"language"],current[@"description"]];
            [self persist];
        } else if ([reply[@"error"] isEqual:@"invalid_request"]) {
            self->_pending = nil;
            self->_notice.stringValue = @"名称不能为空，JSON 转义后最多 80 个 ASCII 字节";
            [self persist];
        } else {
            self->_notice.stringValue = [NSString stringWithFormat:@"原请求待核对（%@），可重新连接后重试",reply[@"error"] ?: @"连接中断"];
        }
    }];
}
- (void)close { if (_window.visible) [_window close]; }
- (void)windowWillClose:(NSNotification *)notification {
    ++_generation;
    if (_method && !_readFailed) [self persist];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)c {
    if (!_window) return @{@"visible":@NO};
    NSString *action = c[@"manager"];
    if ([action isEqual:@"filter"] && _filter.enabled) { [_filter selectItemAtIndex:[c[@"index"] integerValue]]; [self reload:_filter]; }
    if ([action isEqual:@"select"] && _list.enabled) {
        NSInteger index = [c[@"index"] integerValue];
        if (index >= 0 && index < _list.numberOfItems) [_list selectItemAtIndex:index];
        else [_list selectItem:nil];
        [self selected:_list];
    }
    if ([action isEqual:@"return"]) {
        NSEvent *key = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:0
            timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:_window.windowNumber context:nil
            characters:@"\r" charactersIgnoringModifiers:@"\r" isARepeat:NO keyCode:36];
        [_window performKeyEquivalent:key];
    }
    if ([action isEqual:@"name"] && _name.editable) _name.stringValue = c[@"name"];
    if ([action isEqual:@"compose"] && _name.editable) {
        [_window makeFirstResponder:_name];
        NSTextView *editor = (NSTextView *)_window.firstResponder;
        [editor setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
        [self confirm:nil];
        [editor insertText:@"你" replacementRange:NSMakeRange(NSNotFound,0)];
    }
    NSDictionary *buttons = @{@"next":_next, @"refresh":_refresh, @"profile":_profile, @"copy":_copyButton, @"state":_stateButton,
                              @"confirm":_confirm, @"double":_confirm, @"cancel":_cancel};
    NSButton *button = buttons[action];
    if (button.enabled && !button.hidden) [button performClick:nil];
    if ([action isEqual:@"double"]) [self confirm:nil];
    if ([action isEqual:@"close"]) [self close];
    return @{@"visible":@(_window.visible), @"window":@(_window.windowNumber), @"calls":@(_calls), @"busy":@(_busy),
        @"items":_list.itemTitles ?: @[], @"next":@(_next.enabled), @"selected":_list.selectedItem.representedObject ?: @{},
        @"notice":_notice.stringValue ?: @"", @"detail":_detail.string ?: @"", @"name":_name.stringValue ?: @"",
        @"copy_enabled":@(_copyButton.enabled), @"pending":@(_pending != nil), @"filter":@(_filter.indexOfSelectedItem)};
}
#endif
@end
