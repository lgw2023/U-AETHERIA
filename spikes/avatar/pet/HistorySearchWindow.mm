#import "HistorySearchWindow.h"
#import "../apple/Spike.h"

static NSWindow *searchWindow(NSString *title, NSSize size) {
    NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,size.width,size.height)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskResizable|NSWindowStyleMaskClosable
        backing:NSBackingStoreBuffered defer:NO];
    window.title = title;
    window.releasedWhenClosed = NO;
    window.minSize = size;
    [window center];
    return window;
}

static void layout(NSWindow *window, NSArray *views) {
    NSStackView *stack = [NSStackView stackViewWithViews:views];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 10;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-14],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14]]];
    for (NSView *view in views)
        if ([view isKindOfClass:NSScrollView.class] || [view isKindOfClass:NSTextField.class])
            [view.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active = YES;
}

@implementation HistorySearchWindow {
    NSWindow *_results, *_preview;
    NSTextField *_query, *_status, *_caption;
    NSPopUpButton *_scopeChoice, *_speaker;
    NSTableView *_table;
    NSScrollView *_resultScroll;
    NSTextView *_text;
    NSButton *_go, *_more, *_view, *_older, *_newer, *_chat, *_back;
    NSDictionary *_scope, *_card, *_cursor, *_page, *_target, *_criteria;
    NSArray *_items;
    BOOL _active, _busy, _expired;
    NSUInteger _generation;
    dispatch_queue_t _queue;
#ifdef PET_INSTRUMENTATION
    NSUInteger _searches, _locates;
#endif
}

- (NSButton *)button:(NSString *)label action:(SEL)selector {
    return [NSButton buttonWithTitle:label target:self action:selector];
}

- (void)build {
    _queue = dispatch_queue_create("org.uaetheria.history.search", DISPATCH_QUEUE_SERIAL);
    _results = searchWindow(@"搜索历史", NSMakeSize(580,370));
    _preview = searchWindow(@"聊天原文 · 只读", NSMakeSize(560,330));
    _results.delegate = _preview.delegate = self;
    _query = [NSTextField textFieldWithString:@""];
    _query.placeholderString = @"输入正文关键词";
    _query.delegate = self;
    _query.target = self;
    _query.action = @selector(search:);
    _query.cell.sendsActionOnEndEditing = NO;
    _scopeChoice = [NSPopUpButton new];
    [_scopeChoice addItemsWithTitles:@[@"当前角色的全部会话（含已归档）", @"管理窗选中的会话"]];
    _scopeChoice.autoenablesItems = NO;
    _speaker = [NSPopUpButton new];
    [_speaker addItemsWithTitles:@[@"全部发言人", @"我", @"角色"]];
    for (NSPopUpButton *choice in @[_scopeChoice,_speaker]) {
        choice.target = self;
        choice.action = @selector(criteriaChanged:);
    }
    _go = [self button:@"搜索 / 刷新" action:@selector(search:)];
    _more = [self button:@"继续查找更早记录" action:@selector(search:)];
    _view = [self button:@"查看原文" action:@selector(original:)];
    _status = [NSTextField labelWithString:@""];
    _table = [NSTableView new];
    [_table addTableColumn:[[NSTableColumn alloc] initWithIdentifier:@"message"]];
    _table.columnAutoresizingStyle = NSTableViewUniformColumnAutoresizingStyle;
    _table.headerView = nil;
    _table.rowHeight = 48;
    _table.delegate = self;
    _table.dataSource = self;
    _table.target = self;
    _table.doubleAction = @selector(original:);
    _resultScroll = [NSScrollView new];
    _resultScroll.hasVerticalScroller = YES;
    _resultScroll.documentView = _table;
    layout(_results,@[[NSStackView stackViewWithViews:@[_scopeChoice,_speaker]],_query,
        [NSStackView stackViewWithViews:@[_go,_more,_view]],_status,_resultScroll]);
    _caption = [NSTextField labelWithString:@""];
    NSScrollView *scroll = [NSTextView scrollableTextView];
    _text = (NSTextView *)scroll.documentView;
    _text.editable = NO;
    _text.font = [NSFont systemFontOfSize:14];
    _older = [self button:@"更早消息" action:@selector(original:)];
    _newer = [self button:@"较新消息" action:@selector(original:)];
    _back = [self button:@"返回结果" action:@selector(back:)];
    _chat = [self button:@"在快捷聊天中定位" action:@selector(chat:)];
    layout(_preview,@[_caption,scroll,[NSStackView stackViewWithViews:@[_older,_newer,_back,_chat]]]);
}

- (NSInteger)numberOfRowsInTableView:(NSTableView *)table { return _items.count; }

- (NSView *)tableView:(NSTableView *)table viewForTableColumn:(NSTableColumn *)column row:(NSInteger)i {
    NSDictionary *r = _items[i];
    NSString *title = [r[@"title"] isKindOfClass:NSString.class] ? r[@"title"] : @"会话";
    NSString *time = @"时间未知";
    if ([r[@"occurred_at"] isKindOfClass:NSNumber.class]) {
        NSDate *date = [NSDate dateWithTimeIntervalSince1970:[r[@"occurred_at"] doubleValue]/1000];
        time = [NSDateFormatter localizedStringFromDate:date dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle];
    }
    NSString *summary = [r[@"summary"] stringByReplacingOccurrencesOfString:@"\n" withString:@" "];
    NSString *value = [NSString stringWithFormat:@"%@ · #%@　%@　%@　%@\n%@", title,r[@"number"],
        [r[@"state"] isEqual:@"active"] ? @"在用" : @"已归档",[r[@"kind"] isEqual:@"user"] ? @"我" : @"角色",time,summary];
    NSTextField *label = [NSTextField wrappingLabelWithString:value];
    label.maximumNumberOfLines = 2;
    label.toolTip = r[@"summary"];
    return label;
}

- (void)tableViewSelectionDidChange:(NSNotification *)note {
    if (_preview.visible) [_preview close];
    [self controls];
}

- (void)controls {
    _table.enabled = !_busy;
    _go.enabled = !_busy;
    _more.enabled = !_busy && !_expired && _cursor != nil && _criteria != nil;
    _view.enabled = !_busy && !_expired && _criteria && _table.selectedRow >= 0;
    _older.enabled = !_busy && !_expired && [_page[@"older"] isKindOfClass:NSDictionary.class];
    _newer.enabled = !_busy && !_expired && [_page[@"newer"] isKindOfClass:NSDictionary.class];
    _chat.enabled = !_busy && !_expired && _active;
    _chat.title = !_active ? @"已归档 · 只读" : (self.isBound && self.isBound(_target) ?
        @"在快捷聊天中定位" : @"切换到此会话并在快捷聊天中定位");
}

- (void)selectionChanged:(NSDictionary *)card {
    if (![_card[@"conversation_id"] isEqual:card[@"conversation_id"]] && _scopeChoice.indexOfSelectedItem == 1)
        [self criteriaChanged:nil];
    _card = card;
    [_scopeChoice itemAtIndex:1].enabled = card != nil;
    if (!card) [_scopeChoice selectItemAtIndex:0];
}

- (void)open:(NSDictionary *)scope selected:(NSDictionary *)card {
    if (!_results) [self build];
    if (!_results.visible || ![_scope isEqual:scope]) {
        [self close];
        _scope = scope;
        [_scopeChoice selectItemAtIndex:0];
        [_speaker selectItemAtIndex:0];
        _query.stringValue = @"";
        _status.stringValue = @"输入关键词后按回车或点搜索";
    }
    [self selectionChanged:card];
    [_results makeKeyAndOrderFront:nil];
    [self controls];
}

- (void)clearPreview {
    _page = _target = nil;
    _text.string = @"";
    _active = NO;
}

- (void)windowWillClose:(NSNotification *)note {
    ++_generation;
    if (note.object == _results) {
        [_preview close];
        _items = nil;
        _criteria = _scope = _cursor = nil;
        [_table reloadData];
    }
    [self clearPreview];
    [self controls];
}

- (void)close { if (_results.visible) [_results close]; }

- (void)invalidateResults {
    ++_generation;
    _expired = YES;
    _status.stringValue = _caption.stringValue = @"资料已变化，请刷新搜索";
    [self controls];
}

- (void)criteriaChanged:(id)sender {
    ++_generation;
    _criteria = _cursor = nil;
    _status.stringValue = @"条件已更改，请搜索";
    [_preview close];
    [self controls];
}

- (void)controlTextDidChange:(NSNotification *)note { [self criteriaChanged:nil]; }

- (void)read:(NSString *)method body:(NSDictionary *)body done:(void (^)(NSDictionary *))done {
    if (_busy) return;
    NSUInteger generation = _generation;
    _busy = YES;
    [self controls];
#ifdef PET_INSTRUMENTATION
    if ([method isEqual:@"conversation_search"]) ++_searches; else ++_locates;
#endif
    dispatch_async(_queue, ^{
        NSDictionary *r = post(method, body) ?: @{@"error":@"unavailable"};
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_busy = NO;
            if (self->_results.visible && generation == self->_generation) {
                if (r[@"error"]) {
                    BOOL expired = [@[@"invalid_cursor",@"stale_owner",@"not_found"] containsObject:r[@"error"]];
                    self->_expired |= expired;
                    NSString *message = expired ? @"结果已过期，请刷新搜索" :
                        [r[@"error"] isEqual:@"search_unavailable"] ? @"请升级本机 Core 以搜索历史" : @"读取失败，请重试";
                    self->_status.stringValue = self->_caption.stringValue = message;
                } else done(r);
            }
            [self controls];
        });
    });
}

- (void)search:(id)sender {
    if (_busy || [(NSTextView *)_query.currentEditor hasMarkedText]) return;
    NSMutableCharacterSet *spaces = [NSMutableCharacterSet new];
    [spaces addCharactersInRange:NSMakeRange(9,5)];
    [spaces addCharactersInRange:NSMakeRange(28,5)];
    [spaces addCharactersInRange:NSMakeRange(0x2000,11)];
    [spaces addCharactersInString:@"\u0085\u00A0\u1680\u2028\u2029\u202F\u205F\u3000"];
    NSString *query = [_query.stringValue stringByTrimmingCharactersInSet:spaces];
    NSUInteger count = [query lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding]/4;
    if (!count || count > 128) {
        _status.stringValue = count ? @"关键词最多 128 个字符" : @"请输入关键词";
        return;
    }
    NSMutableDictionary *body = [_scope mutableCopy];
    body[@"query"] = query;
    body[@"speaker"] = @[@"all",@"user",@"assistant"][_speaker.indexOfSelectedItem];
    if (_scopeChoice.indexOfSelectedItem == 1) {
        if (!_card) { _status.stringValue = @"请在管理窗选择会话"; return; }
        body[@"conversation_id"] = _card[@"conversation_id"];
    }
    NSDictionary *criteria = [body copy];
    if (sender == _more) {
        if (!_more.enabled || ![_criteria isEqual:criteria]) return;
        body[@"cursor"] = _cursor;
    }
    if (_preview.visible) [_preview close];
    _status.stringValue = @"正在查找…";
    [self read:@"conversation_search" body:body done:^(NSDictionary *r) {
        if (![self validPage:r]) { self->_status.stringValue = @"搜索结果超出上限，请重试"; return; }
        self->_criteria = criteria;
        self->_expired = NO;
        self->_items = r[@"items"];
        self->_cursor = [r[@"next_cursor"] isKindOfClass:NSDictionary.class] ? r[@"next_cursor"] : nil;
        [self->_table reloadData];
        if (self->_items.count) {
            [self->_table selectRowIndexes:[NSIndexSet indexSetWithIndex:0] byExtendingSelection:NO];
            [self->_table scrollRowToVisible:0];
        }
        self->_status.stringValue = [self resultStatus];
    }];
}

- (BOOL)validPage:(NSDictionary *)page {
    return [page isKindOfClass:NSDictionary.class] && [page[@"items"] isKindOfClass:NSArray.class] &&
        [page[@"items"] count] <= 20 && [NSJSONSerialization dataWithJSONObject:page
            options:NSJSONWritingWithoutEscapingSlashes error:nil].length <= 120 * 1024;
}

- (NSString *)resultStatus {
    return [NSString stringWithFormat:@"本页 %lu 条 · %@", (unsigned long)_items.count,
            _cursor ? @"可继续查找" : @"已查到最早记录"];
}

- (void)original:(id)sender {
    if (_busy || !_criteria || _expired || _table.selectedRow < 0) return;
    BOOL paging = sender == _older || sender == _newer;
    NSDictionary *target = paging ? _target : _items[_table.selectedRow][@"target"];
    NSMutableDictionary *body = [_scope mutableCopy];
    body[@"conversation_id"] = target[@"conversation_id"];
    body[@"target"] = target;
    if (paging) body[@"cursor"] = _page[sender == _older ? @"older" : @"newer"];
    _status.stringValue = @"正在读取原文…";
    [self read:@"conversation_locate" body:body done:^(NSDictionary *r) {
        if (![self validPage:r[@"page"]]) { self->_status.stringValue = @"原文页超出上限，请重试"; return; }
        self->_target = target;
        self->_page = r[@"page"];
        self->_active = [r[@"state"] isEqual:@"active"] && [r[@"character_state"] isEqual:@"active"];
        NSMutableString *value = [NSMutableString new];
        NSRange match = NSMakeRange(NSNotFound,0);
        for (NSDictionary *row in self->_page[@"items"]) {
            NSString *kind = row[@"kind"];
            NSString *role = @{@"user":@"我",@"assistant":@"角色",@"terminal":@"回合结束",@"tool_call":@"工具调用",@"tool_result":@"工具结果"}[kind];
            [value appendFormat:@"#%@　%@\n",row[@"seq"],role ?: kind];
            NSString *content = [row[@"content"] isKindOfClass:NSString.class] ? row[@"content"] :
                ([row[@"content_omitted"] boolValue] ? @"〔正文超出本页上限，已省略〕" : @"");
            if ([row[@"message_id"] isEqual:target[@"message_id"]] && [row[@"content"] isKindOfClass:NSString.class]) {
                match = [content rangeOfString:target[@"query"] options:NSLiteralSearch];
                if (match.location != NSNotFound) match.location += value.length;
            }
            [value appendFormat:@"%@\n\n",content];
        }
        self->_text.string = value;
        [self->_text.textStorage removeAttribute:NSBackgroundColorAttributeName range:NSMakeRange(0,value.length)];
        self->_caption.stringValue = self->_active ? @"已提交原文 · 只读" : @"已归档 · 只读，请在管理会话中恢复";
        self->_status.stringValue = [self resultStatus];
        [self->_preview makeKeyAndOrderFront:nil];
        if (match.location != NSNotFound) {
            [self->_text.textStorage addAttribute:NSBackgroundColorAttributeName value:NSColor.systemYellowColor range:match];
            [self->_text setSelectedRange:match];
            [self->_text scrollRangeToVisible:match];
        } else {
            [self->_text setSelectedRange:NSMakeRange(0,0)];
            [self->_text scrollRangeToVisible:NSMakeRange(0,0)];
        }
    }];
}

- (void)windowDidBecomeKey:(NSNotification *)note { [self controls]; }
- (void)back:(id)sender { [_preview close]; [_results makeKeyAndOrderFront:nil]; }
- (void)chat:(id)sender { if (_chat.enabled && self.continueChat) self.continueChat(_target); }

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command {
    NSString *action = command[@"search_action"];
    if (!_results) return @{};
    if ([action isEqual:@"input"] || [action isEqual:@"compose"]) {
        [_results makeKeyAndOrderFront:nil];
        [_results makeFirstResponder:_query];
        NSTextView *editor = (NSTextView *)_query.currentEditor;
        [editor selectAll:nil];
        if ([action isEqual:@"compose"]) {
            [editor setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
            [_go performClick:nil];
        }
        [editor insertText:command[@"text"] replacementRange:NSMakeRange(NSNotFound,0)];
    } else if ([action isEqual:@"place"]) {
        NSUInteger i = [command[@"screen"] unsignedIntegerValue];
        if (i < NSScreen.screens.count) {
            NSRect area = NSScreen.screens[i].visibleFrame;
            // Leave the physical display edges clear of transient system UI.
            NSWindow *chat = [NSApp windowWithWindowNumber:[command[@"chat_window"] integerValue]];
            NSWindow *pet = [NSApp windowWithWindowNumber:[command[@"pet_window"] integerValue]];
            if (chat && pet) {
                CGFloat topHeight = MAX(_results.frame.size.height, _preview.frame.size.height);
                CGFloat bottomHeight = MAX(chat.frame.size.height, pet.frame.size.height);
                CGFloat middle = NSMidX(area), gap = MIN(100, area.size.height / 12);
                CGFloat top = NSMidY(area) + (topHeight + gap + bottomHeight)/2;
                CGFloat lowerTop = top - topHeight - gap;
                [_results setFrameTopLeftPoint:NSMakePoint(middle - gap - _results.frame.size.width, top)];
                [_preview setFrameTopLeftPoint:NSMakePoint(middle + gap, top)];
                [pet setFrameTopLeftPoint:NSMakePoint(middle - gap - pet.frame.size.width, lowerTop)];
                [chat setFrameTopLeftPoint:NSMakePoint(middle + gap, lowerTop)];
                // The controls have already been exercised. Leave this idle fixture
                // visible while allowing the developer to keep using the display.
                for (NSWindow *window in @[pet,chat,_results,_preview]) {
                    window.level = NSFloatingWindowLevel + 1;
                    window.movable = NO;
                    window.ignoresMouseEvents = YES;
                    window.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                        NSWindowCollectionBehaviorStationary | NSWindowCollectionBehaviorFullScreenAuxiliary;
                }
            }
            [_results orderFront:nil];
            [_preview orderFront:nil];
        }
    } else if ([action isEqual:@"select"]) {
        NSUInteger i = [command[@"index"] unsignedIntegerValue];
        if (i < _items.count) {
            [_table selectRowIndexes:[NSIndexSet indexSetWithIndex:i] byExtendingSelection:NO];
            [_table scrollRowToVisible:i];
        }
    } else if ([action isEqual:@"speaker"] || [action isEqual:@"scope"]) {
        NSPopUpButton *popup = [action isEqual:@"scope"] ? _scopeChoice : _speaker;
        [popup selectItemAtIndex:[command[@"index"] integerValue]];
        [NSApp sendAction:popup.action to:popup.target from:popup];
    } else {
        NSDictionary *buttons = @{@"search":_go,@"more":_more,@"view":_view,@"older":_older,@"newer":_newer,
                                  @"chat":_chat,@"back":_back};
        NSButton *b = action ? buttons[action] : nil;
        if (b.enabled) [b performClick:nil];
    }
    return @{@"visible":@(_results.visible),@"preview":@(_preview.visible),@"windows":@[@(_results.windowNumber),@(_preview.windowNumber)],
        @"busy":@(_busy),@"query":_query.stringValue,@"selected":@(_table.selectedRow),@"scroll":@(_resultScroll.contentView.bounds.origin.y),
        @"items":[_items valueForKey:@"message_id"] ?: @[],@"seqs":[_items valueForKey:@"seq"] ?: @[],
        @"more":@(_more.enabled),@"chat":@(_chat.enabled),@"status":_status.stringValue,@"caption":_caption.stringValue,
        @"highlight":[_text.string substringWithRange:_text.selectedRange],@"target":_target ?: @{},
        @"text":_text.string,@"searches":@(_searches),@"locates":@(_locates),
        @"result_bytes":@(_items ? [NSJSONSerialization dataWithJSONObject:_items options:0 error:nil].length : 0),
        @"page_bytes":@(_page ? [NSJSONSerialization dataWithJSONObject:_page options:0 error:nil].length : 0)};
}
#endif
@end
