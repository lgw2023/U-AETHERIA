#import "MemoryWindow.h"
#import "../apple/Spike.h"
#import "GuidanceCapture.h"

static NSString *stringValue(id value) {
    return [value isKindOfClass:NSString.class] ? value : @"";
}

static NSString *reason(NSString *code) {
    NSDictionary *messages = @{
        @"evidence_unavailable": @"来源已失效或权限已变更",
        @"busy": @"文字服务正在处理其他任务，请稍后再确认",
        @"source_already_reviewed": @"此来源已有处理记录，请查看原审核结果",
        @"source_ineligible": @"这条消息不符合角色行为观察条件",
        @"ineligible_selection": @"请选择你对她实际做法的完整描述。单纯要求她怎样做不算行为观察。",
        @"subject_unresolved": @"主体尚未确认",
        @"sensitive": @"受限信息无法晋升",
        @"proposal_unverified": @"未保存。此值超出当前主题可校验范围，草稿已保留",
        @"version_conflict": @"版本冲突。请重新审阅 Core 的当前内容和版本",
        @"memory_conflict": @"与现有记忆冲突",
        @"review_closed": @"审核已结束",
        @"archived": @"角色或会话已归档",
        @"stale_binding": @"会话绑定已变更",
        @"invalid_request": @"请求超出支持范围",
        @"memory_api_unconfigured": @"尚未配置发现 API。请核对 memory-api.json 和 Host 的服务凭据。",
        @"memory_api_unavailable": @"发现 API 不可用，请检查服务与凭据。",
        @"memory_api_changed": @"发现服务已变化，请重新核对。",
        @"memory_api_invalid_output": @"发现 API 未返回可核对的结果。",
        @"memory_api_timeout": @"发现 API 运行超时。",
        @"authorization_changed": @"用途或接收方已变化，请重新核对",
        @"followup_requires_local": @"请先在「主动陪伴…」启用本机固定短句。",
        @"followup_topic_unavailable": @"此主题暂不支持主动续聊",
        @"duplicate_followup_topic": @"每个主题只能选择一个准确版本。",
        @"auto_followup_used": @"此记忆版本已用于一次本机自动续聊。",
        @"memory_category_unapproved": @"当前文字服务尚未启用记忆用途",
        @"unavailable": @"Core 连接中断"
    };
    return messages[code] ?: [NSString stringWithFormat:@"Core 返回 %@", code];
}

static NSString *autoTopic(id topic) {
    return (@{@"preference.drink":@"饮品", @"preference.food":@"饮食",
              @"interest.reading":@"阅读"})[stringValue(topic)];
}

static NSString *autoDate(id date) {
    if (![date isKindOfClass:NSNumber.class]) return @"";
    return [NSDateFormatter localizedStringFromDate:[NSDate dateWithTimeIntervalSince1970:[date doubleValue]/1000]
        dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle];
}

static NSScrollView *autoText(NSString *text, NSString *label, CGFloat height) {
    NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 0, 450, height)];
    scroll.hasVerticalScroller = YES;
    scroll.borderType = NSBezelBorder;
    NSTextView *view = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, scroll.contentSize.width, height)];
    view.editable = NO;
    view.font = [NSFont systemFontOfSize:13];
    view.textContainerInset = NSMakeSize(5, 5);
    view.autoresizingMask = NSViewWidthSizable;
    view.verticallyResizable = YES;
    view.textContainer.widthTracksTextView = YES;
    view.string = text;
    [view setAccessibilityLabel:label];
    scroll.documentView = view;
    return scroll;
}

static id cursor(NSDictionary *page) {
    id value = page[@"next_cursor"];
    return value == NSNull.null ? nil : value;
}

static NSString *discoveryRecipient(id recipient) {
    if (![recipient isKindOfClass:NSDictionary.class]) return nil;
    NSString *provider = stringValue(recipient[@"provider"]), *model = stringValue(recipient[@"model"]);
    NSString *address = stringValue(recipient[@"messages_url"]);
    if (!provider.length || !model.length || !address.length) return nil;
    NSString *name = @{@"dashscope":@"阿里云百炼", @"openai":@"OpenAI"}[provider] ?: provider;
    return [NSString stringWithFormat:@"%@ / %@\n%@", name, model, address];
}

static NSString *discoveryDate(id milliseconds) {
    if (![milliseconds isKindOfClass:NSNumber.class]) return @"—";
    NSDate *date = [NSDate dateWithTimeIntervalSince1970:[milliseconds doubleValue] / 1000];
    return [NSDateFormatter localizedStringFromDate:date dateStyle:NSDateFormatterShortStyle timeStyle:NSDateFormatterShortStyle];
}

static BOOL nativeDiscoveryConfig(NSDictionary *state) {
    return [state[@"memory_api_service"] isEqual:@1] &&
        [NSUserDefaults.standardUserDefaults boolForKey:@"parentPipe"];
}

static NSString *discoveryConfigurationHint(BOOL native) {
    return native ? @"尚未配置可读取的发现凭据。请打开应用的「本机连接…」→「记忆发现服务…」核对。"
                  : reason(@"memory_api_unconfigured");
}

static NSString *discoverySummary(NSDictionary *state) {
    NSDictionary *modes = @{@"local":@"已开启", @"paused":@"已暂停", @"closed":@"已关闭"};
    NSString *mode = stringValue(state[@"mode"]);
    NSMutableArray<NSString *> *lines = [NSMutableArray arrayWithObject:[NSString stringWithFormat:
        @"本机来源登记：%@。范围为此角色在本会话中由获准客户端新完成的本人消息。", modes[mode] ?: @"状态未知"]];
    NSDictionary *api = [state[@"full_message_api"] isKindOfClass:NSDictionary.class] ? state[@"full_message_api"] : nil;
    if (state[@"batch"]) {
        NSDictionary *usage = state[@"batch"];
        [lines addObject:@"已授权同角色跨会话批次提取。静默 45 秒或满 4 轮后，在没有前台生成且未处于勿扰时发送。切换会话保留队列。"];
        [lines addObject:[NSString stringWithFormat:@"此角色今日已准入 %@/%@ 次，已发出 %@ 次。此角色排队或处理中 %@ 条，待审 %@ 条。",
            usage[@"used"], usage[@"limit"], usage[@"sent"], usage[@"queued"], state[@"pending"]]];
        if ([usage[@"categories"] isKindOfClass:NSDictionary.class]) {
            for (NSString *key in @[@"preference",@"plan",@"people"]) {
                NSDictionary *config = usage[@"categories"][key];
                NSString *name = @{@"preference":@"偏好习惯",@"plan":@"日程计划",@"people":@"人物关系与第三方"}[key];
                [lines addObject:[NSString stringWithFormat:@"%@　%@ · %@", name,
                    [config[@"auto"] boolValue] ? @"自动保存" : @"逐条审核",
                    [config[@"chat"] boolValue] ? @"用于文字聊天" : @"仅存本机"]];
            }
        }
        [lines addObject:discoveryRecipient(api[@"authorized_recipient"]) ?: @"服务暂不可用"];
        return [lines componentsJoinedByString:@"\n"];
    }
    if ([api[@"follow_character"] isEqual:@YES])
        [lines addObject:@"已授权跟随此角色切换会话。切换后只处理新完成的消息。"];
    if ([api[@"daily_policy"] isEqual:@"daily_owner_v2"])
        [lines addObject:@"已开启日常自动保存和文字聊天使用。可撤销后台授权以停止新增，已保存的版本可单独停止使用。"];
    NSString *configured = discoveryRecipient(api[@"configured_recipient"]);
    NSString *authorized = discoveryRecipient(api[@"authorized_recipient"]);
    NSString *status = stringValue(api[@"state"]);
    NSDictionary *reasons = @{
        @"not_authorized":@"尚未授权。",
        @"legacy_only":@"仅有原后台提取授权。符合原规则的本人陈述可按该授权发送。使用完整消息发现需另行授权。",
        @"exhausted":@"额度已用尽，继续发送需要重新核对额度。",
        @"expired":@"授权已到期，需要重新核对。",
        @"binding_changed":@"接收方或凭据已变化，需要重新核对。",
        @"unavailable":@"服务不可用。"
    };
    BOOL bound = authorized && ([status isEqual:@"authorized"] || [status isEqual:@"exhausted"]);
    NSString *explanation = reasons[status];
    if ([status isEqual:@"authorized"] && bound) {
        explanation = [mode isEqual:@"local"] ? @"已授权，符合条件的新消息可在空闲且未处于勿扰时发送。" :
            @"已授权，来源登记未开启，当前不会发送。";
    }
    if ([status isEqual:@"exhausted"] && !bound) explanation = nil;
    [lines addObject:[@"云端完整消息发现：" stringByAppendingString:explanation ?: @"当前 Core 未提供可核验的授权状态。"]];
    if (bound) [lines addObject:[@"已授权接收方：" stringByAppendingString:authorized]];
    else if (configured) [lines addObject:[@"当前配置的接收方：" stringByAppendingString:configured]];
    else if (api && [state[@"memory_api_error"] isEqual:@"memory_api_unconfigured"])
        [lines addObject:discoveryConfigurationHint(nativeDiscoveryConfig(state))];
    [lines addObject:[NSString stringWithFormat:@"此角色累计准入 %@ 次，已出站 %@ 次，待审 %@ 条。",
        state[@"used"], state[@"sent"], state[@"pending"]]];
    if ([state[@"queued"] isKindOfClass:NSNumber.class] && !api[@"daily_policy"])
        [lines addObject:[NSString stringWithFormat:@"本会话等待提取 %@ 条。待审候选经确认后才会写入长期记忆。",state[@"queued"]]];
    BOOL legacy = [status isEqual:@"legacy_only"];
    if (bound && [api[@"unlimited"] isEqual:@YES])
        [lines addObject:@"开发版持续认知不限次数、无到期日，按实际使用计费，可随时撤销。"];
    else if (bound || legacy) [lines addObject:[NSString stringWithFormat:@"%@累计上限 %@ 次，到期 %@。",
        legacy ? @"原后台提取授权" : @"云端完整消息授权", state[@"maximum"], discoveryDate(state[@"expires_at"])]];
    if ((legacy || ([status isEqual:@"authorized"] && bound)) && [mode isEqual:@"local"])
        [lines addObject:[@"计次间隔允许的最早时间：" stringByAppendingString:discoveryDate(state[@"next_at"])]];
    return [lines componentsJoinedByString:@"\n"];
}

static NSDictionary *overviewObject(id value) {
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

static NSString *overviewState(NSDictionary *row, NSDictionary *labels) {
    return labels[stringValue(row[@"state"])] ?: @"状态不可用";
}

static NSString *overviewPlan(NSDictionary *row) {
    NSString *state = overviewState(row, @{
        @"none":@"当前会话无计划", @"waiting":@"等待搭话机会", @"active":@"等待搭话机会",
        @"offered":@"本次机会已用", @"used":@"次数已用完", @"expired":@"已到期",
        @"invalid":@"计划已失效", @"revoked":@"已撤销", @"replaced":@"已被新计划替换"
    });
    if ([row[@"remaining"] isKindOfClass:NSNumber.class] && ![row[@"state"] isEqual:@"none"])
        state = [state stringByAppendingFormat:@" · 剩余 %@ 次", row[@"remaining"]];
    NSString *deadline = autoDate(row[@"expires_at"]);
    return deadline.length ? [state stringByAppendingFormat:@" · 截止 %@", deadline] : state;
}

typedef NS_ENUM(NSInteger, OverviewAction) {
    OverviewText = 1, OverviewCognition, OverviewCandidates, OverviewMemory, OverviewCompanion, OverviewAutomatic
};

static NSString *typedKind(NSDictionary *data) {
    return (@{@"event":@"事件", @"relation":@"人物关系", @"open_loop":@"约定"})[data[@"kind"]] ?: @"";
}

static NSString *roleName(id ref) {
    if ([ref isKindOfClass:NSDictionary.class]) return ref[@"mention"];
    if ([ref isEqual:@"owner"]) return @"本人";
    if ([ref isEqual:@"character"]) return @"当前角色";
    return [ref description];
}

static NSDictionary *typedLabels(void) {
    return @{@"content":@"摘要", @"actor":@"行动者", @"recipient":@"接收者", @"object_person":@"涉及的人",
        @"object":@"对象", @"action":@"动作", @"location":@"地点", @"quantity":@"数量", @"condition":@"条件",
        @"from":@"关系起点", @"to":@"关系终点", @"relation":@"关系", @"direction":@"方向", @"holder":@"约定人",
        @"counterparty":@"另一方", @"commitment":@"约定内容", @"loop_kind":@"约定类型", @"modality":@"表述方式",
        @"state":@"状态", @"phase":@"阶段", @"time_quote":@"原文时间", @"time_zone":@"时区", @"precision":@"精度",
        @"valid_at":@"生效时间或计划日期", @"invalid_at":@"失效时间", @"due_from":@"开始时间", @"due_until":@"截止时间"};
}

static NSString *typedValue(NSString *key, id value) {
    if (![@[@"phase",@"state",@"direction",@"loop_kind",@"modality",@"precision"] containsObject:key])
        return roleName(value);
    return (@{@"intended":@"有意愿",@"planned":@"计划中",@"in_progress":@"进行中",@"changed":@"已变更",
        @"cancelled":@"已取消",@"completed":@"已完成",@"confirmed":@"已确认",@"ended":@"已结束",
        @"corrected":@"已更正",@"open":@"待办",@"deferred":@"推迟",@"withdrawn":@"撤回",@"expired":@"已过期",
        @"directed":@"单向",@"mutual":@"双向",@"asserted":@"陈述",@"reported":@"转述",@"conditional":@"有条件",
        @"denied":@"否定",@"owner_plan":@"本人计划",@"agreement":@"双方约定",@"pending_confirmation":@"尚待确认",
        @"instant":@"时刻",@"day":@"日",@"month":@"月",@"year":@"年",@"interval":@"区间",@"relative":@"相对时间"})[value] ?: value;
}

static NSString *memoryTitle(NSDictionary *item) {
    NSString *content = stringValue(item[@"content"]);
    return [item[@"automatic"] boolValue] ? [@"〔自动〕" stringByAppendingString:content] : content;
}

static NSString *typedDescription(NSDictionary *detail) {
    NSDictionary *data = detail[@"payload"], *labels = typedLabels();
    NSMutableString *text = [NSMutableString string];
    for (NSString *key in [data.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        if (!labels[key]) continue;
        id value = data[key];
        [text appendFormat:@"%@　%@",labels[key],[value isKindOfClass:NSNumber.class] ? autoDate(value) : typedValue(key,value)];
        if ([value isKindOfClass:NSDictionary.class]) {
            NSString *identifier = detail[@"people"][value[@"external_id"]];
            if (identifier) [text appendFormat:@"（%@）",identifier];
        }
        [text appendString:@"\n"];
    }
    for (NSDictionary *edge in detail[@"parents"])
        [text appendFormat:@"依据 %@　%@ v%@\n",edge[@"role"],edge[@"id"],edge[@"version"]];
    return text;
}

@interface MemoryOverviewDocument : NSView
@end

@implementation MemoryOverviewDocument
- (BOOL)isFlipped { return YES; }
@end

@implementation MemoryWindow {
    NSDictionary *_selectedSource;
    NSWindow *_window;
    NSView *_listView, *_overviewView;
    NSTextField *_overviewScope, *_overviewReceipt;
    NSTextField *_textStatus, *_discoveryStatus, *_grantStatus, *_cognitionStatus, *_candidateStatus;
    NSTextField *_companionStatus, *_followupStatus, *_automaticStatus;
    NSButton *_overview, *_overviewBack, *_overviewRefresh;
    NSArray<NSButton *> *_overviewActions;
    dispatch_queue_t _overviewIO;
    NSUInteger _overviewEpoch;
    BOOL _overviewInFlight, _overviewWanted, _overviewListNeedsReload;
    NSPopUpButton *_source, *_items;
    NSSegmentedControl *_section;
    NSTextField *_role, *_edit, *_keyword, *_notice, *_summary;
    NSTextView *_evidence;
    NSButton *_extract, *_next, *_search, *_accept, *_reject, *_save, *_forget, *_more, *_retry, *_refresh;
    NSDictionary *_binding, *_target, *_pending;
    NSButton *_viewAccepted, *_reviewAccepted, *_cancelUse;
    NSDictionary *_accepted;
    NSArray *_basis;
    NSString *_serviceRevision;
    NSNumber *_validUntil;
    NSUInteger _useEpoch;
    BOOL _canReviewAccepted, _verifyAccepted, _reviewAfterEvidence, _routeAllowsMemory;
    NSButton *_cognition, *_followup;
    NSAlert *_followupSheet, *_autoSheet;
    NSButton *_autoItem, *_autoConfirm, *_autoView, *_autoClear;
    NSMutableArray<NSDictionary *> *_autoDraft;
    NSDictionary *_autoPending;
    NSAlert *_cognitionSheet;
    NSPopUpButton *_cognitionAction, *_opportunities, *_maximum, *_days;
    NSAlert *_observationSheet;
    NSPopUpButton *_observationTopics;
    NSButton *_observe, *_assist, *_preview, *_authorize, *_confirmExtraction, *_disableExtraction, *_restore, *_cancelExtraction, *_recall;
    NSPopUpButton *_budget;
    NSAlert *_typedSheet;
    NSDictionary *_updateTarget;
    NSDictionary *_assistFields, *_assistPlan, *_recallPlan;
    NSString *_original;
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
        _overviewIO = dispatch_queue_create("org.uaetheria.pet.memory-overview", DISPATCH_QUEUE_SERIAL);
        _sources = [NSMutableArray new];
        _autoDraft = [NSMutableArray new];
        _query = @"";
    }
    return self;
}

- (NSButton *)button:(NSString *)name action:(SEL)action {
    return [NSButton buttonWithTitle:name target:self action:action];
}

- (BOOL)candidates { return _section.selectedSegment == 0; }

- (void)controls {
    BOOL ready = _online && !_busy && !_pending && !_autoPending;
    BOOL chosen = ready && _target != nil;
    _overview.enabled = !_busy;
    _cognition.enabled = ready && [_binding[@"continuous_memory"] boolValue];
    for (NSButton *entry in _overviewActions) {
        BOOL available = ready;
        if (entry.tag == OverviewText) available = self.openTextSettings != nil;
        if (entry.tag == OverviewCognition) available = _cognition.enabled;
        if (entry.tag == OverviewCompanion) available = ready && self.openCompanionSettings &&
            [_binding[@"proactive_companion"] boolValue];
        if (entry.tag == OverviewAutomatic) available = ready && [_binding[@"proactive_auto_followup"] boolValue];
        entry.enabled = available;
    }
    _overviewRefresh.enabled = _online && !_overviewInFlight && [_binding[@"memory_overview"] boolValue];
    _refresh.enabled = _online && !_busy;
    _retry.enabled = _online && !_busy && (_pending || _autoPending);
    _retry.title = _autoPending ? @"重试自动续聊原请求" : @"重试原请求";
    _source.enabled = _section.enabled = ready;
    _items.enabled = ready && _items.numberOfItems;
    _extract.enabled = ready && _source.selectedItem.representedObject;
    _observe.enabled = _extract.enabled && [_binding[@"role_observation"] boolValue];
    _assist.enabled = _extract.enabled && [_binding[@"assisted_memory"] boolValue];
    _preview.enabled = ready && _original && !_assistPlan;
    _budget.enabled = _authorize.enabled = ready && _assistPlan;
    _confirmExtraction.enabled = ready && [_assistPlan[@"authorized"] boolValue] &&
        [_assistPlan[@"used"] integerValue] < [_assistPlan[@"max_calls"] integerValue];
    _restore.enabled = _cancelExtraction.enabled = _disableExtraction.enabled = ready && [_binding[@"assisted_memory"] boolValue];
    _viewAccepted.hidden = !_accepted;
    _viewAccepted.enabled = ready && _accepted;
    _reviewAccepted.hidden = !_accepted || !_canReviewAccepted || !_routeAllowsMemory;
    _reviewAccepted.enabled = ready && !_reviewAccepted.hidden;
    _cancelUse.hidden = !_recallPlan;
    _cancelUse.enabled = ready && _recallPlan;
    _recall.enabled = chosen && !self.candidates && [_target[@"assisted"] boolValue] &&
        ([_target[@"memory_type"] isEqual:@"fact"] || [_target[@"memory_type"] isEqual:@"summary"]);
    _followup.hidden = ![_binding[@"proactive_followup"] boolValue] || self.candidates;
    BOOL namedEvent = [stringValue(_target[@"topic"]) hasPrefix:@"interaction.named."] &&
        [_target[@"memory_type"] isEqual:@"summary"];
    BOOL sharedScene = [stringValue(_target[@"topic"]) hasPrefix:@"interaction.progress.scene."];
    BOOL progressEvent = !sharedScene && ![stringValue(_target[@"topic"]) hasPrefix:@"interaction.progress.narrative."] && [stringValue(_target[@"topic"]) hasPrefix:@"interaction.progress."] &&
        [_target[@"memory_type"] isEqual:@"summary"];
    BOOL closedOrLinked = [stringValue(_target[@"topic"]) hasPrefix:@"interaction.progress.done."] ||
        [stringValue(_target[@"topic"]) hasPrefix:@"interaction.progress.linked."];
    _followup.enabled = chosen && !closedOrLinked && (namedEvent || progressEvent || [@[@"preference.drink", @"preference.food", @"interest.reading"]
        containsObject:stringValue(_target[@"topic"])]) &&
        [@[@"fact", @"summary"] containsObject:stringValue(_target[@"memory_type"])];
    BOOL autoSupported = [_binding[@"proactive_auto_followup"] boolValue];
    _autoItem.hidden = _autoConfirm.hidden = _autoClear.hidden = !autoSupported || self.candidates;
    _autoView.hidden = !autoSupported || self.candidates;
    NSDictionary *selection = [self autoSelection];
    BOOL included = selection && [_autoDraft containsObject:selection];
    _autoItem.title = included ? @"移出自动续聊草稿" : @"加入自动续聊草稿";
    _autoItem.enabled = _followup.enabled && !namedEvent && !progressEvent && (included || _autoDraft.count < 3);
    _autoConfirm.enabled = _autoClear.enabled = ready && _autoDraft.count > 0;
    _autoConfirm.title = [NSString stringWithFormat:@"核对自动续聊（%lu）…", (unsigned long)_autoDraft.count];
    _autoView.enabled = ready;
    _recall.title = !_recallPlan ? @"文字聊天用途…" : ([_recallPlan[@"enabled"] boolValue] ? @"撤销此版本用途" : @"允许此版本用于文字聊天");
    _next.enabled = ready && _listCursor;
    _keyword.enabled = _search.enabled = ready && !self.candidates;
    _accept.enabled = _reject.enabled = chosen && self.candidates;
    if (_target[@"typed"]) _accept.title = [_target[@"base_version"] integerValue] ? @"更新此记忆…" : @"核对并接受…";
    BOOL anotherUnsaved = chosen && _unsavedURL && ![_unsavedURL isEqual:[self draftURL:_target[@"id"]]];
    _edit.enabled = chosen && !anotherUnsaved;
    _save.enabled = _edit.enabled && !(_target[@"typed"] && self.candidates);
    if (anotherUnsaved) _notice.stringValue = @"另一条审核草稿尚未写入，请先恢复本机资料目录的写入";
    _forget.enabled = chosen && !self.candidates;
    _more.enabled = chosen && _evidenceCursor;
    _save.title = _target[@"typed"] ? (self.candidates ? @"随接受保存" : @"核对并纠正…") :
        (self.candidates ? @"保存编辑（仍待审）" : @"保存纠正");
    if (_verifyAccepted && _accepted && ready && _window.visible && !self.showingOverview) {
        _verifyAccepted = NO;
        [self findAccepted:nil action:nil];
    }
}

- (void)build {
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,775,660)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"角色记忆";
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    _window.contentMinSize = NSMakeSize(630,510);
    [_window center];
    _role = [NSTextField wrappingLabelWithString:@""];
    _role.font = [NSFont boldSystemFontOfSize:17];
    _source = [NSPopUpButton new];
    _source.target = self;
    _source.action = @selector(sourceChanged:);
    [_source setAccessibilityLabel:@"本会话已提交的用户消息"];
    _extract = [self button:@"提取候选" action:@selector(extract:)];
    _observe = [self button:@"记录角色行为观察…" action:@selector(observe:)];
    _assist = [self button:@"模型辅助提取…" action:@selector(assistance:)];
    _preview = [self button:@"核对选段" action:@selector(assistance:)];
    _budget = [NSPopUpButton new];
    [_budget setAccessibilityLabel:@"提取累计额度"];
    for (NSInteger n=1; n<=8; n++) [_budget addItemWithTitle:[NSString stringWithFormat:@"%ld 次",(long)n]];
    [_budget selectItemAtIndex:2];
    _authorize = [self button:@"授权额度" action:@selector(assistance:)];
    _confirmExtraction = [self button:@"确认本次提取" action:@selector(assistance:)];
    _disableExtraction = [self button:@"停用提取" action:@selector(assistance:)];
    _cancelExtraction = [self button:@"取消提取" action:@selector(assistance:)];
    _restore = [self button:@"查看原请求" action:@selector(assistance:)];
    _recall = [self button:@"文字聊天用途…" action:@selector(recallUse:)];
    _followup = [self button:@"安排一次续聊…" action:@selector(planFollowup:)];
    _autoItem = [self button:@"加入自动续聊草稿" action:@selector(toggleAutoItem:)];
    _autoConfirm = [self button:@"核对自动续聊（0）…" action:@selector(previewAutoPlan:)];
    _autoClear = [self button:@"清空草稿" action:@selector(clearAutoDraft:)];
    _autoView = [self button:@"查看自动续聊计划…" action:@selector(viewAutoPlan:)];
    _viewAccepted = [self button:@"查看此版本" action:@selector(openAccepted:)];
    _reviewAccepted = [self button:@"核对文字聊天用途" action:@selector(openAccepted:)];
    _cancelUse = [self button:@"取消核对" action:@selector(cancelUse:)];
    _section = [NSSegmentedControl segmentedControlWithLabels:@[@"待审候选", @"有效记忆"]
                                     trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(first:)];
    _section.selectedSegment = 0;
    _keyword = [NSTextField new];
    _keyword.placeholderString = @"有效记忆关键词";
    _keyword.target = self;
    _keyword.action = @selector(first:);
    _search = [self button:@"查询" action:@selector(first:)];
    _cognition = [self button:@"持续认知…" action:@selector(cognition:)];
    _overview = [self button:@"记忆与陪伴概览" action:@selector(openOverview:)];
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
    _forget.toolTip = @"停止使用这条记忆并封锁其来源。原始聊天记录仍会保留。";
    _notice = [NSTextField wrappingLabelWithString:@""];
    _retry = [self button:@"重试原请求" action:@selector(retry:)];
    NSStackView *(^row)(NSArray *) = ^NSStackView *(NSArray *views){ return [NSStackView stackViewWithViews:views]; };
    NSStackView *stack = row(@[row(@[_overview,_cognition]),_role,row(@[_source,_extract,_assist]),row(@[_section,_keyword,_search,_refresh]),
        row(@[_items,_next]),_summary,scroll,row(@[_more,_preview,_budget,_authorize,_confirmExtraction]),
        row(@[_observe,_restore,_cancelExtraction,_disableExtraction]),
        [NSTextField labelWithString:@"接受前请核对原话、人物、时间和条件。修改会留记录。「停止使用」会保留聊天原文。"],
        _edit,row(@[_accept,_reject,_save,_forget,_recall,_followup]),row(@[_autoItem,_autoConfirm,_autoClear,_autoView]),row(@[_retry,_notice]),row(@[_viewAccepted,_reviewAccepted,_cancelUse])]);
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 7;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _listView = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:14],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-14],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14],
        [_source.widthAnchor constraintEqualToConstant:420], [_items.widthAnchor constraintEqualToConstant:420],
        [_role.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_keyword.widthAnchor constraintEqualToConstant:185], [_summary.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [scroll.widthAnchor constraintEqualToAnchor:stack.widthAnchor], [scroll.heightAnchor constraintGreaterThanOrEqualToConstant:72],
        [_edit.widthAnchor constraintEqualToAnchor:stack.widthAnchor]
    ]];
}

- (BOOL)showingOverview { return _overviewView && _window.contentView == _overviewView; }

- (NSTextField *)overviewLabel {
    NSTextField *label = [NSTextField wrappingLabelWithString:@""];
    label.selectable = NO;
    [label setContentCompressionResistancePriority:NSLayoutPriorityRequired
                                     forOrientation:NSLayoutConstraintOrientationVertical];
    return label;
}

- (void)buildOverview {
    _overviewView = [NSView new];
    _overviewScope = [self overviewLabel];
    _overviewScope.font = [NSFont boldSystemFontOfSize:15];
    _overviewReceipt = [self overviewLabel];
    _overviewReceipt.textColor = NSColor.secondaryLabelColor;
    _textStatus = [self overviewLabel];
    _discoveryStatus = [self overviewLabel];
    _grantStatus = [self overviewLabel];
    _cognitionStatus = [self overviewLabel];
    _candidateStatus = [self overviewLabel];
    _companionStatus = [self overviewLabel];
    _followupStatus = [self overviewLabel];
    _automaticStatus = [self overviewLabel];

    NSArray *titles = @[@"文字服务…", @"持续认知与授权…", @"查看待审候选", @"查看有效记忆",
                        @"主动陪伴与一次续聊…", @"查看自动续聊计划…"];
    NSMutableArray *actions = [NSMutableArray new];
    for (NSString *title in titles) {
        NSButton *entry = [self button:title action:@selector(overviewAction:)];
        entry.tag = actions.count + 1;
        [actions addObject:entry];
    }
    _overviewActions = actions;
    BOOL launcher = [NSUserDefaults.standardUserDefaults boolForKey:@"parentPipe"];
    NSTextField *discoveryPath = [self overviewLabel];
    discoveryPath.stringValue = launcher ?
        @"设置路径：U-AETHERIA 菜单 → 本机连接… → 记忆发现服务…" :
        @"设置路径：在 Core 资料目录核对 memory-api.json，并为 Host 配置对应的发现服务凭据。";
    discoveryPath.textColor = NSColor.secondaryLabelColor;
    NSTextField *uses = [self overviewLabel];
    uses.stringValue = @"选择有效记忆后，可核对此版本的「文字聊天用途」或安排续聊。";
    uses.textColor = NSColor.secondaryLabelColor;
    NSStackView *rows = [NSStackView stackViewWithViews:@[
        _overviewScope, _overviewReceipt, _textStatus, actions[0], _discoveryStatus, discoveryPath,
        _grantStatus, _cognitionStatus, actions[1], _candidateStatus, actions[2], uses, actions[3],
        _companionStatus, _followupStatus, actions[4], _automaticStatus, actions[5]
    ]];
    rows.orientation = NSUserInterfaceLayoutOrientationVertical;
    rows.alignment = NSLayoutAttributeLeading;
    rows.spacing = 6;
    rows.translatesAutoresizingMaskIntoConstraints = NO;

    _overviewBack = [self button:@"返回记忆列表" action:@selector(closeOverview:)];
    _overviewBack.keyEquivalent = @"\e";
    _overviewBack.keyEquivalentModifierMask = 0;
    _overviewRefresh = [self button:@"刷新概览" action:@selector(reloadOverview:)];
    _overviewRefresh.keyEquivalent = @"r";
    _overviewRefresh.keyEquivalentModifierMask = NSEventModifierFlagCommand;
    NSStackView *header = [NSStackView stackViewWithViews:@[_overviewBack, _overviewRefresh]];
    header.translatesAutoresizingMaskIntoConstraints = NO;
    NSScrollView *scroll = [NSScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.hasVerticalScroller = YES;
    scroll.autohidesScrollers = YES;
    MemoryOverviewDocument *document = [MemoryOverviewDocument new];
    document.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.documentView = document;
    [document addSubview:rows];
    [_overviewView addSubview:header];
    [_overviewView addSubview:scroll];
    [NSLayoutConstraint activateConstraints:@[
        [header.leadingAnchor constraintEqualToAnchor:_overviewView.leadingAnchor constant:14],
        [header.topAnchor constraintEqualToAnchor:_overviewView.topAnchor constant:12],
        [scroll.topAnchor constraintEqualToAnchor:header.bottomAnchor constant:6],
        [scroll.leadingAnchor constraintEqualToAnchor:_overviewView.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:_overviewView.trailingAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:_overviewView.bottomAnchor],
        [document.widthAnchor constraintEqualToAnchor:scroll.contentView.widthAnchor],
        [rows.leadingAnchor constraintEqualToAnchor:document.leadingAnchor constant:16],
        [rows.trailingAnchor constraintEqualToAnchor:document.trailingAnchor constant:-18],
        [rows.topAnchor constraintEqualToAnchor:document.topAnchor constant:5],
        [rows.bottomAnchor constraintEqualToAnchor:document.bottomAnchor constant:-16]
    ]];
    for (NSView *view in rows.arrangedSubviews) {
        if ([view isKindOfClass:NSTextField.class])
            [view.widthAnchor constraintEqualToAnchor:rows.widthAnchor].active = YES;
    }
    [self paintOverview:nil message:@"" fallback:@"状态不可用"];
}

- (void)paintOverview:(NSDictionary *)reply message:(NSString *)message fallback:(NSString *)fallback {
    NSString *character = stringValue(reply[@"character"]), *conversation = stringValue(reply[@"conversation"]);
    _overviewScope.stringValue = character.length && conversation.length ?
        [NSString stringWithFormat:@"角色：%@\n会话：%@", character, conversation] :
        (_online && _title.length ? _title : @"角色与会话待 Core 核对");
    _overviewReceipt.stringValue = message;

    NSDictionary *text = overviewObject(reply[@"text"]);
    NSString *textState = overviewState(text, @{
        @"unconfigured":@"未配置", @"disabled":@"已停用", @"invalid_configuration":@"配置无效",
        @"approval_required":@"需重新核对接收范围", @"configuration_changed":@"配置已变更，请重新核对",
        @"credential_missing":@"缺少凭据，请在「本机连接…」核对",
        @"credential_source_mismatch":@"凭据来源不匹配，请在「本机连接…」核对",
        @"ready":@"可发送", @"route_ready":@"可发送，服务鉴权待验证", @"sdk_ready":@"可发送，服务鉴权待验证",
        @"completed":@"已完成文字回合", @"streaming":@"正在回复", @"authenticating":@"正在连接或鉴权",
        @"authentication":@"服务鉴权失败", @"model_unavailable":@"模型不可用", @"rate_limit":@"服务限流",
        @"exhausted":@"本次额度已用完", @"applying":@"正在应用配置", @"starting":@"正在连接",
        @"recovering":@"正在重连", @"connection_lost":@"连接中断", @"disconnected":@"连接中断",
        @"timeout":@"连接超时", @"route_disabled_or_changed":@"路由已停用或更改",
        @"context_invalidated":@"原回复已撤回，可核对后继续",
        @"user":@"上一回合已取消", @"synthetic_ready":@"本机合成文字服务可用",
        @"synthetic_unavailable":@"本机合成文字服务不可用"
    });
    NSDictionary *discovery = overviewObject(reply[@"discovery"]);
    NSString *configured = (@{@"ready":@"本机凭据可读取，外部服务鉴权待验证",
        @"missing":@"缺少可读取的凭据", @"pending":@"本机配置待完成", @"invalid":@"本机配置无效",
        @"unconfigured":@"未配置"})[stringValue(discovery[@"credential_state"])] ?: @"状态不可用";
    NSDictionary *grant = overviewObject(reply[@"discovery_grant"]);
    NSString *grantState = overviewState(grant, @{
        @"not_authorized":@"无有效完整消息授权",
        @"legacy_only":@"仅有原后台提取授权",
        @"authorized":@"已授权，发送仍需满足空闲等条件", @"expired":@"授权已到期",
        @"exhausted":@"额度已用尽", @"binding_changed":@"配置或凭据已变化，需重新核对",
        @"unavailable":@"授权暂不可用，请核对配置"
    });
    if ([grant[@"daily"] boolValue])
        grantState = [NSString stringWithFormat:@"此角色今日还可提取 %@ 批", grant[@"remaining"]];
    else if ([grant[@"unlimited"] isEqual:@YES])
        grantState = [grantState stringByAppendingString:@" · 不限次数 · 无到期日"];
    else if ([grant[@"remaining"] isKindOfClass:NSNumber.class] && [grant[@"expires_at"] isKindOfClass:NSNumber.class])
        grantState = [grantState stringByAppendingFormat:@" · 剩余 %@ 次 · 截止 %@", grant[@"remaining"], autoDate(grant[@"expires_at"])];
    NSDictionary *cognition = overviewObject(reply[@"cognition"]);
    NSString *mode = (@{@"local":@"本机来源登记已开启", @"paused":@"已暂停", @"closed":@"已关闭"})[
        stringValue(cognition[@"mode"])] ?: @"状态不可用";
    NSString *pending = [cognition[@"pending"] isKindOfClass:NSNumber.class] ?
        [NSString stringWithFormat:@"%@ 条", cognition[@"pending"]] : @"状态不可用";
    NSDictionary *companion = overviewObject(reply[@"proactive"]);
    NSString *pacing = overviewState(companion, @{@"enabled":@"已启用", @"paused":@"已暂停", @"off":@"已关闭"});
    if (autoDate(companion[@"paused_until"]).length)
        pacing = [pacing stringByAppendingFormat:@"至 %@", autoDate(companion[@"paused_until"])];
    if (autoDate(companion[@"next_at"]).length)
        pacing = [pacing stringByAppendingFormat:@" · 下次搭话机会不早于 %@。实际展示取决于届时状态。", autoDate(companion[@"next_at"])];
    else if ([companion[@"state"] isEqual:@"enabled"])
        pacing = [pacing stringByAppendingString:@" · 暂无已安排的搭话时间"];

    _textStatus.stringValue = [@"文字服务　" stringByAppendingString:reply ? textState : fallback];
    _discoveryStatus.stringValue = [@"云端完整消息发现配置　" stringByAppendingString:reply ? configured : fallback];
    _grantStatus.stringValue = [@"当前会话的完整消息用途　" stringByAppendingString:reply ? grantState : fallback];
    _cognitionStatus.stringValue = [@"持续认知　" stringByAppendingString:reply ? mode : fallback];
    _candidateStatus.stringValue = [@"当前角色待审候选　" stringByAppendingString:reply ? pending : fallback];
    _companionStatus.stringValue = [@"主动陪伴　" stringByAppendingString:reply ? pacing : fallback];
    _followupStatus.stringValue = [@"一次续聊　" stringByAppendingString:reply ? overviewPlan(overviewObject(reply[@"followup"])) : fallback];
    _automaticStatus.stringValue = [@"自动续聊　" stringByAppendingString:reply ? overviewPlan(overviewObject(reply[@"auto_followup"])) : fallback];
}

- (void)openOverview:(id)sender {
    if (_busy || self.showingOverview) return;
    if (!_overviewView) [self buildOverview];
    _window.contentView = _overviewView;
    _window.title = @"角色记忆 · 记忆与陪伴概览";
    _window.autorecalculatesKeyViewLoop = YES;
    [_window recalculateKeyViewLoop];
    [_window makeFirstResponder:_overviewBack];
    [self refreshOverview];
}

- (void)closeOverview:(id)sender {
    if (!self.showingOverview) return;
    [self clearOverview];
    _window.contentView = _listView;
    _window.title = @"角色记忆";
    [_window recalculateKeyViewLoop];
    [_window makeFirstResponder:_overview];
    if (sender && _overviewListNeedsReload) {
        [self fillSources];
        [self first:nil];
    }
    if (sender) [self controls];
}

- (void)overviewAction:(NSButton *)entry {
    if (!entry.enabled || !self.showingOverview) return;
    if (entry.tag == OverviewText) { self.openTextSettings(); return; }
    if (entry.tag == OverviewCompanion) { self.openCompanionSettings(); return; }
    [self closeOverview:nil];
    if (entry.tag == OverviewCognition) [self cognition:entry];
    if (entry.tag == OverviewAutomatic) [self viewAutoPlan:entry];
    if (entry.tag == OverviewCandidates || entry.tag == OverviewMemory) {
        _section.selectedSegment = entry.tag == OverviewCandidates ? 0 : 1;
        if (!self.candidates) _keyword.stringValue = @"";
        [self fillSources];
        [self first:nil];
    }
}

- (void)clearOverview {
    ++_overviewEpoch;
    _overviewWanted = NO;
    [self paintOverview:nil message:@"返回后将重新核对状态。" fallback:@"待核对"];
}

- (void)reloadOverview:(id)sender { [self refreshOverview]; }

- (void)refreshOverview {
    if (!self.showingOverview || !_window.visible) return;
    [self clearOverview];
    if (!_online) {
        [self paintOverview:nil message:@"请先连接并绑定有效的角色与会话。" fallback:@"状态不可用"];
    } else if (![_binding[@"memory_overview"] boolValue]) {
        [self paintOverview:nil message:@"当前 Core 未提供概览能力，可使用已有管理入口。" fallback:@"旧 Core 未提供"];
    } else {
        [self paintOverview:nil message:@"正在从 Core 核对当前会话…" fallback:@"正在读取"];
        _overviewWanted = YES;
        [self readOverview];
    }
    [self controls];
}

- (void)readOverview {
    if (_overviewInFlight || !_overviewWanted) return;
    _overviewWanted = NO;
    NSMutableDictionary *body = [NSMutableDictionary new];
    for (NSString *key in @[@"owner_id", @"character_id", @"conversation_id", @"binding_generation", @"stamp", @"core_generation"])
        body[key] = _binding[key];
    if (body.count != 6) {
        [self paintOverview:nil message:@"当前绑定尚未核对，请刷新。" fallback:@"状态不可用"];
        return;
    }
    _overviewInFlight = YES;
    NSUInteger epoch = _overviewEpoch;
    dispatch_async(_overviewIO, ^{
        NSDictionary *reply = post(@"memory_overview", body);
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_overviewInFlight = NO;
            if (epoch == self->_overviewEpoch && self.showingOverview && self->_window.visible) {
                if (!reply || reply[@"error"]) {
                    BOOL old = [reply[@"error"] isEqual:@"overview_unsupported"];
                    [self paintOverview:nil message:old ? @"当前 Core 未提供概览能力。" :
                        @"暂时无法核对当前状态，请重新连接或手动刷新。"
                        fallback:old ? @"旧 Core 未提供" : @"状态不可用"];
                } else {
                    NSString *checked = autoDate(@(NSDate.date.timeIntervalSince1970 * 1000));
                    [self paintOverview:reply message:[@"上次核对　" stringByAppendingString:checked] fallback:@"状态不可用"];
                }
            }
            [self readOverview];
            [self controls];
        });
    });
}

- (void)windowDidBecomeKey:(NSNotification *)note { [self refreshOverview]; }
- (void)windowDidResignKey:(NSNotification *)note { if (self.showingOverview) [self clearOverview]; }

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
    [self resetAssistance];
    _reviewAfterEvidence = NO;
    _target = nil;
    _edit.stringValue = _summary.stringValue = _evidence.string = @"";
    _evidenceCursor = nil;
}

- (void)clearPage {
    [self clearDetail];
    [_items removeAllItems];
    _listCursor = nil;
}

- (void)dismissSheets {
    NSWindow *typed = _typedSheet.window;
    if (typed.sheetParent) [typed.sheetParent endSheet:typed returnCode:NSModalResponseCancel];
    NSWindow *sheet = _cognitionSheet.window;
    if (sheet.sheetParent) [sheet.sheetParent endSheet:sheet returnCode:NSModalResponseCancel];
    NSWindow *followup = _followupSheet.window;
    if (followup.sheetParent) [followup.sheetParent endSheet:followup returnCode:NSModalResponseCancel];
    NSWindow *automatic = _autoSheet.window;
    if (automatic.sheetParent) [automatic.sheetParent endSheet:automatic returnCode:NSModalResponseCancel];
}

- (void)bind:(NSDictionary *)binding title:(NSString *)title {
    BOOL changed = ![_binding isEqual:binding];
    if (!changed && _online && [_title isEqual:title]) return;
    _online = binding.count != 0;
    if (changed) {
        [self dismissSheets];
        [self serviceChanged];
        _basis = nil;
        ++_revision;
        _busy = NO;
        _overviewListNeedsReload = self.showingOverview;
        [self clearPage];
        [self clearSources];
        _pending = _autoPending = nil;
        [_autoDraft removeAllObjects];
        _query = _keyword.stringValue = @"";
        _section.selectedSegment = 0;
        _notice.stringValue = @"";
    }
    _binding = binding;
    _title = [title copy];
    _role.stringValue = _title ?: @"请先绑定角色与会话";
    if (self.showingOverview) [self refreshOverview];
    else if (_online && _window.visible) { [self fillSources]; [self loadPage:nil]; }
    [self controls];
}

- (void)connectionLost:(NSString *)code {
    if ([code isEqual:@"archived"] || [code isEqual:@"stale_binding"] || [code isEqual:@"not_found"]) {
        [self bind:@{} title:reason(code)];
        return;
    }
    if (!_online) return;
    [self dismissSheets];
    [self serviceChanged];
    ++_revision;
    _online = _busy = NO;
    _overviewListNeedsReload = self.showingOverview;
    [self refreshOverview];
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

- (void)selectSource:(NSDictionary *)source {
    BOOL same = _selectedSource == source ||
        ([_selectedSource[@"source_event_id"] isEqual:source[@"source_event_id"]] &&
         [_selectedSource[@"seq"] isEqual:source[@"seq"]]);
    if (!same) {
        if (_assistFields) {
            _evidence.string = _summary.stringValue = _notice.stringValue = @"";
        }
        [self resetAssistance];
    }
    _selectedSource = source;
}

- (void)clearSources {
    [self selectSource:nil];
    [_sources removeAllObjects];
    [self fillSources];
    [self controls];
}

- (void)selectSourceAtSequence:(NSNumber *)seq {
    NSDictionary *selected = nil;
    for (NSDictionary *source in _sources)
        if ([source[@"seq"] isEqual:seq]) { selected = source; break; }
    [self selectSource:selected];
    [self fillSources];
    [self controls];
}

- (void)replaceSources:(NSArray *)rows {
    NSMutableArray *sources = [NSMutableArray array];
    for (NSDictionary *row in rows) {
        if (![row[@"kind"] isEqual:@"user"] || ![row[@"source_event_id"] isKindOfClass:NSString.class]) continue;
        NSString *content = stringValue(row[@"content"]);
        NSString *preview = [content componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet].firstObject;
        if (preview.length > 52) preview = [preview substringToIndex:[preview rangeOfComposedCharacterSequenceAtIndex:52].location];
        [sources addObject:@{@"source_event_id":row[@"source_event_id"], @"seq":row[@"seq"],
            @"title":[NSString stringWithFormat:@"#%@　%@", row[@"seq"], preview]}];
    }
    if ([_sources isEqual:sources]) return;
    _sources = sources;
    [self fillSources];
}

- (void)open {
    if (!_window) [self build];
    BOOL opening = !_window.visible;
    [_window makeKeyAndOrderFront:nil];
    if (!opening) {
        if (self.showingOverview && !_overviewInFlight) [self refreshOverview];
        return;
    }
    _role.stringValue = _title ?: @"请先绑定角色与会话";
    [self fillSources];
    [self first:nil];
}

- (void)close { if (_window.visible) [_window close]; }
- (void)windowWillClose:(NSNotification *)note {
    [self closeOverview:nil];
    [self dismissSheets];
    [self serviceChanged];
    ++_revision;
    _busy = NO;
    _pending = _autoPending = nil;
    [_autoDraft removeAllObjects];
    [self clearPage];
    [_source removeAllItems];
    _notice.stringValue = @"";
}

- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    if (_busy || !_online || !_window.visible) return;
    _busy = YES;
    [self controls];
    NSMutableDictionary *body = [method hasPrefix:@"proactive_"] ?
        [@{@"binding":@{@"character_id":_binding[@"character_id"], @"conversation_id":_binding[@"conversation_id"]}} mutableCopy] :
        [_binding mutableCopy];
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

- (void)planFollowup:(NSButton *)sender {
    if (!sender.enabled || _followupSheet || !_target) return;
    NSDictionary *selection = @{@"memory_id":_target[@"id"], @"memory_version":_target[@"version"]};
    [self rpc:@"proactive_followup_preview" fields:selection done:^(NSDictionary *reply) {
        if (reply[@"error"]) { self->_notice.stringValue = reason(reply[@"error"]); return; }
        NSAlert *sheet = [NSAlert new];
        sheet.messageText = @"安排一次本机续聊";
        sheet.informativeText = [NSString stringWithFormat:
            @"%@ · %@ · 记忆 v%@\n\n「%@」\n\n在此会话下一次合格的本机搭话机会使用这句邀请，有效期最长 24 小时。确认后替换此会话原来的计划。记忆正文留在记忆窗口，此次续聊没有模型请求。可在「主动陪伴…」撤销。",
            reply[@"character"], reply[@"conversation"], selection[@"memory_version"], reply[@"message"]];
        [sheet addButtonWithTitle:@"确认安排"];
        [sheet addButtonWithTitle:@"取消"];
        self->_followupSheet = sheet;
        NSUInteger revision = self->_revision;
        [sheet beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse result) {
            self->_followupSheet = nil;
            if (result != NSAlertFirstButtonReturn || revision != self->_revision) return;
            NSDictionary *change = @{@"stamp":reply[@"stamp"], @"followup_memory":selection[@"memory_id"],
                @"followup_version":selection[@"memory_version"]};
            NSString *key = NSUUID.UUID.UUIDString;
            [self rpc:@"proactive_configure" fields:@{@"request_key":key, @"expected_version":reply[@"settings_version"],
                @"change":change} done:^(NSDictionary *saved) {
                if ([saved[@"error"] isEqual:@"unavailable"]) {
                    [self rpc:@"proactive_receipt" fields:@{@"request_key":key} done:^(NSDictionary *receipt) {
                        self->_notice.stringValue = receipt[@"version"] ? @"已安排一次本机续聊。" :
                            @"未取得确认回执，可在「主动陪伴…」刷新核对。";
                    }];
                } else self->_notice.stringValue = saved[@"version"] ? @"已安排一次本机续聊。" : reason(saved[@"error"]);
            }];
        }];
    }];
}

- (NSDictionary *)autoSelection {
    if (!_target[@"id"] || !_target[@"version"]) return nil;
    return @{@"memory_id":_target[@"id"], @"memory_version":_target[@"version"]};
}

- (void)toggleAutoItem:(NSButton *)sender {
    NSDictionary *selection = [self autoSelection];
    if (!sender.enabled || !selection) return;
    if ([_autoDraft containsObject:selection]) [_autoDraft removeObject:selection];
    else if (_autoDraft.count < 3) [_autoDraft addObject:selection];
    [self controls];
}

- (void)clearAutoDraft:(id)sender {
    [_autoDraft removeAllObjects];
    [self controls];
}

- (void)saveAutoChange:(NSDictionary *)change version:(NSNumber *)version stamp:(NSArray *)stamp {
    NSMutableDictionary *fields = [change mutableCopy];
    fields[@"stamp"] = stamp;
    _autoPending = @{@"request_key":NSUUID.UUID.UUIDString, @"expected_version":version, @"change":fields};
    [self commitAutoPlan];
}

- (void)commitAutoPlan {
    if (!_autoPending) return;
    NSString *key = _autoPending[@"request_key"];
    BOOL saving = _autoPending[@"change"][@"auto_followup"] != nil;
    [self rpc:@"proactive_configure" fields:_autoPending done:^(NSDictionary *saved) {
        [self rpc:@"proactive_receipt" fields:@{@"request_key":key} done:^(NSDictionary *receipt) {
            if (![receipt[@"auto_followup"] isKindOfClass:NSDictionary.class]) {
                if (saved[@"error"] && ![saved[@"error"] isEqual:@"unavailable"]) {
                    self->_autoPending = nil;
                    self->_notice.stringValue = reason(saved[@"error"]);
                } else self->_notice.stringValue = @"自动续聊尚未取得回执，可重试原请求。";
                return;
            }
            self->_autoPending = nil;
            if (saving) [self->_autoDraft removeAllObjects];
            [self rpc:@"proactive_status" fields:@{} done:^(NSDictionary *status) {
                NSDictionary *current = [status[@"auto_followup"] isKindOfClass:NSDictionary.class] ?
                    status[@"auto_followup"] : nil;
                if (saving && [current[@"key"] isEqual:key] && [current[@"state"] isEqual:@"active"])
                    self->_notice.stringValue = @"自动续聊计划已确认。可随时查看或撤销。";
                else if (!saving)
                    self->_notice.stringValue = @"已取得自动续聊撤销回执。";
                else self->_notice.stringValue = @"已读取原回执，请查看当前计划。";
            }];
        }];
    }];
}

- (void)previewAutoPlan:(NSButton *)sender {
    if (!sender.enabled || _autoSheet) return;
    NSArray *selection = [_autoDraft copy];
    [self rpc:@"proactive_auto_followup_preview" fields:@{@"items":selection} done:^(NSDictionary *reply) {
        if (reply[@"error"]) { self->_notice.stringValue = reason(reply[@"error"]); return; }
        NSMutableArray *lines = [NSMutableArray arrayWithObject:
            [NSString stringWithFormat:@"%@ · %@\n有效期自确认起最多 7 天，共 %@ 次。同角色自动邀请至少间隔 24 小时。\n每项最多一次，记忆较早到期时以记忆期限为准。",
                reply[@"character"], reply[@"conversation"], reply[@"maximum"]]];
        for (NSDictionary *item in reply[@"items"]) {
            NSString *deadline = autoDate(item[@"valid_until"]);
            [lines addObject:[NSString stringWithFormat:@"%@ v%@\n%@\n「%@」%@",
                autoTopic(item[@"topic"]), item[@"memory_version"], item[@"content"], item[@"message"],
                deadline.length ? [@"\n记忆有效至 " stringByAppendingString:deadline] : @""]];
        }
        [lines addObject:@"确认后替换此角色此前的自动续聊计划。可在「查看自动续聊计划…」撤销单项或全部。邀请使用本机固定短句，模型出站为零。"];
        NSAlert *sheet = [NSAlert new];
        sheet.messageText = @"确认本机自动续聊";
        sheet.accessoryView = autoText([lines componentsJoinedByString:@"\n\n"], @"自动续聊授权详情", 300);
        [sheet addButtonWithTitle:@"确认自动续聊"];
        [sheet addButtonWithTitle:@"取消"];
        self->_autoSheet = sheet;
        NSUInteger revision = self->_revision;
        [sheet beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse result) {
            self->_autoSheet = nil;
            if (result != NSAlertFirstButtonReturn || revision != self->_revision) return;
            [self saveAutoChange:@{@"auto_followup":selection, @"preview":reply[@"preview"]}
                version:reply[@"settings_version"] stamp:reply[@"stamp"]];
        }];
    }];
}

- (void)viewAutoPlan:(NSButton *)sender {
    if (!sender.enabled || _autoSheet) return;
    [self rpc:@"proactive_status" fields:@{} done:^(NSDictionary *status) {
        if (status[@"error"]) { self->_notice.stringValue = reason(status[@"error"]); return; }
        NSDictionary *plan = [status[@"auto_followup"] isKindOfClass:NSDictionary.class] ? status[@"auto_followup"] : nil;
        BOOL active = [plan[@"state"] isEqual:@"active"];
        NSPopUpButton *choices = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(0,0,300,28)];
        choices.accessibilityLabel = @"要撤销的自动续聊项目";
        NSMutableArray *lines = [NSMutableArray arrayWithObject:[NSString stringWithFormat:@"%@ · %@",
            status[@"character"], status[@"conversation"]]];
        if (plan) {
            [lines addObject:[NSString stringWithFormat:@"%@ · 剩余 %@ 次 · 有效至 %@",
                active ? @"已确认" : @"已失效", plan[@"remaining"], autoDate(plan[@"expires_at"])]];
            for (NSDictionary *item in plan[@"items"]) {
                NSString *topic = autoTopic(item[@"topic"]);
                NSString *title = topic ? [NSString stringWithFormat:@"%@ v%@",topic,item[@"memory_version"]] :
                    [NSString stringWithFormat:@"第 %@ 项",item[@"position"]];
                NSString *state = (@{@"waiting":@"等待机会", @"used":@"已使用", @"invalid":@"已失效"})[item[@"state"]];
                [lines addObject:[NSString stringWithFormat:@"%@ · %@ · 有效至 %@", title, state, autoDate(item[@"expires_at"])]];
                if (active && topic) {
                    [choices addItemWithTitle:title];
                    choices.lastItem.representedObject = item[@"position"];
                }
            }
        } else [lines addObject:@"此会话没有自动续聊计划。可从「有效记忆」逐项选择。"];
        NSAlert *sheet = [NSAlert new];
        sheet.messageText = @"本机自动续聊计划";
        NSScrollView *details = autoText([lines componentsJoinedByString:@"\n\n"], @"自动续聊计划详情", 190);
        if (choices.numberOfItems) {
            NSView *accessory = [[NSView alloc] initWithFrame:NSMakeRect(0,0,450,224)];
            [details setFrameOrigin:NSMakePoint(0,34)];
            [accessory addSubview:details];
            [accessory addSubview:choices];
            sheet.accessoryView = accessory;
        } else sheet.accessoryView = details;
        [sheet addButtonWithTitle:@"关闭"];
        if (active) {
            [sheet addButtonWithTitle:@"撤销全部"];
            if (choices.numberOfItems) [sheet addButtonWithTitle:@"撤销所选项"];
        }
        self->_autoSheet = sheet;
        NSUInteger revision = self->_revision;
        [sheet beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse result) {
            self->_autoSheet = nil;
            if (!active || revision != self->_revision ||
                (result != NSAlertSecondButtonReturn && result != NSAlertThirdButtonReturn)) return;
            NSMutableDictionary *ref = [@{@"key":plan[@"key"]} mutableCopy];
            if (result == NSAlertThirdButtonReturn) {
                if (!choices.selectedItem.representedObject) return;
                ref[@"position"] = choices.selectedItem.representedObject;
            }
            [self saveAutoChange:@{@"revoke_auto_followup":ref} version:status[@"settings"][@"version"] stamp:status[@"stamp"]];
        }];
    }];
}

- (void)cognition:(id)sender {
    [self rpc:@"cognition_status" fields:@{} done:^(NSDictionary *r){
        if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); return; }
        [self showCognition:r];
    }];
}

- (void)configurePolicy:(NSDictionary *)state {
    NSAlert *sheet = [NSAlert new];
    _cognitionSheet = sheet;
    sheet.messageText = [NSString stringWithFormat:@"%@ · 记忆与文字聊天", _title];
    sheet.informativeText = @"开启后，静默 45 秒或满 4 轮时，可向文字服务发送本角色的新消息用于提取。仅存本机指提取后不把记忆提供给文字聊天。涉及他人、敏感内容或冲突时，先由你审核。";
    NSDictionary *usage = state[@"batch"];
    NSDictionary *existing = overviewObject(usage[@"categories"]);
    NSMutableDictionary *choices = [NSMutableDictionary dictionary];
    NSMutableArray *rows = [NSMutableArray array];
    NSArray *keys = @[@"preference", @"plan", @"people"];
    NSArray *names = @[@"偏好习惯", @"日程计划", @"人物关系与第三方"];
    for (NSUInteger i=0; i<keys.count; ++i) {
        NSPopUpButton *select = [NSPopUpButton new];
        [select setAccessibilityLabel:names[i]];
        NSArray *titles = @[@"审核后仅存本机", @"审核后用于文字聊天", @"自动保存 · 仅存本机", @"自动保存并用于文字聊天"];
        for (NSUInteger j=0; j<(i==2 ? 2 : 4); ++j) [select addItemWithTitle:titles[j]];
        NSDictionary *setting = existing[keys[i]];
        NSInteger option = setting ? ([setting[@"auto"] boolValue] ? 2 : 0) + [setting[@"chat"] boolValue] : (i==2 ? 0 : 3);
        [select selectItemAtIndex:option];
        choices[keys[i]] = select;
        NSTextField *label = [NSTextField labelWithString:names[i]];
        [label.widthAnchor constraintEqualToConstant:140].active=YES;
        [rows addObject:[NSStackView stackViewWithViews:@[label,select]]];
    }
    NSTextField *limit = [NSTextField textFieldWithString:[usage[@"limit"] stringValue] ?: @"60"];
    [limit.widthAnchor constraintEqualToConstant:64].active=YES;
    [limit setAccessibilityLabel:@"每日请求上限"];
    [rows addObject:[NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"每日请求上限"],limit,
        [NSTextField labelWithString:[NSString stringWithFormat:@"1–600 次　今日已用 %@ 次",usage[@"used"] ?: @0]]]]];
    NSStackView *panel = [NSStackView stackViewWithViews:rows];
    panel.orientation = NSUserInterfaceLayoutOrientationVertical;
    panel.alignment = NSLayoutAttributeLeading;
    panel.frame = NSMakeRect(0,0,420,138);
    sheet.accessoryView = panel;
    [sheet addButtonWithTitle:@"核对授权"]; [sheet addButtonWithTitle:@"取消"];
    NSUInteger revision = _revision;
    [sheet beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
        self->_cognitionSheet = nil;
        if (response != NSAlertFirstButtonReturn || revision != self->_revision || !self->_window.visible) return;
        NSInteger value = limit.integerValue;
        if (value < 1 || value > 600 || ![limit.stringValue isEqual:@(value).stringValue]) {
            self->_notice.stringValue = @"每日上限请填写 1 到 600 的整数。";
            return;
        }
        NSMutableDictionary *categories = [NSMutableDictionary dictionary];
        NSMutableArray *lines = [NSMutableArray array];
        for (NSString *key in keys) {
            NSPopUpButton *select = choices[key];
            NSInteger index = select.indexOfSelectedItem;
            categories[key] = @{@"auto":@(index >= 2), @"chat":@(index % 2 == 1)};
            [lines addObject:[NSString stringWithFormat:@"%@　%@",names[[keys indexOfObject:key]],select.titleOfSelectedItem]];
        }
        NSDictionary *args = @{@"categories":categories, @"limit":@(value)};
        [self rpc:@"cognition_policy_review" fields:args done:^(NSDictionary *r) {
            if (r[@"error"]) { self->_notice.stringValue=reason(r[@"error"]); return; }
            NSAlert *confirm = [NSAlert new];
            self->_cognitionSheet = confirm;
            confirm.messageText = @"确认此角色的记忆设置？";
            confirm.informativeText = [NSString stringWithFormat:
                @"%@\n\n%@（%@）按量计费，每天最多 %@ 次请求，提取每批最多 4 条完整消息，每次最多 %@ 输出 tokens。自动保存前另将候选和对应原话发往同一服务的 %@ 独立复核，单独计次计费。开启计划自动保存和聊天使用时，明确改期会一并发送本次授权内原定当天的本人计划摘要，用于匹配，更新仍需确认。复核未通过则待审。切会话或关窗后仍可处理，最长排队 24 小时。\n只处理授权后的新消息。替换旧后台授权，不补发旧消息。收紧聊天用途会停用对应的类别许可，逐条拒绝始终有效。可随时撤销。",
                [lines componentsJoinedByString:@"\n"],r[@"model"],r[@"messages_url"],r[@"batch_limit"],r[@"max_tokens"],r[@"review_model"]];
            [confirm addButtonWithTitle:@"保存并开启"]; [confirm addButtonWithTitle:@"取消"];
            [confirm beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse answer) {
                self->_cognitionSheet=nil;
                if (answer!=NSAlertFirstButtonReturn || revision!=self->_revision || !self->_window.visible) return;
                NSMutableDictionary *terms = [args mutableCopy];
                terms[@"review"] = r[@"review"];
                [self rpc:@"cognition_policy_authorize" fields:terms done:^(NSDictionary *reply){
                    if (reply[@"error"]) self->_notice.stringValue=reason(reply[@"error"]);
                    else [self showCognition:reply];
                }];
            }];
        }];
    }];
}

- (void)showCognition:(NSDictionary *)state {
    BOOL local = [state[@"mode"] isEqual:@"local"];
    BOOL closed = [state[@"mode"] isEqual:@"closed"];
    NSAlert *sheet = [NSAlert new];
    _cognitionSheet = sheet;
    sheet.messageText = [NSString stringWithFormat:@"持续认知 · %@",_title];
    sheet.informativeText = discoverySummary(state);
    _opportunities = [NSPopUpButton new];
    for (NSDictionary *item in state[@"items"]) {
        NSString *status = stringValue(item[@"review_status"]).length ? item[@"review_status"] : item[@"status"];
        if ([item[@"kind"] isEqual:@"full_message"]) {
            if ([status hasPrefix:@"memory_api_"]) status = reason(status);
            else if ([status isEqual:@"invalid_output"]) status = @"模型建议未通过原文核对";
            else if ([status isEqual:@"accepted"]) status = @"已采纳";
            else if ([status isEqual:@"rejected"]) status = @"已拒绝";
            else if ([status isEqual:@"no_candidate"]) status = @"未提取到候选";
            else if ([status isEqual:@"pending"]) status = [item[@"review_status"] isEqual:@"pending"] ? @"候选待审" : @"等待提取";
            else if ([status isEqual:@"queue_full"]) status = @"队列已满，未提取";
        }
        NSString *title = [NSString stringWithFormat:@"#%@ · %@ · %@ · %@",item[@"seq"],
            [item[@"kind"] isEqual:@"observation"] ? @"待核对观察" : ([item[@"kind"] isEqual:@"full_message"] ? @"完整消息" : @"本人事实"),status,
            stringValue(item[@"text"]).length ? item[@"text"] : @"来源已失效"];
        [_opportunities addItemWithTitle:title];
        _opportunities.lastItem.representedObject = item;
    }
    if (!_opportunities.numberOfItems) [_opportunities addItemWithTitle:@"此会话暂无机会"];
    _cognitionAction = [NSPopUpButton new];
    [_cognitionAction setAccessibilityLabel:@"持续认知操作"];
    [_opportunities setAccessibilityLabel:@"认知机会"];
    NSDictionary *names = @{@"policy":@"设置记忆类别与每日预算…", @"refresh":@"刷新状态", @"local":closed ? @"开启本机来源登记" : @"恢复本机来源登记", @"paused":@"暂停发现与提取",
        @"closed":@"关闭持续认知", @"review":@"核对后台模型授权…", @"api_review":@"核对云端完整消息授权…", @"follow_review":@"核对同角色跨会话授权…", @"batch_review":@"核对批次提取与逐条审核…", @"daily_review":@"核对日常自动保存与聊天使用…", @"revoke":@"撤销后台模型授权",
        @"older":@"更早的机会", @"source":@"核对所选来源", @"ignore":@"忽略所选机会"};
    NSMutableArray *actions = [NSMutableArray arrayWithObjects:@"refresh", local ? @"paused" : @"local", nil];
    if ([state[@"next_cursor"] isKindOfClass:NSNumber.class]) [actions addObject:@"older"];
    if (!closed) [actions addObject:@"closed"];
    BOOL development = [state[@"dev_continuous"] isEqual:@YES];
    BOOL policy = local && [state[@"batch_available"] boolValue];
    if (policy) [actions insertObject:@"policy" atIndex:0];
    if (local && development) {
        [actions addObject:@"follow_review"];
        if ([state[@"batch_available"] boolValue]) [actions addObject:@"batch_review"];
        if ([state[@"daily_available"] boolValue]) [actions addObject:@"daily_review"];
    } else if (local && !policy) {
        [actions addObject:@"review"];
        if (state[@"full_message_api"] || state[@"memory_api"] || state[@"memory_api_error"]) [actions addObject:@"api_review"];
        if ([state[@"cognition_follow"] isEqual:@1]) [actions addObject:@"follow_review"];
    }
    if (state[@"maximum"] == NSNull.null || [state[@"maximum"] integerValue] > 0)
        [actions addObject:@"revoke"];
    if ([state[@"items"] count]) [actions addObjectsFromArray:@[@"source",@"ignore"]];
    for (NSString *key in actions) { [_cognitionAction addItemWithTitle:names[key]]; _cognitionAction.lastItem.representedObject=key; }
    NSMutableArray *views = [NSMutableArray arrayWithObjects:_opportunities,_cognitionAction,nil];
    if (policy || development) {
        [views addObject:[NSTextField labelWithString:@"可按角色配置提取、自动保存和文字聊天用途。"]];
    } else {
        _maximum = [NSPopUpButton new]; _days = [NSPopUpButton new];
        for (int i=1; i<=8; ++i) [_maximum addItemWithTitle:[NSString stringWithFormat:@"%d 次",i]];
        [_maximum selectItemAtIndex:MIN(7, MAX(2,[state[@"used"] integerValue]-1))];
        for (int i=1; i<=7; ++i) [_days addItemWithTitle:[NSString stringWithFormat:@"%d 天",i]];
        NSStackView *limits = [NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"授权累计上限"],_maximum,
            [NSTextField labelWithString:@"有效期"],_days]];
        [views addObject:limits];
    }
    NSStackView *panel = [NSStackView stackViewWithViews:views];
    panel.orientation = NSUserInterfaceLayoutOrientationVertical;
    panel.alignment = NSLayoutAttributeLeading;
    panel.frame = NSMakeRect(0,0,430,100);
    [_opportunities.widthAnchor constraintEqualToConstant:420].active=YES;
    sheet.accessoryView = panel;
    [sheet addButtonWithTitle:@"执行所选操作"]; [sheet addButtonWithTitle:@"返回记忆"];
    NSUInteger revision = _revision;
    [sheet beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
        self->_cognitionSheet=nil;
        if (response!=NSAlertFirstButtonReturn || revision!=self->_revision || !self->_window.visible) return;
        NSString *action = self->_cognitionAction.selectedItem.representedObject;
        if ([action isEqual:@"policy"]) { [self configurePolicy:state]; return; }
        if ([action isEqual:@"refresh"]) { [self cognition:nil]; return; }
        NSDictionary *item = self->_opportunities.selectedItem.representedObject;
        if ([action isEqual:@"source"]) {
            if (!stringValue(item[@"text"]).length) { self->_notice.stringValue=@"来源已失效"; return; }
            [self selectSource:@{@"seq":item[@"seq"],@"source_event_id":item[@"source_event_id"],@"title":item[@"text"]}];
            [self fillSources]; [self controls];
            if ([item[@"kind"] isEqual:@"observation"]) [self observe:nil];
            else [self assistance:self->_assist];
            return;
        }
        if ([action isEqual:@"batch_review"] || [action isEqual:@"review"] || [action isEqual:@"api_review"] || [action isEqual:@"follow_review"] || [action isEqual:@"daily_review"]) {
            NSDictionary *terms = development ? @{@"maximum":NSNull.null, @"days":NSNull.null} :
                @{@"maximum":@(self->_maximum.indexOfSelectedItem+1),@"days":@(self->_days.indexOfSelectedItem+1)};
            [self reviewContinuous:terms
                 api:![action isEqual:@"review"] follow:([action isEqual:@"follow_review"] || [action isEqual:@"daily_review"]) daily:[action isEqual:@"daily_review"] batch:[action isEqual:@"batch_review"] nativeConfig:nativeDiscoveryConfig(state)];
            return;
        }
        NSString *method=@"cognition_mode";
        NSDictionary *args=@{@"revision":state[@"revision"],@"mode":action};
        if ([action isEqual:@"older"]) { method=@"cognition_history"; args=@{@"before":state[@"next_cursor"]}; }
        if ([action isEqual:@"revoke"]) { method=@"cognition_revoke"; args=@{@"revision":state[@"revision"]}; }
        if ([action isEqual:@"ignore"]) { method=@"cognition_ignore"; args=@{@"source_event_id":item[@"source_event_id"]}; }
        [self rpc:method fields:args done:^(NSDictionary *r){
            if (r[@"error"]) self->_notice.stringValue=reason(r[@"error"]);
            else [self showCognition:r];
        }];
    }];
}

- (void)reviewContinuous:(NSDictionary *)limits api:(BOOL)api follow:(BOOL)follow daily:(BOOL)daily batch:(BOOL)batch nativeConfig:(BOOL)nativeConfig {
    NSString *review = follow ? @"cognition_follow_review" : (api ? @"cognition_api_review" : @"cognition_review");
    NSString *authorize = follow ? @"cognition_follow_authorize" : (api ? @"cognition_api_authorize" : @"cognition_authorize");
    if (batch) { review = @"cognition_batch_review"; authorize = @"cognition_batch_authorize"; }
    if (daily) { review = @"cognition_daily_review"; authorize = @"cognition_daily_authorize"; }
    [self rpc:review fields:limits done:^(NSDictionary *r){
        if (r[@"error"]) {
            self->_notice.stringValue = [r[@"error"] isEqual:@"memory_api_unconfigured"] ?
                discoveryConfigurationHint(nativeConfig) : reason(r[@"error"]);
            return;
        }
        NSAlert *sheet=[NSAlert new];
        self->_cognitionSheet=sheet;
        sheet.messageText=api ? @"授权云端 API 发现待审记忆" : @"授权后台提取待审记忆";
        if (api) {
            BOOL unlimited = [r[@"unlimited"] isEqual:@YES];
            NSString *terms = unlimited ? @"开发版不限次数、无到期日，按实际使用计费，直至撤销或授权失效。" :
                [NSString stringWithFormat:@"累计上限 %@ 次，期限 %@ 天。失败仍计次。", r[@"maximum"], r[@"days"]];
            if ([r[@"keep_pending"] isEqual:@YES])
                terms = [terms stringByAppendingString:@"保留本会话同一授权范围内仍有效的排队消息。"];
            sheet.informativeText=[NSString stringWithFormat:@"%@ · API 完整消息提取\n授权后，%@新完成的一整条本人消息可送至 %@ / %@。每条最多 1000 个字符、4096 字节，模型可提出零条或一条待审候选，包括日常事实、共同命名、单次进展和共同经历中本人当时的感受。进展会保留整条原话，可能包含他人的安排，请逐条核对。聊天引用已保存记忆时另行核对版本和用途。\n接收地址：%@\n凭据引用：%@\n%@间隔至少 10 分钟。",
                self->_title,follow ? @"同一角色在当前及以后切换到的会话中" : @"此会话",r[@"provider"],r[@"model"],r[@"messages_url"],r[@"credential_ref"],terms];
        } else sheet.informativeText=[NSString stringWithFormat:@"%@ · continuous_memory\n只处理授权后本会话各获准客户端的新完成消息。固定指令与完整一条本人事实会送至 %@ / %@，%@。凭据 %@ / %@。\n六个主题为饮品、饮食、阅读、交流、工作日、日常作息。例：“工作日里，我更爱喝冰滴咖啡。”混合内容跳过，最长 180 字、720 字节。\n累计上限 %@ 次，期限 %@ 天，间隔至少 10 分钟，每次最多 %@ tokens。失败仍计次。结果由你审核。",
            self->_title,r[@"provider"],r[@"model"],r[@"messages_url"],r[@"credential_source"],r[@"credential_target"][@"credential_ref"],
            r[@"maximum"],r[@"days"],r[@"max_tokens"]];
        if (daily) {
            if (![r[@"daily_policy"] isEqual:@"daily_owner_v2"]) return;
            sheet.messageText = @"开启日常自动保存并允许文字聊天使用？";
            sheet.informativeText = [NSString stringWithFormat:
                @"此角色今后完成的整条本人消息可发送至 %@（%@），每次最多 %@ tokens，至少间隔 10 分钟。不限次数、无到期日，按量计费。\n明确无冲突的本人偏好、指定日期的本人计划会自动保存，允许同一文字服务在聊天中使用。其他候选仍需逐项确认。\n这会替换旧的后台授权。撤销后台授权可停止新增，已有版本需在「文字聊天用途」单独撤销。",
                r[@"messages_url"], r[@"model"], r[@"max_tokens"]];
        }
        if (batch) {
            if (![r[@"discovery_rules"] isEqual:@"memory_batch_v1"]) return;
            sheet.messageText = @"开启批次提取与逐条审核？";
            sheet.informativeText = [NSString stringWithFormat:
                @"替换旧的后台授权。此角色今后各会话新完成的本人消息，静默 45 秒或满 4 轮后，每批最多发送 4 条完整消息给 %@（%@）。每批最多 %@ tokens，按量计费，本机每天最多 60 批。切换会话或关窗后仍可发送，排队最长 24 小时。无到期日，随时可撤销。\n每批最多提出 6 项。相同事实可在本机合并证据。新增和冲突更新均须逐项审核，文字聊天用途另行授权。",
                r[@"messages_url"], r[@"model"], r[@"max_tokens"]];
        }
        if (follow) sheet.informativeText = [sheet.informativeText stringByAppendingString:
            @"\n切换会话会终止旧会话的排队任务。授权随同一角色延续，可随时撤销。"];
        [sheet addButtonWithTitle:daily ? @"允许自动保存和聊天使用" : ([r[@"keep_pending"] isEqual:@YES] ? @"授权并保留排队消息" : @"授权未来新消息")]; [sheet addButtonWithTitle:@"取消"];
        NSUInteger generation=self->_revision;
        [sheet beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse response){
            self->_cognitionSheet=nil;
            if (response!=NSAlertFirstButtonReturn || generation!=self->_revision || !self->_window.visible) return;
            NSMutableDictionary *args=[limits mutableCopy]; args[@"review"]=r[@"review"];
            [self rpc:authorize fields:args done:^(NSDictionary *reply){
                if (reply[@"error"]) self->_notice.stringValue=reason(reply[@"error"]);
                else [self showCognition:reply];
            }];
        }];
    }];
}

- (void)observationTopicChanged:(NSPopUpButton *)sender {
    _observationSheet.buttons.firstObject.enabled = (sender.selectedItem.representedObject != nil);
}

- (void)observe:(id)sender {
    NSDictionary *src = _source.selectedItem.representedObject;
    if (!src) return;
    NSDictionary *source = @{@"source_event_id":src[@"source_event_id"], @"seq":src[@"seq"]};
    [self rpc:@"observation_source" fields:source done:^(NSDictionary *r) {
        if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); return; }
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"记录角色行为观察";
        NSString *suggestion = stringValue(r[@"suggested_topic"]);
        alert.informativeText = suggestion.length
            ? @"本机根据你的原话预选了一个主题。请核对她实际做过的事和原文，主题可以改。确认后只提交待审。"
            : @"选择你描述她实际做法的完整陈述，核对回复和主题。确认后只提交待审。";
        [alert addButtonWithTitle:@"我确认并提交待审"];
        [alert addButtonWithTitle:@"取消"];
        NSTextView *(^reader)(NSString *) = ^NSTextView *(NSString *content) {
            NSTextView *view = [[NSTextView alloc] initWithFrame:NSMakeRect(0,0,440,74)];
            view.editable = NO;
            view.string = content;
            view.textContainer.widthTracksTextView = YES;
            return view;
        };
        NSTextView *original = reader(r[@"text"]);
        NSPopUpButton *topics = [NSPopUpButton new];
        for (NSDictionary *topic in r[@"topics"]) {
            NSString *field = [topic[@"field"] isEqual:@"expression_style"] ? @"表达风格" : @"互动偏好";
            [topics addItemWithTitle:[NSString stringWithFormat:@"%@ · %@",field,topic[@"label"]]];
            topics.lastItem.representedObject = topic[@"id"];
            if ([suggestion isEqual:topic[@"id"]]) [topics selectItem:topics.lastItem];
        }
        if (!suggestion.length) {
            [topics addItemWithTitle:@"请选择观察主题"];
            [topics selectItem:topics.lastItem];
        }
        topics.target = self;
        topics.action = @selector(observationTopicChanged:);
        NSView *panel = [[NSView alloc] initWithFrame:NSMakeRect(0,0,440,227)];
        NSArray *views = @[reader(r[@"reply"]), original];
        for (NSUInteger n=0; n<2; n++) {
            NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(0,30+n*100,440,74)];
            scroll.hasVerticalScroller = YES;
            scroll.documentView = views[n];
            [panel addSubview:scroll];
            NSTextField *label = [NSTextField labelWithString:n ? @"本人原文（可选段）" : @"同回合已提交的角色回复"];
            [label setFrameOrigin:NSMakePoint(0,105+n*100)];
            [panel addSubview:label];
        }
        topics.frame = NSMakeRect(0,0,300,27);
        [panel addSubview:topics];
        alert.accessoryView = panel;
        self->_observationSheet = alert;
        self->_observationTopics = topics;
        [self observationTopicChanged:topics];
        [original setSelectedRange:NSMakeRange(0,original.string.length)];
        NSUInteger generation = self->_revision;
        [alert beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse response) {
            self->_observationSheet = nil; self->_observationTopics = nil;
            if (response != NSAlertFirstButtonReturn || generation != self->_revision || !self->_window.visible) return;
            if (!topics.selectedItem.representedObject) return;
            NSRange range = original.selectedRange;
            if (!range.length) { self->_notice.stringValue = @"请选择完整观察原文"; return; }
            NSUInteger start = [[original.string substringToIndex:range.location] lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding]/4;
            NSUInteger length = [[original.string substringWithRange:range] lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding]/4;
            NSMutableDictionary *fields = [source mutableCopy];
            [fields addEntriesFromDictionary:@{@"topic":topics.selectedItem.representedObject, @"review":r[@"review"],
                                               @"start":@(start), @"end":@(start+length), @"confirmed":@YES}];
            [self rpc:@"observation_record" fields:fields done:^(NSDictionary *reply) {
                if (reply[@"error"]) { self->_notice.stringValue = reason(reply[@"error"]); return; }
                self->_section.selectedSegment = 0;
                [self loadPage:nil selectID:reply[@"candidate_id"] autoSelect:YES];
            }];
        }];
    }];
}

- (void)sourceChanged:(id)sender {
    [self selectSource:_source.selectedItem.representedObject];
    [self controls];
}
- (NSURL *)requestURL {
    return [self draftURL:[@"request-" stringByAppendingString:stringValue(_binding[@"conversation_id"])]];
}

- (void)resetAssistance {
    _updateTarget = _assistFields = _assistPlan = nil;
    _original = nil;
    _recallPlan = nil;
}

- (void)assistance:(id)sender {
    if (sender == _restore || sender == _cancelExtraction) {
        NSString *key = [NSString stringWithContentsOfURL:[self requestURL] encoding:NSUTF8StringEncoding error:nil];
        if (!key.length) { _notice.stringValue = @"本会话没有已确认的提取请求"; return; }
        [self rpc:sender == _restore ? @"assisted_receipt" : @"assisted_cancel" fields:@{@"request_key":key}
            done:^(NSDictionary *r){ [self extractionReceipt:r]; }];
        return;
    }
    if (sender == _disableExtraction) {
        [self rpc:@"assisted_disable" fields:@{} done:^(NSDictionary *r){
            [self resetAssistance];
            self->_notice.stringValue = r[@"error"] ? reason(r[@"error"]) : @"已停用模型提取";
        }];
        return;
    }
    if (sender == _assist) {
        NSDictionary *selected = !self.candidates && _target[@"typed"] ? _target : nil;
        [self clearDetail];
        NSDictionary *src = _source.selectedItem.representedObject;
        if (!src) return;
        // AppKit can deliver the popup action after the assisted-source reply.
        [self selectSource:src];
        _updateTarget = selected;
        NSDictionary *fields = @{@"source_event_id":src[@"source_event_id"], @"seq":src[@"seq"]};
        _assistFields = fields;
        [self rpc:@"assisted_source" fields:fields done:^(NSDictionary *r){
            if (self->_assistFields != fields) return;
            if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); return; }
            self->_original = r[@"text"];
            self->_evidence.string = self->_original;
            [self->_evidence setSelectedRange:NSMakeRange(0,self->_original.length)];
            [self->_window makeFirstResponder:self->_evidence];
            self->_notice.stringValue = self->_updateTarget ?
                @"将更新所选事项。如需新建，请从待审候选页开始提取。" : @"请选择完整的本人原话，再核对发送内容。";
        }];
        return;
    }
    if (sender == _preview) {
        NSRange range = _evidence.selectedRange;
        if (!_original || ![_original isEqual:_evidence.string] || !range.length) return;
        NSString *prefix = [_original substringToIndex:range.location];
        NSString *selected = [_original substringWithRange:range];
        NSUInteger start = [prefix lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding]/4;
        NSUInteger end = start + [selected lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding]/4;
        _assistFields = @{@"source_event_id":_assistFields[@"source_event_id"], @"seq":_assistFields[@"seq"],
                          @"start":@(start), @"end":@(end), @"request_key":NSUUID.UUID.UUIDString, @"renderer_pid":@(NSProcessInfo.processInfo.processIdentifier)};
        [self previewExtraction];
        return;
    }
    if (sender == _authorize && _assistPlan) {
        NSDictionary *plan = _assistPlan;
        [self rpc:@"assisted_authorize" fields:@{@"review":_assistPlan[@"review"], @"max_calls":@(_budget.indexOfSelectedItem+1)}
            done:^(NSDictionary *r){
                if (self->_assistPlan != plan) return;
                if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); return; }
                [self previewExtraction];
            }];
        return;
    }
    if (sender == _confirmExtraction && [_assistPlan[@"authorized"] boolValue]) {
        NSString *key = _assistFields[@"request_key"];
        NSURL *url = [self requestURL];
        if (!url || ![key writeToURL:url atomically:YES encoding:NSUTF8StringEncoding error:nil]) {
            _notice.stringValue = @"无法保存本机对账键"; return;
        }
        NSMutableDictionary *fields = [_assistFields mutableCopy];
        fields[@"preview"] = _assistPlan[@"preview"]; fields[@"request_key"] = key;
        [self resetAssistance];
        [self rpc:@"assisted_confirm" fields:fields done:^(NSDictionary *r){
            [self extractionReceipt:r];
            if ([r[@"status"] isEqual:@"admitted"]) [self pollExtraction:key revision:self->_revision];
        }];
    }
}

- (void)previewExtraction {
    NSDictionary *fields = _assistFields;
    NSMutableDictionary *selection = [fields mutableCopy];
    if (_updateTarget) {
        selection[@"memory_id"] = _updateTarget[@"id"];
        selection[@"memory_version"] = _updateTarget[@"version"];
    }
    [self rpc:_updateTarget ? @"assisted_update_preview" : @"assisted_preview" fields:selection done:^(NSDictionary *r){
        if (self->_assistFields != fields) return;
        if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); return; }
        self->_assistPlan = r;
        self->_evidence.string = [NSString stringWithFormat:@"固定指令\n%@\n\n准确选段\n%@",r[@"instruction"],r[@"text"]];
        self->_summary.stringValue = [NSString stringWithFormat:@"用途 memory_extraction　%@ / %@\n%@　凭据 %@ / %@（代次 %@）\n已用 %@ 次，获准累计 %@ 次，单次上限 %@ tokens",
            r[@"provider"],r[@"model"],r[@"messages_url"],r[@"credential_target"][@"credential_ref"],r[@"credential_source"],r[@"credential_generation"],
            r[@"used"],r[@"max_calls"],r[@"max_tokens"]];
        if ([r[@"discovery_rules"] isEqual:@"memory_extraction_v3"]) {
            NSString *target = self->_updateTarget ? [NSString stringWithFormat:@"更新 v%@　%@（仅本机）",
                self->_updateTarget[@"version"],self->_updateTarget[@"content"]] : @"新建独立事项";
            self->_evidence.string = [NSString stringWithFormat:@"%@\n%@　Thinking %@　原流 %@ 字节　公开 %@ 字符\n%@",
                target,r[@"discovery_rules"],r[@"thinking_effort"],r[@"raw_limit"],r[@"public_chars"],self->_evidence.string];
        }
        self->_notice.stringValue = @"仅检查已知受限模式，请核对选段中的主体和私人信息。";
    }];
}

- (void)pollExtraction:(NSString *)key revision:(NSUInteger)revision {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 450*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (self->_revision != revision || !self->_window.visible) return;
        if (self->_busy) { [self pollExtraction:key revision:revision]; return; }
        [self rpc:@"assisted_receipt" fields:@{@"request_key":key} done:^(NSDictionary *r){
            if ([r[@"status"] isEqual:@"admitted"]) [self pollExtraction:key revision:revision];
            else [self extractionReceipt:r];
        }];
    });
}

- (void)extractionReceipt:(NSDictionary *)r {
    if (r[@"error"]) { _notice.stringValue = reason(r[@"error"]); return; }
    NSString *cid = stringValue(r[@"candidate_id"]);
    _notice.stringValue = [NSString stringWithFormat:@"提取状态 %@　%@",r[@"status"],
                          r[@"sent_at"] != NSNull.null ? @"已出站" : @"无已登记出站"];
    if (cid.length) {
        _section.selectedSegment = 0;
        [self rpc:@"memory_inspect" fields:@{@"candidate_id":cid} done:^(NSDictionary *detail){
            if (detail[@"error"]) { self->_notice.stringValue = reason(detail[@"error"]); return; }
            if (![detail[@"status"] isEqual:@"pending"]) { [self loadPage:nil]; return; }
            [self clearPage];
            [self->_items addItemWithTitle:stringValue(detail[@"content"])];
            self->_items.selectedItem.representedObject = detail;
            [self show:detail];
        }];
    }
}

- (void)clearAccepted {
    _accepted = nil;
    _validUntil = nil;
    _verifyAccepted = _canReviewAccepted = _reviewAfterEvidence = NO;
}

- (BOOL)watchingUse { return _window.visible && (_accepted || (_target && !self.candidates && [_target[@"assisted"] boolValue])); }

- (void)serviceChanged {
    ++_useEpoch;
    _serviceRevision = nil;
    if (_accepted || _recallPlan) _notice.stringValue = @"配置已变化，可重新查看记忆和核对用途。";
    [self clearAccepted];
    _recallPlan = nil;
    _routeAllowsMemory = NO;
    [self controls];
}

- (void)observeBasis:(NSArray *)basis route:(NSDictionary *)route {
    if (![basis isKindOfClass:NSArray.class]) basis = nil;
    NSString *revision = route[@"service_revision"];
    if (revision && _serviceRevision && ![_serviceRevision isEqual:revision]) [self serviceChanged];
    if (revision) _serviceRevision = revision;
    BOOL allowed = [route[@"memory_available"] boolValue];
    if ([_basis isEqual:basis] && allowed == _routeAllowsMemory &&
        (!_validUntil || NSDate.date.timeIntervalSince1970 * 1000 < _validUntil.doubleValue)) return;
    if (_basis.count == 4 && basis.count == 4 &&
        (![_basis[0] isEqual:basis[0]] || ![_basis[2] isEqual:basis[2]] || ![_basis[3] isEqual:basis[3]]))
        [self serviceChanged];
    if ((_basis && ![_basis isEqual:basis]) || allowed != _routeAllowsMemory ||
        (_validUntil && NSDate.date.timeIntervalSince1970 * 1000 >= _validUntil.doubleValue)) {
        ++_useEpoch;
        if (_recallPlan) _notice.stringValue = @"记忆或服务已变化，请重新核对用途。";
        _recallPlan = nil;
        _reviewAfterEvidence = NO;
        _validUntil = nil;
        _verifyAccepted = _accepted != nil;
    }
    _basis = basis;
    _routeAllowsMemory = allowed;
    [self controls];
}

- (BOOL)openReceipt:(NSDictionary *)receipt withdraw:(BOOL)withdraw {
    if (!_online || _busy || _pending || _autoPending || _window.attachedSheet) return NO;
    if (!_window) [self build];
    [self closeOverview:nil];
    [_window makeKeyAndOrderFront:nil];
    _role.stringValue = _title;
    [self fillSources];
    [self clearAccepted];
    [self clearPage];
    _section.selectedSegment = 1;
    _query = _keyword.stringValue = @"";
    _notice.stringValue = @"正在核对自动保存的版本…";
    if (withdraw) {
        _pending = @{@"target_id":receipt[@"memory_id"], @"request_key":NSUUID.UUID.UUIDString,
                     @"change":@{@"action":@"forget", @"expected_version":receipt[@"memory_version"]}};
        [self retry:nil];
    } else {
        _accepted = receipt;
        [self findAccepted:nil action:_viewAccepted];
    }
    return YES;
}

- (void)openAccepted:(NSButton *)sender {
    if (!_accepted || _busy || _pending) return;
    [self findAccepted:nil action:sender];
}

- (void)findAccepted:(id)after action:(NSButton *)action {
    NSDictionary *receipt = _accepted;
    NSUInteger epoch = _useEpoch;
    NSMutableDictionary *fields = [@{@"query":@{@"include_typed":@YES}, @"limit":@5} mutableCopy];
    if (after) fields[@"cursor"] = after;
    [self rpc:@"memory_search" fields:fields done:^(NSDictionary *r) {
        if (receipt != self->_accepted || epoch != self->_useEpoch) return;
        if (r[@"error"]) {
            self->_canReviewAccepted = NO;
            self->_notice.stringValue = [r[@"error"] isEqual:@"invalid_cursor"] ?
                @"记忆列表已变化，请再次查看此版本。" : reason(r[@"error"]);
            return;
        }
        NSDictionary *match = nil;
        for (NSDictionary *item in r[@"items"])
            if ([item[@"id"] isEqual:receipt[@"memory_id"]]) { match = item; break; }
        if (!match && cursor(r)) { [self findAccepted:cursor(r) action:action]; return; }
        if (![match[@"version"] isEqual:receipt[@"memory_version"]] || ![match[@"status"] isEqual:@"active"]) {
            [self clearAccepted];
            self->_recallPlan = nil;
            self->_notice.stringValue = match ?
                [NSString stringWithFormat:@"记忆已更新，当前为 v%@。请重新选择。",match[@"version"]] :
                @"此版本已不在有效记忆中。";
            [self loadPage:nil selectID:nil autoSelect:NO];
            return;
        }
        self->_validUntil = [match[@"valid_until"] isKindOfClass:NSNumber.class] ? match[@"valid_until"] : nil;
        self->_canReviewAccepted = [match[@"assisted"] boolValue] &&
            [@[@"fact",@"summary"] containsObject:match[@"memory_type"]];
        if (!action) return;
        [self clearPage];
        self->_section.selectedSegment = 1;
        self->_query = self->_keyword.stringValue = @"";
        [self->_items addItemWithTitle:memoryTitle(match)];
        self->_items.selectedItem.representedObject = match;
        self->_reviewAfterEvidence = action == self->_reviewAccepted && self->_canReviewAccepted && self->_routeAllowsMemory;
        self->_notice.stringValue = @"已保存到本机";
        [self show:match];
    }];
}

- (void)cancelUse:(id)sender {
    _recallPlan = nil;
    _notice.stringValue = @"已取消用途核对，记忆保留在本机。";
    [self controls];
}

- (void)recallUse:(id)sender {
    if (!_target || self.candidates) return;
    NSMutableDictionary *fields = [@{@"memory_id":_target[@"id"],@"memory_version":_target[@"version"]} mutableCopy];
    NSUInteger epoch = _useEpoch;
    BOOL confirm = sender == _recall && _recallPlan != nil;
    if (confirm) { fields[@"review"] = _recallPlan[@"review"]; fields[@"allow"] = @(![_recallPlan[@"enabled"] boolValue]); }
    [self rpc:confirm ? @"assisted_recall_set" : @"assisted_recall_review" fields:fields done:^(NSDictionary *r){
        if (epoch != self->_useEpoch) return;
        if (r[@"error"]) { self->_notice.stringValue = reason(r[@"error"]); self->_recallPlan=nil;
            self->_verifyAccepted = self->_accepted != nil; return; }
        if (confirm) {
            self->_recallPlan=nil;
            self->_notice.stringValue = [r[@"enabled"] boolValue] ? @"已允许此版本用于文字聊天" : @"已撤销此版本的文字聊天用途";
            if (self.changed) self.changed(self->_binding[@"character_id"]);
        } else {
            self->_recallPlan=r;
            self->_notice.stringValue = [NSString stringWithFormat:@"核对 %@ / %@，仅限当前角色和 v%@。",r[@"messages_url"],r[@"model"],fields[@"memory_version"]];
        }
    }];
}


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
            if (!cid.length) { self->_notice.stringValue = @"此消息未产生候选。可选中一条偏好，点「模型辅助提取…」核对后再发送。"; return; }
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
    [self clearAccepted];
    _pending = nil;
    _query = [_keyword.stringValue copy];
    _notice.stringValue = @"";
    [self loadPage:nil];
}

- (void)next:(id)sender { if (_listCursor) [self loadPage:_listCursor]; }
- (void)loadPage:(id)after { [self loadPage:after selectID:nil autoSelect:YES]; }

- (void)loadPage:(id)after selectID:(NSString *)preferred autoSelect:(BOOL)autoSelect {
    _overviewListNeedsReload = NO;
    [self clearPage];
    if (!_online) { _summary.stringValue = @"请连接有效会话后刷新"; [self controls]; return; }
    _summary.stringValue = @"正在读取…";
    NSMutableDictionary *fields = [@{@"limit":@5} mutableCopy];
    if (!self.candidates) fields[@"query"] = @{@"keyword":_query ?: @"", @"include_typed":@YES};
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
            NSString *text = memoryTitle(item);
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
        else self->_summary.stringValue = self.candidates ? @"没有待审内容。想知道记住了什么？点「有效记忆」。" : @"没有符合条件的有效记忆。聊天里提过的事不一定会保存。";
    }];
}

- (void)selected:(id)sender {
    if (sender) [self clearAccepted];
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
        if ([conflict[@"kind"] isEqual:@"different_value"] && (item[@"proposal"] || [item[@"topic"] hasPrefix:@"observation."] || [item[@"topic"] isEqual:@"interaction.shared"])) replace = YES;
    _accept.title = replace ? ((item[@"proposal"] || [item[@"topic"] hasPrefix:@"observation."]) ? @"更新此记忆" : @"更新共同经历") : @"接受";
    BOOL namedEvent = [stringValue(item[@"topic"]) hasPrefix:@"interaction.named."];
    NSString *content = stringValue(item[@"content"]);
    NSString *subject = stringValue(item[@"subject_actor_id"]);
    NSDictionary *kinds = @{@"fact":@"事实", @"summary":@"摘要", @"reflection":@"反思", @"model":@"自述模型"};
    NSMutableArray *blocks = [NSMutableArray new];
    for (NSString *code in item[@"blocks"]) [blocks addObject:reason(code)];
    if ([item[@"conflicts"] count]) [blocks addObject:@"存在同主题冲突"];
    _summary.stringValue = [NSString stringWithFormat:@"%@　·　%@ v%@\n主体 %@　%@",content,namedEvent ? @"共同经历" : (kinds[item[@"memory_type"]] ?: item[@"memory_type"]),
        item[@"version"],subject.length ? subject : @"未确认",[blocks componentsJoinedByString:@"，"]];
    if (NSDictionary *proposal = item[@"proposal"]) {
        _evidence.string = [NSString stringWithFormat:@"原文　%@\n主题　%@　主体　Owner\n模型提议　%@\n限定　%@\n%@%@\n",
            proposal[@"quote"],namedEvent ? @"共同经历命名" : ([item[@"topic"] hasPrefix:@"interaction.progress.scene."] ? @"共同经历（含原话）" : [item[@"topic"] hasPrefix:@"interaction.progress."] ? @"单次进展（含原话）" : item[@"topic"]),proposal[@"proposed_value"],[proposal[@"qualifiers"] componentsJoinedByString:@"、"],
            [item[@"owner_edited"] boolValue] ? @"当前值经 Owner 编辑。 " : @"",
            item[@"current_content"] ? [@"现有记忆　" stringByAppendingString:item[@"current_content"]] : @""];
    }
    if (NSDictionary *typed = item[@"typed"]) {
        NSDictionary *prior = [typed[@"previous"] isKindOfClass:NSDictionary.class] ? typed[@"previous"] : nil;
        NSString *label = typedKind(typed[@"payload"]);
        self->_summary.stringValue = [NSString stringWithFormat:@"%@　%@ v%@\n%@",label,
            self.candidates ? @"待核对" : @"本机已审",item[@"version"],content];
        self->_evidence.string = [NSString stringWithFormat:@"%@%@%@",
            prior ? [NSString stringWithFormat:@"原版本 v%@　%@\n",item[@"base_version"],typedDescription(prior)] : @"",
            self.candidates ? @"待核对　" : @"已确认　", typedDescription(typed)];
    }
    if ([item[@"automatic"] boolValue])
        _summary.stringValue = [@"〔自动〕" stringByAppendingString:_summary.stringValue];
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
            if (stringValue(row[@"quote"]).length) [text appendFormat:@"原文片段　%@\n",row[@"quote"]];
            [text appendFormat:@"会话 %@　消息 #%@\n来源 %@\n证据 %@　权限 v%@　规则 %@\n\n",
                row[@"conversation_id"], row[@"history_seq"], row[@"source_event_id"], row[@"evidence_id"],
                row[@"permission_version"], row[@"rules_version"]];
        }
        self->_evidence.string = text.length ? text : @"没有获准来源";
        self->_evidenceCursor = cursor(r);
        if (self->_reviewAfterEvidence) {
            self->_reviewAfterEvidence = NO;
            [self recallUse:nil];
        }
    }];
}

- (void)reviewTyped {
    NSDictionary *item = _target, *detail = item[@"typed"];
    if (!detail || _typedSheet) return;
    NSMutableDictionary *data = [detail[@"payload"] mutableCopy];
    data[@"content"] = _edit.stringValue;
    NSDictionary *previous = [detail[@"previous"] isKindOfClass:NSDictionary.class] ? detail[@"previous"] : detail;
    NSString *action = self.candidates ? ([item[@"base_version"] integerValue] ? @"update" : @"accept") : @"correct";
    NSAlert *sheet = _typedSheet = [NSAlert new];
    sheet.messageText = [NSString stringWithFormat:@"核对%@和人物指向",typedKind(data)];
    sheet.informativeText = @"请逐项核实原话与摘要。每个人都需明确选择，同名不会自动合并。保存后需另行授权聊天用途。";
    [sheet addButtonWithTitle:@"确认保存"];
    [sheet addButtonWithTitle:@"取消"];
    NSStackView *stack = [NSStackView stackViewWithViews:@[]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    NSString *summary = [NSString stringWithFormat:@"本人原话　%@\n%@%@",
        data[@"quote"],previous != detail ? [@"原版本　" stringByAppendingString:typedDescription(previous)] : @"",
        typedDescription(@{@"payload":data})];
    [stack addArrangedSubview:autoText(summary, @"来源与变更", 185)];
    NSMutableDictionary *choices = [NSMutableDictionary dictionary], *fields = [NSMutableDictionary dictionary];
    NSMutableArray *roles = [NSMutableArray arrayWithArray:@[@"owner",@"character"]];
    for (id ref in data.allValues) if ([ref isKindOfClass:NSDictionary.class] && ![roles containsObject:ref]) [roles addObject:ref];
    NSDictionary *labels = typedLabels();
    NSDictionary *enums = @{
        @"phase":@[@"intended",@"planned",@"in_progress",@"changed",@"cancelled",@"completed"],
        @"state":[data[@"kind"] isEqual:@"relation"] ? @[@"confirmed",@"ended",@"corrected"] :
            @[@"open",@"deferred",@"completed",@"withdrawn",@"expired"],
        @"direction":@[@"directed",@"mutual"],
        @"modality":@[@"asserted",@"planned",@"reported",@"conditional",@"corrected",@"denied"],
        @"loop_kind":@[@"owner_plan",@"agreement",@"pending_confirmation"],
        @"precision":@[@"instant",@"day",@"month",@"year",@"interval",@"relative"]};
    for (NSString *key in [data.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        id ref = data[key];
        if (!labels[key] || [key isEqual:@"content"]) continue;
        NSControl *control = nil;
        if (enums[key] || [@[@"actor",@"recipient",@"object_person",@"from",@"to",@"holder",@"counterparty"] containsObject:key]) {
            NSPopUpButton *menu = [NSPopUpButton new];
            for (id role in (enums[key] ?: roles)) {
                NSMenuItem *option = [[NSMenuItem alloc] initWithTitle:typedValue(key,role) action:nil keyEquivalent:@""];
                option.representedObject = role;
                [menu.menu addItem:option];
                if ([role isEqual:ref]) [menu selectItem:option];
            }
            control = menu;
        } else if ([ref isKindOfClass:NSString.class]) control = [NSTextField textFieldWithString:ref];
        if (!control) continue;
        fields[key] = control;
        [control.widthAnchor constraintEqualToConstant:310].active = YES;
        [stack addArrangedSubview:[NSStackView stackViewWithViews:@[[NSTextField labelWithString:labels[key]],control]]];
    }
    for (id ref in roles) {
        if (![ref isKindOfClass:NSDictionary.class]) continue;
        NSPopUpButton *menu = [NSPopUpButton new];
        [menu addItemWithTitle:[NSString stringWithFormat:@"%@　请选择身份",roleName(ref)]];
        if (!data[@"alias"]) {
            [menu addItemWithTitle:@"独立的新人物"];
            menu.lastItem.representedObject = @"new";
        }
        for (NSString *pid in [previous[@"people"] allValues]) {
            for (id old in [previous[@"payload"] allValues]) {
                if (![old isKindOfClass:NSDictionary.class] || ![previous[@"people"][old[@"external_id"]] isEqual:pid]) continue;
                [menu addItemWithTitle:[NSString stringWithFormat:@"沿用 %@ · %@",roleName(old),pid]];
                menu.lastItem.representedObject = pid;
                break;
            }
        }
        for (NSDictionary *option in item[@"identity_options"]) {
            NSString *title = [NSString stringWithFormat:@"沿用 %@ · %@ · %@（关联依据 v%@）",option[@"mention"],
                option[@"person"],option[@"content"],option[@"parent"][@"version"]];
            [menu addItemWithTitle:title];
            menu.lastItem.representedObject = option;
        }
        [menu.widthAnchor constraintEqualToConstant:445].active = YES;
        choices[ref[@"external_id"]] = menu;
        [stack addArrangedSubview:menu];
    }
    BOOL distinct = [detail[@"confirm_distinct"] boolValue];
    NSButton *separate = [NSButton checkboxWithTitle:@"我确认此事与已停止使用的内容无关" target:nil action:nil];
    if (distinct) [stack addArrangedSubview:separate];
    [stack setFrameSize:stack.fittingSize];
    if (stack.fittingSize.height > 460) {
        NSScrollView *scroll = [[NSScrollView alloc] initWithFrame:NSMakeRect(0,0,490,460)];
        scroll.hasVerticalScroller = YES;
        scroll.documentView = stack;
        [stack scrollPoint:NSMakePoint(0,stack.frame.size.height)];
        sheet.accessoryView = scroll;
    } else sheet.accessoryView = stack;
    NSUInteger revision = _revision;
    [sheet beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
        self->_typedSheet = nil;
        if (response != NSAlertFirstButtonReturn || revision != self->_revision || item != self->_target) return;
        for (NSString *key in fields) {
            NSControl *field = fields[key];
            data[key] = [field isKindOfClass:NSPopUpButton.class] ?
                ((NSPopUpButton *)field).selectedItem.representedObject : field.stringValue;
        }
        NSMutableArray *parents = [([previous[@"parents"] count] ? previous[@"parents"] : detail[@"parents"]) mutableCopy];
        NSMutableDictionary *people = [NSMutableDictionary dictionary];
        for (id role in data.allValues) if ([role isKindOfClass:NSDictionary.class]) {
            NSString *alias = role[@"external_id"];
            id selection = ((NSPopUpButton *)choices[alias]).selectedItem.representedObject;
            if (!selection) { self->_notice.stringValue = @"请重新核对并选择每个人的身份"; return; }
            if ([selection isKindOfClass:NSDictionary.class]) {
                if (![parents containsObject:selection[@"parent"]]) [parents addObject:selection[@"parent"]];
                selection = selection[@"person"];
            }
            people[alias] = selection;
        }
        NSMutableDictionary *typed = [@{@"stamp":detail[@"stamp"], @"payload":data, @"people":people, @"parents":parents} mutableCopy];
        if (distinct) typed[@"distinct"] = @(separate.state == NSControlStateValueOn);
        NSDictionary *change = @{@"action":action, @"expected_version":item[@"version"], @"typed":typed};
        self->_pending = @{@"change":change, @"request_key":NSUUID.UUID.UUIDString, @"target_id":item[@"id"]};
        [self retry:nil];
    }];
}

- (void)reviewPersonForget:(NSDictionary *)item {
    NSDictionary *detail = item[@"typed"];
    NSAlert *sheet = _typedSheet = [NSAlert new];
    sheet.messageText = @"选择停止使用的范围";
    sheet.informativeText = @"停止使用会封锁选中的记忆及其来源。原始聊天记录仍保留。";
    [sheet addButtonWithTitle:@"仅此事项"];
    [sheet addButtonWithTitle:@"核对关联范围…"];
    [sheet addButtonWithTitle:@"取消"];
    NSPopUpButton *menu = [NSPopUpButton new];
    NSMutableSet *seen = [NSMutableSet set];
    for (id role in [detail[@"payload"] allValues]) {
        if (![role isKindOfClass:NSDictionary.class]) continue;
        NSString *pid = detail[@"people"][role[@"external_id"]];
        if (!pid || [seen containsObject:pid]) continue;
        [seen addObject:pid];
        [menu addItemWithTitle:[NSString stringWithFormat:@"%@ · %@",roleName(role),pid]];
        menu.lastItem.representedObject = pid;
    }
    [menu sizeToFit];
    sheet.accessoryView = menu;
    NSUInteger revision = _revision;
    void (^submit)(NSDictionary *) = ^(NSDictionary *impact) {
        if (item != self->_target || revision != self->_revision || self->_pending) return;
        NSMutableDictionary *change = [@{@"action":@"forget",@"expected_version":item[@"version"]} mutableCopy];
        if (impact) change[@"person_impact"] = impact;
        self->_pending = @{@"change":change,@"target_id":item[@"id"],@"request_key":NSUUID.UUID.UUIDString};
        [self retry:nil];
    };
    [sheet beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
        self->_typedSheet = nil;
        if (revision != self->_revision || item != self->_target) return;
        if (response == NSAlertFirstButtonReturn) { submit(nil); return; }
        if (response != NSAlertSecondButtonReturn || !menu.selectedItem.representedObject) return;
        NSDictionary *query = @{@"memory_id":item[@"id"],@"memory_version":item[@"version"],
                                @"person":menu.selectedItem.representedObject};
        [self rpc:@"memory_search" fields:@{@"query":query} done:^(NSDictionary *impact) {
            if (impact[@"error"] || ![impact[@"items"] count]) { self->_notice.stringValue = @"范围已变更，请刷新"; return; }
            NSAlert *confirm = self->_typedSheet = [NSAlert new];
            confirm.messageText = [NSString stringWithFormat:@"停止使用关联的 %lu 项记忆？",(unsigned long)[impact[@"items"] count]];
            confirm.informativeText = @"范围包含此人在本角色中的历史关联及依赖这些记录的事项。";
            NSMutableString *rows = [NSMutableString stringWithFormat:@"%@\n",menu.titleOfSelectedItem];
            for (NSDictionary *row in impact[@"items"])
                [rows appendFormat:@"%@ v%@\n",row[@"memory_id"],row[@"version"]];
            confirm.accessoryView = autoText(rows,@"即将封锁的版本",150);
            [confirm addButtonWithTitle:@"取消"];
            [confirm addButtonWithTitle:@"确认停止使用以上全部事项"];
            [confirm beginSheetModalForWindow:self->_window completionHandler:^(NSModalResponse choice) {
                self->_typedSheet = nil;
                if (choice == NSAlertSecondButtonReturn) submit(impact);
            }];
        }];
    }];
}

- (void)review:(id)sender {
    if (!_target || _busy || _pending) return;
    if (sender == _forget && [_target[@"typed"][@"people"] count]) {
        [self reviewPersonForget:_target];
        return;
    }
    if (_target[@"typed"] && (sender == _accept || sender == _save)) {
        [self reviewTyped];
        return;
    }
    if (sender == _save && [_edit.stringValue isEqual:stringValue(_target[@"content"])]) {
        _notice.stringValue = @"内容未变更";
        return;
    }
    NSString *action = sender == _save ? (self.candidates ? @"edit" : @"correct") :
        sender == _accept ? ([_accept.title hasPrefix:@"更新"] ? @"update" : @"accept") : sender == _reject ? @"reject" : @"forget";
    NSMutableDictionary *change = [@{@"action":action, @"expected_version":_target[@"version"]} mutableCopy];
    if (sender == _save) change[@"content"] = [_edit.stringValue copy];
    _pending = @{@"change":[change copy], @"request_key":NSUUID.UUID.UUIDString, @"target_id":_target[@"id"]};
    [self retry:nil];
}

- (void)retry:(id)sender {
    if (_autoPending) { [self commitAutoPlan]; return; }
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
        [self clearAccepted];
        [self clearPage];
        [self removeDraft:target];
        NSDictionary *labels = @{@"pending":@"编辑已保存，候选仍待审", @"accepted":@"已接受，已保存到本机", @"rejected":@"已拒绝",
            @"active":@"纠正已保存", @"suppressed_local":@"已在本机停止使用，原始聊天仍保留"};
        self->_notice.stringValue = labels[r[@"status"]] ?: stringValue(r[@"status"]);
        if ([r[@"status"] isEqual:@"accepted"] && stringValue(r[@"memory_id"]).length &&
            [r[@"memory_version"] isKindOfClass:NSNumber.class] && [r[@"memory_version"] integerValue] > 0) {
            self->_accepted = @{@"memory_id":r[@"memory_id"], @"memory_version":r[@"memory_version"]};
            self->_verifyAccepted = YES;
        }
        BOOL edited = [r[@"status"] isEqual:@"active"] || [r[@"status"] isEqual:@"pending"];
        [self loadPage:nil selectID:edited ? target : nil autoSelect:NO];
    }];
}

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command {
    NSString *action = command[@"memory"];
    if ([action isEqual:@"captureAccepted"] && _accepted) captureGuidance(@[_notice,_viewAccepted,_reviewAccepted], @"accepted.png");
    if ([action isEqual:@"confirm_observation"] && _observationSheet) {
        if (command[@"index"]) {
            [_observationTopics selectItemAtIndex:[command[@"index"] integerValue]];
            [self observationTopicChanged:_observationTopics];
        }
        [_observationSheet.buttons.firstObject performClick:nil];
    } else if ([action isEqual:@"measure"] && _window.visible) {
        NSUInteger index = [command[@"screen"] unsignedIntegerValue];
        if (index < NSScreen.screens.count) {
            NSRect area = NSScreen.screens[index].visibleFrame;
            [_window setFrameOrigin:NSMakePoint(NSMinX(area)+12,NSMidY(area)-NSHeight(_window.frame)/2)];
            _window.level = NSFloatingWindowLevel + 1;
            [_window makeKeyAndOrderFront:nil];
        }
    } else if ([action isEqual:@"cognition_choose"] && _cognitionSheet) {
        NSInteger index=[_cognitionAction indexOfItemWithRepresentedObject:command[@"choice"]];
        if(index>=0) { [_cognitionAction selectItemAtIndex:index]; [_cognitionSheet.buttons.firstObject performClick:nil]; }
    } else if ([action isEqual:@"cognition_confirm"] && _cognitionSheet) [_cognitionSheet.buttons.firstObject performClick:nil];
    else if ([action isEqual:@"cognition_back"] && _cognitionSheet) [_cognitionSheet.buttons.lastObject performClick:nil];
    else if ([action isEqual:@"close"]) [self close];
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
    } else if ([action isEqual:@"select_text"] && _original) {
        NSRange range = [_original rangeOfString:command[@"text"]];
        if (range.location != NSNotFound) [_evidence setSelectedRange:range];
    } else if (_window) {
        NSDictionary *buttons = @{@"cognition":_cognition,@"observe":_observe,@"assist":_assist,@"preview":_preview,@"authorize":_authorize,@"confirm":_confirmExtraction,
            @"view_accepted":_viewAccepted,@"review_accepted":_reviewAccepted,@"cancel_use":_cancelUse,@"restore":_restore,@"cancel_extraction":_cancelExtraction,@"disable_extraction":_disableExtraction,@"recall":_recall,
            @"extract":_extract, @"accept":_accept, @"reject":_reject, @"save":_save,
            @"forget":_forget, @"refresh":_refresh, @"retry":_retry, @"next":_next, @"more":_more, @"search":_search};
        NSButton *button = buttons[action];
        if (button.enabled) [button performClick:nil];
        if ([command[@"double"] boolValue] && button.enabled) [button performClick:nil];
    }
    @synchronized(self) {
        return @{@"cognition_sheet":_cognitionSheet.messageText ?: @"", @"cognition_state":_cognitionSheet.informativeText ?: @"", @"observation_sheet":@(_observationSheet != nil),
            @"observation_topic":_observationTopics.selectedItem.representedObject ?: @"", @"visible":@(_window.visible), @"window":@(_window.windowNumber), @"busy":@(_busy),
            @"service_revision":_serviceRevision ?: @"", @"can_view":@(_viewAccepted.enabled), @"can_review":@(_reviewAccepted.enabled), @"use_preview":@(_recallPlan != nil),
            @"title":_role.stringValue ?: @"", @"summary":_summary.stringValue ?: @"", @"notice":_notice.stringValue ?: @"",
            @"sources":_source.itemTitles ?: @[], @"items":_items.itemTitles ?: @[], @"target":_target[@"id"] ?: @"",
            @"version":_target[@"version"] ?: @0, @"draft":_edit.stringValue ?: @"", @"evidence":_evidence.string ?: @"",
            @"more":@(_more.enabled), @"next":@(_next.enabled), @"retry":@(_retry.enabled), @"calls":@(_calls), @"peak":@(_peak), @"in_flight":@(_inFlight)};
    }
}
#endif
@end
