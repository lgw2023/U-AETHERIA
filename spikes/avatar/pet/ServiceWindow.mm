#import "ServiceWindow.h"
#import "../apple/Spike.h"
#import "GuidanceCapture.h"

static NSArray *baseCategories() {
    return @[@"current_input", @"character_identity", @"recent_conversation_text"];
}

static NSString *describe(NSDictionary *r) {
    if (![r[@"grant"] length]) return @"尚无配置";
    NSArray *categories = r[@"data_categories"];
    return [NSString stringWithFormat:@"%@ · %@ · %@%@\nBase URL %@\nMessages POST %@\n本轮输入、角色身份、近期对话%@%@%@\n额度已用 %@ / %@，剩余 %@。单次最多 %@ tokens\n凭据引用 %@ · %@",
        r[@"service"], r[@"provider"], r[@"model"],
        [r[@"reply_schema"] isEqual:@"natural_chat_v1"] ? @" · 自然流式（只读）" : @"", r[@"endpoint"], r[@"messages_url"],
        [categories containsObject:@"approved_character_memory"] ? @"、已批准记忆" : @"",
        [categories containsObject:@"approved_character_persona"] ? @"、已批准人格" : @"",
        [categories containsObject:@"current_emotion_style"] ? @"、当前情绪风格" : @"",
        r[@"used_calls"], r[@"max_calls"], r[@"remaining_calls"], r[@"max_output_tokens"],
        r[@"credential_ref"], [NSString stringWithFormat:@"%@ · %@", [r[@"credential_source"] isEqual:@"keychain"] ? @"钥匙串" : @"环境变量",
        [r[@"credential_available"] boolValue] ? @"当前 Host 已加载" : @"当前 Host 缺少匹配凭据"]];
}

static NSString *stateName(NSString *state) {
    return @{@"ready":@"本机运行时已就绪", @"disabled":@"已停用", @"applying":@"应用中",
             @"invalid_configuration":@"配置无效", @"approval_required":@"需要重新核对", @"unconfigured":@"未配置", @"configuration_changed":@"磁盘配置已变化，需重新核对",
             @"credential_missing":@"当前 Host 缺少匹配凭据", @"credential_source_mismatch":@"DSH 凭据来源不匹配",
             @"route_ready":@"等待显式聊天，服务待验证", @"sdk_ready":@"等待显式聊天", @"completed":@"最近回复已完成",
             @"authentication":@"供应商鉴权失败", @"unsupported":@"此 Host 版本仅支持查看模式",
             @"apply_failed":@"应用失败", @"applied":@"已应用", @"failed":@"失败",
             @"reviewed":@"已离线核对", @"version_conflict":@"配置已变化，草稿已保留，请重新核对",
             @"invalid_request":@"请检查字段、凭据引用名称和额度范围"}[state ?: @""] ?: state ?: @"";
}

@implementation ServiceWindow {
    NSWindow *_window;
    NSTextField *_current, *_notice, *_reviewText;
    NSDictionary<NSString *, NSTextField *> *_fields;
    NSButton *_memory, *_persona, *_apply, *_disable, *_save, *_review, *_refresh;
    NSDictionary *_loadedDraft;
    NSDictionary *_status, *_checked, *_pending, *_scope;
    NSURL *_file;
    NSUInteger _generation, _polls;
    BOOL _busy, _dirty;
    dispatch_queue_t _io;
}

- (NSButton *)button:(NSString *)title action:(SEL)action {
    return [NSButton buttonWithTitle:title target:self action:action];
}

- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.service", DISPATCH_QUEUE_SERIAL);
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,620,650)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    _window.title = @"当前 Host 的文字服务";
    [_window center];
    NSStackView *stack = [NSStackView new];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 6;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [_window.contentView addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:_window.contentView.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:_window.contentView.trailingAnchor constant:-14],
        [stack.topAnchor constraintEqualToAnchor:_window.contentView.topAnchor constant:12]]];
    _current = [NSTextField wrappingLabelWithString:@""];
    _current.selectable = YES;
    [stack addArrangedSubview:_current];
    NSMutableDictionary *fields = [NSMutableDictionary new];
    NSArray *keys = @[@"service",@"endpoint",@"model",@"credential_ref",@"max_calls",@"max_output_tokens"];
    NSArray *labels = @[@"服务名",@"Messages base URL",@"模型",@"凭据引用",@"调用上限（1–64）",@"单次输出上限（tokens）"];
    for (NSUInteger i=0; i<keys.count; ++i) {
        NSTextField *field = [NSTextField textFieldWithString:@""];
        field.delegate = self;
        [field setAccessibilityLabel:labels[i]];
        NSTextField *label = [NSTextField labelWithString:labels[i]];
        [label.widthAnchor constraintEqualToConstant:155].active = YES;
        NSStackView *row = [NSStackView stackViewWithViews:@[label,field]];
        [stack addArrangedSubview:row];
        [row.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active = YES;
        fields[keys[i]] = field;
    }
    _fields = fields;
    _memory = [NSButton checkboxWithTitle:@"已批准记忆" target:self action:@selector(changed:)];
    _persona = [NSButton checkboxWithTitle:@"已批准人格" target:self action:@selector(changed:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_memory,_persona]]];
    _save = [self button:@"保存草稿" action:@selector(save:)];
    _review = [self button:@"离线核对" action:@selector(review:)];
    _apply = [self button:@"启用或应用修改" action:@selector(apply:)];
    _disable = [self button:@"停用文字服务" action:@selector(disable:)];
    _refresh = [self button:@"读取当前状态" action:@selector(refresh:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_save,_review,_apply,_disable,_refresh]]];
    [stack addArrangedSubview:[NSTextField labelWithString:@"应用或停用会撤销当前 Host 排队及生成中的回复。"]];
    _reviewText = [NSTextField wrappingLabelWithString:@""];
    _notice = [NSTextField wrappingLabelWithString:@""];
    for (NSTextField *v in @[_reviewText,_notice]) [stack addArrangedSubview:v];
    for (NSTextField *v in @[_current,_reviewText,_notice])
        [v.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active = YES;
}

- (NSDictionary *)draft {
    NSMutableDictionary *d = [NSMutableDictionary dictionaryWithObject:@"deepseek-official" forKey:@"provider"];
    for (NSString *k in _fields) {
        NSString *value = _fields[k].stringValue;
        BOOL numeric = [k hasPrefix:@"max_"] && value.length && value.length <= 6 &&
            [value rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789"] invertedSet]].location == NSNotFound;
        d[k] = numeric ? @(value.integerValue) : value;
    }
    NSMutableArray *cats = [baseCategories() mutableCopy];
    if (_memory.state == NSControlStateValueOn) [cats addObject:@"approved_character_memory"];
    if (_persona.state == NSControlStateValueOn) [cats addObject:@"approved_character_persona"];
    if ([_status[@"natural_chat_available"] boolValue] && [d[@"model"] isEqual:@"deepseek-flash"]) {
        // The offline review binds a fresh grant. Never rewrite the running service.
        [d addEntriesFromDictionary:@{@"version":@2, @"reply_schema":@"natural_chat_v1",
            @"role_schema":@"semantic_roles_v1", @"public_chars":@0,
            @"thinking":_loadedDraft[@"thinking"] ?: @"enabled",
            @"thinking_effort":_loadedDraft[@"thinking_effort"] ?: @"low"}];
        if (cats.count > baseCategories().count && [_loadedDraft[@"data_categories"] containsObject:@"current_emotion_style"])
            [cats addObject:@"current_emotion_style"];
    }
    d[@"data_categories"] = cats;
    return d;
}

- (void)fill:(NSDictionary *)d {
    _loadedDraft = d;
    for (NSString *k in _fields)
        _fields[k].stringValue = [d[k] description] ?: ([k isEqual:@"max_calls"] ? @"1" : [k isEqual:@"max_output_tokens"] ? @"256" : @"");
    _memory.state = [d[@"data_categories"] containsObject:@"approved_character_memory"];
    _persona.state = [d[@"data_categories"] containsObject:@"approved_character_persona"];
}

- (BOOL)persist {
    if (!_file) return NO;
    NSString *ref = _fields[@"credential_ref"].stringValue;
    if (ref.length && [ref rangeOfString:@"^AETHERIA_[A-Z0-9_]{1,60}_KEY$" options:NSRegularExpressionSearch].length != ref.length) {
        _notice.stringValue = @"凭据栏仅接受 AETHERIA_ 开头、_KEY 结尾的环境变量名";
        return NO;
    }
    NSMutableDictionary *record = [@{@"draft":[self draft]} mutableCopy];
    if (_checked) record[@"review_key"] = _checked[@"request_key"];
    if (_pending) record[@"pending"] = _pending;
    if (![record writeToURL:_file error:nil]) {
        _notice.stringValue = @"写入本机草稿失败";
        return NO;
    }
    return YES;
}

- (void)controls {
    BOOL editable = !_busy && !_pending && _status[@"host_id"] && [_status[@"adapter"] isEqual:@"live"] && _file;
    for (NSTextField *f in _fields.allValues) f.editable = editable;
    _memory.enabled = _persona.enabled = _review.enabled = _save.enabled = editable;
    _apply.enabled = editable && _checked != nil;
    _disable.enabled = editable && ([_status[@"disk"] count] || [_status[@"applied"] count]);
    _refresh.enabled = !_busy;
}

- (void)changed:(id)sender {
    _dirty = YES;
    BOOL invalidate = _checked != nil;
    _checked = nil;
    if (invalidate) [self persist];
    _reviewText.stringValue = @"";
    _notice.stringValue = @"正在编辑本地草稿，应用前请离线核对。";
    [self controls];
}
- (void)controlTextDidChange:(NSNotification *)note { [self changed:note.object]; }
- (void)save:(id)sender { if ([self persist]) _notice.stringValue = _checked ? @"草稿已保存并已核对，可应用。" : @"草稿已保存在本机，下一步可离线核对。"; }

- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    _busy = YES;
    [self controls];
    NSUInteger generation = _generation;
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, fields) ?: @{};
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self->_generation || !self->_window.visible) return;
            self->_busy = NO;
            done(reply);
            [self controls];
        });
    });
}

- (void)read:(BOOL)restore {
    [self rpc:@"service_status" fields:@{} done:^(NSDictionary *r) {
        if (!r[@"state"]) {
            self->_current.stringValue = @"暂时无法读取 Host，保留本机草稿。可重新读取当前状态。";
            self->_status = nil;
            return;
        }
        if (self->_status[@"revision"] && ![self->_status[@"revision"] isEqual:r[@"revision"]] && self.routeChanged)
            self.routeChanged();
        self->_status = r;
        NSString *mode = r[@"adapter"];
        NSString *connection = [r[@"connection"] isKindOfClass:NSString.class] ? r[@"connection"] : nil;
        BOOL unsupported = [r[@"state"] isEqual:@"unsupported"];
        NSString *availability;
        if (unsupported)
            availability = @"使用支持文字服务设置的 Host 后可修改配置";
        else if (![mode isEqual:@"live"])
            availability = @"修改文字服务需以 live 模式启动 Host";
        else
            availability = [r[@"can_send"] boolValue] ? @"可提交聊天" : @"当前无法发送";
        self->_current.stringValue = [NSString stringWithFormat:@"当前应用的文字服务 · %@ · %@ %@\n%@\n%@",
            mode, stateName(r[@"state"]), stateName(connection), unsupported ? @"此版本无法读取文字服务详情" : describe(r[@"applied"]), availability];
        NSDictionary *last = r[@"last"];
        if ([last[@"state"] length])
            self->_current.stringValue = [self->_current.stringValue stringByAppendingFormat:@" · 最近操作 %@ %@",stateName(last[@"state"]),stateName(last[@"reason"])];
        if ([r[@"applied"] count] && [r[@"applied"][@"remaining_calls"] integerValue] == 0)
            self->_current.stringValue = [self->_current.stringValue stringByAppendingString:@" · 额度已用尽"];
        if ([r[@"state"] isEqual:@"configuration_changed"])
            self->_current.stringValue = [self->_current.stringValue stringByAppendingFormat:@"\n当前磁盘配置 %@",describe(r[@"disk"])];
        if (!r[@"host_id"]) return;
        NSDictionary *scope = @{@"host_id":r[@"host_id"],@"owner_id":r[@"owner_id"]};
        if (![scope isEqual:self->_scope] || restore) {
            self->_scope = scope;
            NSString *root = [[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] stringByDeletingLastPathComponent];
            NSString *name = [NSString stringWithFormat:@"service-%@-%@.plist",scope[@"host_id"],scope[@"owner_id"]];
            self->_file = [NSURL fileURLWithPath:[root stringByAppendingPathComponent:name]];
            NSError *error = nil;
            NSDictionary *record = [NSDictionary dictionaryWithContentsOfURL:self->_file error:&error];
            if (!record && !(error.code == NSFileReadNoSuchFileError && [error.domain isEqual:NSCocoaErrorDomain])) {
                self->_file = nil;
                self->_notice.stringValue = @"本机草稿无法读取，请检查 Renderer 状态目录后重新读取";
                return;
            }
            self->_reviewText.stringValue = @"";
            self->_pending = record[@"pending"];
            self->_checked = nil;
            [self fill:record[@"draft"] ?: r[@"disk"]];
            if ([r[@"state"] isEqual:@"natural_chat_required"])
                self->_notice.stringValue = @"旧回复协议已下线。请选 deepseek-flash，离线核对 natural_chat_v1 的接收方、类别和额度，再重新核准启用。";
            else if ([r[@"natural_chat_available"] boolValue] && [self->_fields[@"model"].stringValue isEqual:@"deepseek-flash"]
                    && ![r[@"applied"][@"reply_schema"] isEqual:@"natural_chat_v1"])
                self->_notice.stringValue = @"切换到自然流式（只读）需重新核准。点「离线核对」，确认接收方、类别和额度，再点「启用或应用修改」。之后请重新核对持续认知及记忆使用授权。";
            else self->_notice.stringValue = record[@"draft"] ? @"已读取本机草稿，可离线核对后应用。" : @"填写本地草稿，核对后可启用或应用。";
        }
        if (self->_checked && ![self->_checked[@"revision"] isEqual:r[@"revision"]]) {
            self->_checked = nil;
            self->_reviewText.stringValue = @"";
            self->_notice.stringValue = @"配置已变化，请重新核对本地草稿。";
        }
        if (restore && self->_pending) [self dispatchPending:NO];
    }];
}

- (void)open {
    if (!_window) [self build];
    BOOL opening = !_window.visible;
    [_window makeKeyAndOrderFront:nil];
    if (opening) { _polls = 0; [self read:YES]; }
    else if (!_busy && !_pending) [self read:NO];
}
- (void)refresh:(id)sender { _polls = 0; if (_pending) [self dispatchPending:NO]; else [self read:!_file]; }
- (void)coreRestarted {
    if (!_window.visible) return;
    if (_file && (_dirty || _pending)) [self persist];
    ++_generation;
    _busy = NO;
    _polls = 0;
    _checked = nil;
    _reviewText.stringValue = @"";
    [self read:YES];
}
- (void)close { [_window close]; }
- (void)windowWillClose:(NSNotification *)note {
    if (_file && (_dirty || _pending)) [self persist];
    ++_generation;
    _status = _scope = _pending = _checked = nil;
    _file = nil;
    _busy = _dirty = NO;
    _reviewText.stringValue = @"";
}

- (void)begin:(NSString *)method {
    NSMutableDictionary *fields = [_scope mutableCopy];
    fields[@"expected_revision"] = _status[@"revision"];
    fields[@"request_key"] = NSUUID.UUID.UUIDString;
    if (![method isEqual:@"service_disable"]) fields[@"draft"] = [self draft];
    if ([method isEqual:@"service_apply"]) fields[@"review_key"] = _checked[@"request_key"];
    _pending = @{@"method":method, @"fields":[fields copy]};
    if (![self persist]) { _pending = nil; return; }
    _polls = 0;
    if (![method isEqual:@"service_review"] && self.routeChanged) self.routeChanged();
    _checked = nil;
    _notice.stringValue = [method isEqual:@"service_review"] ? @"离线核对中" : @"应用中";
    [self dispatchPending:NO];
}
- (void)review:(id)sender { [self begin:@"service_review"]; }
- (void)apply:(id)sender { [self begin:@"service_apply"]; }
- (void)disable:(id)sender { [self begin:@"service_disable"]; }

- (void)dispatchPending:(BOOL)query {
    NSDictionary *fields = _pending[@"fields"];
    NSDictionary *lookup = @{@"host_id":fields[@"host_id"],@"owner_id":fields[@"owner_id"],@"request_key":fields[@"request_key"]};
    [self rpc:query ? @"service_receipt" : _pending[@"method"] fields:query ? lookup : fields done:^(NSDictionary *r) {
        NSString *state = r[@"state"], *error = r[@"error"];
        if ([state isEqual:@"applying"]) {
            self->_notice.stringValue = @"应用中，正在等待本机运行时";
            if (++self->_polls >= 125) return;
            NSUInteger generation = self->_generation;
            self->_busy = YES;
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC/4),dispatch_get_main_queue(),^{
                if (generation == self->_generation) [self dispatchPending:YES];
            });
            return;
        }
        if (!state && (!error || [@[@"no_core",@"unavailable",@"stopping",@"persistence_failed"] containsObject:error])) {
            self->_notice.stringValue = @"操作回执暂不可读。读取当前状态可用原请求键恢复。";
            return;
        }
        self->_pending = nil;
        [self persist];
        if ([state isEqual:@"reviewed"]) {
            self->_checked = r;
            [self persist];
            self->_reviewText.stringValue = [@"本次离线核对\n" stringByAppendingString:describe(r[@"review"])];
        } else self->_reviewText.stringValue = @"";
        self->_notice.stringValue = [state isEqual:@"reviewed"] ? @"草稿已离线核对，选择「启用或应用修改」后生效。" :
            [NSString stringWithFormat:@"原操作 %@ %@",stateName(error ?: state),stateName(r[@"reason"])];
        [self read:NO];
    }];
}

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command {
    if (!_window) return @{@"visible":@NO,@"busy":@NO};
    NSString *action = command[@"service"];
    if ([action isEqual:@"captureDraft"]) captureGuidance(@[_save,_notice], @"draft.png");
    if ([action isEqual:@"fill"] && _review.enabled) {
        NSDictionary *draft = command[@"fields"];
        for (NSString *k in _fields) if (draft[k]) {
            [_window makeFirstResponder:_fields[k]];
            [_fields[k] selectText:nil];
            [[_window fieldEditor:NO forObject:_fields[k]] insertText:[draft[k] description]];
        }
        for (NSButton *button in @[_memory,_persona]) {
            NSString *key = button == _memory ? @"memory" : @"persona";
            if (draft[key] && [draft[key] boolValue] != (button.state == NSControlStateValueOn)) [button performClick:nil];
        }
    }
    if ([action isEqual:@"close"]) [_window performClose:nil];
    NSDictionary *buttons = @{@"review":_review,@"apply":_apply,@"disable":_disable,@"save":_save,@"refresh":_refresh};
    NSButton *button = buttons[action];
    if (button.enabled) [button performClick:nil];
    return @{@"visible":@(_window.visible),@"window":@(_window.windowNumber),@"busy":@(_busy),
        @"draft":[self draft],@"status":_status ?: @{},@"checked":_checked ?: @{},@"pending":_pending ?: @{},
        @"notice":_notice.stringValue ?: @"",@"apply_enabled":@(_apply.enabled),@"current":_current.stringValue ?: @"",@"review_text":_reviewText.stringValue ?: @""};
}
#endif
@end
