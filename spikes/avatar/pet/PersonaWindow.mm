#import "PersonaWindow.h"
#import "../apple/Spike.h"

typedef NS_ENUM(NSInteger, Pane) { Fields, Memories, Candidates, AllCandidates, Versions, Audit };

static NSString *label(NSString *key) {
    NSDictionary *names = @{@"character_id":@"角色标识", @"values":@"价值观", @"core_trait":@"核心性格",
        @"self_definition":@"自我定位", @"boundaries":@"边界", @"interest":@"兴趣", @"habit":@"习惯",
        @"expression_style":@"表达风格", @"interaction_preference":@"互动偏好", @"energy":@"精力",
        @"relationship":@"关系", @"identity":@"身份", @"core":@"核心", @"trait":@"特质", @"dynamic":@"动态",
        @"pending":@"待审", @"accepted":@"已接受", @"rejected":@"已拒绝", @"invalid":@"来源失效",
        @"stale":@"基线已更新", @"insufficient_evidence":@"独立回合证据不足", @"no_signal":@"未发现成长信号",
        @"unchanged":@"内容未变化", @"evidence_consumed":@"依据已消费", @"edit":@"手动编辑",
        @"accept":@"接受建议", @"reject":@"拒绝建议", @"edit_candidate":@"编辑待审建议",
        @"lock":@"字段锁", @"pause":@"暂停控制", @"rollback":@"回滚", @"initial":@"初始版本",
        @"version_conflict":@"版本冲突，请核对当前内容", @"field_locked":@"字段已锁定",
        @"evidence_unavailable":@"证据已失效或不具备资格", @"id_conflict":@"请求键内容冲突",
        @"invalid_request":@"请检查输入。值与场景均须非空且无控制字符，转义后 JSON 共限 240 字节",
        @"unavailable":@"无法连接 Core", @"review_closed":@"审核已结束"};
    return names[key ?: @""] ?: key ?: @"";
}
static NSString *valueText(id pair) {
    return [pair isKindOfClass:NSDictionary.class] ?
        [NSString stringWithFormat:@"%@（%@）",pair[@"value"],pair[@"scene"]] : @"未设置";
}
static NSString *references(NSArray *rows) {
    NSMutableArray *lines = [NSMutableArray new];
    for (NSDictionary *r in rows)
        [lines addObject:[NSString stringWithFormat:@"会话 %@ · 回合 %@\n来源 %@",r[@"conversation_id"],r[@"turn_id"],r[@"source_event_id"]]];
    return [lines componentsJoinedByString:@"\n"];
}
static BOOL writable(NSDictionary *schema) {
    return [@[@"core",@"trait"] containsObject:schema[@"field_group"]] &&
        ![@[@"immutable",@"dynamic"] containsObject:schema[@"mutability"]];
}

@implementation PersonaWindow {
    NSWindow *_window;
    NSSegmentedControl *_sections;
    NSPopUpButton *_filter, *_items;
    NSTextField *_heading, *_notice, *_value, *_scene;
    NSTextView *_detail;
    NSStackView *_inputs;
    NSMutableDictionary<NSString *,NSButton *> *_buttons;
    NSString *_owner, *_target, *_draftKey;
    NSURL *_file;
    NSDictionary *_current, *_selected, *_pending;
    NSMutableDictionary *_drafts, *_selections, *_pages;
    NSString *_focusCandidate;
    id _next, _sourceNext;
    BOOL _busy, _blocked, _conflict;
    Pane _pane;
    NSUInteger _revision;
    dispatch_queue_t _io;
}

- (NSButton *)button:(NSString *)key title:(NSString *)title {
    NSButton *b = [NSButton buttonWithTitle:title target:self action:@selector(clicked:)];
    b.identifier = key;
    _buttons[key] = b;
    return b;
}
- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.persona", DISPATCH_QUEUE_SERIAL);
    _buttons = [NSMutableDictionary new];
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,590,490)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    _window.minSize = NSMakeSize(575,470);
    [_window center];
    _heading = [NSTextField labelWithString:@""];
    _sections = [NSSegmentedControl segmentedControlWithLabels:@[@"当前人格",@"成长建议",@"版本与控制"]
        trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(sectionChanged:)];
    _filter = [NSPopUpButton new];
    _filter.target = self;
    _filter.action = @selector(filterChanged:);
    _items = [NSPopUpButton new];
    _items.target = self;
    _items.action = @selector(selectRow:);
    [_items setAccessibilityLabel:@"选择条目"];
    NSStackView *navigation = [NSStackView stackViewWithViews:@[_sections,_filter]];
    NSStackView *picker = [NSStackView stackViewWithViews:@[_items,[self button:@"first" title:@"首页"],[self button:@"next" title:@"下一页"],
        [self button:@"refresh" title:@"刷新"]]];
    [_items.widthAnchor constraintEqualToConstant:310].active = YES;
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    _detail = [[NSTextView alloc] initWithFrame:NSMakeRect(0,0,520,150)];
    _detail.editable = NO;
    _detail.richText = NO;
    _detail.autoresizingMask = NSViewWidthSizable;
    _detail.textContainer.widthTracksTextView = YES;
    scroll.documentView = _detail;
    _value = [NSTextField textFieldWithString:@""];
    _scene = [NSTextField textFieldWithString:@""];
    _value.delegate = _scene.delegate = self;
    _value.placeholderString = @"字段值";
    _scene.placeholderString = @"适用场景";
    [_value setAccessibilityLabel:@"字段值"];
    [_scene setAccessibilityLabel:@"适用场景"];
    _inputs = [NSStackView stackViewWithViews:@[_value,_scene]];
    _inputs.distribution = NSStackViewDistributionFillEqually;
    NSButton *save = [self button:@"save" title:@"保存字段"];
    save.keyEquivalent = @"s";
    save.keyEquivalentModifierMask = NSEventModifierFlagCommand;
    NSStackView *actions = [NSStackView stackViewWithViews:@[save,[self button:@"clear" title:@"清除字段"],
        [self button:@"lock" title:@"锁定字段"],[self button:@"evaluate" title:@"允许此版本用于成长评估"],
        [self button:@"sources" title:@"更多来源"],[self button:@"accept" title:@"接受"],[self button:@"reject" title:@"拒绝"],
        [self button:@"rollback" title:@"确认回滚到此版"],[self button:@"pause" title:@"暂停自动提交"]]];
    NSStackView *recovery = [NSStackView stackViewWithViews:@[[self button:@"retry" title:@"恢复原操作"],
        [self button:@"rebase" title:@"核对后继续用此草稿"],[self button:@"discard" title:@"采用当前内容"]]];
    _notice = [NSTextField wrappingLabelWithString:@""];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,navigation,picker,scroll,_inputs,actions,recovery,_notice]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 8;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:15],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-15],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14],
        [scroll.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [scroll.heightAnchor constraintGreaterThanOrEqualToConstant:110],
        [_inputs.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_notice.widthAnchor constraintEqualToAnchor:stack.widthAnchor]]];
}

- (BOOL)persist {
    if (_blocked) return NO;
    NSMutableDictionary *record = [@{@"drafts":_drafts, @"pane":@(_pane), @"selection":_selections, @"pages":_pages} mutableCopy];
    if (_pending) record[@"pending"] = _pending;
    NSError *error = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:record options:0 error:&error];
    if (!data || ![NSFileManager.defaultManager createDirectoryAtURL:_file.URLByDeletingLastPathComponent
            withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:&error] ||
        ![data writeToURL:_file options:NSDataWritingAtomic error:&error]) {
        _notice.stringValue = @"无法写入本机草稿，请检查状态目录";
        return NO;
    }
    return YES;
}
- (void)openForOwner:(NSString *)owner character:(NSString *)character name:(NSString *)name {
    if (!owner.length || !character.length) return;
    if (!_window) [self build];
    if (_window.visible && [_owner isEqual:owner] && [_target isEqual:character]) {
        [_window makeKeyAndOrderFront:nil];
        return;
    }
    [self close];
    ++_revision;
    _owner = [owner copy];
    _target = [character copy];
    NSString *root = [[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] stringByDeletingLastPathComponent];
    _file = [[[[NSURL fileURLWithPath:root] URLByAppendingPathComponent:@"persona-drafts"]
        URLByAppendingPathComponent:owner] URLByAppendingPathComponent:character];
    NSError *error = nil;
    NSData *data = [NSData dataWithContentsOfURL:_file options:0 error:&error];
    NSDictionary *record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:&error] : nil;
    _blocked = ![record isKindOfClass:NSDictionary.class] &&
        !([error.domain isEqual:NSCocoaErrorDomain] && error.code == NSFileReadNoSuchFileError);
    if ([record isKindOfClass:NSDictionary.class]) {
        for (NSString *key in @[@"selection",@"drafts",@"pages",@"pending"])
            if (record[key] && ![record[key] isKindOfClass:NSDictionary.class]) _blocked = YES;
        if (![record[@"pane"] isKindOfClass:NSNumber.class] || [record[@"pane"] integerValue] < Fields ||
            [record[@"pane"] integerValue] > Audit) _blocked = YES;
        for (id draft in [record[@"drafts"] isKindOfClass:NSDictionary.class] ? [record[@"drafts"] allValues] : @[]) {
            if (![draft isKindOfClass:NSDictionary.class] || ![draft[@"value"] isKindOfClass:NSString.class] ||
                ![draft[@"scene"] isKindOfClass:NSString.class] || ![draft[@"version"] isKindOfClass:NSNumber.class]) _blocked = YES;
        }
    }
    if (_blocked) record = nil;
    _busy = NO;
    _focusCandidate = nil;
    _current = nil;
    _pending = record[@"pending"];
    _drafts = [record[@"drafts"] mutableCopy] ?: [NSMutableDictionary new];
    _pages = [record[@"pages"] mutableCopy] ?: [NSMutableDictionary new];
    _selections = [record[@"selection"] mutableCopy] ?: [NSMutableDictionary new];
    _window.title = [NSString stringWithFormat:@"%@ · 角色人格 · %@",name,character];
    _notice.stringValue = _blocked ? @"无法读取本机草稿，请检查状态目录后重新打开" : @"";
    [_window makeKeyAndOrderFront:nil];
    [self setPane:(Pane)[record[@"pane"] integerValue]];
    if (_blocked) return;
    if (_pending) [self dispatchPending];
    else [self refresh];
}
- (void)closeForCharacter:(NSString *)character { if ([_target isEqual:character]) [self close]; }
- (void)close { if (_window.visible) [_window close]; }
- (void)windowWillClose:(NSNotification *)note { ++_revision; [self persist]; }
- (BOOL)candidatePane { return _pane == Candidates || _pane == AllCandidates; }
- (NSString *)paneKey { return [@(_pane) stringValue]; }
- (void)clearDetail {
    _selected = nil;
    _sourceNext = nil;
    _draftKey = nil;
    _conflict = NO;
    _detail.string = _value.stringValue = _scene.stringValue = @"";
}
- (void)clearPage {
    [self clearDetail];
    _next = nil;
    [_items removeAllItems];
    [_items addItemWithTitle:@"请选择…"];
}
- (void)setPane:(Pane)pane {
    _pane = pane;
    _sections.selectedSegment = pane == Fields ? 0 : pane < Versions ? 1 : 2;
    [_filter removeAllItems];
    if (_sections.selectedSegment == 1) {
        [_filter addItemsWithTitles:@[@"选择记忆",@"待审建议",@"全部建议"]];
        [_filter selectItemAtIndex:pane-Memories];
    } else if (_sections.selectedSegment == 2) {
        [_filter addItemsWithTitles:@[@"人格版本",@"控制记录"]];
        [_filter selectItemAtIndex:pane-Versions];
    }
    _filter.hidden = pane == Fields;
    [self clearPage];
    [self controls];
}
- (void)sectionChanged:(id)sender {
    [self setPane:_sections.selectedSegment == 0 ? Fields : _sections.selectedSegment == 1 ? Memories : Versions];
    [self refresh];
}
- (void)filterChanged:(id)sender {
    [self setPane:(Pane)((_sections.selectedSegment == 1 ? Memories : Versions) + _filter.indexOfSelectedItem)];
    [self refresh];
}
- (void)show:(NSString *)key when:(BOOL)show enabled:(BOOL)enabled {
    NSButton *b = _buttons[key];
    b.hidden = !show;
    b.enabled = show && enabled && !_busy && !_blocked;
}
- (void)controls {
    BOOL ready = !_busy && !_blocked && !_pending && _current;
    BOOL field = _pane == Fields && _selected;
    BOOL candidate = self.candidatePane && [_selected[@"status"] isEqual:@"pending"];
    BOOL locked = [_selected[@"locked"] boolValue];
    BOOL editable = (field && writable(_selected)) || (candidate && !locked);
    _heading.stringValue = _current ? [NSString stringWithFormat:@"Persona v%@   ·   自动提交%@",
        _current[@"version"],[_current[@"paused"] boolValue] ? @"已暂停" : @"未暂停"] : @"正在核对当前人格";
    _sections.enabled = _filter.enabled = _items.enabled = ready;
    _inputs.hidden = !editable;
    _value.editable = _scene.editable = ready && editable;
    _buttons[@"save"].title = field ? @"保存字段" : @"保存编辑并保留待审";
    _buttons[@"lock"].title = locked ? @"解除字段锁" : @"锁定字段";
    _buttons[@"pause"].title = [_current[@"paused"] boolValue] ? @"解除自动提交暂停" : @"暂停自动提交";
    [self show:@"save" when:editable enabled:ready && !_conflict];
    [self show:@"clear" when:field && editable enabled:ready && !_conflict];
    [self show:@"lock" when:field && editable enabled:ready];
    [self show:@"evaluate" when:_pane == Memories enabled:ready && _selected];
    [self show:@"sources" when:_sourceNext != nil enabled:ready];
    [self show:@"accept" when:candidate enabled:ready && !locked && _draftKey && !_drafts[_draftKey]];
    [self show:@"reject" when:candidate enabled:ready];
    [self show:@"rollback" when:_pane == Versions enabled:ready && _selected && ![_selected[@"version"] isEqual:_current[@"version"]]];
    [self show:@"pause" when:_pane >= Versions enabled:ready];
    [self show:@"first" when:_pane != Fields enabled:ready && _pages[self.paneKey]];
    [self show:@"next" when:_pane != Fields enabled:ready && _next];
    [self show:@"refresh" when:YES enabled:!_pending];
    [self show:@"retry" when:_pending != nil enabled:YES];
    [self show:@"rebase" when:_conflict enabled:ready];
    [self show:@"discard" when:_conflict enabled:ready];
}
- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    NSMutableDictionary *body = [fields mutableCopy];
    body[@"owner_id"] = _owner;
    body[@"character_id"] = _target;
    _busy = YES;
    [self controls];
    NSUInteger rev = _revision;
    NSString *target = _target;
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, body) ?: @{@"error":@"unavailable"};
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self->_revision != rev || !self->_window.visible || ![self->_target isEqual:target]) return;
            self->_busy = NO;
            done(reply);
            [self controls];
        });
    });
}
- (BOOL)failed:(NSDictionary *)r {
    if (!r[@"error"]) return NO;
    _notice.stringValue = label(r[@"error"]);
    return YES;
}
- (void)refresh {
    [self clearPage];
    _current = nil;
    [self rpc:@"persona_get" fields:@{} done:^(NSDictionary *r) {
        if ([self failed:r] || ![r[@"character_id"] isEqual:self->_target]) return;
        self->_current = r;
        if (self->_pane == Fields) [self populate:r[@"field_schema"] cursor:nil];
        else [self loadPage:self->_pages[self.paneKey]];
    }];
}
- (void)loadPage:(id)cursor {
    NSMutableDictionary *fields = [@{@"limit":@6} mutableCopy];
    if (cursor) _pages[self.paneKey] = cursor;
    else [_pages removeObjectForKey:self.paneKey];
    if (cursor) fields[_pane == Memories ? @"cursor" : @"after"] = cursor;
    if (self.candidatePane) fields[@"pending_only"] = @(_pane == Candidates);
    NSString *method = _pane == Memories ? @"persona_memories" : self.candidatePane ? @"persona_candidates" :
        _pane == Versions ? @"persona_versions" : @"persona_audit";
    [self clearPage];
    [self rpc:method fields:fields done:^(NSDictionary *r) {
        if (cursor && [r[@"error"] isEqual:@"invalid_cursor"]) { [self loadPage:nil]; return; }
        if (![self failed:r]) [self populate:r[@"items"] cursor:r[@"next_cursor"]];
    }];
}
- (id)rowKey:(NSDictionary *)row { return row[@"id"] ?: row[@"seq"] ?: row[@"version"]; }
- (void)populate:(NSArray *)rows cursor:(id)cursor {
    _next = cursor == NSNull.null ? nil : cursor;
    NSInteger pick = 0;
    for (NSDictionary *r in rows) {
        NSString *title;
        if (_pane == Fields) title = [NSString stringWithFormat:@"%@ · %@ · %@",label(r[@"field_group"]),label(r[@"id"]),
            writable(r) ? ([r[@"locked"] boolValue] ? @"已锁定" : @"可编辑") : @"只读"];
        else if (_pane == Memories) title = [NSString stringWithFormat:@"角色本人 · v%@ · %@",r[@"version"],r[@"content"]];
        else if (self.candidatePane) title = [NSString stringWithFormat:@"%@ · %@ · %@",label(r[@"field_id"]),label(r[@"status"]),r[@"id"]];
        else if (_pane == Versions) title = [NSString stringWithFormat:@"v%@ · %@",r[@"version"],label(r[@"action"])];
        else title = [NSString stringWithFormat:@"#%@ · %@",r[@"seq"],label(r[@"action"])];
        // addItemWithTitle: coalesces duplicate titles. Each immutable row needs its own item.
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
        item.representedObject = r;
        [_items.menu addItem:item];
        if ([[self rowKey:r] isEqual:_selections[self.paneKey]]) pick = _items.numberOfItems-1;
    }
    if (!pick && _pane == Fields && rows.count) pick = 1;
    [_items selectItemAtIndex:pick];
    NSString *focus = _focusCandidate;
    _focusCandidate = nil;
    if (focus && self.candidatePane && !pick) {
        [self rpc:@"persona_inspect" fields:@{@"candidate_id":focus} done:^(NSDictionary *r) {
            if ([self failed:r]) return;
            NSString *title = [NSString stringWithFormat:@"%@ · %@ · %@",label(r[@"field_id"]),label(r[@"status"]),focus];
            NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
            item.representedObject = r;
            [self->_items.menu addItem:item];
            [self->_items selectItem:item];
            [self displayCandidate:r];
        }];
        return;
    }
    if (pick) [self selectRow:nil];
    else _detail.string = rows.count ? @"选择条目查看详情" : _next ? @"本页没有可用条目，请继续下一页" : @"暂无条目";
}
- (void)selectRow:(id)sender {
    [self clearDetail];
    NSDictionary *r = _items.selectedItem.representedObject;
    if (!r) { [_selections removeObjectForKey:self.paneKey]; [self controls]; return; }
    _selections[self.paneKey] = [self rowKey:r];
    if (_pane == Fields) {
        _selected = r;
        id pair = _current[@"fields"][r[@"id"]];
        _detail.string = [NSString stringWithFormat:@"%@ · %@\n当前值　%@\n%@ · %@",label(r[@"field_group"]),label(r[@"id"]),
            valueText(pair),writable(r) ? @"允许手动编辑" : @"只读",[r[@"locked"] boolValue] ? @"建议已锁定" : @"未锁定"];
        [self editPair:pair key:r[@"id"]];
    } else if (_pane == Memories) {
        [self sources:r after:nil];
    } else if (self.candidatePane) {
        [self rpc:@"persona_inspect" fields:@{@"candidate_id":r[@"id"]} done:^(NSDictionary *reply) {
            if (![self failed:reply]) [self displayCandidate:reply];
        }];
    } else if (_pane == Versions) {
        [self rpc:@"persona_get" fields:@{@"persona_version":r[@"version"]} done:^(NSDictionary *v) {
            if ([self failed:v]) return;
            self->_selected = v;
            NSMutableArray *lines = [NSMutableArray arrayWithObject:[NSString stringWithFormat:@"预览 v%@ · 父版本 %@ · 恢复自 %@",
                v[@"version"],v[@"parent_version"],v[@"restored_from"] == NSNull.null ? @"无" : v[@"restored_from"]]];
            for (NSString *k in [v[@"fields"] allKeys]) [lines addObject:[NSString stringWithFormat:@"%@　%@",label(k),valueText(v[@"fields"][k])]];
            [lines addObject:@"本版差异"];
            for (NSDictionary *c in v[@"field_changes"]) [lines addObject:[NSString stringWithFormat:@"%@　%@ → %@",label(c[@"field_id"]),valueText(c[@"before"]),valueText(c[@"after"])]];
            [lines addObject:references(v[@"evidence_refs"])];
            self->_detail.string = [lines componentsJoinedByString:@"\n"];
        }];
    } else {
        NSDictionary *result = r[@"result"];
        _detail.string = [NSString stringWithFormat:@"控制记录 #%@ · %@\n人格 v%@\n%@ %@\n操作者 %@",r[@"seq"],label(r[@"action"]),
            result[@"version"], label(result[@"field_id"]), result[@"locked"] ? ([result[@"locked"] boolValue] ? @"已锁定" : @"已解锁") :
            result[@"paused"] ? ([result[@"paused"] boolValue] ? @"已暂停自动提交" : @"已解除暂停") : label(result[@"status"]),r[@"created_by"]];
    }
    [self controls];
}
- (void)sources:(NSDictionary *)row after:(id)cursor {
    NSMutableDictionary *fields = [@{@"memory_id":row[@"id"],@"memory_version":row[@"version"],@"limit":@6} mutableCopy];
    if (cursor) fields[@"after"] = cursor;
    [self rpc:@"persona_sources" fields:fields done:^(NSDictionary *r) {
        if ([self failed:r]) { [self clearPage]; return; }
        self->_selected = row;
        self->_sourceNext = r[@"next_cursor"] == NSNull.null ? nil : r[@"next_cursor"];
        NSString *heading = cursor ? self->_detail.string : [NSString stringWithFormat:@"角色本人 · 记忆 v%@ · 权限 v%@\n%@",
            row[@"version"],row[@"permission_version"],row[@"content"]];
        self->_detail.string = [NSString stringWithFormat:@"%@\n%@",heading,references(r[@"items"])];
    }];
}
- (void)displayCandidate:(NSDictionary *)r {
    _selected = r;
    _detail.string = [NSString stringWithFormat:@"%@ · %@ · 建议 v%@\n变更前　%@\n建议值　%@\n%@\n%@",
        label(r[@"field_id"]),label(r[@"status"]),r[@"version"],valueText(r[@"before"]),valueText(r[@"after"]),
        [r[@"reason"] isKindOfClass:NSString.class] ? r[@"reason"] : @"",references(r[@"evidence_refs"])];
    if ([r[@"status"] isEqual:@"pending"]) [self editPair:r[@"after"] key:r[@"id"]];
    else if ([r[@"evidence_state"] isEqual:@"invalid"]) [_drafts removeObjectForKey:r[@"id"]];
    else if (_drafts[r[@"id"]]) {
        _detail.string = [_detail.string stringByAppendingFormat:@"\n保留的本机草稿　%@",valueText(_drafts[r[@"id"]])];
    }
}
- (void)editPair:(NSDictionary *)pair key:(NSString *)key {
    _draftKey = key;
    NSDictionary *draft = _drafts[key];
    // Never refill a derived value that Core has since withdrawn.
    if (draft[@"origin"] && ![_current[@"field_origins"][key] isEqual:draft[@"origin"]] && !pair) {
        [_drafts removeObjectForKey:key];
        draft = nil;
    }
    _conflict = draft && (![draft[@"version"] isEqual:_current[@"version"]] ||
        (self.candidatePane && ![draft[@"candidate_version"] isEqual:_selected[@"version"]]));
    _value.stringValue = draft[@"value"] ?: pair[@"value"] ?: @"";
    _scene.stringValue = draft[@"scene"] ?: pair[@"scene"] ?: @"";
    if (_conflict) _notice.stringValue = @"草稿基线已改变，请核对上方权威内容";
}
- (void)controlTextDidChange:(NSNotification *)note { [self captureDraft]; }
- (void)captureDraft {
    if (!_draftKey || _pending || [self composing]) return;
    NSMutableDictionary *draft = [_drafts[_draftKey] mutableCopy] ?: [@{@"version":_current[@"version"]} mutableCopy];
    if (self.candidatePane && !draft[@"candidate_version"]) draft[@"candidate_version"] = _selected[@"version"];
    if (_pane == Fields && _current[@"field_origins"][_draftKey]) draft[@"origin"] = _current[@"field_origins"][_draftKey];
    draft[@"value"] = _value.stringValue;
    draft[@"scene"] = _scene.stringValue;
    _drafts[_draftKey] = draft;
    [self persist];
    [self controls];
}
- (BOOL)composing {
    id editor = _window.firstResponder;
    return [editor respondsToSelector:@selector(hasMarkedText)] && [editor hasMarkedText];
}
- (void)clicked:(NSButton *)sender {
    if (!sender.enabled || sender.hidden || _busy || [self composing]) return;
    NSString *key = sender.identifier;
    if ([key isEqual:@"retry"]) { [self dispatchPending]; return; }
    if (_pending) return;
    if ([key isEqual:@"refresh"]) { [self refresh]; return; }
    if ([key isEqual:@"first"]) { [self loadPage:nil]; return; }
    if ([key isEqual:@"next"]) { [self loadPage:_next]; return; }
    if ([key isEqual:@"sources"]) { [self sources:_selected after:_sourceNext]; return; }
    if ([key isEqual:@"discard"] || [key isEqual:@"rebase"]) {
        [_drafts removeObjectForKey:_draftKey];
        if ([key isEqual:@"rebase"]) [self captureDraft];
        _notice.stringValue = @"";
        [self selectRow:nil];
        [self persist];
        return;
    }
    NSString *method = @"persona_control";
    NSDictionary *body;
    if ([key isEqual:@"evaluate"]) {
        method = @"persona_evaluate";
        body = @{@"memory_id":_selected[@"id"],@"memory_version":_selected[@"version"],
            @"permission_version":_selected[@"permission_version"],@"expected_persona_version":_current[@"version"],@"allow":@YES};
    } else {
        NSString *action = [key isEqual:@"save"] ? (self.candidatePane ? @"edit_candidate" : @"edit") :
            [key isEqual:@"clear"] ? @"edit" : key;
        NSMutableDictionary *change = [@{@"action":action, @"expected_persona_version":_current[@"version"]} mutableCopy];
        if (_pane == Fields) change[@"field_id"] = _selected[@"id"];
        if (self.candidatePane) {
            change[@"candidate_id"] = _selected[@"id"];
            change[@"expected_candidate_version"] = _selected[@"version"];
        }
        if ([key isEqual:@"save"]) change[@"value"] = @{@"value":_value.stringValue,@"scene":_scene.stringValue};
        if ([key isEqual:@"clear"]) change[@"value"] = NSNull.null;
        if ([key isEqual:@"lock"]) change[@"locked"] = @(![_selected[@"locked"] boolValue]);
        if ([key isEqual:@"pause"]) change[@"paused"] = @(![_current[@"paused"] boolValue]);
        if ([key isEqual:@"rollback"]) change[@"target_version"] = _selected[@"version"];
        body = @{@"request_key":NSUUID.UUID.UUIDString,@"change":change};
    }
    _pending = @{@"method":method, @"body":body, @"owner_id":_owner, @"character_id":_target};
    if (![self persist]) { _pending = nil; return; }
    [self dispatchPending];
}
- (void)dispatchPending {
    if (![@[@"persona_control", @"persona_evaluate"] containsObject:_pending[@"method"]] ||
        ![_pending[@"body"] isKindOfClass:NSDictionary.class] || ![_pending[@"owner_id"] isEqual:_owner] || ![_pending[@"character_id"] isEqual:_target]) {
        _notice.stringValue = @"本机未决操作目标不匹配";
        return;
    }
    NSDictionary *body = _pending[@"body"];
    NSString *method = _pending[@"method"];
    [self rpc:method fields:body done:^(NSDictionary *r) {
        NSString *error = r[@"error"];
        NSArray *rejections = @[@"invalid_request",@"version_conflict",@"field_locked",@"field_read_only",
            @"review_closed",@"evidence_unavailable",@"proposal_unverified",@"id_conflict",@"not_found",@"archived"];
        if ((error && ![rejections containsObject:error]) ||
            (!error && !r[@"status"] && !r[@"version"])) {
            self->_notice.stringValue = @"操作结果待核对，可按原载荷恢复";
            return;
        }
        self->_pending = nil;
        NSDictionary *change = body[@"change"];
        NSString *candidate = change[@"candidate_id"];
        if (!error && ([change[@"action"] isEqual:@"edit"] || candidate))
            [self->_drafts removeObjectForKey:candidate ?: change[@"field_id"]];
        self->_notice.stringValue = error ? label(error) : r[@"status"] ? label(r[@"status"]) : @"Core 已确认";
        if (candidate && !error) {
            for (NSNumber *p in @[@(Candidates),@(AllCandidates)])
                [self->_selections removeObjectForKey:p.stringValue];
        }
        if (candidate && [error isEqual:@"version_conflict"]) {
            [self setPane:AllCandidates];
            self->_focusCandidate = candidate;
            self->_selections[self.paneKey] = candidate;
        }
        if ([method isEqual:@"persona_evaluate"] && (error || [r[@"candidate_id"] isKindOfClass:NSString.class])) {
            [self setPane:AllCandidates];
            [self->_pages removeObjectForKey:self.paneKey];
            if (!error) {
                self->_focusCandidate = r[@"candidate_id"];
                self->_selections[self.paneKey] = self->_focusCandidate;
            }
            else [self->_selections removeObjectForKey:self.paneKey];
        }
        [self persist];
        if (candidate) {
            [self rpc:@"persona_inspect" fields:@{@"candidate_id":candidate} done:^(NSDictionary *detail) {
                if (!error && detail[@"status"]) self->_notice.stringValue = [NSString stringWithFormat:@"建议当前状态 · %@",label(detail[@"status"])];
                [self refresh];
            }];
        } else [self refresh];
    }];
}
- (void)memoryChanged:(NSString *)character {
    if (!_window.visible || ![_target isEqual:character] || _blocked) return;
    ++_revision;
    _busy = NO;
    [self refresh];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)c {
    NSString *key = c[@"persona"];
    if ([key isEqual:@"close"]) [self close];
    if ([key isEqual:@"pane"] && _sections.enabled) { [self setPane:(Pane)[c[@"index"] integerValue]]; [self refresh]; }
    if ([key isEqual:@"item"] && _items.enabled) {
        NSInteger i = [c[@"index"] integerValue];
        if (i >= 0 && i < _items.numberOfItems) { [_items selectItemAtIndex:i]; [self selectRow:nil]; }
    }
    if ([key isEqual:@"fill"] && _value.editable) {
        _value.stringValue = c[@"value"]; _scene.stringValue = c[@"scene"]; [self captureDraft];
    }
    if ([key isEqual:@"compose"] && _value.editable) {
        [_window makeFirstResponder:_value];
        NSTextView *editor = (NSTextView *)_window.firstResponder;
        [editor setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
        [self clicked:_buttons[@"save"]];
        [editor insertText:@"你" replacementRange:NSMakeRange(NSNotFound,0)];
    }
    if (_buttons[key].enabled && !_buttons[key].hidden) {
        [_buttons[key] performClick:nil];
        if ([c[@"double"] boolValue]) [self clicked:_buttons[key]];
    }
    return @{@"visible":@(_window.visible),@"window":@(_window.windowNumber),@"target":_target ?: @"",
        @"busy":@(_busy),@"pending":@(_pending != nil),@"conflict":@(_conflict),@"pane":@(_pane),
        @"version":_current[@"version"] ?: @0,@"items":_items.itemTitles ?: @[],@"selected":_selected ?: @{},
        @"value":_value.stringValue ?: @"",@"scene":_scene.stringValue ?: @"",@"detail":_detail.string ?: @"",
        @"notice":_notice.stringValue ?: @"",@"next":@(_next != nil),@"accept":@(_buttons[@"accept"].enabled)};
}
#endif
@end
