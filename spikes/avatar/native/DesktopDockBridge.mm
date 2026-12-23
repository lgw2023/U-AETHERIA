#import "DesktopDockBridge.h"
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
@property(nonatomic,copy) NSString *operation, *prefix;
@property(nonatomic,strong) id attempt, epoch;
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
static DockMessage *message(NSString *text, BOOL user = NO) {
    return [[DockMessage alloc] initWithText:text fromUser:user memory:nil];
}

@implementation DesktopDockBridge {
    dispatch_queue_t _io;
    __weak ProactiveCompanion *_companion;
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
    BOOL _reading, _ended;
    DesktopDockTurn *_turn;
    DockWhisperItem *_invitation;
    void (^_completion)(NSString *);
}
@synthesize revoked = _revoked, deliver = _deliver, mutedUntil = _mutedUntil;
@synthesize demoEnabled = _demoEnabled, suppressed = _suppressed;

- (instancetype)initWithCompanion:(ProactiveCompanion *)companion {
    if (!(self = [super init])) return nil;
    _io = dispatch_queue_create("org.uaetheria.desktop.dock",DISPATCH_QUEUE_SERIAL);
    _companion = companion;
    _drafts = [NSMutableDictionary dictionary];
    _messages = [NSMutableArray array];
    _view = [[PerchView alloc] initWithImages:[NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain]];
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
    DockRuntimeServices *services = [[DockRuntimeServices alloc] initWithChat:self proactive:self
        voice:[DockMockVoiceInputService new]];
    _panel = [[PerchPanel alloc] initWithPerch:_view preferences:prefs services:services];
    [_panel present];
    __weak DesktopDockBridge *weak = self;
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

- (void)clearBinding {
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
    [_turn cancel];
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
        NSDictionary *snapshot = post(@"chat_snapshot",scope);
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
        DockTechDetail *detail = [[DockTechDetail alloc] initWithModel:@"本机记忆" route:@"Core" persona:type];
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
        dock->_turn = nil;
        dispatch_async(dock->_io, ^{ post(@"chat_cancel",cancel); });
    };
    dispatch_async(_io, ^{
        NSDictionary *r = post(@"chat_submit",body);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (turn != self->_turn) return;
            if (![r[@"submitted"] isEqual:turn.operation]) {
                [self finish:turn text:@"未确认发送，请在快捷聊天中核对。"];
                return;
            }
            [self follow:turn];
        });
    });
    return turn;
}

- (void)finish:(DesktopDockTurn *)turn text:(NSString *)text {
    DockMessage *answer = message(text);
    [_messages addObject:answer];
    _turn = nil;
    turn.retire = nil;
    turn.update(answer,YES);
    turn.update = nil;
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
            NSDictionary *current = map(snapshot[@"current"]), *stream = map(snapshot[@"stream"]);
            for (NSDictionary *row in rows(map(snapshot[@"page"])[@"items"])) {
                if (![row[@"operation"] isEqual:turn.operation]) continue;
                if ([row[@"kind"] isEqual:@"assistant"]) {
                    [self finish:turn text:string(row[@"content"])];
                    return;
                }
                if ([row[@"kind"] isEqual:@"terminal"]) {
                    [self finish:turn text:[row[@"state"] isEqual:@"cancelled"] ? @"已取消回复" : @"本轮已结束，请核对会话。"];
                    return;
                }
            }
            NSDictionary *prefix = map(stream[@"prefix"]);
            NSString *text = string(prefix[@"text"]);
            if ([turn.operation isEqual:current[@"operation"]] && [turn.operation isEqual:stream[@"operation"]] &&
                [current[@"turn_id"] isEqual:stream[@"turn_id"]] && text.length == [prefix[@"cursor"] unsignedIntegerValue]) {
                if (![turn.attempt isEqual:stream[@"attempt"]] || ![turn.epoch isEqual:stream[@"generation"]]) {
                    turn.prefix = @"";
                    turn.attempt = stream[@"attempt"];
                    turn.epoch = stream[@"generation"];
                }
                if ((!turn.prefix.length || [text hasPrefix:turn.prefix]) && text.length > turn.prefix.length) {
                    turn.prefix = text;
                    turn.update(message(text),NO);
                }
            }
            NSString *state = string(map(snapshot[@"receipt"])[@"state"]);
            if ([@[@"failed",@"cancelled",@"unknown",@"not_found",@"completed"] containsObject:state]) {
                [self finish:turn text:@"本轮已结束，请在快捷聊天中核对。"];
                return;
            }
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,150*NSEC_PER_MSEC),dispatch_get_main_queue(), ^{
                [self follow:turn];
            });
        });
    });
}
@end
