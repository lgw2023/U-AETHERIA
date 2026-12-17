#import "WorkshopFollower.h"
#import "PetOutfits.h"
#ifdef PET_INSTRUMENTATION
#include <atomic>
#endif
#import "../apple/Spike.h"

// Pending entries and attempt counts belong to the serial I/O queue.
static const NSUInteger PendingLimit = 16;
static const NSUInteger AttemptLimit = 3;

static void receiptEvent(NSString *kind, NSDictionary *receipt, NSDictionary *details) {
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue]) {
        NSMutableDictionary *row = [receipt mutableCopy];
        [row addEntriesFromDictionary:details];
        row[@"kind"] = kind;
        post(@"evidence", row);
    }
#endif
}

@implementation WorkshopFollower {
    WorkshopPlayer *_player;
    dispatch_queue_t _io;
    NSUInteger _revision;
#ifdef PET_INSTRUMENTATION
    NSUInteger _reads, _inFlight, _peakInFlight;
    std::atomic<NSUInteger> _queueDepth;
    double _readMs, _longestReadMs;
#endif
    double _lastStateMs;
    BOOL _readUnavailable, _completedIdleDraw, _emptyIdle, _enabled, _motion, _expressions, _polling, _switching, _finished;
    NSDictionary *_current, *_binding, *_staticScope;
    BOOL _noticeConnected, _noticeDirty;
    NSUInteger _noticeRevision;
    PetOutfits *_staticTarget;
    NSMutableArray<NSDictionary *> *_pending;
    NSUInteger _attempts;
}

- (instancetype)initWithPlayer:(WorkshopPlayer *)player binding:(NSDictionary *)binding {
    if ((self = [super init])) {
        _player = player;
        _binding = [binding copy];
        _pending = [NSMutableArray new];
        _io = dispatch_queue_create("org.uaetheria.pet.workshop", DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (NSDictionary *)completedIdle {
    if (!_enabled || _switching || _readUnavailable || !_completedIdleDraw ||
        [_current[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000) return nil;
    return [_current dictionaryWithValuesForKeys:@[@"command_id", @"core_epoch", @"generation", @"revision"]];
}
- (NSDictionary *)companionIdle {
    if (_enabled && !_switching && !_readUnavailable && !_noticeDirty && _emptyIdle)
        return @{@"empty":@YES, @"revision":@(_revision)};
    return self.completedIdle;
}
- (NSDictionary *)ambientIdle {
    // Empty sessions have no command lease. Retain a bounded observation lifetime.
    return _emptyIdle && !_noticeConnected && nowMs()-_lastStateMs > 2000 ? nil : self.companionIdle;
}
- (void)changingCommand {
    _completedIdleDraw = NO;
    _emptyIdle = NO;
    if (_willReplaceCommand) _willReplaceCommand();
}
- (void)retire {
    [self changingCommand];
    // Reset delivers an interruption before the fence on the same serial queue.
    if (_staticTarget) [_staticTarget retireAutomatic];
    else [_player select:@"待机" motionAllowed:NO];
    NSNumber *old = @(_revision++);
    NSDictionary *body = @{@"revision": old, @"binding": _binding};
    dispatch_async(_io, ^{
        [self endPending:@"retired"];
        post(@"workshop_retire", body);
    });
    _current = nil;
}

- (void)setStaticTarget:(PetOutfits *)target scope:(NSDictionary *)scope {
    if (_staticTarget == target && (_staticScope == scope || [_staticScope isEqual:scope])) return;
    if (_enabled) [self retire];
    _enabled = NO;
    _staticTarget = target;
    _staticScope = [scope copy];
}

- (void)configureVisible:(BOOL)visible automatic:(BOOL)automatic motion:(BOOL)motion expressions:(BOOL)expressions {
    BOOL enabled = visible && automatic;
    if (enabled == _enabled && motion == _motion && expressions == _expressions) return;
    if (_enabled) [self retire];
    else if (enabled && !_staticTarget) [_player select:@"待机" motionAllowed:NO];
    _enabled = enabled;
    _motion = motion;
    _expressions = expressions;
}

- (void)endPending:(NSString *)reason {
    for (NSDictionary *receipt in _pending)
        receiptEvent(@"workshop_local_end", receipt, @{@"reason": reason});
    [_pending removeAllObjects];
#ifdef PET_INSTRUMENTATION
    _queueDepth.store(0);
#endif
    _attempts = 0;
}

- (void)flushReceipts {
    while (_pending.count) {
        NSDictionary *receipt = _pending.firstObject;
        NSString *end = nil;
        if ([receipt[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000) {
            end = @"lease_expired";
        } else {
            NSNumber *attempt = @(++_attempts);
            receiptEvent(@"workshop_attempt", receipt, @{@"attempt": attempt});
            NSMutableDictionary *body = [receipt mutableCopy];
            body[@"attempt"] = attempt;
            NSDictionary *result = post(@"workshop_receipt", body);
            if (result[@"local_end"]) {
                end = result[@"local_end"];
            } else if (![result[@"stages"] isEqual:receipt[@"stages"]] && !result[@"rejected"]) {
                NSString *reason = result[@"unavailable"] ?: @"bridge_unavailable";
                receiptEvent(@"workshop_retryable", receipt, @{@"reason": reason, @"attempt": attempt});
                if (_attempts < AttemptLimit) return;
                end = @"attempt_limit";
            }
        }
        if (end) receiptEvent(@"workshop_local_end", receipt, @{@"reason": end});
        [_pending removeObjectAtIndex:0];
#ifdef PET_INSTRUMENTATION
        _queueDepth.store(_pending.count);
#endif
        _attempts = 0;
    }
}

- (void)finish {
    _finished = YES;
    [self configureVisible:NO automatic:NO motion:NO expressions:NO];
    // No main-thread callback is required to finish an already queued receipt or fence.
    dispatch_sync(_io, ^{ [self endPending:@"shutdown"]; });
    _polling = NO;
#ifdef PET_INSTRUMENTATION
    _inFlight = 0;
#endif
}

- (void)record:(NSArray *)stages intent:(NSDictionary *)item revision:(NSUInteger)revision {
    if ([stages.lastObject isEqual:@"completed"] && [item[@"semantic_state"] isEqual:@"idle"] &&
        [item[@"command_id"] isEqual:_current[@"command_id"]] && revision == _revision)
        _completedIdleDraw = _staticTarget || _player.idleDrawn;
    NSMutableDictionary *receipt = [[item dictionaryWithValuesForKeys:
        @[@"generation", @"command_id", @"core_epoch", @"turn_id", @"operation"]] mutableCopy];
    NSDictionary *lease = [item[@"command_id"] isEqual:_current[@"command_id"]] ? _current : item;
    receipt[@"expires_at"] = lease[@"expires_at"];
    receipt[@"stages"] = stages;
    receipt[@"binding"] = item[@"binding"];
    if (item[@"outfit_scope"]) receipt[@"outfit_scope"] = item[@"outfit_scope"];
    receipt[@"revision"] = @(revision);
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue])
        evidence(@{@"kind": @"workshop_visual", @"stages": stages, @"command_id": item[@"command_id"],
                   @"core_epoch": item[@"core_epoch"], @"turn_id": item[@"turn_id"],
                   @"generation": item[@"generation"], @"trace_seq": @([_player traceSequence]),
                   @"state": item[@"semantic_state"], @"operation": item[@"operation"],
                   @"digest": item[@"outfit_scope"] ? @"" : ([_player imageDigest] ?: @""),
                   @"player": item[@"outfit_scope"] ? @{} : ([_player state] ?: @{})});
#endif
    dispatch_async(_io, ^{
        if (self->_pending.count >= PendingLimit) {
            receiptEvent(@"workshop_local_end", receipt, @{@"reason": @"queue_full"});
            return;
        }
        [self->_pending addObject:receipt];
#ifdef PET_INSTRUMENTATION
        self->_queueDepth.store(self->_pending.count);
#endif
        if (self->_pending.count == 1) [self flushReceipts];
    });
}

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)pollMetrics {
    return @{@"reads": @(_reads), @"total_ms": @(_readMs), @"max_ms": @(_longestReadMs),
             @"receipt_queue": @(_queueDepth.load()), @"in_flight": @(_inFlight), @"peak_in_flight": @(_peakInFlight)};
}
#endif

- (void)restoreBinding:(NSDictionary *)binding {
    if ([_binding isEqual:binding]) return;
    [self retire];
    _binding = [binding copy];
}

- (void)bind:(NSDictionary *)body completion:(void (^)(NSDictionary *))completion {
    _switching = YES;
    [self retire];
    dispatch_async(_io, ^{
        NSDictionary *result = post(@"chat_bind", body);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self->_finished) return;
            if (result[@"binding"]) self->_binding = result[@"binding"];
            self->_switching = NO;
            completion(result ?: @{@"error": @"unavailable"});
        });
    });
}

- (BOOL)observesEmptyState { return _emptyIdle || !_current; }

- (void)notice:(BOOL)connected {
    _noticeConnected = connected;
    _noticeDirty = YES;
    ++_noticeRevision;
    if (!connected) {
        _emptyIdle = NO;
        _readUnavailable = YES;
    }
}

- (void)poll {
    if (_finished || _switching || !_enabled) return;
    if (_current && [_current[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000)
        [self apply:nil revision:_revision];
    if (_polling || (_noticeConnected && _emptyIdle && !_noticeDirty)) return;
    NSUInteger revision = _revision;
    NSUInteger noticeRevision = _noticeRevision;
    _polling = YES;
    NSMutableDictionary *body = [@{@"revision": @(revision), @"binding": _binding} mutableCopy];
    if (_staticScope) body[@"outfit_scope"] = _staticScope;
#ifdef PET_INSTRUMENTATION
    ++_inFlight;
    _peakInFlight = MAX(_inFlight, _peakInFlight);
    double start = nowMs();
#endif
    dispatch_async(_io, ^{
        [self flushReceipts];
        NSDictionary *item = post(@"workshop_state", body);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self->_finished) return;
#ifdef PET_INSTRUMENTATION
            double ms = nowMs() - start;
            ++self->_reads;
            --self->_inFlight;
            self->_readMs += ms;
            self->_longestReadMs = MAX(ms, self->_longestReadMs);
#endif
            self->_polling = NO;
            if (revision != self->_revision || !self->_enabled) return;
            if (noticeRevision != self->_noticeRevision) { [self poll]; return; }
            self->_noticeDirty = NO;
            self->_lastStateMs = nowMs();
            self->_readUnavailable = !item || item[@"unavailable"] != nil;
            if (!self->_staticTarget && self->_readUnavailable) {
                // Default playback keeps its original expiry fence during a transport outage.
                if (self->_willReplaceCommand) self->_willReplaceCommand();
                return;
            }
            NSMutableDictionary *request = [item mutableCopy];
            [request addEntriesFromDictionary:body];
            [self apply:request revision:revision];
        });
    });
}

- (void)apply:(NSDictionary *)item revision:(NSUInteger)revision {
    if (!item[@"command_id"] || [item[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000) {
        if (_current) [self retire];
        _emptyIdle = [item[@"semantic_state"] isEqual:@"idle"];
        return;
    }
    if ([item[@"command_id"] isEqual:_current[@"command_id"]] &&
        [item[@"core_epoch"] isEqual:_current[@"core_epoch"]] && [item[@"generation"] isEqual:_current[@"generation"]]) {
        _current = item;
        return;
    }
    BOOL animate = _motion && [_current[@"semantic_state"] isEqual:@"attentive"] &&
        [item[@"turn_id"] isEqual:_current[@"turn_id"]] && [item[@"core_epoch"] isEqual:_current[@"core_epoch"]];
    [self changingCommand];
    _current = item;
    __weak WorkshopFollower *weak = self;
    if (_staticTarget) {
        [_staticTarget retireAutomatic];
        NSString *code = _expressions ? @{@"thinking":@"E07", @"speaking":@"E01"}[item[@"semantic_state"]] : nil;
        dispatch_queue_t io = _io;
        [_staticTarget presentAutomatic:code ?: _staticTarget.neutralCode request:item valid:^BOOL{
            WorkshopFollower *s = weak;
            return s && revision == s->_revision && [s->_current[@"command_id"] isEqual:item[@"command_id"]] &&
                [s->_current[@"expires_at"] doubleValue] > NSDate.date.timeIntervalSince1970 * 1000;
        } validateDraw:^(void (^reply)(BOOL)) {
            dispatch_async(io, ^{
                BOOL valid = [post(@"workshop_validate", item)[@"valid"] boolValue];
                dispatch_async(dispatch_get_main_queue(), ^{ reply(valid); });
            });
        } receipt:^(NSArray *stages) { [weak record:stages intent:item revision:revision]; }];
    } else if (_player) {
        [_player presentState:item[@"semantic_state"] animateThinking:animate expressions:_expressions
                      receipt:^(NSArray *stages) { [weak record:stages intent:item revision:revision]; }];
    } else {
        [self record:@[@"accepted"] intent:item revision:revision];
        [self record:@[@"accepted", @"failed"] intent:item revision:revision];
    }
}
@end
