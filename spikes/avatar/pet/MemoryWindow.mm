#import "MemoryWindow.h"
#import "../apple/Spike.h"

static NSString *stringValue(id value) {
    return [value isKindOfClass:NSString.class] ? value : @"";
}

static NSString *reason(NSString *code) {
    NSDictionary *messages = @{
        @"evidence_unavailable": @"来源已失效或权限已变更",
        @"subject_unresolved": @"主体尚未确认",
        @"sensitive": @"受限信息无法晋升",
        @"proposal_unverified": @"未保存。此值超出当前主题可校验范围，草稿已保留",
        @"version_conflict": @"版本冲突。请重新审阅 Core 的当前内容和版本",
        @"memory_conflict": @"与现有记忆冲突",
        @"review_closed": @"审核已结束",
        @"archived": @"角色或会话已归档",
        @"stale_binding": @"会话绑定已变更",
        @"invalid_request": @"请求超出支持范围",
        @"unavailable": @"Core 连接中断"
    };
    return messages[code] ?: [NSString stringWithFormat:@"Core 返回 %@", code];
}

static id cursor(NSDictionary *page) {
    id value = page[@"next_cursor"];
    return value == NSNull.null ? nil : value;
}

@implementation MemoryWindow {
    NSDictionary *_selectedSource;
    NSWindow *_window;
    NSPopUpButton *_source, *_items;
    NSSegmentedControl *_section;
    NSTextField *_role, *_edit, *_keyword, *_notice, *_summary;
    NSTextView *_evidence;
    NSButton *_extract, *_next, *_search, *_accept, *_reject, *_save, *_forget, *_more, *_retry, *_refresh;
    NSDictionary *_binding, *_target, *_pending;
    NSURL *_unsavedURL;
    NSString *_unsavedText;
    NSString *_title, *_query;
    NSMutableArray *_sources;
    dispatch_queue_t _io;
    NSUInteger _revision;
    BOOL _busy, _online;
    id _listCursor, _evidenceCursor;
#ifdef PET_INSTRUMENTATION
    NSUInteger _calls, _inFlight, _peak;
#endif
}

- (instancetype)init {
    if ((self = [super init])) {
        _io = dispatch_queue_create("org.uaetheria.pet.memory", DISPATCH_QUEUE_SERIAL);
        _sources = [NSMutableArray new];
        _query = @"";
    }
    return self;
}

- (NSButton *)button:(NSString *)name action:(SEL)action {
    return [NSButton buttonWithTitle:name target:self action:action];
}

- (BOOL)candidates { return _section.selectedSegment == 0; }

- (void)controls {
    BOOL ready = _online && !_busy && !_pending;
    BOOL chosen = ready && _target != nil;
    _refresh.enabled = _online && !_busy;
    _retry.enabled = _online && !_busy && _pending;
    _source.enabled = _section.enabled = ready;
    _items.enabled = ready && _items.numberOfItems;
    _extract.enabled = ready && _source.selectedItem.representedObject;
    _next.enabled = ready && _listCursor;
    _keyword.enabled = _search.enabled = ready && !self.candidates;
    _accept.enabled = _reject.enabled = chosen && self.candidates;
    BOOL anotherUnsaved = chosen && _unsavedURL && ![_unsavedURL isEqual:[self draftURL:_target[@"id"]]];
    _edit.enabled = _save.enabled = chosen && !anotherUnsaved;
    if (anotherUnsaved) _notice.stringValue = @"另一条审核草稿尚未写入，请先恢复本机资料目录的写入";
    _forget.enabled = chosen && !self.candidates;
    _more.enabled = chosen && _evidenceCursor;
    _save.title = self.candidates ? @"保存编辑（仍待审）" : @"保存纠正";
}

- (void)build {
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,690,530)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"角色记忆";
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    _window.contentMinSize = NSMakeSize(630,510);
    [_window center];
    _role = [NSTextField labelWithString:@""];
    _role.font = [NSFont boldSystemFontOfSize:17];
    _source = [NSPopUpButton new];
    _source.target = self;
    _source.action = @selector(sourceChanged:);
    [_source setAccessibilityLabel:@"本会话已提交的用户消息"];
    _extract = [self button:@"提取候选" action:@selector(extract:)];
    _section = [NSSegmentedControl segmentedControlWithLabels:@[@"待审候选", @"有效记忆"]
                                     trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(first:)];
    _section.selectedSegment = 0;
    _keyword = [NSTextField new];
    _keyword.placeholderString = @"有效记忆关键词";
    _keyword.target = self;
    _keyword.action = @selector(first:);
    _search = [self button:@"查询" action:@selector(first:)];
    _refresh = [self button:@"刷新" action:@selector(first:)];
    _items = [NSPopUpButton new];
    _items.target = self;
    _items.action = @selector(selected:);
    [_items setAccessibilityLabel:@"当前页条目"];
    _next = [self button:@"下一页" action:@selector(next:)];
    _summary = [NSTextField wrappingLabelWithString:@""];
    _summary.selectable = YES;
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    _evidence = [[NSTextView alloc] initWithFrame:NSMakeRect(0,0,600,100)];
    _evidence.editable = NO;
    _evidence.autoresizingMask = NSViewWidthSizable;
    _evidence.textContainer.widthTracksTextView = YES;
    [_evidence setAccessibilityLabel:@"获准来源"];
    scroll.documentView = _evidence;
    _more = [self button:@"更多来源" action:@selector(more:)];
    _edit = [NSTextField new];
    _edit.placeholderString = @"输入当前主题支持的完整值，如“喜欢：茶”";
    [_edit setAccessibilityLabel:@"编辑或纠正内容"];
    _accept = [self button:@"接受" action:@selector(review:)];
    _reject = [self button:@"拒绝" action:@selector(review:)];
    _save = [self button:@"保存编辑" action:@selector(review:)];
    _forget = [self button:@"停止使用" action:@selector(review:)];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _retry = [self button:@"重试原请求" action:@selector(retry:)];
    NSStackView *(^row)(NSArray *) = ^NSStackView *(NSArray *views){ return [NSStackView stackViewWithViews:views]; };
    NSStackView *stack = row(@[_role,row(@[_source,_extract]),row(@[_section,_keyword,_search,_refresh]),
        row(@[_items,_next]),_summary,scroll,_more,
        [NSTextField labelWithString:@"编辑限于当前主题已知值。例如饮品偏好可填“喜欢：茶”或“喜欢：咖啡”。"],
        _edit,row(@[_accept,_reject,_save,_forget]),row(@[_retry,_notice])]);
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 7;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-14],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14],
        [_source.widthAnchor constraintEqualToConstant:420], [_items.widthAnchor constraintEqualToConstant:420],
        [_keyword.widthAnchor constraintEqualToConstant:185], [_summary.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [scroll.widthAnchor constraintEqualToAnchor:stack.widthAnchor], [scroll.heightAnchor constraintGreaterThanOrEqualToConstant:72],
        [_edit.widthAnchor constraintEqualToAnchor:stack.widthAnchor]
    ]];
}

// Read a draft only when its exact candidate or memory is opened. Draft files
// contain user edits, never a catalog of previously visited messages or targets.
- (NSURL *)draftURL:(NSString *)target {
    NSArray *identity = @[_binding[@"owner_id"] ?: @"", _binding[@"character_id"] ?: @"", target];
    for (NSString *part in identity) {
        if (!part.length || part.length > 64 ||
            [part rangeOfString:@"^[A-Za-z0-9_-]+$" options:NSRegularExpressionSearch].length != part.length) return nil;
    }
    NSString *prefs = [NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"];
    if (!prefs.length) return nil;
    NSString *name = [NSString stringWithFormat:@"memory-edit-%@.txt",[identity componentsJoinedByString:@"."]];
    return [[[NSURL fileURLWithPath:prefs] URLByDeletingLastPathComponent] URLByAppendingPathComponent:name];
}

- (void)removeDraft:(NSString *)target {
    NSURL *url = [self draftURL:target];
    if (!url) return;
    if ([_unsavedURL isEqual:url]) { _unsavedURL = nil; _unsavedText = nil; }
    [NSFileManager.defaultManager removeItemAtURL:url error:nil];
}

- (void)clearDetail {
    if (_target) {
        NSURL *url = [self draftURL:_target[@"id"]];
        if ([_edit.stringValue isEqual:stringValue(_target[@"content"])] ||
            [_target[@"blocks"] containsObject:@"evidence_unavailable"]) {
            [self removeDraft:_target[@"id"]];
        } else if (_unsavedURL && ![_unsavedURL isEqual:url]) {
            // This field is read-only until the pending disk write is resolved.
        } else if (url && ![_edit.stringValue writeToURL:url atomically:YES encoding:NSUTF8StringEncoding error:nil]) {
            _unsavedURL = url;
            _unsavedText = [_edit.stringValue copy];
            _notice.stringValue = @"无法保存本机审核草稿，已在当前窗口保留";
        } else if ([_unsavedURL isEqual:url]) { _unsavedURL = nil; _unsavedText = nil; }
    }
    _target = nil;
    _edit.stringValue = _summary.stringValue = _evidence.string = @"";
    _evidenceCursor = nil;
}

- (void)clearPage {
    [self clearDetail];
    [_items removeAllItems];
    _listCursor = nil;
}

- (void)bind:(NSDictionary *)binding title:(NSString *)title {
    BOOL changed = ![_binding isEqual:binding];
    if (!changed && _online) return;
    _online = binding.count != 0;
    if (changed) {
        ++_revision;
        _busy = NO;
        [self clearPage];
        [self clearSources];
        _pending = nil;
        _query = _keyword.stringValue = @"";
        _section.selectedSegment = 0;
        _notice.stringValue = @"";
    }
    _binding = binding;
    _title = [title copy];
    _role.stringValue = _title ?: @"请先绑定角色与会话";
    if (_online && _window.visible) { [self fillSources]; [self loadPage:nil]; }
    [self controls];
}

- (void)connectionLost:(NSString *)code {
    if ([code isEqual:@"archived"] || [code isEqual:@"stale_binding"] || [code isEqual:@"not_found"]) {
        [self bind:@{} title:reason(code)];
        return;
    }
    if (!_online) return;
    ++_revision;
    _online = _busy = NO;
    [self clearPage];
    [_source removeAllItems];
    _notice.stringValue = _pending ? @"审核结果未确认。重新连接后可重试原请求或刷新核对。" : reason(code);
    [self controls];
}

- (void)appendSource:(NSDictionary *)item {
    NSMenuItem *option = [[NSMenuItem alloc] initWithTitle:item[@"title"] action:nil keyEquivalent:@""];
    option.representedObject = item;
    [_source.menu addItem:option];
}

- (void)fillSources {
    [_source removeAllItems];
    [_source addItemWithTitle:@"选择阅读窗口内的用户消息"];
    if (_online) for (NSDictionary *item in _sources) [self appendSource:item];
    if (_online && _selectedSource && ![_sources containsObject:_selectedSource]) [self appendSource:_selectedSource];
    NSInteger index = [_source indexOfItemWithRepresentedObject:_selectedSource];
    [_source selectItemAtIndex:index >= 0 ? index : 0];
}

- (BOOL)hasSelectedSource { return _selectedSource != nil; }
- (NSUInteger)sourceCount { return _sources.count; }

- (void)clearSources { _selectedSource = nil; [_sources removeAllObjects]; [self fillSources]; }

- (void)selectSourceAtSequence:(NSNumber *)seq {
    _selectedSource = nil;
    for (NSDictionary *source in _sources)
        if ([source[@"seq"] isEqual:seq]) { _selectedSource = source; break; }
    [self fillSources];
    [self controls];
}

- (void)replaceSources:(NSArray *)rows {
    [_sources removeAllObjects];
    for (NSDictionary *row in rows) {
        if ([row[@"kind"] isEqual:@"user"] && [row[@"source_event_id"] isKindOfClass:NSString.class])
            [self addSource:row];
    }
    [self fillSources];
}

- (void)addSource:(NSDictionary *)row {
    NSString *content = stringValue(row[@"content"]);
    NSString *preview = [content componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet].firstObject;
    if (preview.length > 52) preview = [preview substringToIndex:[preview rangeOfComposedCharacterSequenceAtIndex:52].location];
    NSDictionary *item = @{@"source_event_id":row[@"source_event_id"], @"seq":row[@"seq"],
        @"title":[NSString stringWithFormat:@"#%@　%@", row[@"seq"], preview]};
    [_sources addObject:item];

}

- (void)open {
    if (!_window) [self build];
    BOOL opening = !_window.visible;
    [_window makeKeyAndOrderFront:nil];
    if (!opening) return;
    _role.stringValue = _title ?: @"请先绑定角色与会话";
    [self fillSources];
    [self first:nil];
}

- (void)close { if (_window.visible) [_window close]; }
- (void)windowWillClose:(NSNotification *)note {
    ++_revision;
    _busy = NO;
    _pending = nil;
    [self clearPage];
    [_source removeAllItems];
    _notice.stringValue = @"";
}

- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    if (_busy || !_online || !_window.visible) return;
    _busy = YES;
    [self controls];
    NSMutableDictionary *body = [_binding mutableCopy];
    [body addEntriesFromDictionary:fields];
    NSUInteger revision = _revision;
    dispatch_async(_io, ^{
#ifdef PET_INSTRUMENTATION
        @synchronized(self) { ++self->_calls; ++self->_inFlight; self->_peak = MAX(self->_peak, self->_inFlight); }
#endif
        NSDictionary *reply = post(method, body);
#ifdef PET_INSTRUMENTATION
        @synchronized(self) { --self->_inFlight; }
#endif
        dispatch_async(dispatch_get_main_queue(), ^{
            if ([method isEqual:@"memory_review"] && self.changed &&
                ([@[@"correct", @"forget"] containsObject:body[@"change"][@"action"]]))
                self.changed(body[@"character_id"]);
            if (revision != self->_revision) return;
            self->_busy = NO;
            done(reply ?: @{@"error":@"unavailable"});
            [self controls];
        });
    });
}

- (void)sourceChanged:(id)sender { _selectedSource = _source.selectedItem.representedObject; [self controls]; }
- (void)extract:(id)sender {
    NSDictionary *source = _source.selectedItem.representedObject;
    if (!source) return;
    [self rpc:@"memory_extract" fields:@{@"source_event_id":source[@"source_event_id"], @"seq":source[@"seq"], @"allow":@YES}
        done:^(NSDictionary *r){
            if (r[@"error"]) {
                self->_notice.stringValue = [r[@"error"] isEqual:@"unavailable"] ?
                    @"提取结果未确认。可重新提取同一来源核对。" : reason(r[@"error"]);
                return;
            }
            NSString *cid = stringValue(r[@"candidate_id"]);
            if (!cid.length) { self->_notice.stringValue = @"此消息未产生候选"; return; }
            [self rpc:@"memory_inspect" fields:@{@"candidate_id":cid} done:^(NSDictionary *detail){
                if (detail[@"error"]) { self->_notice.stringValue = reason(detail[@"error"]); return; }
                NSDictionary *states = @{@"pending":@"等待审核", @"accepted":@"已接受", @"rejected":@"已拒绝"};
                self->_notice.stringValue = [@"此来源的候选" stringByAppendingString:states[detail[@"status"]] ?: @"已提取"];
                self->_section.selectedSegment = 0;
                if ([detail[@"status"] isEqual:@"pending"]) {
                    [self clearPage];
                    NSString *label = stringValue(detail[@"content"]);
                    [self->_items addItemWithTitle:label.length ? label : @"来源不可用"];
                    self->_items.selectedItem.representedObject = detail;
                    [self show:detail];
                } else [self loadPage:nil];
            }];
        }];
}

- (void)first:(id)sender {
    if (_busy) return;
    _pending = nil;
    _query = [_keyword.stringValue copy];
    _notice.stringValue = @"";
    [self loadPage:nil];
}

- (void)next:(id)sender { if (_listCursor) [self loadPage:_listCursor]; }
- (void)loadPage:(id)after { [self loadPage:after selectID:nil autoSelect:YES]; }

- (void)loadPage:(id)after selectID:(NSString *)preferred autoSelect:(BOOL)autoSelect {
    [self clearPage];
    if (!_online) { _summary.stringValue = @"请连接有效会话后刷新"; [self controls]; return; }
    _summary.stringValue = @"正在读取…";
    NSMutableDictionary *fields = [@{@"limit":@5} mutableCopy];
    if (!self.candidates) fields[@"query"] = @{@"keyword":_query ?: @""};
    if (after) fields[self.candidates ? @"after" : @"cursor"] = after;
    [self rpc:self.candidates ? @"memory_candidates" : @"memory_search" fields:fields done:^(NSDictionary *r){
        if (after && [r[@"error"] isEqual:@"invalid_cursor"]) {
            self->_notice.stringValue = @"列表已变化，已从第一页重新读取";
            [self loadPage:nil selectID:preferred autoSelect:autoSelect];
            return;
        }
        if (r[@"error"]) { self->_summary.stringValue = reason(r[@"error"]); return; }
        self->_listCursor = cursor(r);
        for (NSDictionary *item in r[@"items"]) {
            NSString *text = stringValue(item[@"content"]);
            NSMenuItem *option = [[NSMenuItem alloc] initWithTitle:text.length ? text : @"来源不可用" action:nil keyEquivalent:@""];
            option.representedObject = item;
            [self->_items.menu addItem:option];
        }
        if (preferred) {
            for (NSMenuItem *option in self->_items.itemArray) {
                if ([option.representedObject[@"id"] isEqual:preferred]) {
                    [self->_items selectItem:option];
                    [self selected:nil];
                    return;
                }
            }
            if (self->_listCursor) [self loadPage:self->_listCursor selectID:preferred autoSelect:autoSelect];
            else {
                [self->_items selectItem:nil];
                self->_summary.stringValue = @"该条目已离开当前列表。可选择其他条目或刷新。";
            }
        } else if (self->_items.numberOfItems && !autoSelect) {
            [self->_items insertItemWithTitle:@"选择下一条" atIndex:0];
            [self->_items selectItemAtIndex:0];
            self->_summary.stringValue = @"请选择要查看的条目";
        } else if (self->_items.numberOfItems) [self selected:nil];
        else self->_summary.stringValue = self.candidates ? @"没有待审候选" : @"没有符合条件的有效记忆";
    }];
}

- (void)selected:(id)sender {
    [self clearDetail];
    NSDictionary *item = _items.selectedItem.representedObject;
    if (!item) return;
    if (!self.candidates) { [self show:item]; return; }
    [self rpc:@"memory_inspect" fields:@{@"candidate_id":item[@"id"]} done:^(NSDictionary *r){
        if (r[@"error"]) { self->_summary.stringValue = reason(r[@"error"]); return; }
        if (![r[@"status"] isEqual:@"pending"]) { [self loadPage:nil]; return; }
        [self show:r];
    }];
}

- (void)show:(NSDictionary *)item {
    _target = item;
    BOOL replace = NO;
    for (NSDictionary *conflict in item[@"conflicts"])
        if ([conflict[@"kind"] isEqual:@"different_value"] && [item[@"topic"] isEqual:@"interaction.shared"]) replace = YES;
    _accept.title = replace ? @"更新共同经历" : @"接受";
    NSString *content = stringValue(item[@"content"]);
    NSString *subject = stringValue(item[@"subject_actor_id"]);
    NSDictionary *kinds = @{@"fact":@"事实", @"summary":@"摘要", @"reflection":@"反思", @"model":@"自述模型"};
    NSMutableArray *blocks = [NSMutableArray new];
    for (NSString *code in item[@"blocks"]) [blocks addObject:reason(code)];
    if ([item[@"conflicts"] count]) [blocks addObject:@"存在同主题冲突"];
    _summary.stringValue = [NSString stringWithFormat:@"%@　·　%@ v%@\n主体 %@　%@",content,kinds[item[@"memory_type"]] ?: item[@"memory_type"],
        item[@"version"],subject.length ? subject : @"未确认",[blocks componentsJoinedByString:@"，"]];
    NSURL *url = [self draftURL:item[@"id"]];
    NSString *draft = [_unsavedURL isEqual:url] ? _unsavedText :
        (url ? [NSString stringWithContentsOfURL:url encoding:NSUTF8StringEncoding error:nil] : nil);
    _edit.stringValue = draft ?: content;
    if ([item[@"blocks"] containsObject:@"evidence_unavailable"]) {
        [self removeDraft:item[@"id"]];
        _edit.stringValue = @"";
        _evidence.string = @"来源已失效";
        [self controls];
    } else [self loadEvidence:nil];
}

- (void)more:(id)sender { if (_evidenceCursor) [self loadEvidence:_evidenceCursor]; }
- (void)loadEvidence:(id)after {
    NSMutableDictionary *fields = [@{@"limit":@5} mutableCopy];
    if (self.candidates) fields[@"candidate_id"] = _target[@"id"];
    else { fields[@"memory_id"] = _target[@"id"]; fields[@"memory_version"] = _target[@"version"]; }
    if (after) fields[@"after"] = after;
    [self rpc:@"memory_evidence" fields:fields done:^(NSDictionary *r){
        if (r[@"error"]) {
            [self clearDetail];
            self->_summary.stringValue = reason(r[@"error"]);
            return;
        }
        NSMutableString *text = [self->_evidence.string mutableCopy];
        for (NSDictionary *row in r[@"items"]) {
            [text appendFormat:@"会话 %@　消息 #%@\n来源 %@\n证据 %@　权限 v%@　规则 %@\n\n",
                row[@"conversation_id"], row[@"history_seq"], row[@"source_event_id"], row[@"evidence_id"],
                row[@"permission_version"], row[@"rules_version"]];
        }
        self->_evidence.string = text.length ? text : @"没有获准来源";
        self->_evidenceCursor = cursor(r);
    }];
}

- (void)review:(id)sender {
    if (!_target || _busy || _pending) return;
    if (sender == _save && [_edit.stringValue isEqual:stringValue(_target[@"content"])]) {
        _notice.stringValue = @"内容未变更";
        return;
    }
    NSString *action = sender == _save ? (self.candidates ? @"edit" : @"correct") :
        sender == _accept ? ([_accept.title isEqual:@"更新共同经历"] ? @"update" : @"accept") : sender == _reject ? @"reject" : @"forget";
    NSMutableDictionary *change = [@{@"action":action, @"expected_version":_target[@"version"]} mutableCopy];
    if (sender == _save) change[@"content"] = [_edit.stringValue copy];
    _pending = @{@"change":[change copy], @"request_key":NSUUID.UUID.UUIDString, @"target_id":_target[@"id"]};
    [self retry:nil];
}

- (void)retry:(id)sender {
    if (!_pending) return;
    [self rpc:@"memory_review" fields:_pending done:^(NSDictionary *r){
        NSString *error = r[@"error"];
        if ([error isEqual:@"unavailable"] || (!error && !stringValue(r[@"status"]).length)) {
            self->_notice.stringValue = @"审核结果未确认。可重试原请求，或刷新以核对 Core。";
            return;
        }
        NSString *target = self->_pending[@"target_id"];
        self->_pending = nil;
        if (error) {
            self->_notice.stringValue = reason(error);
            if (![error isEqual:@"proposal_unverified"]) [self loadPage:nil selectID:target autoSelect:NO];
            return;
        }
        [self clearPage];
        [self removeDraft:target];
        NSDictionary *labels = @{@"pending":@"编辑已保存，候选仍待审", @"accepted":@"已接受", @"rejected":@"已拒绝",
            @"active":@"纠正已保存", @"suppressed_local":@"已在本机停止使用，原始聊天仍保留"};
        self->_notice.stringValue = labels[r[@"status"]] ?: stringValue(r[@"status"]);
        BOOL edited = [r[@"status"] isEqual:@"active"] || [r[@"status"] isEqual:@"pending"];
        [self loadPage:nil selectID:edited ? target : nil autoSelect:NO];
    }];
}

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command {
    NSString *action = command[@"memory"];
    if ([action isEqual:@"close"]) [self close];
    else if ([action isEqual:@"source"] || [action isEqual:@"item"]) {
        NSPopUpButton *popup = [action isEqual:@"source"] ? _source : _items;
        NSInteger i = [command[@"index"] integerValue];
        if (popup.enabled && i >= 0 && i < popup.numberOfItems) {
            [popup selectItemAtIndex:i];
            [NSApp sendAction:popup.action to:popup.target from:popup];
        }
    } else if ([action isEqual:@"active"] || [action isEqual:@"candidates"]) {
        if (_section.enabled) {
            _section.selectedSegment = [action isEqual:@"active"] ? 1 : 0;
            [NSApp sendAction:_section.action to:_section.target from:_section];
        }
    } else if ([action isEqual:@"draft"] || [action isEqual:@"keyword"]) {
        NSTextField *field = [action isEqual:@"draft"] ? _edit : _keyword;
        if (field.enabled) field.stringValue = command[@"text"];
    } else if (_window) {
        NSDictionary *buttons = @{@"extract":_extract, @"accept":_accept, @"reject":_reject, @"save":_save,
            @"forget":_forget, @"refresh":_refresh, @"retry":_retry, @"next":_next, @"more":_more, @"search":_search};
        NSButton *button = buttons[action];
        if (button.enabled) [button performClick:nil];
        if ([command[@"double"] boolValue] && button.enabled) [button performClick:nil];
    }
    @synchronized(self) {
        return @{@"visible":@(_window.visible), @"window":@(_window.windowNumber), @"busy":@(_busy),
            @"title":_role.stringValue ?: @"", @"summary":_summary.stringValue ?: @"", @"notice":_notice.stringValue ?: @"",
            @"sources":_source.itemTitles ?: @[], @"items":_items.itemTitles ?: @[], @"target":_target[@"id"] ?: @"",
            @"version":_target[@"version"] ?: @0, @"draft":_edit.stringValue ?: @"", @"evidence":_evidence.string ?: @"",
            @"more":@(_more.enabled), @"next":@(_next.enabled), @"retry":@(_retry.enabled), @"calls":@(_calls), @"peak":@(_peak), @"in_flight":@(_inFlight)};
    }
}
#endif
@end
