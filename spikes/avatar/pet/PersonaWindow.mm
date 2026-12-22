#import "PersonaWindow.h"
#import "../apple/Spike.h"

typedef NS_ENUM(NSInteger, Pane) { Fields, Memories, Candidates, AllCandidates, Versions, Audit, ReflectionInbox };

static NSString *label(NSString *key) {
    NSDictionary *names = @{@"character_id":@"角色标识", @"values":@"价值观", @"core_trait":@"核心性格",
        @"self_definition":@"自我定位", @"boundaries":@"边界", @"interest":@"兴趣", @"habit":@"习惯",
        @"expression_style":@"表达风格", @"interaction_preference":@"互动偏好", @"energy":@"精力",
        @"relationship":@"关系", @"identity":@"身份", @"core":@"核心", @"trait":@"特质", @"dynamic":@"动态",
        @"pending":@"待审", @"accepted":@"已接受", @"rejected":@"已拒绝", @"invalid":@"来源失效",
        @"busy":@"文字服务正在处理其他任务，请稍后再确认", @"budget_exhausted":@"本用途累计额度已用完",
        @"authorization_changed":@"本次授权已变更，请重新核对", @"duplicate_evidence":@"请选择不同回合的证据",
        @"origin_unapproved":@"当前字段没有可单独授权的反思来源", @"stale":@"基线已更新", @"insufficient_evidence":@"独立回合证据不足", @"no_signal":@"未发现成长信号",
        @"unchanged":@"内容未变化", @"evidence_consumed":@"依据已消费", @"edit":@"手动编辑",
        @"accept":@"接受建议", @"reject":@"拒绝建议", @"edit_candidate":@"编辑待审建议",
        @"lock":@"字段锁", @"pause":@"暂停控制", @"rollback":@"回滚", @"initial":@"初始版本",
        @"version_conflict":@"版本冲突，请核对当前内容", @"field_locked":@"字段已锁定",
        @"evidence_unavailable":@"证据已失效或不具备资格", @"id_conflict":@"请求键内容冲突",
        @"invalid_request":@"请检查输入。值与场景均须非空且无控制字符，转义后 JSON 共限 240 字节",
        @"cancelled":@"已取消", @"candidate":@"已生成待审建议", @"expired":@"已过期",
        @"unavailable":@"无法连接 Core", @"review_closed":@"审核已结束"};
    return names[key ?: @""] ?: key ?: @"";
}
static NSString *valueText(id pair) {
    return [pair isKindOfClass:NSDictionary.class] ?
        [NSString stringWithFormat:@"%@（%@）",pair[@"value"],pair[@"scene"]] : @"未设置";
}
static NSString *references(NSArray *rows) {
    NSMutableArray *lines = [NSMutableArray new];
    for (NSDictionary *r in rows) {
        if (r[@"preview_number"]) [lines addObject:[NSString stringWithFormat:@"观察 %@ · %@",
            r[@"preview_number"],[r[@"model_cited"] boolValue] ? @"模型引用" : @"送审，模型未引用"]];
        if (r[@"quote"]) [lines addObject:[NSString stringWithFormat:@"记忆 %@ v%@\nOwner 原文 %@\n审核值 %@",r[@"memory_id"],r[@"memory_version"],r[@"quote"],r[@"content"]]];
        [lines addObject:[NSString stringWithFormat:@"会话 %@ · 回合 %@\n来源 %@",r[@"conversation_id"],r[@"turn_id"],r[@"source_event_id"]]];
    }
    return [lines componentsJoinedByString:@"\n"];
}
static BOOL writable(NSDictionary *schema) {
    if (schema[@"pair"]) return YES;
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
    NSDictionary *_reflectionBinding, *_plan, *_textPlan, *_growth;
    NSString *_reflectionField, *_requestKey;
    NSMutableArray *_choices;
    NSPopUpButton *_reports, *_quota;
    NSStackView *_reflectionRow, *_selectionRow;
    id _reportCursor;
    BOOL _running;
    NSString *_idleKey;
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
    _sections = [NSSegmentedControl segmentedControlWithLabels:@[@"当前人格",@"成长建议",@"版本与控制",@"反思待审"]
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
        [self button:@"sources" title:@"更多来源"],[self button:@"reviewReflection" title:@"审阅"],[self button:@"accept" title:@"接受"],[self button:@"reject" title:@"拒绝"],
        [self button:@"rollback" title:@"确认回滚到此版"],[self button:@"pause" title:@"暂停演化"]]];
    NSStackView *recovery = [NSStackView stackViewWithViews:@[[self button:@"retry" title:@"恢复原操作"],
        [self button:@"rebase" title:@"核对后继续用此草稿"],[self button:@"discard" title:@"采用当前内容"]]];
    _reports = [NSPopUpButton new];
    [_reports.widthAnchor constraintEqualToConstant:240].active = YES;
    _quota = [NSPopUpButton new];
    for (int i=1; i<=8; ++i) [_quota addItemWithTitle:[NSString stringWithFormat:@"%d 次",i]];
    _selectionRow = [NSStackView stackViewWithViews:@[_reports,[self button:@"addReport" title:@"加入证据"],
        [self button:@"removeReport" title:@"移除末条"],[self button:@"nextReports" title:@"下一页来源"],[self button:@"previewReports" title:@"核对本次出站"]]];
    _reflectionRow = [NSStackView stackViewWithViews:@[_quota,[self button:@"authorizeReports" title:@"设置累计额度"],
        [self button:@"confirmReports" title:@"立即反思"],[self button:@"deferReports" title:@"空闲时反思"],[self button:@"leaveReports" title:@"取消"],
        [self button:@"disableReports" title:@"停用反思"]]];
    NSStackView *uses = [NSStackView stackViewWithViews:@[[self button:@"reflect" title:@"模型辅助成长评估…"],
        [self button:@"growth" title:@"有新的成长材料…"],[self button:@"dismissGrowth" title:@"忽略本组"],[self button:@"textUse" title:@"允许此字段用于文字聊天…"]]];
    _notice = [NSTextField wrappingLabelWithString:@""];
    NSStackView *queue = [NSStackView stackViewWithViews:@[[self button:@"receipt" title:@"查看原反思请求"],[self button:@"cancelIdle" title:@"取消排队"]]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_heading,navigation,picker,scroll,_inputs,actions,uses,queue,_selectionRow,_reflectionRow,recovery,_notice]];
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
    NSMutableDictionary *record = [@{@"drafts":_drafts, @"pane":@(_pane == ReflectionInbox ? Fields : _pane), @"selection":_selections, @"pages":_pages} mutableCopy];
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
- (void)windowWillClose:(NSNotification *)note { [self retireReflection]; ++_revision; [self persist]; }
- (BOOL)candidatePane { return _pane == Candidates || _pane == AllCandidates || _pane == ReflectionInbox; }
- (NSString *)paneKey {
    return _pane == ReflectionInbox ? [@"inbox-" stringByAppendingString:_reflectionBinding[@"conversation_id"] ?: @""] : [@(_pane) stringValue];
}
- (BOOL)inboxAvailable {
    return [_reflectionBinding[@"character_id"] isEqual:_target] && [_reflectionBinding[@"owner_id"] isEqual:_owner] &&
        [_reflectionBinding[@"continuous_memory"] boolValue] && [_reflectionBinding[@"conversation_id"] length];
}
- (void)clearDetail {
    _textPlan = nil;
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
    _sections.selectedSegment = pane == Fields ? 0 : pane == ReflectionInbox ? 3 : pane < Versions ? 1 : 2;
    [_filter removeAllItems];
    if (_sections.selectedSegment == 1) {
        [_filter addItemsWithTitles:@[@"选择记忆",@"待审建议",@"全部建议"]];
        [_filter selectItemAtIndex:pane-Memories];
    } else if (_sections.selectedSegment == 2) {
        [_filter addItemsWithTitles:@[@"人格版本",@"控制记录"]];
        [_filter selectItemAtIndex:pane-Versions];
    }
    _filter.hidden = pane == Fields || pane == ReflectionInbox;
    [self clearPage];
    [self controls];
}
- (void)showReflectionInbox {
    if (!_window.visible || !self.inboxAvailable || _pending || _blocked || _reflectionField) return;
    if (_busy && _current) return;
    [self setPane:ReflectionInbox];
    // An in-flight persona_get reads the selected pane on completion.
    if (!_busy) [self refresh];
}
- (void)sectionChanged:(id)sender {
    [self setPane:_sections.selectedSegment == 0 ? Fields : _sections.selectedSegment == 1 ? Memories : _sections.selectedSegment == 3 ? ReflectionInbox : Versions];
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
    BOOL inbox = _pane == ReflectionInbox;
    BOOL entry = field && _selected[@"pair"];
    BOOL editable = (field && writable(_selected) && !(entry && locked)) || (!inbox && candidate && !locked);
    [_sections setEnabled:self.inboxAvailable forSegment:3];
    [self show:@"reviewReflection" when:inbox && !candidate enabled:ready && _items.selectedItem.representedObject != nil];
    _buttons[@"accept"].title = inbox ? @"采纳" : @"接受";
    _buttons[@"reject"].title = inbox ? @"忽略" : @"拒绝";
    _heading.stringValue = _current ? [NSString stringWithFormat:@"Persona v%@   ·   自动提交%@",
        _current[@"version"],[_current[@"paused"] boolValue] ? @"已暂停" : @"未暂停"] : @"正在核对当前人格";
    BOOL supports = field && [@[@"expression_style",@"interaction_preference"] containsObject:_selected[@"id"]] &&
        [_reflectionBinding[@"character_id"] isEqual:_target];
    BOOL reflecting = _reflectionField != nil;
    _selectionRow.hidden = _reflectionRow.hidden = !reflecting;
    BOOL growth = supports && !reflecting && [_growth[@"items"] count]>=2;
    [self show:@"growth" when:growth enabled:ready];
    [self show:@"dismissGrowth" when:growth enabled:ready];
    [self show:@"removeReport" when:reflecting enabled:ready && !_plan && !_running && _choices.count];
    [self show:@"reflect" when:supports && !reflecting enabled:ready && !locked && ![_current[@"paused"] boolValue]];
    [self show:@"textUse" when:supports && !reflecting enabled:ready && _current[@"fields"][_selected[@"id"]] != nil];
    _buttons[@"textUse"].title = !_textPlan ? @"文字聊天用途…" : ([_textPlan[@"enabled"] boolValue] ? @"撤销此字段文字用途" : @"允许此字段用于文字聊天");
    [self show:@"receipt" when:(supports || inbox) && !reflecting enabled:ready && self.inboxAvailable];
    [self show:@"cancelIdle" when:_idleKey && inbox && !reflecting enabled:ready && self.inboxAvailable];
    _reports.enabled = ready && !_plan && !_running;
    _quota.enabled = ready && _plan && !_running;
    [self show:@"addReport" when:reflecting enabled:ready && !_plan && !_running && _choices.count<4 && _reports.numberOfItems];
    [self show:@"nextReports" when:reflecting enabled:ready && !_plan && !_running && _reportCursor];
    [self show:@"previewReports" when:reflecting enabled:ready && !_plan && !_running && _choices.count>=2];
    [self show:@"authorizeReports" when:reflecting enabled:ready && _plan && !_running];
    [self show:@"confirmReports" when:reflecting enabled:ready && [_plan[@"authorized"] boolValue] && !_running &&
        [_plan[@"used"] integerValue]<[_plan[@"max_calls"] integerValue]];
    BOOL queueable = reflecting && [_plan[@"thinking_effort"] isEqual:@"low"] && [_growth[@"items"] count] >= 2 &&
        [_growth[@"items"] count] == _choices.count;
    [self show:@"deferReports" when:queueable enabled:_buttons[@"confirmReports"].enabled];
    [self show:@"leaveReports" when:reflecting enabled:YES];
    [self show:@"disableReports" when:reflecting enabled:ready];
    ready = ready && !reflecting;
    _sections.enabled = _filter.enabled = _items.enabled = ready;
    _inputs.hidden = !editable;
    _value.editable = _scene.editable = ready && editable;
    _buttons[@"save"].title = field ? @"保存字段" : @"保存编辑并保留待审";
    _buttons[@"lock"].title = locked ? @"解除字段锁" : @"锁定字段";
    _buttons[@"pause"].title = [_current[@"paused"] boolValue] ? @"恢复演化" : @"暂停演化";
    [self show:@"save" when:editable enabled:ready && !_conflict];
    if (entry) {
        _buttons[@"save"].title = @"保存条目";
        _buttons[@"lock"].title = locked ? @"解锁条目" : @"锁定条目";
    }
    _buttons[@"clear"].title = entry ? (_selected[@"axis"] ? @"撤回此条" : @"回滚此条") : @"清除字段";
    [self show:@"clear" when:field && editable enabled:ready && !_conflict];
    [self show:@"lock" when:field && (entry || editable) enabled:ready];
    [self show:@"evaluate" when:_pane == Memories enabled:ready && _selected];
    [self show:@"sources" when:_sourceNext != nil enabled:ready];
    [self show:@"accept" when:candidate enabled:ready && !locked && _draftKey && !_drafts[_draftKey]];
    [self show:@"reject" when:candidate enabled:ready && (!inbox || !_drafts[_draftKey])];
    [self show:@"rollback" when:_pane == Versions enabled:ready && _selected && ![_selected[@"version"] isEqual:_current[@"version"]]];
    [self show:@"pause" when:_pane == Versions || _pane == Audit enabled:ready];
    [self show:@"first" when:_pane != Fields enabled:ready && _pages[self.paneKey]];
    [self show:@"next" when:_pane != Fields enabled:ready && _next];
    [self show:@"refresh" when:!reflecting enabled:!_pending && !_busy];
    [self show:@"retry" when:_pending != nil enabled:YES];
    [self show:@"rebase" when:_conflict enabled:ready];
    [self show:@"discard" when:_conflict enabled:ready];
}
- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    NSMutableDictionary *body = [fields mutableCopy];
    body[@"owner_id"] = _owner;
    body[@"character_id"] = _target;
    if ([method hasPrefix:@"reflection_"] || [method hasPrefix:@"cognition_"]) [body addEntriesFromDictionary:_reflectionBinding];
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
        if (self->_pane == Fields) [self populate:[r[@"field_schema"] arrayByAddingObjectsFromArray:r[@"entries"] ?: @[]] cursor:nil];
        else [self loadPage:self->_pages[self.paneKey]];
    }];
}
- (void)loadPage:(id)cursor {
    NSMutableDictionary *fields = [@{@"limit":@6} mutableCopy];
    if (cursor) _pages[self.paneKey] = cursor;
    else [_pages removeObjectForKey:self.paneKey];
    if (_pane == ReflectionInbox) {
        [self clearPage];
        if (!self.inboxAvailable) { _detail.string = @"请先在快捷聊天中绑定当前角色的会话。"; return; }
        [self rpc:@"reflection_inbox" fields:@{@"before":cursor ?: @(INT64_MAX)} done:^(NSDictionary *r) {
            if ([self failed:r]) return;
            [self populate:r[@"items"] cursor:r[@"next_cursor"]];
            if (self->_idleKey) {
                [self rpc:@"reflection_receipt" fields:@{@"request_key":self->_idleKey} done:^(NSDictionary *receipt) {
                    if (![receipt[@"status"] isEqual:@"waiting_idle"]) self->_idleKey = nil;
                }];
            }
        }];
        return;
    }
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
        if (_pane == Fields && r[@"pair"]) title = [NSString stringWithFormat:@"%@ · %@ · %@%@",
            label(r[@"field_id"]), r[@"title"], r[@"pair"][@"scene"], [r[@"locked"] boolValue] ? @" · 已锁定" : @""];
        else if (_pane == Fields) title = [NSString stringWithFormat:@"%@ · %@ · %@",label(r[@"field_group"]),label(r[@"id"]),
            writable(r) ? ([r[@"locked"] boolValue] ? @"已锁定" : @"可编辑") : @"只读"];
        else if (_pane == Memories) title = [NSString stringWithFormat:@"角色本人 · v%@ · %@",r[@"version"],r[@"content"]];
        else if (_pane == ReflectionInbox) title = [NSString stringWithFormat:@"%@ · 建议 v%@ · %@",label(r[@"field_id"]),r[@"version"],valueText(r[@"after"])];
        else if (self.candidatePane) title = [NSString stringWithFormat:@"%@ · %@ · %@",label(r[@"field_id"]),label(r[@"status"]),r[@"id"]];
        else if (_pane == Versions) title = [NSString stringWithFormat:@"v%@ · %@",r[@"version"],label(r[@"action"])];
        else title = [NSString stringWithFormat:@"#%@ · %@",r[@"seq"],label(r[@"action"])];
        // addItemWithTitle: coalesces duplicate titles. Each immutable row needs its own item.
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
        item.representedObject = r;
        [_items.menu addItem:item];
        if ([[self rowKey:r] isEqual:_selections[self.paneKey]]) pick = _items.numberOfItems-1;
    }
    if (!pick && (_pane == Fields || _pane == ReflectionInbox) && rows.count) pick = 1;
    [_items selectItemAtIndex:pick];
    NSString *focus = _focusCandidate;
    _focusCandidate = nil;
    if (focus && self.candidatePane && _pane != ReflectionInbox && !pick) {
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
    else if (_pane == ReflectionInbox && !_next) _detail.string = @"当前会话没有待审反思。";
    else _detail.string = rows.count ? @"选择条目查看详情" : _next ? @"本页没有可用条目，请继续下一页" : @"暂无条目";
}
- (void)selectRow:(id)sender {
    [self clearDetail];
    _growth=nil;
    NSDictionary *r = _items.selectedItem.representedObject;
    if (!r) { [_selections removeObjectForKey:self.paneKey]; [self controls]; return; }
    _selections[self.paneKey] = [self rowKey:r];
    if (_pane == Fields) {
        _selected = r;
        id pair = r[@"pair"] ?: _current[@"fields"][r[@"id"]];
        _detail.string = [NSString stringWithFormat:@"%@ · %@\n当前值　%@\n%@ · %@",label(r[@"field_group"]),label(r[@"id"]),
            valueText(pair),writable(r) ? @"允许手动编辑" : @"只读",[r[@"locked"] boolValue] ? @"建议已锁定" : @"未锁定"];
        if (r[@"pair"]) _detail.string = [NSString stringWithFormat:@"%@ · %@ · v%@ · %@\n%@\n支持 %@ 条 · 反例 %@ 条 · %@",
            label(r[@"field_id"]),r[@"target"],r[@"version"],[r[@"state"] isEqual:@"active"] ? @"生效" : @"已撤回",
            valueText(pair),r[@"support"],r[@"contrary"],r[@"candidate_id"]];
        if (r[@"axis"]) {
            NSString *origin = @{@"self":@"栖光自身", @"shared":@"双方互动", @"owner":@"用户设定"}[r[@"origin"]];
            _detail.string = [NSString stringWithFormat:@"%@ · %@ · %@%@\n%@\n支持 %@ 次 · 反例 %@ 次 · 置信度 %.0f%%%@",
                origin,r[@"title"],[r[@"state"] isEqual:@"active"] ? @"已记录" : @"已撤回",
                [r[@"locked"] boolValue] ? @" · 已锁定" : @"",valueText(pair),r[@"support"],r[@"contrary"],
                [r[@"confidence"] doubleValue]*100,[r[@"excluded"] count] ?
                    [@" · 不用于 " stringByAppendingString:[r[@"excluded"] componentsJoinedByString:@"、"]] : @""];
        }
        [self editPair:pair key:r[@"id"]];
        if ([_reflectionBinding[@"continuous_memory"] boolValue] && [_reflectionBinding[@"character_id"] isEqual:_target] &&
            [@[@"expression_style",@"interaction_preference"] containsObject:r[@"id"]]) {
            [self rpc:@"cognition_growth" fields:@{@"field_id":r[@"id"]} done:^(NSDictionary *reply){
                if (![self failed:reply]) self->_growth=reply;
            }];
        }
    } else if (_pane == Memories) {
        [self sources:r after:nil];
    } else if (_pane == ReflectionInbox) {
        _detail.string = [NSString stringWithFormat:@"%@ · 待审反思\n%@\n\n审阅后可采纳或忽略。忽略不会修改当前人格。",
            label(r[@"field_id"]), r[@"reason"] ?: @""];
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
            if ([v[@"reason"] isKindOfClass:NSString.class]) [lines addObject:v[@"reason"]];
            [lines addObject:references(v[@"evidence_refs"])];
            self->_detail.string = [lines componentsJoinedByString:@"\n"];
        }];
    } else {
        NSDictionary *result = r[@"result"];
        _detail.string = [NSString stringWithFormat:@"控制记录 #%@ · %@\n人格 v%@\n%@ %@\n操作者 %@",r[@"seq"],label(r[@"action"]),
            result[@"version"], label(result[@"field_id"]), result[@"locked"] ? ([result[@"locked"] boolValue] ? @"已锁定" : @"已解锁") :
            result[@"paused"] ? ([result[@"paused"] boolValue] ? @"已暂停演化" : @"已恢复演化") : label(result[@"status"]),r[@"created_by"]];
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
- (void)bindReflection:(NSDictionary *)binding {
    if ([_reflectionBinding isEqual:binding]) return;
    [self retireReflection];
    _growth=nil;
    _idleKey = nil;
    _reflectionBinding = [binding copy];
    _textPlan = nil;
    if (_window.visible) { ++_revision; _busy = NO; [self refresh]; }
}
- (NSURL *)reflectionFile {
    return [[_file URLByDeletingLastPathComponent] URLByAppendingPathComponent:
        [NSString stringWithFormat:@"reflection-%@-%@",_target,_reflectionBinding[@"conversation_id"]]];
}
- (void)retireReflection {
    if (_running && _reflectionBinding && _requestKey) {
        NSMutableDictionary *body = [_reflectionBinding mutableCopy];
        body[@"request_key"] = _requestKey;
        dispatch_async(_io, ^{ post(@"reflection_cancel",body); });
    }
    _running = NO;
    _reflectionField = _requestKey = nil;
    _choices = nil;
    _plan = _textPlan = nil;
    _reportCursor = nil;
}
- (void)reportPage:(NSNumber *)after {
    [self rpc:@"reflection_sources" fields:@{@"field_id":_reflectionField,@"after":after} done:^(NSDictionary *r){
        if ([self failed:r]) return;
        [self->_reports removeAllItems];
        for (NSDictionary *report in r[@"items"]) {
            if ([self->_choices containsObject:report]) continue;
            NSString *title = [NSString stringWithFormat:@"v%@ · %@",report[@"memory_version"],report[@"text"]];
            NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
            item.representedObject = report;
            [self->_reports.menu addItem:item];
        }
        self->_reportCursor = r[@"next_cursor"] == NSNull.null ? nil : r[@"next_cursor"];
        self->_notice.stringValue = @"选择 2–4 条不同回合的已审核观察。";
    }];
}
- (NSDictionary *)reportSelection {
    NSMutableArray *refs = [NSMutableArray new];
    for (NSDictionary *r in _choices) [refs addObject:@{@"memory_id":r[@"memory_id"],@"memory_version":r[@"memory_version"],@"evidence_id":r[@"evidence_id"]}];
    return @{@"selection":refs,@"field_id":_reflectionField,@"request_key":_requestKey,@"renderer_pid":@(NSProcessInfo.processInfo.processIdentifier)};
}
- (void)previewReports {
    [self rpc:@"reflection_preview" fields:[self reportSelection] done:^(NSDictionary *r){
        if ([self failed:r]) return;
        self->_plan = r;
        self->_detail.string = [NSString stringWithFormat:@"固定指令\n%@\n\n实际发送内容\n%@\n\n%@ · %@\n%@\n凭据 %@ / %@ · 代次 %@\n已用 %@ 次，累计 %@ 次，最多 %@ 输出 tokens",
            r[@"instruction"],r[@"text"],r[@"provider"],r[@"model"],r[@"messages_url"],r[@"credential_target"][@"credential_ref"],
            r[@"credential_source"],r[@"credential_generation"],r[@"used"],r[@"max_calls"],r[@"max_tokens"]];
        self->_notice.stringValue = [r[@"thinking_effort"] isEqual:@"low"] && [self->_growth[@"items"] count] >= 2 ?
            @"空闲反思将立即占用一次额度，最多等待 15 分钟。结果需手动审阅。" : @"请逐项核对本次反思内容。";
    }];
}
- (void)reflectionReceipt:(NSDictionary *)r {
    if ([self failed:r]) { _running = NO; return; }
    _idleKey = [r[@"status"] isEqual:@"waiting_idle"] ? [r[@"request_key"] copy] : nil;
    if (_idleKey) {
        _running = NO;
        [self retireReflection];
        [self setPane:ReflectionInbox];
        _notice.stringValue = @"已排队。请关闭快捷聊天，保持桌宠可见。稍后回到本会话的「反思待审」查看。";
        [self refresh];
        return;
    }
    if ([r[@"status"] isEqual:@"admitted"]) {
        self->_notice.stringValue = @"已准入，等待原请求回执…";
        NSUInteger rev = _revision;
        NSString *key = _requestKey;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,400*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
            if (self->_revision==rev && self->_window.visible && [key isEqual:self->_requestKey] && !self->_busy)
                [self rpc:@"reflection_receipt" fields:@{@"request_key":key} done:^(NSDictionary *reply){ [self reflectionReceipt:reply]; }];
        });
        return;
    }
    _running = NO;
    [self retireReflection];
    _notice.stringValue = [NSString stringWithFormat:@"原反思请求 · %@ · %@",label(r[@"status"]),r[@"sent_at"]==NSNull.null ? @"未出站" : @"已出站"];
    if ([r[@"candidate_id"] isKindOfClass:NSString.class]) {
        [self setPane:Candidates];
        _focusCandidate = r[@"candidate_id"];
        _selections[self.paneKey] = _focusCandidate;
        [_pages removeObjectForKey:self.paneKey];
        [self refresh];
    }
}
- (void)showSelectedReports {
    NSMutableString *text=[[NSString stringWithFormat:@"%@ · 当前值 %@",label(_reflectionField),valueText(_current[@"fields"][_reflectionField])] mutableCopy];
    for (NSDictionary *r in _choices) [text appendFormat:@"\n\n记忆 %@ v%@ · 来源 %@\n原文 %@\n审核后 %@",r[@"memory_id"],r[@"memory_version"],r[@"source_event_id"],r[@"quote"],r[@"text"]];
    _detail.string=text;
}

- (BOOL)reflectionAction:(NSString *)key {
    if ([key isEqual:@"reviewReflection"]) {
        NSDictionary *item = _items.selectedItem.representedObject;
        if (!self.inboxAvailable || !item || _pane != ReflectionInbox) return YES;
        [self rpc:@"persona_inspect" fields:@{@"candidate_id":item[@"id"]} done:^(NSDictionary *r) {
            if ([self failed:r] || ![r[@"id"] isEqual:item[@"id"]] || ![r[@"version"] isEqual:item[@"version"]] ||
                    ![r[@"status"] isEqual:@"pending"] || ![r[@"evidence_state"] isEqual:@"valid"]) {
                self->_notice.stringValue = @"建议或依据已变化，已刷新待审列表。";
                [self refresh];
                return;
            }
            [self displayCandidate:r];
            if (self->_drafts[r[@"id"]]) self->_notice.stringValue = @"有未保存的编辑，请先在成长建议中处理草稿。";
        }];
    } else if ([key isEqual:@"growth"] || [key isEqual:@"dismissGrowth"]) {
        NSString *field=_selected[@"id"];
        if (!_growth[@"signature"]) return YES;
        BOOL dismiss=[key isEqual:@"dismissGrowth"];
        NSDictionary *fields=dismiss ? @{@"field_id":field,@"signature":_growth[@"signature"]} : @{@"field_id":field};
        [self rpc:dismiss ? @"cognition_dismiss" : @"cognition_growth" fields:fields done:^(NSDictionary *r){
            if ([self failed:r]) return;
            if (dismiss || ![r[@"signature"] isEqual:self->_growth[@"signature"]]) { [self refresh]; return; }
            self->_reflectionField=field;
            self->_requestKey=NSUUID.UUID.UUIDString;
            self->_choices=[r[@"items"] mutableCopy];
            [self showSelectedReports];
            [self reportPage:@0];
        }];
    } else if ([key isEqual:@"removeReport"]) {
        [_choices removeLastObject]; [self showSelectedReports]; [self reportPage:@0];
    } else if ([key isEqual:@"reflect"]) {
        _reflectionField = _selected[@"id"]; _choices = [NSMutableArray new]; _requestKey = NSUUID.UUID.UUIDString;
        _detail.string = [NSString stringWithFormat:@"%@ · 当前值 %@",label(_reflectionField),valueText(_current[@"fields"][_reflectionField])];
        [self reportPage:@0];
    } else if ([key isEqual:@"nextReports"]) [self reportPage:_reportCursor];
    else if ([key isEqual:@"addReport"]) {
        NSDictionary *r = _reports.selectedItem.representedObject;
        if (!r || [_choices containsObject:r]) return YES;
        [_choices addObject:r];
        _detail.string = [_detail.string stringByAppendingFormat:@"\n\n%@ · 记忆 %@ v%@\n来源 %@ · 会话 %@\nOwner 原文 %@\n%@ %@",
            @(_choices.count),r[@"memory_id"],r[@"memory_version"],r[@"source_event_id"],r[@"conversation_id"],r[@"quote"],
            [r[@"owner_edited"] boolValue] ? @"Owner 编辑后确认" : @"审核确认",r[@"text"]];
        [_reports removeItemAtIndex:_reports.indexOfSelectedItem]; [self controls];
    } else if ([key isEqual:@"previewReports"]) [self previewReports];
    else if ([key isEqual:@"authorizeReports"] || [key isEqual:@"confirmReports"] || [key isEqual:@"deferReports"]) {
        NSMutableDictionary *fields = [[self reportSelection] mutableCopy];
        if ([key isEqual:@"authorizeReports"]) {
            fields[@"review"] = _plan[@"review"]; fields[@"max_calls"] = @(_quota.indexOfSelectedItem+1);
            [self rpc:@"reflection_authorize" fields:fields done:^(NSDictionary *r){ if (![self failed:r]) [self previewReports]; }];
        } else {
            [self persist];
            if (![_requestKey writeToURL:[self reflectionFile] atomically:YES encoding:NSUTF8StringEncoding error:nil]) {
                _notice.stringValue = @"无法保存反思请求键"; return YES;
            }
            fields[@"preview"] = _plan[@"preview"]; _running = YES;
            [self rpc:([key isEqual:@"deferReports"] ? @"reflection_defer" : @"reflection_confirm") fields:fields done:^(NSDictionary *r){ [self reflectionReceipt:r]; }];
        }
    } else if ([key isEqual:@"receipt"] || [key isEqual:@"cancelIdle"]) {
        _requestKey = [key isEqual:@"cancelIdle"] ? _idleKey : [NSString stringWithContentsOfURL:[self reflectionFile] encoding:NSUTF8StringEncoding error:nil];
        if (_requestKey.length) [self rpc:([key isEqual:@"cancelIdle"] ? @"reflection_cancel" : @"reflection_receipt") fields:@{@"request_key":_requestKey} done:^(NSDictionary *r){ [self reflectionReceipt:r]; }];
        else _notice.stringValue = @"当前会话没有已确认的反思请求";
    } else if ([key isEqual:@"leaveReports"]) { [self retireReflection]; [self refresh]; }
    else if ([key isEqual:@"disableReports"]) {
        [self rpc:@"reflection_disable" fields:@{} done:^(NSDictionary *r){ if (![self failed:r]) { self->_idleKey = nil; [self retireReflection]; [self refresh]; } }];
    } else if ([key isEqual:@"textUse"]) {
        NSMutableDictionary *fields = [@{@"field_id":_selected[@"id"]} mutableCopy];
        BOOL confirm = _textPlan != nil;
        if (confirm) { fields[@"review"] = _textPlan[@"review"]; fields[@"allow"] = @(![_textPlan[@"enabled"] boolValue]); }
        [self rpc:confirm ? @"reflection_text_set" : @"reflection_text_review" fields:fields done:^(NSDictionary *r){
            self->_textPlan = nil;
            if ([self failed:r]) return;
            if (confirm) self->_notice.stringValue = [r[@"enabled"] boolValue] ? @"已授权当前字段用于文字聊天" : @"已撤销文字聊天用途";
            else { self->_textPlan = r; self->_detail.string = [NSString stringWithFormat:@"普通文字聊天 · 人格来源 v%@\n%@\n%@ · %@",
                r[@"origin_version"],valueText(r[@"value"]),r[@"messages_url"],r[@"model"]]; }
        }];
    } else return NO;
    return YES;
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
    if ([self reflectionAction:key]) return;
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
        BOOL entry = _pane == Fields && _selected[@"pair"];
        if (_pane == Fields) change[entry ? @"entry_id" : @"field_id"] = _selected[@"id"];
        if (self.candidatePane) {
            change[@"candidate_id"] = _selected[@"id"];
            change[@"expected_candidate_version"] = _selected[@"version"];
        }
        if ([key isEqual:@"save"]) change[@"value"] = @{@"value":_value.stringValue,@"scene":_scene.stringValue};
        if ([key isEqual:@"clear"]) {
            if (entry) change[@"action"] = @"rollback";
            else change[@"value"] = NSNull.null;
        }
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
            [self->_drafts removeObjectForKey:candidate ?: change[@"entry_id"] ?: change[@"field_id"]];
        self->_notice.stringValue = error ? label(error) : r[@"status"] ? label(r[@"status"]) : @"Core 已确认";
        if (candidate && !error) {
            for (NSNumber *p in @[@(Candidates),@(AllCandidates)])
                [self->_selections removeObjectForKey:p.stringValue];
        }
        if (candidate && self->_pane == ReflectionInbox) {
            [self->_selections removeObjectForKey:self.paneKey];
            [self->_pages removeObjectForKey:self.paneKey];
            if (!error) self->_notice.stringValue = [change[@"action"] isEqual:@"accept"] ? @"已采纳反思建议" : @"已忽略，当前人格未改变";
            [self persist];
            [self refresh];
            return;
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
    [self retireReflection];
    ++_revision;
    _busy = NO;
    [self refresh];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)c {
    NSString *key = c[@"persona"];
    if ([key isEqual:@"quota"] && _quota.enabled) [_quota selectItemAtIndex:[c[@"index"] integerValue]];
    if ([key isEqual:@"measure"] && _window.visible && [c[@"screen"] unsignedIntegerValue]<NSScreen.screens.count) {
        NSRect area = NSScreen.screens[[c[@"screen"] unsignedIntegerValue]].visibleFrame;
        [_window setFrameOrigin:NSMakePoint(NSMinX(area)+12,NSMidY(area)-NSHeight(_window.frame)/2)];
        _window.level = NSFloatingWindowLevel+1;
        [_window makeKeyAndOrderFront:nil];
    }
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
