#import "DesktopDockBridge.h"
#import "DockNativeVoiceInputService.h"
#import "VoiceInput.h"
#import "../apple/Spike.h"
#import "../pet/ProactiveCompanion.h"
#import "../side-dock/PerchPanel.h"
#import "../side-dock/PerchView.h"
#import "../side-dock/DockChatView.h"

// RPC writes and their cancellation fences share a FIFO. UI generations are
// main-thread only. No Core handle, credential or model client enters the dock.
@interface DesktopDockTurn : NSObject <DockTurnStream>
@property(nonatomic,copy) void (^retire)(void);
@property(nonatomic,copy) void (^update)(DockMessage *, BOOL);
@property(nonatomic,copy) NSString *operation, *prefix, *speechKey;
@property(nonatomic,strong) id attempt, epoch;
@property(nonatomic) BOOL silenced;
@end
@implementation DesktopDockTurn
- (void)cancel {
    void (^retire)(void) = _retire;
    _retire = nil;
    _update = nil;
    if (retire) retire();
}
@end

static NSString *string(id value) { return [value isKindOfClass:NSString.class] ? value : @""; }
static NSDictionary *map(id value) { return [value isKindOfClass:NSDictionary.class] ? value : @{}; }
static NSArray *rows(id value) { return [value isKindOfClass:NSArray.class] ? value : @[]; }
// Keep only local display strings. Neither the grant nor the endpoint is UI metadata.
static NSString *routeNotice(NSDictionary *route) {
    if ([route[@"mode"] isEqual:@"synthetic"]) return nil;
    static NSDictionary *issues = @{
        @"unconfigured":@"未配置文字服务", @"approval_required":@"请核准接收范围",
        @"credential_missing":@"缺少本机凭据", @"credential_source_mismatch":@"凭据来源不匹配",
        @"configuration_changed":@"配置已变更", @"invalid_configuration":@"配置无效",
        @"disabled":@"文字服务已停用", @"route_disabled_or_changed":@"服务已停用或变更",
        @"natural_chat_required":@"请重新核准文字服务", @"authentication":@"凭据验证失败"
    };
    NSString *issue = issues[string(route[@"status"])] ?: issues[string(route[@"runtime"])];
    if (issue) return issue;
    if (![route[@"model"] isEqual:@"deepseek-flash"] || ![route[@"provider"] isEqual:@"deepseek-official"] ||
        ![route[@"reply_schema"] isEqual:@"natural_chat_v1"] ||
        ![@[@"local_fixture",@"live"] containsObject:string(route[@"mode"])]) return @"未核准文字服务";
    NSNumber *remaining = route[@"remaining_calls"];
    if (![remaining isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)remaining) == CFBooleanGetTypeID()) return @"额度待核实";
    if (remaining.integerValue <= 0) return @"本次额度已用完";
    return [route[@"runtime"] isEqual:@"ready"] && [route[@"route_ready"] isEqual:@YES]
        ? nil : @"文字服务未就绪";
}

static NSString *routeModel(NSDictionary *route) {
    if ([route[@"mode"] isEqual:@"synthetic"] || [route[@"mode"] isEqual:@"local_fixture"])
        return @"本机模拟";
    return routeNotice(route) ? @"未启用" : @"deepseek-flash";
}

#ifdef PET_INSTRUMENTATION
void verifyDockRoutes(void) {
    NSDictionary *cases = @{@"unconfigured":@"未配置", @"approval_required":@"核准",
        @"credential_missing":@"凭据", @"configuration_changed":@"变更", @"disabled":@"停用"};
    for (NSString *status in cases) {
        NSDictionary *blocked = @{@"status":status, @"remaining_calls":@0};
        NSCAssert([routeNotice(blocked) containsString:cases[status]] &&
                  [routeModel(blocked) isEqual:@"未启用"], @"refusal precedes quota");
    }
    NSMutableDictionary *live = [@{@"mode":@"live", @"provider":@"deepseek-official",
        @"model":@"deepseek-flash", @"reply_schema":@"natural_chat_v1", @"status":@"route_ready",
        @"runtime":@"ready", @"route_ready":@YES, @"remaining_calls":@1} mutableCopy];
    NSCAssert(!routeNotice(live) && [routeModel(live) isEqual:@"deepseek-flash"], @"authorized route");
    live[@"remaining_calls"] = @0;
    NSCAssert([routeNotice(live) containsString:@"额度"], @"quota");
    live[@"remaining_calls"] = @1;
    [live removeObjectForKey:@"model"];
    NSCAssert(routeNotice(live) && [routeModel(live) isEqual:@"未启用"], @"no fallback");
}
#endif

static NSString *routeMessage(NSString *notice) {
    return [notice stringByAppendingString:@"。请从菜单打开「文字服务设置」，核对并启用 deepseek-flash。"];
}

static NSDictionary *observed(NSDictionary *scope) {
    NSMutableDictionary *request = [scope mutableCopy];
    request[@"observe_service"] = @YES;
    return post(@"chat_snapshot",request);
}

static DockMessage *message(NSString *text, BOOL user = NO) {
    return [[DockMessage alloc] initWithText:text fromUser:user memory:nil];
}

@implementation DesktopDockBridge {
    dispatch_queue_t _io;
    __weak ProactiveCompanion *_companion;
    AudioEngine *_audio;
    PerchView *_view;
    NSDictionary *_scope;
    NSString *_owner, *_thread, *_title;
    NSMutableDictionary<NSString *,NSString *> *_drafts;
    NSMutableArray<DockMessage *> *_messages;
    NSArray<DockConversation *> *_choices;
    NSArray<DockMemoryLink *> *_links;
    NSArray *_version, *_lastCards;
    NSString *_lastQuery;
    NSNumber *_bindingGeneration;
    NSUInteger _generation, _archiveGeneration;
    BOOL _reading, _ended, _refreshPending, _focusing, _activePhase, _conversing;
    double _pageAt, _resumeAt;
    NSTimer *_lease;
    NSDictionary *_presentation;
    long long _sequence;
    NSString *_model;
    DesktopDockTurn *_turn;
    DockWhisperItem *_invitation;
    void (^_completion)(NSString *);
}
@synthesize revoked = _revoked, deliver = _deliver, mutedUntil = _mutedUntil;
@synthesize demoEnabled = _demoEnabled, suppressed = _suppressed;

- (instancetype)initWithCompanion:(ProactiveCompanion *)companion audio:(AudioEngine *)audio images:(NSDictionary *)images {
    if (!(self = [super init])) return nil;
    _io = dispatch_queue_create("org.uaetheria.desktop.dock",DISPATCH_QUEUE_SERIAL);
    _companion = companion;
    _audio = audio;
    _drafts = [NSMutableDictionary dictionary];
    _messages = [NSMutableArray array];
    CGFloat scale = 2;
    for (NSScreen *screen in NSScreen.screens) scale = MAX(scale,screen.backingScaleFactor);
    _view = [[PerchView alloc] initWithImages:images displayScale:scale];
#ifdef AETHERIA_COMPANION
    if (!_view.dualPose) return nil;
    for (auto mood : {DockExpressionHappy, DockExpressionBlink, DockExpressionCurious})
        if (![_view hasSlot:mood resting:NO]) return nil;
    for (auto mood : {DockExpressionHappy, DockExpressionBlink, DockExpressionListening, DockExpressionThinking})
        if (![_view hasSlot:mood resting:YES]) return nil;
#endif
    return self;
}

- (void)start:(NSDictionary *)scope {
    if (_ended || !string(scope[@"conversation_id"]).length || !string(scope[@"character_id"]).length) return;
    if (_scope && ![_scope isEqual:scope]) [self clearBinding];
    if (_scope) return;
    _scope = [scope copy];
    _thread = scope[@"conversation_id"];
    _title = @"正在连接…";
    [self refresh];
}

- (void)open {
    if (!_ready) { if (_fallback) _fallback(); return; }
    [_panel openChat];
}

- (BOOL)retired { return _ended; }

- (BOOL)available {
    return _ready && !_ended && !_turn && (!_suppressed || _invitation) && _mutedUntil.timeIntervalSinceNow <= 0;
}

- (void)install {
    if (_panel || _ended) return;
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:@"org.uaetheria.desktop.dock.preferences"];
    id<DockVoiceInputService> voice;
    if (NSProcessInfo.processInfo.environment[@"NATIVE_EXERCISE"]) {
        voice = [DockMockVoiceInputService new];
    } else {
        voice = [[DockNativeVoiceInputService alloc] initWithAudio:_audio controller:[VoiceInputController new]];
    }
    DockRuntimeServices *services = [[DockRuntimeServices alloc] initWithChat:self proactive:self voice:voice];
    _panel = [[PerchPanel alloc] initWithPerch:_view preferences:prefs services:services];
    __weak DesktopDockBridge *weak = self;
    _panel.focusChanged = ^(BOOL active, BOOL completed) {
        [weak focus:active completed:completed];
    };
    _panel.openTextService = _openTextService;
    [_panel present];
    if ([NSProcessInfo.processInfo.environment[@"AETHERIA_Q_AUDIT"] isEqual:@"1"])
        fprintf(stderr, "Q dock presented dual=%d slots=%lu\n", (int)_view.dualPose,
                (unsigned long)_view.slotCount);
    _companion.dockPresent = ^BOOL(NSString *text, void (^complete)(NSString *)) {
        DesktopDockBridge *dock = weak;
        if (!dock.available || !dock.deliver) return NO;
        dock->_invitation = [[DockWhisperItem alloc] initWithText:text memory:nil];
        dock->_completion = [complete copy];
        dock.deliver(dock->_invitation);
        return dock->_invitation != nil;
    };
    _companion.dockVisible = ^BOOL(NSString *text, NSScreen *screen) {
        return [weak.panel witnessedText:text screen:screen];
    };
    _companion.dockWithdraw = ^{
        DesktopDockBridge *dock = weak;
        if (!dock) return;
        dock->_completion = nil;
        [dock.panel withdrawWhisper];
        dock->_invitation = nil;
    };
}

- (void)preview {
    if (self.available && _deliver) _deliver([[DockWhisperItem alloc] initWithText:@"这是本机搭话预览。" memory:nil]);
}
- (void)acknowledge:(DockWhisperItem *)item receipt:(DockWhisperReceipt)receipt {
    if (item != _invitation) return;
    void (^complete)(NSString *) = _completion;
    _completion = nil;
    _invitation = nil;
    if (complete) complete(receipt == DockWhisperAccepted ? @"continued" :
                           receipt == DockWhisperSuppressed ? @"suppressed" : @"closed");
}

- (void)focus:(BOOL)active completed:(BOOL)completed {
    _focusing = active;
    _conversing = NO;
    _resumeAt = 0;
    _pageAt = NSProcessInfo.processInfo.systemUptime + 50;
    if (_stage) _stage(active ? DockStageRead : completed ? DockStageComplete : DockStageEnd);
}

- (void)releaseMood {
    [_lease invalidate];
    _lease = nil;
    _activePhase = NO;
    _view.projectedMood = nil;
}

- (void)resetProjection {
    [self releaseMood];
    _presentation = nil;
    _sequence = 0;
}

// Main thread, after Motion.acceptBound. Never publish or acknowledge a frame here.
- (void)project:(NSDictionary *)packet binding:(NSDictionary *)binding {
    if (!_ready || _ended || ![binding[@"core_epoch"] isEqual:_version[2]]) return;
    if (![_presentation isEqual:binding]) {
        [self resetProjection];
        _presentation = [binding copy];
    }
    long long sequence = [packet[@"sequence"] longLongValue];
    if (sequence <= _sequence) return;
    _sequence = sequence;
    NSString *phase = packet[@"phase"];
    BOOL active = ![phase isEqual:@"idle"];
    if (active) _resumeAt = NSProcessInfo.processInfo.systemUptime + 1.2;
    if (active && !_activePhase) {
        _conversing = YES;
        _pageAt = NSProcessInfo.processInfo.systemUptime + 50;
        if (_stage) _stage(DockStageConversation);
    }
    _activePhase = active;
    static NSDictionary *moods = @{
        @"happy":@(DockExpressionHappy), @"warm_laugh":@(DockExpressionHappy),
        @"shy":@(DockExpressionHappy), @"surprised":@(DockExpressionCurious),
        @"serious":@(DockExpressionThinking), @"pout":@(DockExpressionThinking),
        @"annoyed":@(DockExpressionThinking), @"sad":@(DockExpressionListening),
        @"comfort":@(DockExpressionListening), @"neutral":@(DockExpressionNeutral)
    };
    NSNumber *mood = moods[string(packet[@"turnExpression"])];
    if (!mood && active) mood = @([phase isEqual:@"thinking"] ? DockExpressionThinking : DockExpressionListening);
    [_lease invalidate];
    _lease = nil;
    _view.projectedMood = mood;
    if (mood) {
        NSDate *expiry = [NSDate dateWithTimeIntervalSince1970:[packet[@"expires_at"] doubleValue]/1000];
        __weak DesktopDockBridge *weak = self;
        _lease = [[NSTimer alloc] initWithFireDate:expiry interval:0 repeats:NO block:^(NSTimer *) {
            [weak releaseMood];
        }];
        [NSRunLoop.mainRunLoop addTimer:_lease forMode:NSRunLoopCommonModes];
    }
    if ([packet[@"memoryCommittedPulse"] boolValue]) {
        [_view remembered];
        [self closeArchive];
        if (_view.chat.browsing) {
            if (_reading) _refreshPending = YES;
            else [self refresh];
        }
    }
}

- (void)interruptAudio {
    // A late final from an interrupted stream must not speak over dictation.
    _turn.silenced = YES;
    [_audio stop];
}

- (void)clearBinding {
    [self interruptAudio];
    [_panel endFocus];
    [self resetProjection];
    _conversing = NO;
    _resumeAt = 0;
    _ready = NO;
    ++_generation;
    [_turn cancel];
    _reading = NO;
    [_companion interrupt];
    _scope = nil;
    _version = nil;
    _bindingGeneration = nil;
    _thread = nil;
    _title = nil;
    _owner = nil;
    _choices = nil;
    [self closeArchive];
    [_messages removeAllObjects];
    [_drafts removeAllObjects];
    [_panel withdrawWhisper];
    [_view.chat revokeAccess];
}
- (void)invalidate {
    if (_ended) return;
    _ended = YES;
    [self clearBinding];
    _deliver = nil;
    void (^notify)(void) = _revoked;
    _revoked = nil;
    if (notify) notify();
    _companion.dockPresent = nil;
    _companion.dockVisible = nil;
    _companion.dockWithdraw = nil;
    _completion = nil;
    _invitation = nil;
    [_panel close];
    _panel = nil;
    _view.chat = nil;
}
- (void)shutdown {
    [self invalidate];
    dispatch_sync(_io, ^{});
}

- (DockConversation *)currentConversation {
    return [[DockConversation alloc] initWithID:_thread ?: @"" title:_title ?: @"未连接"
        messages:_messages draft:_thread ? _drafts[_thread] ?: @"" : @""];
}
- (NSArray *)conversations { return _choices ?: @[]; }
- (void)appendOpening:(DockMessage *)opening { if (_ready) [_messages addObject:opening]; }
- (void)saveDraft:(NSString *)draft { if (_thread) _drafts[_thread] = [draft copy]; }
- (NSArray *)initialMessages { return [_messages copy]; }
- (void)closeArchive {
    ++_archiveGeneration;
    _refreshPending = NO;
    _links = nil;
    _lastCards = nil;
    _lastQuery = nil;
}
- (NSArray *)memoriesMatching:(NSString *)query {
    if (!_ready || !_view.chat.browsing) return @[];
    if (!query.length) return _links ?: @[];
    NSMutableArray *hits = [NSMutableArray array];
    for (DockMemoryLink *link in _links)
        if ([link.card.body localizedCaseInsensitiveContainsString:query] ||
            [link.card.title localizedCaseInsensitiveContainsString:query]) [hits addObject:link];
    return hits;
}

- (void)createConversation { [self bind:nil]; }
- (BOOL)selectConversation:(NSString *)identifier {
    for (DockConversation *thread in _choices) if ([thread.identifier isEqual:identifier]) {
        if ([_thread isEqual:identifier]) return _ready;
        return [self bind:identifier];
    }
    return NO;
}
- (BOOL)bind:(NSString *)identifier {
    if (!_ready || !_owner || _ended) return NO;
    [_view.chat stop];
    [self interruptAudio];
    [_turn cancel];
    [_panel endFocus];
    [self resetProjection];
    [_companion interrupt];
    [_panel withdrawWhisper];
    _ready = NO;
    _reading = NO;
    [self closeArchive];
    _version = nil;
    _bindingGeneration = nil;
    [_messages removeAllObjects];
    _title = @"正在切换…";
    _thread = identifier ?: NSUUID.UUID.UUIDString;
    NSString *pending = _thread;
    NSDictionary *target = @{@"character_id":_scope[@"character_id"], @"owner_id":_owner};
    NSUInteger generation = ++_generation;
    dispatch_async(_io, ^{
        NSDictionary *created = identifier ? nil : post(@"chat_prepare_create",target);
        NSString *key = identifier ?: string(map(created[@"current"])[@"conversation_id"]);
        NSMutableDictionary *request = [target mutableCopy];
        request[@"conversation_id"] = key;
        NSDictionary *scope = key.length ? map(post(@"chat_bind",request)[@"binding"]) : nil;
        BOOL ok = [scope[@"conversation_id"] isEqual:key] && [scope[@"character_id"] isEqual:target[@"character_id"]];
        if (ok && created[@"request_key"]) {
            [request removeObjectForKey:@"conversation_id"];
            request[@"request_key"] = created[@"request_key"];
            post(@"chat_ack_create",request);
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self->_generation) return;
            if (!ok) { [self clearBinding]; if (self.fallback) self.fallback(); return; }
            if (!identifier) {
                self->_drafts[key] = self->_drafts[pending];
                [self->_drafts removeObjectForKey:pending];
            }
            self->_scope = scope;
            self->_thread = key;
            self->_companion.binding = scope;
            [self refresh];
        });
    });
    return YES;
}

- (void)poll {
    if (_ready && _panel.expanded) [self refresh];
    double now = NSProcessInfo.processInfo.systemUptime;
    BOOL talking = _turn || _activePhase || _view.chat.listening || _view.chat.streaming || _audio.reading;
    if (_ready && talking) {
        _resumeAt = now + 1.2;
        if (!_conversing) {
            _conversing = YES;
            _pageAt = now + 50;
            if (_stage) _stage(DockStageConversation);
        }
    } else if (_ready && _conversing && now >= _resumeAt) {
        _conversing = NO;
        _pageAt = now + 50;
        if (_stage) _stage(DockStageResumeReading);
    }
    if (!_ready || !_focusing) return;
    if (talking || _conversing || _panel.expanded || _view.motionPaused || _invitation)
        _pageAt = now + 50;
    else if (now >= _pageAt) {
        _pageAt = now + 50;
        if (_stage) _stage(DockStagePage);
    }
}

- (void)refresh {
    if (_ended || !_scope || _reading) return;
    _reading = YES;
    NSUInteger generation = _generation;
    NSDictionary *scope = _scope;
    BOOL initial = !_ready;
    NSUInteger archive = _archiveGeneration;
    BOOL memory = _view.chat.browsing;
    NSString *query = _view.chat.memoryQuery ?: @"";
    dispatch_async(_io, ^{
        NSDictionary *choices = initial ? post(@"chat_choices",@{}) : nil;
        NSDictionary *snapshot = observed(scope);
        NSMutableArray *cards = [NSMutableArray array];
        if (memory && snapshot[@"binding_generation"] && !snapshot[@"error"]) {
            NSMutableDictionary *body = [scope mutableCopy];
            body[@"binding_generation"] = snapshot[@"binding_generation"];
            body[@"owner_id"] = snapshot[@"owner_id"];
            body[@"query"] = @{@"keyword":query, @"include_typed":@YES};
            body[@"limit"] = @5;
            // Bound the UI cache. Narrower searches always start at Core, not at the last page.
            for (int page = 0; page < 4; ++page) {
                NSDictionary *result = post(@"memory_search",body);
                if (!result || result[@"error"]) { [cards removeAllObjects]; break; }
                [cards addObjectsFromArray:rows(result[@"items"])];
                if (![result[@"next_cursor"] isKindOfClass:NSDictionary.class]) break;
                body[@"cursor"] = result[@"next_cursor"];
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (generation != self->_generation) return;
            self->_reading = NO;
            if (![self authorized:snapshot] || (initial && (![map(choices[@"binding"]) isEqual:scope] ||
                ![choices[@"owner_id"] isEqual:snapshot[@"owner_id"]]))) {
                [self invalidate];
                return;
            }
            if (initial) [self connected:choices snapshot:snapshot];
            NSDictionary *route = map(snapshot[@"route"]);
            NSString *notice = routeNotice(route);
            self->_view.chat.routeNotice = notice;
            NSString *model = routeModel(route);
            if (![model isEqual:self->_model]) self->_lastCards = nil;
            self->_model = model;
            if (self->_refreshPending) {
                self->_refreshPending = NO;
                if (self->_view.chat.browsing) [self refresh];
            }
            if (memory && archive == self->_archiveGeneration && self->_view.chat.browsing && [self->_view.chat.memoryQuery isEqual:query])
                [self showCards:cards];
        });
    });
}

- (BOOL)authorized:(NSDictionary *)snapshot {
    NSArray *version = rows(snapshot[@"scope_version"]);
    return !snapshot[@"error"] && !string(snapshot[@"page_error"]).length && ![snapshot[@"archived"] boolValue] &&
        [snapshot[@"character_state"] isEqual:@"active"] && string(snapshot[@"owner_id"]).length &&
        [snapshot[@"binding_generation"] isKindOfClass:NSNumber.class] && version.count >= 4 && (!_version || ([_version isEqual:version] &&
        [_bindingGeneration isEqual:snapshot[@"binding_generation"]] && [_owner isEqual:snapshot[@"owner_id"]]));
}

- (void)connected:(NSDictionary *)choices snapshot:(NSDictionary *)snapshot {
    _owner = snapshot[@"owner_id"];
    _version = snapshot[@"scope_version"];
    _bindingGeneration = snapshot[@"binding_generation"];
    NSMutableArray *threads = [NSMutableArray array];
    for (NSDictionary *row in rows(choices[@"conversations"])) {
        if (![row[@"state"] isEqual:@"active"]) continue;
        NSString *key = string(row[@"id"]);
        NSString *name = string(row[@"name"]);
        if ([_thread isEqual:key]) _title = name;
        [threads addObject:[[DockConversation alloc] initWithID:key title:name messages:@[] draft:_drafts[key] ?: @""]];
    }
    _choices = threads;
    [_messages removeAllObjects];
    for (NSDictionary *row in rows(map(snapshot[@"page"])[@"items"])) {
        BOOL user = [row[@"kind"] isEqual:@"user"];
        if (user || [row[@"kind"] isEqual:@"assistant"])
            [_messages addObject:message(string(row[@"content"]),user)];
    }
    _ready = YES;
    [self install];
    [_view.chat refreshConversation];
}

- (void)showCards:(NSArray *)cards {
    NSString *query = _view.chat.memoryQuery;
    if ([_lastQuery isEqual:query] && [_lastCards isEqual:cards]) return;
    _lastCards = [cards copy];
    _lastQuery = [query copy];
    NSMutableArray *links = [NSMutableArray array];
    for (NSDictionary *row in cards) {
        NSString *content = string(row[@"content"]);
        if (!content.length || ![row[@"status"] isEqual:@"active"]) continue;
        NSString *type = string(row[@"memory_type"]);
        DockTechDetail *detail = [[DockTechDetail alloc] initWithModel:_model route:@"当前文字服务" persona:type];
        DockMemoryCard *card = [[DockMemoryCard alloc] initWithTitle:content body:content
            source:[NSString stringWithFormat:@"角色记忆 · %@ · v%@",type,row[@"version"]] detail:detail];
        // memory_search intentionally omits source rows. Never invent a message index.
        [links addObject:[[DockMemoryLink alloc] initWithID:@"role" index:NSNotFound card:card]];
    }
    _links = links;
    [_view.chat refreshArchive];
}

- (BOOL)canSubmit { return _ready && !_turn && !_ended; }

- (id<DockTurnStream>)replyTo:(NSString *)prompt update:(void (^)(DockMessage *,BOOL))update {
    return [self replyTo:prompt attachments:@[] update:update];
}

- (id<DockTurnStream>)replyTo:(NSString *)prompt attachments:(NSArray *)attachments
                       update:(void (^)(DockMessage *,BOOL))update {
    [self interruptAudio];
    DesktopDockTurn *turn = [DesktopDockTurn new];
    turn.update = update;
    if (!_ready || _turn) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (turn.update) turn.update(message(@"会话尚未就绪，请稍后重试。"),YES);
        });
        return turn;
    }
    [_companion interrupt];
    [self saveDraft:@""];
    _turn = turn;
    _pageAt = NSProcessInfo.processInfo.systemUptime + 50;
    [_messages addObject:[[DockMessage alloc] initWithText:prompt fromUser:YES memory:nil attachments:attachments]];
    NSMutableString *text = [prompt mutableCopy];
    for (DockAttachment *attachment in attachments) {
        // #307 exposes a tag or bounded preview only. Do not reopen files or dereference URLs.
        [text appendFormat:@"\n〔%@〕%@",attachment.detail,
            attachment.previewText.length ? attachment.previewText : attachment.displayName];
    }
    turn.operation = NSUUID.UUID.UUIDString;
    NSDictionary *scope = _scope;
    NSMutableDictionary *body = [scope mutableCopy];
    body[@"operation"] = turn.operation;
    NSDictionary *cancel = [body copy];
    body[@"text"] = text;
    __weak DesktopDockBridge *weak = self;
    __weak DesktopDockTurn *handle = turn;
    turn.retire = ^{
        DesktopDockBridge *dock = weak;
        if (!dock || !handle || dock->_turn != handle) return;
        [dock interruptAudio];
        dock->_turn = nil;
        dispatch_async(dock->_io, ^{ post(@"chat_cancel",cancel); });
    };
    dispatch_async(_io, ^{
        NSDictionary *snapshot = observed(scope);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (turn != self->_turn) return;
            if (![self authorized:snapshot]) { [self invalidate]; return; }
            NSString *notice = routeNotice(map(snapshot[@"route"]));
            self->_view.chat.routeNotice = notice;
            if (notice) [self finish:turn text:routeMessage(notice)];
            else {
                self->_conversing = YES;
                self->_resumeAt = NSProcessInfo.processInfo.systemUptime + 1.2;
                if (self.stage) self.stage(DockStageConversation);
                [self submit:turn body:body scope:scope];
            }
        });
    });
    return turn;
}

- (void)submit:(DesktopDockTurn *)turn body:(NSDictionary *)body scope:(NSDictionary *)scope {
    dispatch_async(_io, ^{
        NSDictionary *r = post(@"chat_submit",body);
        NSDictionary *latest = [r[@"submitted"] isEqual:turn.operation] ? nil : observed(scope);
        NSString *notice = latest[@"route"] ? routeNotice(map(latest[@"route"])) : nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            if (turn != self->_turn) return;
            if (![r[@"submitted"] isEqual:turn.operation]) {
                [self finish:turn text:notice ? routeMessage(notice) : @"未确认发送，请在快捷聊天中核对。"];
                return;
            }
            [self follow:turn];
        });
    });
}

- (void)finish:(DesktopDockTurn *)turn text:(NSString *)text {
    DockMessage *answer = message(text);
    [_messages addObject:answer];
    _turn = nil;
    turn.retire = nil;
    turn.update(answer,YES);
    turn.update = nil;
}

- (void)narrate:(NSString *)text turn:(DesktopDockTurn *)turn final:(BOOL)final {
    if (turn.silenced) return;
    if (_view.chat.listening || _audio.muted || _audio.quiet || !_audio.readReplies) {
        if (turn.speechKey || _view.chat.listening) [self interruptAudio];
        return;
    }
    if (!turn.speechKey) turn.speechKey = NSUUID.UUID.UUIDString;
    [_audio streamReplyPrefix:text ?: @"" turn:turn.speechKey final:final];
}

- (void)follow:(DesktopDockTurn *)turn {
    if (turn != _turn) return;
    NSMutableDictionary *body = [_scope mutableCopy];
    body[@"pending_operation"] = turn.operation;
    body[@"pending_owner"] = _owner;
    dispatch_async(_io, ^{
        NSDictionary *snapshot = post(@"chat_snapshot",body);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (turn != self->_turn) return;
            if (![self authorized:snapshot]) { [self invalidate]; return; }
            NSString *notice = routeNotice(map(snapshot[@"route"]));
            NSDictionary *current = map(snapshot[@"current"]), *stream = map(snapshot[@"stream"]);
            for (NSDictionary *row in rows(map(snapshot[@"page"])[@"items"])) {
                if (![row[@"operation"] isEqual:turn.operation]) continue;
                if ([row[@"kind"] isEqual:@"assistant"]) {
                    // Only follow consumes the active operation. finish retires
                    // it synchronously, before any UI callback or history reload.
                    NSString *text = string(row[@"content"]);
                    [self narrate:text turn:turn final:YES];
                    [self finish:turn text:text];
                    return;
                }
                if ([row[@"kind"] isEqual:@"terminal"]) {
                    if (turn.speechKey) [self interruptAudio];
                    NSString *reason = [row[@"state"] isEqual:@"cancelled"] ? @"已取消回复" : @"本轮已结束，请核对会话。";
                    [self finish:turn text:notice ? routeMessage(notice) : reason];
                    return;
                }
            }
            NSDictionary *prefix = map(stream[@"prefix"]);
            NSString *text = string(prefix[@"text"]);
            if ([turn.operation isEqual:current[@"operation"]] && [turn.operation isEqual:stream[@"operation"]] &&
                [current[@"turn_id"] isEqual:stream[@"turn_id"]] && text.length == [prefix[@"cursor"] unsignedIntegerValue]) {
                if (![turn.attempt isEqual:stream[@"attempt"]] || ![turn.epoch isEqual:stream[@"generation"]]) {
                    if (turn.speechKey) [self->_audio stop];
                    turn.speechKey = nil;
                    turn.prefix = @"";
                    turn.attempt = stream[@"attempt"];
                    turn.epoch = stream[@"generation"];
                }
                if ((!turn.prefix.length || [text hasPrefix:turn.prefix]) && text.length > turn.prefix.length) {
                    turn.prefix = text;
                    [self narrate:text turn:turn final:NO];
                    turn.update(message(text),NO);
                }
            }
            NSString *state = string(map(snapshot[@"receipt"])[@"state"]);
            if ([@[@"failed",@"cancelled",@"unknown",@"not_found",@"completed"] containsObject:state]) {
                if (turn.speechKey) [self interruptAudio];
                [self finish:turn text:notice ? routeMessage(notice) : @"本轮已结束，请在快捷聊天中核对。"];
                return;
            }
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,150*NSEC_PER_MSEC),dispatch_get_main_queue(), ^{
                [self follow:turn];
            });
        });
    });
}
@end
