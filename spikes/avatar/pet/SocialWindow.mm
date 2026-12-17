#import "SocialWindow.h"
#import "../apple/Spike.h"

static NSArray *dimensions() { return @[@"familiarity",@"trust",@"intimacy"]; }
static NSArray *sections() { return @[@"memories",@"candidates",@"audit",@"sources"]; }
static NSString *label(id value) {
    if (![value isKindOfClass:NSString.class]) return @"未知";
    NSDictionary *labels = @{@"shared_coordination":@"有过协作分工", @"observed_followthrough":@"有过履约经历",
        @"voluntary_sharing":@"自愿分享过回忆", @"engaged":@"投入", @"settled":@"平静", @"unknown":@"未知",
        @"pending":@"待审核", @"stale":@"原版本已变化", @"stopped":@"已停止使用", @"expired":@"已过期",
        @"invalid":@"来源已失效", @"reject":@"已拒绝", @"accept":@"已接受", @"correct":@"已纠正", @"stop":@"已停用",
        @"rejected":@"已拒绝", @"accepted":@"已接受", @"insufficient_evidence":@"独立且未消费的回合不足",
        @"no_signal":@"这条记录没有适用的明确陈述", @"evidence_unavailable":@"来源已失效",
        @"version_conflict":@"版本已变化，请核对后重新操作", @"invalid_cursor":@"列表已变化，请回到首页",
        @"invalid_request":@"请求无法处理，请核对 Core 版本", @"unavailable":@"无法连接本机 Core"};
    return labels[value] ?: value;
}
static NSString *dateText(id value) {
    if (![value isKindOfClass:NSNumber.class]) return @"—";
    return [NSDateFormatter localizedStringFromDate:[NSDate dateWithTimeIntervalSince1970:[value doubleValue]/1000]
        dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterMediumStyle];
}
static NSString *refText(NSDictionary *r) {
    return [NSString stringWithFormat:@"记忆 %@ v%@\n来源 %@ · %@\n会话 %@ · 回合 %@",
        r[@"memory_id"] ?: @"", r[@"memory_version"] ?: @"",r[@"source_event_id"],dateText(r[@"occurred_at"]),
        r[@"conversation_id"],r[@"turn_id"]];
}

@implementation SocialWindow {
    NSWindow *_window;
    NSSegmentedControl *_domains, *_lists;
    NSPopUpButton *_items, *_dim;
    NSTextField *_summary, *_notice;
    NSTextView *_detail;
    NSMutableDictionary<NSString *,NSButton *> *_buttons;
    dispatch_queue_t _io;
    NSDictionary *_scope, *_status, *_source;
    NSURL *_journal;
    NSTimer *_expiry;
    id _cursor, _next;
    NSUInteger _epoch;
    BOOL _busy, _blocked, _checking;
    double _nextCheck;
}
- (BOOL)relationship { return _domains.selectedSegment == 0; }
- (NSString *)domain { return self.relationship ? @"relationship" : @"emotion"; }
- (NSString *)purpose { return self.relationship ? @"wording" : @"expression"; }
- (NSButton *)button:(NSString *)key title:(NSString *)title {
    NSButton *b = [NSButton buttonWithTitle:title target:self action:@selector(clicked:)];
    b.identifier = key;
    _buttons[key] = b;
    return b;
}
- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.social-review", DISPATCH_QUEUE_SERIAL);
    _buttons = [NSMutableDictionary new];
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,670,530) styleMask:NSWindowStyleMaskTitled |
        NSWindowStyleMaskClosable | NSWindowStyleMaskResizable backing:NSBackingStoreBuffered defer:NO];
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    [_window center];
    _domains = [NSSegmentedControl segmentedControlWithLabels:@[@"与 Owner 的关系",@"角色自身情绪"]
        trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(domainChanged:)];
    _lists = [NSSegmentedControl segmentedControlWithLabels:@[@"已审核记忆",@"待审变化",@"审核记录",@"精确来源"]
        trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(sectionChanged:)];
    _summary = [NSTextField wrappingLabelWithString:@""];
    _summary.selectable = YES;
    _items = [NSPopUpButton new]; _items.target = self; _items.action = @selector(select:);
    [_items setAccessibilityLabel:@"本页记录"];
    _dim = [NSPopUpButton new]; [_dim addItemsWithTitles:@[@"熟悉",@"信任",@"自愿分享"]];
    _dim.target = self; _dim.action = @selector(select:);
    [_dim setAccessibilityLabel:@"关系维度"];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _detail = [NSTextView new]; _detail.editable = NO;
    NSScrollView *scroll = [NSScrollView new]; scroll.documentView = _detail; scroll.hasVerticalScroller = YES;
    _detail.autoresizingMask = NSViewWidthSizable;
    NSStackView *nav = [NSStackView stackViewWithViews:@[_items,[self button:@"first" title:@"首页"],
        [self button:@"next" title:@"下一页"],[self button:@"refresh" title:@"重新读取"]]];
    NSStackView *review = [NSStackView stackViewWithViews:@[_dim,[self button:@"evaluate" title:@"允许评估所选记忆"],
        [self button:@"accept" title:@"接受"],[self button:@"reject" title:@"拒绝"],[self button:@"sources" title:@"查看来源"]]];
    NSStackView *use = [NSStackView stackViewWithViews:@[[self button:@"correct" title:@"纠正所选维度"],
        [self button:@"stop" title:@"停止使用当前情绪"],[self button:@"use" title:@"启用本机联动"]]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[_domains,_summary,_lists,nav,scroll,review,use,_notice]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical; stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 10; stack.translatesAutoresizingMaskIntoConstraints = NO;
    [_window.contentView addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:_window.contentView.leadingAnchor constant:16],
        [stack.trailingAnchor constraintEqualToAnchor:_window.contentView.trailingAnchor constant:-16],
        [stack.topAnchor constraintEqualToAnchor:_window.contentView.topAnchor constant:16],
        [stack.bottomAnchor constraintEqualToAnchor:_window.contentView.bottomAnchor constant:-16],
        [scroll.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_summary.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_items.widthAnchor constraintLessThanOrEqualToConstant:340]]];
    _window.minSize = NSMakeSize(640,480);
}
- (void)openForOwner:(NSString *)owner character:(NSString *)character name:(NSString *)name {
    if (!owner || !character) return;
    if (!_window) [self build];
    _scope = @{@"owner_id":owner, @"character_id":character};
    NSString *prefs = [NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"];
    NSString *file = [NSString stringWithFormat:@"social-%@-%@.plist",owner,character];
    _journal = prefs.isAbsolutePath ? [[[NSURL fileURLWithPath:prefs] URLByDeletingLastPathComponent] URLByAppendingPathComponent:file] : nil;
    _domains.selectedSegment = _lists.selectedSegment = 0;
    _window.title = [NSString stringWithFormat:@"关系与情绪 · %@ · %@",name,character];
    [_window makeKeyAndOrderFront:nil];
    [self invalidate];
}
- (void)clear {
    [_expiry invalidate]; _expiry = nil;
    [_items removeAllItems]; _summary.stringValue = _detail.string = @"";
    _next = _status = nil;
}
- (void)windowWillClose:(NSNotification *)note { ++_epoch; _scope = nil; _source = nil; [self clear]; }
- (BOOL)visible { return _window.visible; }
- (void)close { [_window close]; }
- (void)follow {
    if (!_window.visible || !_scope || _busy || _checking || !_status || nowMs() < _nextCheck) return;
    _nextCheck = nowMs() + 4000;
    _checking = YES;
    NSUInteger epoch = _epoch;
    NSDictionary *scope = _scope;
    dispatch_async(_io, ^{
        NSDictionary *reply = post(@"social_revision",scope);
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_checking = NO;
            if (epoch == self->_epoch && ![reply[@"stamp"] isEqual:self->_status[@"stamp"]])
                [self invalidate];
        });
    });
}
- (void)invalidate {
    if (!_window.visible) return;
    _cursor = _source = nil;
    if (_lists.selectedSegment == 3) _lists.selectedSegment = 0;
    [self load:nil];
}
- (void)domainChanged:(id)sender { _lists.selectedSegment = 0; [self invalidate]; }
- (void)sectionChanged:(id)sender { _cursor = nil; [self load:nil]; }
- (void)controls {
    BOOL ready = !_busy && _status != nil;
    NSDictionary *row = _items.selectedItem.representedObject;
    for (NSButton *b in _buttons.allValues) b.enabled = ready && !_blocked;
    _domains.enabled = _lists.enabled = _items.enabled = !_busy;
    _dim.hidden = !self.relationship;
    _dim.enabled = !_busy;
    _buttons[@"correct"].hidden = !self.relationship;
    _buttons[@"stop"].hidden = self.relationship;
    _buttons[@"correct"].enabled = ready && !_blocked && _status[@"relationship"][@"state"][dimensions()[_dim.indexOfSelectedItem]] != nil;
    _buttons[@"stop"].enabled = ready && !_blocked && [_status[@"emotion"][@"validity"] isEqual:@"current"];
    _buttons[@"refresh"].enabled = !_busy;
    _buttons[@"first"].enabled = !_busy;
    _buttons[@"next"].enabled = ready && _next && _next != NSNull.null;
    _buttons[@"sources"].enabled = ready && row && _lists.selectedSegment == 0;
    [_lists setEnabled:_source != nil forSegment:3];
    _buttons[@"evaluate"].enabled = ready && !_blocked && row && _lists.selectedSegment == 0;
    _buttons[@"accept"].enabled = _buttons[@"reject"].enabled = ready && !_blocked && _lists.selectedSegment == 1 && [row[@"status"] isEqual:@"pending"];
    BOOL on = [_status[@"settings"][self.purpose][@"enabled"] boolValue];
    _buttons[@"use"].title = [NSString stringWithFormat:@"%@%@",on ? @"关闭" : @"启用",self.relationship ? @"关系措辞联动" : @"情绪表情联动"];
}
- (void)load:(NSString *)notice {
    NSUInteger epoch = ++_epoch;
    NSDictionary *scope = _scope, *target = _source;
    NSURL *journal = _journal;
    NSString *domain = self.domain, *kind = sections()[_lists.selectedSegment];
    id cursor = _cursor ?: NSNull.null;
    [self clear]; _busy = YES; _notice.stringValue = @"正在读取…"; [self controls];
    dispatch_async(_io, ^{
        NSString *message = notice;
        BOOL blocked = NO;
        NSDictionary *pending = journal ? [NSDictionary dictionaryWithContentsOfURL:journal error:nil] : nil;
        if (pending) {
            NSMutableDictionary *lookup = [scope mutableCopy]; lookup[@"request_key"] = pending[@"request_key"];
            NSDictionary *r = post(@"social_receipt",lookup);
            if (r[@"action"] || r[@"status"] || [r[@"error"] isEqual:@"not_found"]) {
                [NSFileManager.defaultManager removeItemAtURL:journal error:nil];
                message = r[@"error"] ? @"原操作未提交，请核对后重新操作。" : @"已核对原操作回执。";
            } else { blocked = YES; message = @"原操作结果待核对，请重新读取。"; }
        }
        NSDictionary *status = post(@"social_status", scope);
        NSDictionary *page = nil;
        if ([status[@"character_id"] isEqual:scope[@"character_id"]] && [status[@"owner_id"] isEqual:scope[@"owner_id"]]) {
            NSMutableDictionary *req = [scope mutableCopy];
            [req addEntriesFromDictionary:@{@"domain":domain, @"list":kind, @"cursor":cursor, @"limit":@8,
                @"target":[kind isEqual:@"sources"] && target ? target : (id)NSNull.null, @"permission_version":status[@"permission_version"]}];
            page = post(@"social_page", req);
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (epoch != self->_epoch || !self->_window.visible) return;
            self->_busy = NO; self->_blocked = blocked;
            if (![page[@"items"] isKindOfClass:NSArray.class]) {
                self->_notice.stringValue = label(page[@"error"] ?: status[@"error"] ?: @"unavailable");
                [self controls]; return;
            }
            self->_status = status; self->_next = page[@"next_cursor"];
            [self showStatus];
            for (NSDictionary *r in page[@"items"]) {
                NSString *title = r[@"content"] ?: r[@"source_event_id"];
                if (!title && [r[@"reason"] isKindOfClass:NSString.class]) title = r[@"reason"];
                if (!title) title = label(r[@"action"] ?: r[@"status"]);
                NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:nil keyEquivalent:@""];
                item.representedObject = r; [self->_items.menu addItem:item];
            }
            self->_notice.stringValue = message ?: (self->_items.numberOfItems ? @"" : @"本页没有记录。");
            [self select:nil];
        });
    });
}
- (void)showStatus {
    NSDictionary *rel = _status[@"relationship"], *emotion = _status[@"emotion"];
    NSMutableArray *tags = [NSMutableArray new];
    for (NSString *dim in dimensions()) [tags addObject:label(rel[@"state"][dim][@"state"])];
    NSString *why = label(emotion[@"validity"]);
    if ([emotion[@"validity"] isEqual:@"current"]) why = @"角色短期模拟";
    if ([emotion[@"validity"] isEqual:@"unknown"])
        why = [emotion[@"version"] integerValue] ? @"当前未启用原情绪策略" : @"尚无已接受的共同经历评估";
    _summary.stringValue = [NSString stringWithFormat:@"熟悉 / 信任 / 自愿分享（v%@）  %@\n标签仅限已确认经历。其他互动仍需单独同意。\n角色情绪（v%@）  %@ · %@ · 有效至 %@",
        rel[@"version"],[tags componentsJoinedByString:@" / "], emotion[@"version"], label(emotion[@"state"]),
        why,dateText(emotion[@"valid_until"])];
    NSTimeInterval until = [emotion[@"valid_until"] isKindOfClass:NSNumber.class] ? [emotion[@"valid_until"] doubleValue]/1000 : 0;
    if (until && [emotion[@"validity"] isEqual:@"current"]) {
        __weak SocialWindow *weak = self;
        _expiry = [NSTimer scheduledTimerWithTimeInterval:MAX(0.01,until-NSDate.date.timeIntervalSince1970)
            repeats:NO block:^(NSTimer *timer){ [weak invalidate]; }];
    }
}
- (void)select:(id)sender {
    NSDictionary *r = _items.selectedItem.representedObject;
    NSMutableArray *lines = [NSMutableArray new];
    if (_lists.selectedSegment == 0) {
        [lines addObject:self.relationship ? @"可识别的记录示例：“我们一起核对了分工，也都完成了约定的任务。” 需有两条来自不同已完成回合的适用记录，经记忆审核后方可评估。" :
            @"可识别的记录示例：“我们一起完成了阅读计划。” 情绪模拟从用户陈述的记录发生时起保持 30 分钟。"];
        if (r) [lines addObject:[NSString stringWithFormat:@"%@\n记忆 %@ v%@",r[@"content"],r[@"id"],r[@"version"]]];
    } else if (_lists.selectedSegment == 1 && r) {
        [lines addObject:[NSString stringWithFormat:@"%@ · 基线 v%@ → %@\n%@ · %@",label(r[@"status"]),r[@"base_version"],
            label(r[@"suggestion"] ?: r[@"signal"]),r[@"reason"] ?: @"",r[@"rules_version"]]];
        for (NSDictionary *ref in r[@"evidence_refs"]) [lines addObject:refText(ref)];
    } else if (_lists.selectedSegment == 2 && r) {
        [lines addObject:[NSString stringWithFormat:@"%@ · v%@ · %@\n审核人 %@ · 候选 %@", label(r[@"action"]),
            r[@"result"][@"version"],dateText(r[@"created_at"]),r[@"actor_id"],r[@"candidate_id"] ?: @"—"]];
        if ([r[@"reason"] isKindOfClass:NSString.class]) [lines addObject:r[@"reason"]];
        for (NSDictionary *ref in r[@"evidence_refs"]) [lines addObject:refText(ref)];
    } else if (r) {
        if ([r[@"source_excerpt"] isKindOfClass:NSString.class])
            [lines addObject:[@"用户当时的陈述：" stringByAppendingString:r[@"source_excerpt"]]];
        [lines addObject:refText(@{@"memory_id":_source[@"id"], @"memory_version":_source[@"version"],
            @"source_event_id":r[@"source_event_id"], @"occurred_at":r[@"occurred_at"],
            @"conversation_id":r[@"conversation_id"], @"turn_id":r[@"turn_id"]})];
    }
    if (!self.relationship) for (NSDictionary *ref in _status[@"emotion"][@"evidence_refs"]) [lines addObject:refText(ref)];
    _detail.string = [lines componentsJoinedByString:@"\n\n"];
    [self controls];
}
- (void)clicked:(NSButton *)button {
    NSString *action = button.identifier;
    if (!button.enabled || _busy) return;
    NSDictionary *r = _items.selectedItem.representedObject;
    if ([action isEqual:@"sources"]) {
        _source = @{@"id":r[@"id"], @"version":r[@"version"]};
        _lists.selectedSegment = 3; _cursor = nil; [self load:nil]; return;
    }
    if ([action isEqual:@"refresh"] || [action isEqual:@"first"] || [action isEqual:@"next"]) {
        if ([action isEqual:@"first"]) _cursor = nil;
        if ([action isEqual:@"next"]) _cursor = _next;
        [self load:nil]; return;
    }
    NSDictionary *setting = _status[@"settings"][self.purpose];
    NSMutableDictionary *change = [@{@"action":action, @"expected_version":_status[self.domain][@"version"]} mutableCopy];
    if ([action isEqual:@"use"]) {
        change[@"expected_version"] = setting[@"version"]; change[@"enabled"] = @(![setting[@"enabled"] boolValue]);
    } else if ([action isEqual:@"accept"] || [action isEqual:@"reject"]) change[@"candidate_id"] = r[@"id"];
    else {
        if (self.relationship) change[@"dimension"] = dimensions()[_dim.indexOfSelectedItem];
        if ([action isEqual:@"evaluate"]) {
            change[@"allow"] = @YES; change[@"memory_id"] = r[@"id"]; change[@"memory_version"] = r[@"version"];
        }
    }
    NSUInteger epoch = ++_epoch;
    NSURL *journal = _journal;
    NSMutableDictionary *req = [_scope mutableCopy];
    [req addEntriesFromDictionary:@{@"request_key":NSUUID.UUID.UUIDString, @"domain":self.domain,
        @"permission_version":_status[@"permission_version"], @"change":change}];
    _busy = YES; [self controls];
    dispatch_async(_io, ^{
        NSString *notice = @"无法记录原操作，请重新读取。";
        if (journal && ![NSFileManager.defaultManager fileExistsAtPath:journal.path] &&
            [@{@"request_key":req[@"request_key"]} writeToURL:journal error:nil]) {
            NSDictionary *reply = post(@"social_apply",req);
            BOOL done = reply[@"version"] || reply[@"status"];
            NSString *error = reply[@"error"];
            if (done || [@[@"version_conflict",@"review_closed",@"stale_owner",@"archived",@"evidence_unavailable",
                           @"id_conflict",@"not_found",@"expired",@"invalid_request"] containsObject:error ?: @""]) {
                [NSFileManager.defaultManager removeItemAtURL:journal error:nil];
                notice = done ? (reply[@"status"] ? label(reply[@"status"]) : @"操作已记录。") : label(error);
            } else notice = @"结果待核对。";
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (epoch != self->_epoch) return;
            if ([action isEqual:@"evaluate"]) self->_lists.selectedSegment = 1;
            self->_cursor = nil; [self load:notice];
        });
    });
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)c {
    if (!_window.visible) return @{@"visible":@NO};
    NSString *op = c[@"social"];
    if (!_busy && [op isEqual:@"domain"]) { _domains.selectedSegment = [c[@"index"] integerValue]; [self domainChanged:nil]; }
    else if (!_busy && [op isEqual:@"list"]) { _lists.selectedSegment = [c[@"index"] integerValue]; [self sectionChanged:nil]; }
    else if (!_busy && [op isEqual:@"item"]) { [_items selectItemAtIndex:[c[@"index"] integerValue]]; [self select:nil]; }
    else if ([op isEqual:@"close"]) [self close];
    else if (op && _buttons[op].enabled) [_buttons[op] performClick:nil];
    return @{@"visible":@(_window.visible), @"busy":@(_busy), @"notice":_notice.stringValue,
        @"summary":_summary.stringValue, @"detail":_detail.string, @"count":@(_items.numberOfItems),
        @"items":[_items.itemArray valueForKey:@"representedObject"], @"state":_status ?: @{}, @"list":@(_lists.selectedSegment)};
}
#endif
@end
