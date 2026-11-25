#import "WorkshopFollower.h"
#import "../apple/Spike.h"

@implementation WorkshopFollower {
    WorkshopPlayer *_player;
    dispatch_queue_t _io;
    NSUInteger _revision;
#ifdef PET_INSTRUMENTATION
    NSUInteger _reads, _inFlight, _peakInFlight;
    double _readMs, _longestReadMs;
#endif
    BOOL _enabled, _motion, _expressions, _polling, _switching;
    NSDictionary *_current, *_pendingReceipt, *_binding;
}

- (instancetype)initWithPlayer:(WorkshopPlayer *)player binding:(NSDictionary *)binding {
    if ((self = [super init])) {
        _player = player;
        _binding = [binding copy];
        _io = dispatch_queue_create("org.uaetheria.pet.workshop", DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (void)retire {
    // Reset delivers an interruption before the fence on the same serial queue.
    [_player select:@"待机" motionAllowed:NO];
    NSNumber *old = @(_revision++);
    NSDictionary *body = @{@"revision": old, @"binding": _binding};
    dispatch_async(_io, ^{ post(@"workshop_retire", body); });
    _current = nil;
    _pendingReceipt = nil;
}

- (void)configureVisible:(BOOL)visible automatic:(BOOL)automatic motion:(BOOL)motion expressions:(BOOL)expressions {
    BOOL enabled = visible && automatic;
    if (enabled == _enabled && motion == _motion && expressions == _expressions) return;
    if (_enabled) [self retire];
    else if (enabled) [_player select:@"待机" motionAllowed:NO];
    _enabled = enabled;
    _motion = motion;
    _expressions = expressions;
}

- (void)sendReceipt:(NSDictionary *)receipt {
    dispatch_async(_io, ^{
        NSDictionary *ack = post(@"workshop_receipt", receipt);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self->_pendingReceipt == receipt && [ack[@"stages"] isEqual:receipt[@"stages"]])
                self->_pendingReceipt = nil;
        });
    });
}

- (void)record:(NSArray *)stages intent:(NSDictionary *)item revision:(NSUInteger)revision {
    NSMutableDictionary *receipt = [[item dictionaryWithValuesForKeys:
        @[@"generation", @"command_id", @"core_epoch", @"turn_id", @"operation"]] mutableCopy];
    receipt[@"stages"] = stages;
    receipt[@"binding"] = _binding;
    receipt[@"revision"] = @(revision);
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue])
        evidence(@{@"kind": @"workshop_visual", @"stages": stages, @"command_id": item[@"command_id"],
                   @"generation": item[@"generation"], @"trace_seq": @([_player traceSequence]),
                   @"state": item[@"semantic_state"], @"operation": item[@"operation"],
                   @"digest": [_player imageDigest] ?: @"", @"player": [_player state] ?: @{}});
#endif
    _pendingReceipt = receipt;
    [self sendReceipt:receipt];
}

#ifdef PET_INSTRUMENTATION
- (NSDictionary *)pollMetrics {
    return @{@"reads": @(_reads), @"total_ms": @(_readMs), @"max_ms": @(_longestReadMs),
             @"in_flight": @(_inFlight), @"peak_in_flight": @(_peakInFlight)};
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
            if (result[@"binding"]) self->_binding = result[@"binding"];
            self->_switching = NO;
            completion(result ?: @{@"error": @"unavailable"});
        });
    });
}

- (void)poll {
    if (_switching || !_enabled) return;
    if (_current && [_current[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000)
        [self apply:nil revision:_revision];
    if (_polling) return;
    NSUInteger revision = _revision;
    _polling = YES;
    NSDictionary *body = @{@"revision": @(revision), @"binding": _binding};
#ifdef PET_INSTRUMENTATION
    ++_inFlight;
    _peakInFlight = MAX(_inFlight, _peakInFlight);
    double start = nowMs();
#endif
    dispatch_async(_io, ^{
        NSDictionary *item = post(@"workshop_state", body);
        dispatch_async(dispatch_get_main_queue(), ^{
#ifdef PET_INSTRUMENTATION
            double ms = nowMs() - start;
            ++self->_reads;
            --self->_inFlight;
            self->_readMs += ms;
            self->_longestReadMs = MAX(ms, self->_longestReadMs);
#endif
            self->_polling = NO;
            if (revision != self->_revision || !self->_enabled) return;
            [self apply:item revision:revision];
        });
    });
}

- (void)apply:(NSDictionary *)item revision:(NSUInteger)revision {
    if (!item[@"command_id"] || [item[@"expires_at"] doubleValue] <= NSDate.date.timeIntervalSince1970 * 1000) {
        if (_current) [self retire];
        return;
    }
    if ([item[@"command_id"] isEqual:_current[@"command_id"]]) {
        _current = item;
        if (_pendingReceipt) [self sendReceipt:_pendingReceipt];
        return;
    }
    BOOL animate = _motion && [_current[@"semantic_state"] isEqual:@"attentive"] &&
        [item[@"turn_id"] isEqual:_current[@"turn_id"]] && [item[@"core_epoch"] isEqual:_current[@"core_epoch"]];
    _current = item;
    __weak WorkshopFollower *weak = self;
    if (_player) {
        [_player presentState:item[@"semantic_state"] animateThinking:animate expressions:_expressions
                      receipt:^(NSArray *stages) { [weak record:stages intent:item revision:revision]; }];
    } else {
        [self record:@[@"accepted"] intent:item revision:revision];
        [self record:@[@"accepted", @"failed"] intent:item revision:revision];
    }
}
@end
