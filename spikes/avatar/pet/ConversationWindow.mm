#import "ConversationWindow.h"
#import "HistorySearchWindow.h"
#import "../apple/Spike.h"

static NSString *conversationName(NSDictionary *row) {
    return [row[@"title"] isKindOfClass:NSString.class] ? row[@"title"] :
        [NSString stringWithFormat:@"会话 %@",row[@"number"]];
}

static NSString *titleTrim(NSString *text) {
    return [text stringByTrimmingCharactersInSet:[NSCharacterSet characterSetWithCharactersInString:@" \t\r\n\u3000"]];
}

static BOOL validTitle(NSString *text) {
    NSData *scalars = [text dataUsingEncoding:NSUTF32LittleEndianStringEncoding allowLossyConversion:NO];
    if (!scalars || scalars.length / 4 > 80) return NO;
    const uint32_t *values = (const uint32_t *)scalars.bytes;
    for (NSUInteger i = 0; i < scalars.length / 4; ++i) {
        uint32_t value = values[i];
        if (value < 32 || (value >= 127 && value <= 159) || value == 0x2028 || value == 0x2029) return NO;
    }
    return YES;
}

@implementation ConversationWindow {
    NSWindow *_window;
    HistorySearchWindow *_search;
    NSButton *_searchButton;
    NSPopUpButton *_filter, *_list;
    NSTextField *_heading, *_detail, *_title, *_notice, *_historyStatus;
    NSTextView *_history;
    NSButton *_first, *_next, *_create, *_rename, *_state, *_bind, *_recover;
    NSButton *_preview, *_historyNext, *_historyRefresh, *_historyClose;
    __weak NSButton *_archiveConfirm;
    NSStackView *_historyPanel;
    dispatch_queue_t _io;
    NSDictionary *_target, *_parent, *_cursor, *_pending, *_historyCursor;
    NSURL *_file;
    NSString *_draftID, *_conflictDraft;
    NSNumber *_historyWatermark;
    NSUInteger _generation, _historyGeneration;
    BOOL _busy, _historyBusy, _journalError;
#ifdef PET_INSTRUMENTATION
    NSUInteger _calls, _historyCalls;
#endif
}

- (NSButton *)button:(NSString *)title action:(SEL)action {
    return [NSButton buttonWithTitle:title target:self action:action];
}

- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.conversation", DISPATCH_QUEUE_SERIAL);
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,630,510)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"管理会话";
    _window.minSize = NSMakeSize(620,490);
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    [_window center];
    _heading = [NSTextField labelWithString:@""];
    _heading.font = [NSFont boldSystemFontOfSize:16];
    _filter = [NSPopUpButton new];
    [_filter addItemsWithTitles:@[@"在用",@"已归档"]];
    _filter.target = self;
    _filter.action = @selector(reload:);
    _list = [NSPopUpButton new];
    [_list setAccessibilityLabel:@"会话"];
    _list.target = self;
    _list.action = @selector(selected:);
    _first = [self button:@"刷新列表" action:@selector(reload:)];
    _next = [self button:@"下一页" action:@selector(reload:)];
    _create = [self button:@"新建会话" action:@selector(write:)];
    _rename = [self button:@"保存标题" action:@selector(write:)];
    _state = [self button:@"归档" action:@selector(write:)];
    _bind = [self button:@"绑定到快捷聊天" action:@selector(bind:)];
    _recover = [self button:@"核对原请求" action:@selector(recover:)];
    _search = [HistorySearchWindow new];
    _searchButton = [self button:@"搜索历史…" action:@selector(openSearch:)];
    _preview = [self button:@"查看历史" action:@selector(historyAction:)];
    _historyNext = [self button:@"历史下一页" action:@selector(historyAction:)];
    _historyRefresh = [self button:@"刷新历史" action:@selector(historyAction:)];
    _historyClose = [self button:@"收起历史" action:@selector(historyAction:)];
    _title = [NSTextField textFieldWithString:@""];
    _title.placeholderString = @"会话标题，留空恢复默认名称";
    _title.delegate = self;
    [_title setAccessibilityLabel:@"会话标题"];
    _detail = [NSTextField wrappingLabelWithString:@""];
    _detail.selectable = YES;
    _notice = [NSTextField wrappingLabelWithString:@""];
    _historyStatus = [NSTextField labelWithString:@""];
    NSScrollView *scroll = [NSTextView scrollableTextView];
    _history = (NSTextView *)scroll.documentView;
    _history.editable = _history.richText = NO;
    _history.font = [NSFont systemFontOfSize:14];
    [_history setAccessibilityLabel:@"已保存历史"];
    NSStackView *historyButtons = [NSStackView stackViewWithViews:@[_historyNext,_historyRefresh,_historyClose]];
    _historyPanel = [NSStackView stackViewWithViews:@[_historyStatus,scroll,historyButtons]];
    _historyPanel.orientation = NSUserInterfaceLayoutOrientationVertical;
    _historyPanel.alignment = NSLayoutAttributeLeading;
    _historyPanel.spacing = 6;
    _historyPanel.hidden = YES;
    NSStackView *paging = [NSStackView stackViewWithViews:@[_filter,_first,_next,_create]];
    NSStackView *naming = [NSStackView stackViewWithViews:@[_title,_rename]];
    NSStackView *actions = [NSStackView stackViewWithViews:@[_searchButton,_preview,_state,_bind,_recover]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,paging,_list,_detail,naming,actions,_notice,_historyPanel]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 8;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:16],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-16],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:16],
        [_list.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_detail.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_notice.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [naming.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_historyPanel.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [scroll.widthAnchor constraintEqualToAnchor:_historyPanel.widthAnchor],
        [scroll.heightAnchor constraintEqualToConstant:155]]];
}

- (NSDictionary *)row { return _list.selectedItem.representedObject; }

- (NSString *)draftTitle {
    NSText *editor = _title.currentEditor;
    return editor ? editor.string : _title.stringValue;
}

- (BOOL)saveRecord:(NSDictionary *)record {
    return [[NSFileManager defaultManager] createDirectoryAtURL:_file.URLByDeletingLastPathComponent
        withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:nil] &&
        [record writeToURL:_file error:nil];
}

- (void)controls {
    NSDictionary *row = [self row];
    BOOL browse = !_busy;
    BOOL writable = browse && !_journalError && !_pending && [_parent[@"state"] isEqual:@"active"];
    BOOL active = [row[@"state"] isEqual:@"active"];
    _filter.enabled = _first.enabled = _list.enabled = browse;
    _next.enabled = browse && _cursor != nil;
    _create.enabled = writable;
    _title.editable = writable && row;
    NSTextView *editor = (NSTextView *)_title.currentEditor;
    _rename.enabled = _title.editable && !editor.hasMarkedText && validTitle(titleTrim([self draftTitle]));
    _state.enabled = writable && row;
    _state.title = active ? @"归档…" : @"恢复";
    _bind.enabled = writable && active;
    _recover.enabled = browse && _pending && !_journalError;
    _recover.hidden = !_pending;
    _preview.enabled = row && !_historyBusy;
    _historyNext.enabled = !_historyBusy && _historyCursor;
    _historyRefresh.enabled = !_historyBusy && row;
}

- (void)controlTextDidChange:(NSNotification *)note { [self controls]; }

- (void)rpc:(NSString *)method body:(NSDictionary *)body history:(BOOL)history
       done:(void (^)(NSDictionary *))done {
    NSUInteger generation = _generation, preview = _historyGeneration;
    if (history) _historyBusy = YES;
    else _busy = YES;
#ifdef PET_INSTRUMENTATION
    if (history) ++_historyCalls;
    else ++_calls;
#endif
    [self controls];
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, body) ?: @{@"error":@"unavailable"};
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self->_generation || !self->_window.visible ||
                (history && preview != self->_historyGeneration)) return;
            if (history) self->_historyBusy = NO;
            else self->_busy = NO;
            done(reply);
            [self controls];
        });
    });
}

- (void)resetHistory {
    ++_historyGeneration;
    _historyBusy = NO;
    _historyCursor = nil;
    _historyWatermark = nil;
    _historyPanel.hidden = YES;
    _history.string = @"";
    _historyStatus.stringValue = @"";
}

- (void)selected:(id)sender {
    if (_title.currentEditor) [_window endEditingFor:_title];
    [self resetHistory];
    NSDictionary *row = [self row];
    if (row) {
        NSDate *date = [NSDate dateWithTimeIntervalSince1970:[row[@"created_at"] doubleValue] / 1000];
        NSString *created = [NSDateFormatter localizedStringFromDate:date dateStyle:NSDateFormatterMediumStyle
                                                          timeStyle:NSDateFormatterShortStyle];
        _detail.stringValue = [NSString stringWithFormat:@"%@　%@\n%@",
            [row[@"state"] isEqual:@"active"] ? @"在用" : @"已归档",created,row[@"conversation_id"]];
    } else {
        _detail.stringValue = _list.numberOfItems ? @"请选择会话" :
            (_filter.indexOfSelectedItem ? @"没有已归档会话" : @"没有在用会话");
    }
    [_search selectionChanged:row];
    _title.stringValue = [_draftID isEqual:row[@"conversation_id"]] ? _conflictDraft :
        ([row[@"title"] isKindOfClass:NSString.class] ? row[@"title"] : @"");
    [self controls];
}

- (void)page:(NSDictionary *)cursor select:(NSDictionary *)current {
    NSMutableDictionary *body = [_target mutableCopy];
    body[@"filter_state"] = _filter.indexOfSelectedItem ? @"archived" : @"active";
    NSString *identifier = current[@"conversation_id"];
    if (identifier) body[@"start_at"] = identifier;
    if (cursor) body[@"cursor"] = cursor;
    _cursor = nil;
    [_list removeAllItems];
    [self selected:nil];
    [self rpc:@"conversation_manage_list" body:body history:NO done:^(NSDictionary *reply) {
        self->_parent = reply[@"parent"];
        if (!self->_parent) {
            self->_notice.stringValue = @"列表读取失败，请刷新列表";
            return;
        }
        self->_heading.stringValue = self->_parent[@"display_name"];
        self->_heading.toolTip = self->_target[@"character_id"];
        if ([self->_parent[@"state"] isEqual:@"archived"])
            self->_notice.stringValue = @"角色已归档。请先在「管理角色」恢复角色。";
        if (self->_journalError) self->_notice.stringValue = @"无法读取本机操作记录，请检查状态目录。";
        for (NSDictionary *row in reply[@"items"]) {
            NSString *display = conversationName(row);
            NSString *label = [NSString stringWithFormat:@"%@ · #%@",display,row[@"number"]];
            [self->_list addItemWithTitle:label];
            self->_list.lastItem.representedObject = row;
        }
        if (identifier && ![identifier isEqual:[self row][@"conversation_id"]]) {
            [self->_list selectItem:nil];
            self->_notice.stringValue = @"目标已改变状态，请刷新相应列表。";
        }
        self->_cursor = [reply[@"next_cursor"] isKindOfClass:NSDictionary.class] ? reply[@"next_cursor"] : nil;
        [self selected:nil];
    }];
}

- (void)reload:(id)sender {
    if (_busy) return;
    _notice.stringValue = @"";
    [self page:sender == _next ? _cursor : nil select:nil];
}

- (void)openForOwner:(NSString *)owner character:(NSString *)character select:(NSDictionary *)current {
    if (!owner.length || !character.length) return;
    if (!_window) [self build];
    NSDictionary *target = @{@"owner_id":owner,@"character_id":character};
    if (_window.visible && [target isEqual:_target]) {
        [_window makeKeyAndOrderFront:nil];
        if (current && !_busy && !_pending) [self locate:current];
        return;
    }
    [self close];
    _target = target;
    _parent = _cursor = _pending = nil;
    _draftID = _conflictDraft = nil;
    _busy = _journalError = NO;
    _heading.stringValue = @"正在读取角色…";
    _notice.stringValue = @"";
    NSString *root = [[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] stringByDeletingLastPathComponent];
    NSString *name = [NSString stringWithFormat:@"%@-%@.plist",owner,character];
    _file = [[[NSURL fileURLWithPath:root] URLByAppendingPathComponent:@"conversation-drafts"] URLByAppendingPathComponent:name];
    NSError *error = nil;
    NSDictionary *stored = [NSDictionary dictionaryWithContentsOfURL:_file error:&error];
    _journalError = !stored && !(error.code == NSFileReadNoSuchFileError && [error.domain isEqual:NSCocoaErrorDomain]);
    NSDictionary *pending = stored[@"pending"];
    NSString *selection = stored[@"selection"];
    NSString *draft = stored[@"draft"];
    if (selection && ![selection isKindOfClass:NSString.class]) _journalError = YES;
    if (draft && ![draft isKindOfClass:NSString.class]) _journalError = YES;
    if (pending && ![pending isKindOfClass:NSDictionary.class]) _journalError = YES;
    if (pending && !_journalError) {
        NSDictionary *body = pending[@"body"];
        NSString *method = pending[@"method"];
        if (![body isKindOfClass:NSDictionary.class] || ![body[@"owner_id"] isEqual:owner] ||
            ![body[@"character_id"] isEqual:character] || ![body[@"request_key"] isKindOfClass:NSString.class] ||
            ![@[@"conversation_create_receipted",@"conversation_rename_receipted",
                @"conversation_archive_receipted",@"conversation_restore_receipted"] containsObject:method])
            _journalError = YES;
        else _pending = pending;
    }
    if (!_journalError && draft && selection) {
        _draftID = selection;
        _conflictDraft = draft;
    }
    [_list removeAllItems];
    [self selected:nil];
    [_window makeKeyAndOrderFront:nil];
    if (_pending && !_journalError) [self recover:nil];
    else if (current) [self locate:current];
    else if (selection && !_journalError) [self resolveSelection:selection];
    else {
        [_filter selectItemAtIndex:0];
        [self reload:nil];
    }
}

- (void)locate:(NSDictionary *)current {
    [_filter selectItemAtIndex:[current[@"state"] isEqual:@"archived"] ? 1 : 0];
    [self page:nil select:current];
}

- (void)resolveSelection:(NSString *)identifier {
    NSMutableDictionary *target = [_target mutableCopy];
    target[@"conversation_id"] = identifier;
    [self rpc:@"conversation_manage_get" body:target history:NO done:^(NSDictionary *card) {
        if (card[@"conversation_id"]) [self locate:card];
        else [self page:nil select:nil];
    }];
}

- (void)write:(id)sender {
    if (_busy || _pending || _journalError || ![_parent[@"state"] isEqual:@"active"]) return;
    NSDictionary *row = [self row];
    if (sender != _create && !row) return;
    if (sender == _rename) {
        NSTextView *editor = (NSTextView *)_title.currentEditor;
        if (editor.hasMarkedText || !validTitle(titleTrim([self draftTitle]))) return;
    }
    if (sender == _state && [row[@"state"] isEqual:@"active"]) {
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"归档此会话？";
        alert.informativeText = @"此会话将停止发送并撤销排队回复。保留历史、草稿和角色已审核的记忆与人格。如需停用记忆，请打开「角色记忆」。";
        _archiveConfirm = [alert addButtonWithTitle:@"归档"];
        [alert addButtonWithTitle:@"取消"];
        NSUInteger generation = _generation;
        [alert beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
            if (response == NSAlertFirstButtonReturn && generation == self->_generation)
                [self writeMethod:@"conversation_archive_receipted" row:row];
        }];
        return;
    }
    NSString *method = sender == _create ? @"conversation_create_receipted" :
        sender == _rename ? @"conversation_rename_receipted" : @"conversation_restore_receipted";
    [self writeMethod:method row:row];
}

- (void)writeMethod:(NSString *)method row:(NSDictionary *)row {
    if (_pending || _busy) return;
    NSMutableDictionary *body = [_target mutableCopy];
    body[@"request_key"] = NSUUID.UUID.UUIDString;
    body[@"expected_permission_version"] = _parent[@"permission_version"];
    if (![method isEqual:@"conversation_create_receipted"]) body[@"conversation_id"] = row[@"conversation_id"];
    if ([method isEqual:@"conversation_rename_receipted"]) {
        // AppKit's field editor can mutate its string as it resigns focus.
        body[@"title"] = [[self draftTitle] copy];
        body[@"expected_metadata_revision"] = row[@"metadata_revision"];
    } else if (body[@"conversation_id"]) body[@"expected_version"] = row[@"version"];
    NSDictionary *record = @{@"method":method,@"body":body};
    if (![self saveRecord:@{@"pending":record}]) {
        _notice.stringValue = @"无法保存本机操作记录。";
        return;
    }
    if (_title.currentEditor) [_window endEditingFor:_title];
    _pending = record;
    [self recover:nil];
}

- (void)recover:(id)sender {
    if (!_pending || _busy || _journalError) return;
    NSString *method = _pending[@"method"];
    NSDictionary *body = _pending[@"body"];
    _notice.stringValue = @"正在核对会话操作…";
    [self rpc:method body:body history:NO done:^(NSDictionary *reply) {
        NSDictionary *current = reply[@"current"];
        NSString *error = reply[@"error"];
        NSArray *rejected = @[@"archived",@"version_conflict",@"invalid_request",@"not_found",@"stale_owner",@"id_conflict"];
        if (!current && ![rejected containsObject:error ?: @""]) {
            self->_notice.stringValue = @"结果待核对，可重试原请求。";
            return;
        }
        NSString *identifier = current[@"conversation_id"] ?: body[@"conversation_id"];
        NSMutableDictionary *record = [NSMutableDictionary new];
        if (identifier) record[@"selection"] = identifier;
        if (!current && body[@"title"]) record[@"draft"] = body[@"title"];
        if (![self saveRecord:record]) {
            self->_notice.stringValue = @"无法更新本机操作记录，可核对原请求。";
            return;
        }
        self->_pending = nil;
        if (current) {
            self->_draftID = self->_conflictDraft = nil;
            self->_notice.stringValue = @"已保存";
            [self->_search invalidateResults];
            if (self.changed) self.changed(current);
            NSDictionary *selected = [self row];
            if ([method isEqual:@"conversation_rename_receipted"] &&
                [selected[@"conversation_id"] isEqual:current[@"conversation_id"]] &&
                [selected[@"state"] isEqual:current[@"state"]]) {
                self->_list.selectedItem.representedObject = current;
                self->_list.selectedItem.title = [NSString stringWithFormat:@"%@ · #%@",conversationName(current),
                                                 current[@"number"]];
                self->_title.stringValue = [current[@"title"] isKindOfClass:NSString.class] ? current[@"title"] : @"";
                if ([current[@"character_state"] isEqual:@"archived"]) {
                    NSMutableDictionary *parent = [self->_parent mutableCopy];
                    parent[@"state"] = @"archived";
                    self->_parent = parent;
                    self->_notice.stringValue = @"已核对。请先在「管理角色」恢复角色。";
                }
            } else [self locate:current];
            return;
        }
        if (body[@"title"]) {
            self->_draftID = body[@"conversation_id"];
            self->_conflictDraft = body[@"title"];
        }
        self->_notice.stringValue = [error isEqual:@"archived"] ? @"请先在「管理角色」恢复角色。" :
            [error isEqual:@"version_conflict"] ? @"资料已更新。请核对当前版本后再保存，已保留标题草稿。" : @"会话操作未接受。";
        if (identifier) [self resolveSelection:identifier];
        else [self page:nil select:nil];
    }];
}

- (void)bind:(id)sender {
    if (!_bind.enabled || !self.bindSelection) return;
    self.bindSelection(@{@"owner_id":_target[@"owner_id"],@"character_id":_target[@"character_id"],
                        @"conversation_id":[self row][@"conversation_id"]});
}

- (void)openSearch:(id)sender {
    _search.isBound = self.isBound;
    _search.continueChat = self.continueChat;
    [_search open:_target selected:[self row]];
}

- (void)historyAction:(id)sender {
    if (sender == _historyClose) { [self resetHistory]; [self controls]; return; }
    NSDictionary *row = [self row];
    if (!row || _historyBusy) return;
    if (sender == _preview && !_historyPanel.hidden) { [_window makeKeyAndOrderFront:nil]; return; }
    NSDictionary *cursor = sender == _historyNext ? _historyCursor : nil;
    NSMutableDictionary *body = [_target mutableCopy];
    body[@"conversation_id"] = row[@"conversation_id"];
    if (cursor) body[@"cursor"] = cursor;
    _historyPanel.hidden = NO;
    _historyStatus.stringValue = @"正在读取已保存历史…";
    [self rpc:@"conversation_manage_history" body:body history:YES done:^(NSDictionary *reply) {
        if (![reply[@"items"] isKindOfClass:NSArray.class]) {
            self->_historyStatus.stringValue = @"读取失败，可重试翻页或刷新历史。";
            return;
        }
        self->_historyCursor = [reply[@"next_cursor"] isKindOfClass:NSDictionary.class] ? reply[@"next_cursor"] : nil;
        self->_historyWatermark = reply[@"as_of"];
        NSDictionary *roles = @{@"user":@"我",@"assistant":@"回复",@"tool_result":@"工具结果",
                                 @"terminal":@"回合结束",@"tool_call":@"工具调用"};
        NSDictionary *states = @{@"completed":@"已完成",@"cancelled":@"已取消",@"unknown":@"结果未知",@"failed":@"失败"};
        NSMutableString *text = [NSMutableString new];
        for (NSDictionary *entry in reply[@"items"]) {
            NSString *kind = entry[@"kind"];
            NSString *content = [entry[@"content"] isKindOfClass:NSString.class] ? entry[@"content"] : @"";
            if (entry[@"content_omitted"]) content = @"内容超出单页上限，已保留原始记录";
            else if ([kind isEqual:@"terminal"]) content = states[entry[@"state"]] ?: entry[@"state"];
            [text appendFormat:@"#%@　%@　%@\n\n",entry[@"seq"],roles[kind] ?: kind,content];
        }
        self->_historyStatus.stringValue = text.length ? @"已保存历史 · 只读" : @"暂无已保存历史";
        self->_history.string = text;
        [self->_history scrollRangeToVisible:NSMakeRange(0,0)];
    }];
}

- (void)windowWillClose:(NSNotification *)note {
    ++_generation;
    [_search close];
    [self resetHistory];
}
- (void)invalidateSearch { [_search invalidateResults]; }
- (void)close { if (_window.visible) [_window close]; }

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command {
    NSString *action = command[@"conversation_manager"];
    if ([action isEqual:@"close"]) [self close];
    else if ([action isEqual:@"select"]) {
        for (NSMenuItem *item in _list.itemArray) {
            if ([item.representedObject[@"conversation_id"] isEqual:command[@"id"]]) {
                [_list selectItem:item];
                [NSApp sendAction:_list.action to:_list.target from:_list];
                break;
            }
        }
    } else if ([action isEqual:@"filter"] && _filter.enabled) {
        [_filter selectItemAtIndex:[command[@"archived"] boolValue] ? 1 : 0];
        [NSApp sendAction:_filter.action to:_filter.target from:_filter];
    } else if (([action isEqual:@"title"] || [action isEqual:@"compose"]) && _title.editable) {
        [_window makeFirstResponder:_title];
        NSTextView *editor = (NSTextView *)_title.currentEditor;
        [editor selectAll:nil];
        if ([action isEqual:@"compose"]) {
            [editor setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
            [self write:_rename];
        }
        [editor insertText:command[@"title"] ?: @"你" replacementRange:NSMakeRange(NSNotFound,0)];
    } else if ([action isEqual:@"confirm"] && _window.attachedSheet) {
        [_archiveConfirm performClick:nil];
    } else if (_window) {
        NSDictionary *buttons = @{@"search":_searchButton,@"create":_create,@"rename":_rename,@"state":_state,@"bind":_bind,
                                  @"refresh":_first,@"next":_next,@"recover":_recover,@"history":_preview,
                                  @"history_next":_historyNext,@"history_refresh":_historyRefresh,
                                  @"history_close":_historyClose};
        NSButton *button = buttons[action];
        if (button.enabled) [button performClick:nil];
        if ([action isEqual:@"create"] && [command[@"double"] boolValue]) [_create performClick:nil];
    }
    return @{@"search":[_search probe:command] ?: @{},@"visible":@(_window.visible),@"window":@(_window.windowNumber),@"busy":@(_busy),
        @"history_busy":@(_historyBusy),@"history_open":@(_historyPanel && !_historyPanel.hidden),
        @"history":_history.string ?: @"",@"history_status":_historyStatus.stringValue ?: @"",
        @"as_of":_historyWatermark ?: NSNull.null,@"history_next":@(_historyNext.enabled),
        @"calls":@(_calls),@"history_calls":@(_historyCalls),@"scope":_target ?: @{},
        @"notice":_notice.stringValue ?: @"",@"title":_title.stringValue ?: @"",
        @"selected":[self row] ?: @{},@"list":[_list.itemArray valueForKey:@"representedObject"] ?: @[],
        @"next":@(_next.enabled),@"can_create":@(_create.enabled),@"pending":@(_pending != nil)};
}
#endif
@end
