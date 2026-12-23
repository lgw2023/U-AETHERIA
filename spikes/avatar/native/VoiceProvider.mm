#import "VoiceProvider.h"
#import <AVFoundation/AVFoundation.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#include <cmath>
#include <cstring>

static NSString *const kBailianOfficialEndpoint =
    @"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime";

#ifdef AETHERIA_VOICE_PROBE
static NSString *VoiceProbeEventName(NSString *type) {
    static NSSet *known;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        known = [NSSet setWithArray:@[
            @"session.created", @"session.updated", @"session.finished", @"session.failed",
            @"response.created", @"response.output_item.added", @"response.content_part.added",
            @"response.audio.delta", @"response.audio.done", @"response.content_part.done",
            @"response.output_item.done", @"response.done", @"input_text_buffer.committed",
            @"input_text_buffer.appended", @"error"
        ]];
    });
    return [known containsObject:type] ? type : @"unknown_event";
}
static NSString *VoiceProbeDoneStatus(NSDictionary *event) {
    NSString *status = nil;
    BOOL error = NO;
    id response = event[@"response"];
    if ([response isKindOfClass:NSDictionary.class]) {
        id value = ((NSDictionary *)response)[@"status"];
        if ([value isKindOfClass:NSString.class]) status = value;
        id detail = ((NSDictionary *)response)[@"error"];
        if (detail && detail != NSNull.null) error = YES;
    } else if ([event[@"status"] isKindOfClass:NSString.class]) {
        status = event[@"status"];
    }
    if (error) return @"failed";
    if (!status.length) return @"absent";
    NSString *lower = status.lowercaseString;
    if ([lower isEqual:@"completed"] || [lower isEqual:@"succeeded"] ||
        [lower isEqual:@"success"] || [lower isEqual:@"done"]) return @"completed";
    if ([lower isEqual:@"failed"] || [lower isEqual:@"error"]) return @"failed";
    if ([lower isEqual:@"cancelled"] || [lower isEqual:@"canceled"]) return @"cancelled";
    if ([lower isEqual:@"incomplete"] || [lower isEqual:@"in_progress"] ||
        [lower isEqual:@"running"]) return @"incomplete";
    return @"other";
}
static NSString *VoiceProbeErrorStatus(NSError *error) {
    if (!error) return @"ok";
    if ([error.domain isEqual:NSURLErrorDomain] && error.code == NSURLErrorCancelled)
        return @"cancelled";
    return @"error";
}
#endif

@interface AudioSpeechConsent ()
@property (nonatomic, readwrite, copy) NSString *text;
@property (nonatomic, readwrite, copy) NSString *profile;
@property (nonatomic, readwrite, copy) NSURL *endpoint;
@property (nonatomic, readwrite, copy) NSString *keychainAccount;
- (instancetype)initWithText:(NSString *)text profile:(NSString *)profile
                    endpoint:(NSURL *)endpoint account:(NSString *)account;
@end

@implementation AudioSpeechConsent
+ (nullable instancetype)consentForText:(NSString *)text profile:(NSString *)profile
                               endpoint:(NSURL *)endpoint {
    if (!text.length || !profile.length || !endpoint) return nil;
    NSString *canonical = AudioSpeechCanonicalEndpoint(endpoint);
    if (!canonical) return nil;
    NSURL *canonicalURL = [NSURL URLWithString:canonical];
    if (![canonicalURL.scheme.lowercaseString isEqual:@"wss"]) return nil;
    NSString *account = AudioSpeechKeychainAccount(profile, canonicalURL);
    if (!account.length) return nil;
    return [[self alloc] initWithText:text profile:profile endpoint:canonicalURL account:account];
}
- (instancetype)initWithText:(NSString *)text profile:(NSString *)profile
                    endpoint:(NSURL *)endpoint account:(NSString *)account {
    if ((self = [super init])) {
        _text = [text copy];
        _profile = [profile copy];
        _endpoint = [endpoint copy];
        _keychainAccount = [account copy];
    }
    return self;
}
@end

@class BailianRealtimeSpeechProvider;

@interface BailianSessionDelegate : NSObject <NSURLSessionDelegate, NSURLSessionTaskDelegate,
                                                NSURLSessionWebSocketDelegate>
@property (nonatomic, weak) BailianRealtimeSpeechProvider *owner;
@property (nonatomic) uint64_t run;
@end

@interface BailianRealtimeSpeechProvider ()
@property (nonatomic, readwrite, copy) NSURL *endpoint;
@property (nonatomic, readwrite, copy) NSString *voice;
- (void)webSocketOpenedForRun:(uint64_t)run;
- (void)webSocketClosedForRun:(uint64_t)run code:(NSURLSessionWebSocketCloseCode)code;
- (void)taskCompletedForRun:(uint64_t)run error:(NSError *)error;
- (void)redirectRejectedForRun:(uint64_t)run;
- (void)handleChallenge:(NSURLAuthenticationChallenge *)challenge
      completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))completionHandler;
- (void)failRun:(uint64_t)run;
- (void)sendJSON:(NSDictionary *)event run:(uint64_t)run
      completion:(void (^)(BOOL ok))completion;
#ifdef AETHERIA_VOICE_PROBE
- (void)sessionInvalidatedForRun:(uint64_t)run error:(nullable NSError *)error;
#endif
@end

@implementation BailianRealtimeSpeechProvider {
    AudioSpeechConsent *_consent;
    NSOperationQueue *_queue;
    dispatch_queue_t _timerQueue;
    dispatch_source_t _timer, _totalTimer;
    uint64_t _timerRun, _totalRun;
    NSURLSession *_session;
    NSURLSessionWebSocketTask *_task;
    uint64_t _run;
    BOOL _active, _opened, _created, _updated, _committed, _finishSent;
    BOOL _sawAudioDone, _sawResponseDone, _responseComplete, _hasOdd;
    BOOL _started, _cancelled;
#ifdef AETHERIA_VOICE_PROBE
    BOOL _probePaused;
#endif
    uint8_t _oddByte;
    uint64_t _audioBytes;
    uint64_t _lastReceivedAudioBytes;
    BOOL _completed;
    AudioStream _emit;
    void (^_failure)(void);
}

+ (NSURL *)officialEndpoint {
    return [NSURL URLWithString:kBailianOfficialEndpoint];
}
+ (NSString *)defaultVoice { return @"Momo"; }
- (NSTimeInterval)audioGapTimeout { return 1.25; }

+ (nullable instancetype)providerForText:(NSString *)text profile:(NSString *)profile
                                endpoint:(nullable NSURL *)endpoint {
    NSURL *target = endpoint ?: self.officialEndpoint;
    AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text profile:profile endpoint:target];
    return consent ? [[self alloc] initWithConsent:consent] : nil;
}

- (nullable instancetype)initWithConsent:(AudioSpeechConsent *)consent {
    return [self initWithConsent:consent voice:self.class.defaultVoice];
}
- (nullable instancetype)initWithConsent:(AudioSpeechConsent *)consent voice:(NSString *)voice {
    if (!consent || !consent.text.length || !consent.keychainAccount.length || !consent.endpoint) return nil;
    if ((self = [super init])) {
        _consent = consent;
        _endpoint = consent.endpoint;
        _voice = voice.length ? [voice copy] : self.class.defaultVoice;
        _queue = [NSOperationQueue new];
        _queue.maxConcurrentOperationCount = 1;
        _queue.name = @"org.uaetheria.voice.provider.session";
        _timerQueue = dispatch_queue_create("org.uaetheria.voice.provider.timer", DISPATCH_QUEUE_SERIAL);
        _run = 0;
        _timerRun = _totalRun = 0;
        _started = _cancelled = NO;
        _handshakeTimeout = 8;
        _idleTimeout = 8;
        _totalTimeout = 90;
    }
    return self;
}

- (void)dealloc {
    if (_task) [_task cancel];
    if (_session) [_session invalidateAndCancel];
    if (_timer) dispatch_source_cancel(_timer);
    if (_totalTimer) dispatch_source_cancel(_totalTimer);
}

- (NSString *)keychainAccount { return _consent.keychainAccount; }

- (void)cancelTimersLocked {
    if (_timer) { dispatch_source_cancel(_timer); _timer = nil; }
    if (_totalTimer) { dispatch_source_cancel(_totalTimer); _totalTimer = nil; }
    _timerRun = _totalRun = 0;
}

- (void)armTimerLocked:(NSTimeInterval)delay run:(uint64_t)run total:(BOOL)total {
    if (delay <= 0) delay = .001;
    dispatch_source_t source = total ? _totalTimer : _timer;
    uint64_t sourceRun = total ? _totalRun : _timerRun;
    if (source && sourceRun != run) {
        dispatch_source_cancel(source);
        source = nil;
    }
    if (!source) {
        source = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, _timerQueue);
        __weak BailianRealtimeSpeechProvider *weak = self;
        dispatch_source_set_event_handler(source, ^{
            BailianRealtimeSpeechProvider *strong = weak;
            if (!strong) return;
            if (total) [strong totalTimerFiredForRun:run];
            else [strong timerFiredForRun:run];
        });
        if (total) { _totalTimer = source; _totalRun = run; }
        else { _timer = source; _timerRun = run; }
        dispatch_resume(source);
    }
    dispatch_source_set_timer(source, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)),
                              DISPATCH_TIME_FOREVER, 10 * NSEC_PER_MSEC);
}

- (void)resetIdleTimerLockedForRun:(uint64_t)run {
    NSTimeInterval delay = _idleTimeout;
    if (_audioBytes > 0) {
        NSTimeInterval gap = self.audioGapTimeout;
        if (isfinite(delay) && delay < gap) gap = delay;
        delay = gap;
    }
    [self armTimerLocked:delay run:run total:NO];
}
- (void)timerFiredForRun:(uint64_t)run { [self failRun:run]; }
- (void)totalTimerFiredForRun:(uint64_t)run { [self failRun:run]; }

#ifdef AETHERIA_VOICE_PROBE
- (void)probeObserve:(NSString *)event status:(nullable NSString *)status
               bytes:(uint64_t)bytes frames:(uint64_t)frames {
    void (^observer)(NSString *, NSString *, uint64_t, uint64_t) = nil;
    @synchronized (self) { observer = self.probeObserver; }
    if (observer) observer(event, status, bytes, frames);
}
- (void)probeAudio:(uint64_t)frames peak:(double)peak rms:(double)rms
           clipped:(uint64_t)clipped trailing:(uint64_t)trailing {
    void (^pcm)(uint64_t, double, double, uint64_t, uint64_t) = nil;
    @synchronized (self) { pcm = self.probePCM; }
    if (pcm) pcm(frames, peak, rms, clipped, trailing);
}
- (BOOL)probeActive {
    @synchronized (self) { return _active && !_completed; }
}
- (void)probeCutTask {
    NSURLSessionWebSocketTask *task = nil;
    @synchronized (self) {
        if (!_active) return;
        task = _task;
    }
    [task cancel];
}
- (void)probePauseRead:(BOOL)paused {
    @synchronized (self) { _probePaused = paused; }
}
#endif

- (void)cancel {
    NSURLSessionWebSocketTask *task = nil;
    NSURLSession *session = nil;
    @synchronized (self) {
        _cancelled = YES;
        _active = NO;
        [self cancelTimersLocked];
        _emit = nil;
        _failure = nil;
        task = _task;
        _task = nil;
        session = _session;
        _session = nil;
    }
    [task cancel];
    [session invalidateAndCancel];
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"cancelled" status:nil bytes:0 frames:0];
#endif
}

- (void)succeedRun:(uint64_t)run {
    NSURLSessionWebSocketTask *task = nil;
    NSURLSession *session = nil;
    AudioStream emit = nil;
    @synchronized (self) {
        if (!_active || run != _run) return;
        _active = NO;
        _completed = YES;
        _lastReceivedAudioBytes = _audioBytes;
        [self cancelTimersLocked];
        emit = _emit;
        _emit = nil;
        _failure = nil;
        task = _task;
        _task = nil;
        session = _session;
        _session = nil;
    }
    [task cancel];
    [session invalidateAndCancel];
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"completed" status:nil bytes:0 frames:0];
#endif
    if (emit) emit(nil);
}

- (void)failRun:(uint64_t)run {
    NSURLSessionWebSocketTask *task = nil;
    NSURLSession *session = nil;
    void (^failure)(void) = nil;
    AudioStream emit = nil;
    BOOL succeeded = NO;
#ifdef AETHERIA_VOICE_PROBE
    BOOL probeSucceeded = NO, probeFailed = NO;
#endif
    @synchronized (self) {
        if (!_active || run != _run) return;
        _active = NO;
        [self cancelTimersLocked];
        task = _task;
        _task = nil;
        session = _session;
        _session = nil;
        if (_responseComplete && !_hasOdd && _audioBytes > 0) {
            succeeded = YES;
#ifdef AETHERIA_VOICE_PROBE
            probeSucceeded = YES;
#endif
            _completed = YES;
            _lastReceivedAudioBytes = _audioBytes;
            emit = _emit;
            _emit = nil;
            _failure = nil;
        } else {
#ifdef AETHERIA_VOICE_PROBE
            probeFailed = YES;
#endif
            _emit = nil;
            failure = _failure;
            _failure = nil;
        }
    }
    [task cancel];
    [session invalidateAndCancel];
#ifdef AETHERIA_VOICE_PROBE
    if (probeSucceeded) [self probeObserve:@"completed" status:nil bytes:0 frames:0];
    if (probeFailed) [self probeObserve:@"failed" status:nil bytes:0 frames:0];
#endif
    if (succeeded) {
        if (emit) emit(nil);
    } else if (failure) {
        failure();
    }
}

- (NSString *)newEventID {
    return [@"evt_" stringByAppendingString:
        [NSUUID.UUID.UUIDString stringByReplacingOccurrencesOfString:@"-" withString:@""]];
}

- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    [self startText:text rate:rate key:key emit:emit failure:^{}];
}

- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit
           failure:(void (^)(void))failure {
    NSString *token = key.length ? [[NSString alloc] initWithData:key encoding:NSUTF8StringEncoding] : nil;
    BOOL tokenOK = token.length > 0 && token.length <= 8192;
    if (tokenOK) {
        const char *bytes = token.UTF8String;
        size_t length = strlen(bytes);
        if (length != [token lengthOfBytesUsingEncoding:NSUTF8StringEncoding]) tokenOK = NO;
        for (size_t i = 0; tokenOK && i < length; ++i) {
            unsigned char c = (unsigned char)bytes[i];
            if (c < 0x21 || c > 0x7e) tokenOK = NO;
        }
    }
    if (!emit || !failure || !_consent || !text.length || ![text isEqual:_consent.text] ||
        !key.length || !tokenOK || ![self.endpoint.scheme.lowercaseString isEqual:@"wss"]) {
        if (failure) dispatch_async(_timerQueue, ^{ failure(); });
        return;
    }
    BOOL claimed = NO;
    @synchronized (self) {
        if (!_started && !_cancelled) {
            _started = YES;
            claimed = YES;
        }
    }
    if (!claimed) {
        if (failure) dispatch_async(_timerQueue, ^{ failure(); });
        return;
    }
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"request" status:nil bytes:0 frames:0];
#endif
    NSURLSessionConfiguration *config = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    config.URLCache = nil;
    config.requestCachePolicy = NSURLRequestReloadIgnoringLocalAndRemoteCacheData;
    config.HTTPShouldSetCookies = NO;
    config.HTTPCookieStorage = nil;
    config.URLCredentialStorage = nil;
    config.waitsForConnectivity = NO;
    config.HTTPMaximumConnectionsPerHost = 1;
    config.timeoutIntervalForRequest = 60;
    config.timeoutIntervalForResource = MAX(30, self.totalTimeout + 5);
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:self.endpoint
        cachePolicy:NSURLRequestReloadIgnoringLocalAndRemoteCacheData timeoutInterval:60];
    request.HTTPMethod = @"GET";
    [request setValue:[@"Bearer " stringByAppendingString:token] forHTTPHeaderField:@"Authorization"];

    uint64_t run = 0;
    BOOL blocked = NO;
    @synchronized (self) {
        if (_cancelled) {
            blocked = YES;
        } else {
            _run += 1;
            run = _run;
            _active = YES;
            _opened = _created = _updated = _committed = _finishSent = NO;
            _sawAudioDone = _sawResponseDone = _responseComplete = _hasOdd = NO;
            _oddByte = 0;
            _audioBytes = 0;
            _lastReceivedAudioBytes = 0;
            _completed = NO;
            _emit = [emit copy];
            _failure = [failure copy];
            BailianSessionDelegate *delegate = [BailianSessionDelegate new];
            delegate.owner = self;
            delegate.run = run;
            NSURLSession *session = [NSURLSession sessionWithConfiguration:config delegate:delegate
                                                             delegateQueue:_queue];
            NSURLSessionWebSocketTask *task = [session webSocketTaskWithRequest:request];
            task.maximumMessageSize = 4 * 1024 * 1024;
            _session = session;
            _task = task;
            [self armTimerLocked:_handshakeTimeout run:run total:NO];
            if (self.totalTimeout > 0) [self armTimerLocked:self.totalTimeout run:run total:YES];
            [task resume];
        }
    }
    if (blocked) {
        dispatch_async(_timerQueue, ^{ failure(); });
    }
}

- (uint64_t)receivedAudioBytes {
    @synchronized (self) { return _lastReceivedAudioBytes ?: _audioBytes; }
}
- (BOOL)completed {
    @synchronized (self) { return _completed; }
}

- (void)sendJSON:(NSDictionary *)event run:(uint64_t)run
      completion:(void (^)(BOOL ok))completion {
    NSData *data = [NSJSONSerialization dataWithJSONObject:event options:0 error:nil];
    if (!data) { [self failRun:run]; if (completion) completion(NO); return; }
    NSURLSessionWebSocketTask *task = nil;
    @synchronized (self) {
        if (!_active || run != _run) return;
        task = _task;
    }
    __weak BailianRealtimeSpeechProvider *weak = self;
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (!text) { [self failRun:run]; if (completion) completion(NO); return; }
    NSURLSessionWebSocketMessage *message = [[NSURLSessionWebSocketMessage alloc] initWithString:text];
    [task sendMessage:message completionHandler:^(NSError *error) {
        BailianRealtimeSpeechProvider *strong = weak;
        if (!strong) return;
        if (error) {
            [strong failRun:run];
            if (completion) completion(NO);
            return;
        }
        if (completion) completion(YES);
    }];
}

- (void)sendAppendThenCommitForRun:(uint64_t)run {
    NSDictionary *append = @{@"event_id": [self newEventID], @"type": @"input_text_buffer.append",
                             @"text": _consent.text};
    __weak BailianRealtimeSpeechProvider *weak = self;
    [self sendJSON:append run:run completion:^(BOOL ok) {
        BailianRealtimeSpeechProvider *strong = weak;
        if (!strong || !ok) return;
        [strong sendCommitForRun:run];
    }];
}

- (void)sendCommitForRun:(uint64_t)run {
    @synchronized (self) {
        if (!_active || run != _run || !_updated || _committed) return;
        _committed = YES;
        [self resetIdleTimerLockedForRun:run];
    }
    NSDictionary *commit = @{@"event_id": [self newEventID], @"type": @"input_text_buffer.commit"};
    [self sendJSON:commit run:run completion:nil];
}

- (void)sendFinishForRun:(uint64_t)run {
    NSDictionary *finish = @{@"event_id": [self newEventID], @"type": @"session.finish"};
    [self sendJSON:finish run:run completion:nil];
}

- (void)receiveNextForRun:(uint64_t)run {
    NSURLSessionWebSocketTask *task = nil;
    @synchronized (self) {
        if (!_active || run != _run || !_task) return;
#ifdef AETHERIA_VOICE_PROBE
        if (_probePaused) return;
#endif
        task = _task;
    }
    __weak BailianRealtimeSpeechProvider *weak = self;
    [task receiveMessageWithCompletionHandler:^(id message, NSError *error) {
        BailianRealtimeSpeechProvider *strong = weak;
        if (!strong) return;
        @autoreleasepool { [strong handleMessage:message error:error run:run]; }
    }];
}

- (void)handleMessage:(id)message error:(NSError *)error run:(uint64_t)run {
    if (error) {
#ifdef AETHERIA_VOICE_PROBE
        [self probeObserve:@"error" status:@"transport" bytes:0 frames:0];
#endif
        [self failRun:run]; return;
    }
    NSData *data = nil;
    if ([message isKindOfClass:NSURLSessionWebSocketMessage.class]) {
        NSURLSessionWebSocketMessage *frame = message;
        if (frame.type == NSURLSessionWebSocketMessageTypeString && frame.string)
            data = [frame.string dataUsingEncoding:NSUTF8StringEncoding];
        else
            data = frame.data;
    } else if ([message isKindOfClass:NSData.class]) data = message;
    else if ([message isKindOfClass:NSString.class]) data = [(NSString *)message dataUsingEncoding:NSUTF8StringEncoding];
    id decoded = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (![decoded isKindOfClass:NSDictionary.class]) {
#ifdef AETHERIA_VOICE_PROBE
        [self probeObserve:@"error" status:@"protocol" bytes:0 frames:0];
#endif
        [self failRun:run]; return;
    }
    NSDictionary *event = decoded;
    NSString *type = [event[@"type"] isKindOfClass:NSString.class] ? event[@"type"] : nil;
    if (!type.length) {
#ifdef AETHERIA_VOICE_PROBE
        [self probeObserve:@"error" status:@"protocol" bytes:0 frames:0];
#endif
        [self failRun:run]; return;
    }
#ifdef AETHERIA_VOICE_PROBE
    NSString *probeName = VoiceProbeEventName(type);
    if (![type isEqual:@"response.audio.delta"]) {
        NSString *probeStatus = [type isEqual:@"response.done"] ? VoiceProbeDoneStatus(event) : nil;
        [self probeObserve:probeName status:probeStatus bytes:0 frames:0];
    }
#endif
    if ([type isEqual:@"error"]) { [self failRun:run]; return; }

    if ([type isEqual:@"session.created"]) {
        BOOL sendUpdate = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (!_created) { _created = YES; sendUpdate = YES; }
        }
        if (sendUpdate) {
            NSDictionary *update = @{
                @"event_id": [self newEventID],
                @"type": @"session.update",
                @"session": @{@"voice": self.voice, @"mode": @"commit",
                              @"response_format": @"pcm", @"sample_rate": @24000}
            };
            [self sendJSON:update run:run completion:nil];
        }
        [self receiveNextForRun:run];
        return;
    }

    if ([type isEqual:@"session.updated"]) {
        BOOL send = NO, duplicate = NO, invalid = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (!_created) invalid = YES;
            else if (_updated || _committed) duplicate = YES;
            else {
                _updated = YES;
                send = YES;
                [self resetIdleTimerLockedForRun:run];
            }
        }
        if (invalid) { [self failRun:run]; return; }
        if (duplicate) { [self receiveNextForRun:run]; return; }
        if (!send) { [self failRun:run]; return; }
        [self receiveNextForRun:run];
        [self sendAppendThenCommitForRun:run];
        return;
    }

    if ([type isEqual:@"response.audio.delta"]) {
        AudioStream emit = nil;
        BOOL fail = NO, skip = NO;
        NSString *deltaText = nil;
        BOOL hadOdd = NO;
        uint8_t oddByte = 0;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (_responseComplete) skip = YES;
            else if (!_created || !_updated || !_committed || _sawAudioDone ||
                     _sawResponseDone || _finishSent) fail = YES;
            else if (![event[@"delta"] isKindOfClass:NSString.class]) fail = YES;
            else {
                deltaText = event[@"delta"];
                hadOdd = _hasOdd;
                oddByte = _oddByte;
            }
        }
        if (fail) {
#ifdef AETHERIA_VOICE_PROBE
            [self probeObserve:@"response.audio.delta" status:nil bytes:0 frames:0];
#endif
            [self failRun:run]; return;
        }
        if (skip) {
#ifdef AETHERIA_VOICE_PROBE
            [self probeObserve:@"response.audio.delta" status:nil bytes:0 frames:0];
#endif
            [self receiveNextForRun:run]; return;
        }
        NSData *raw = deltaText.length
            ? [[NSData alloc] initWithBase64EncodedString:deltaText options:0] : [NSData data];
        if (!raw) {
#ifdef AETHERIA_VOICE_PROBE
            [self probeObserve:@"error" status:@"protocol" bytes:0 frames:0];
#endif
            [self failRun:run]; return;
        }
#ifdef AETHERIA_VOICE_PROBE
        [self probeObserve:@"response.audio.delta" status:nil
                       bytes:raw.length frames:raw.length / 2];
#endif
        BOOL hasOdd = hadOdd;
        uint8_t odd = oddByte;
        BOOL active = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (_responseComplete) skip = YES;
            else {
                NSUInteger total = (hadOdd ? 1 : 0) + raw.length;
                if (raw.length == 0) {
                    // Keep any previously carried byte.
                } else if (total % 2) {
                    _hasOdd = YES;
                    _oddByte = ((const uint8_t *)raw.bytes)[raw.length - 1];
                } else {
                    _hasOdd = NO;
                    _oddByte = 0;
                }
                if (raw.length) _audioBytes += raw.length;
                emit = _emit;
                active = YES;
                [self resetIdleTimerLockedForRun:run];
            }
        }
        if (skip) { [self receiveNextForRun:run]; return; }
        if (!active) return;
        if (emit && (raw.length || hasOdd)) {
            const uint8_t *bytes = (const uint8_t *)raw.bytes;
            NSUInteger offset = 0;
            BOOL pending = hasOdd;
            uint8_t pendingByte = odd;
            auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
            constexpr unsigned maxFrames = 4800; // <= 0.2 s avoids a long producer lock hold
            while (true) {
                unsigned produced = 0;
                @autoreleasepool {
                    AVAudioPCMBuffer *pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format
                                                                          frameCapacity:maxFrames];
                    if (!pcm) { [self failRun:run]; return; }
                    pcm.frameLength = maxFrames;
                    float *destination = pcm.floatChannelData[0];
                    while (produced < maxFrames) {
                        if (pending) {
                            if (offset >= raw.length) break;
                            uint8_t high = bytes[offset++];
                            uint16_t value = (uint16_t)pendingByte | ((uint16_t)high << 8);
                            destination[produced++] = (float)(int16_t)value / 32768.0f;
                            pending = NO;
                        } else {
                            if (offset + 1 >= raw.length) {
                                if (offset < raw.length) {
                                    pending = YES;
                                    pendingByte = bytes[offset++];
                                }
                                break;
                            }
                            uint16_t value = (uint16_t)bytes[offset] | ((uint16_t)bytes[offset + 1] << 8);
                            destination[produced++] = (float)(int16_t)value / 32768.0f;
                            offset += 2;
                        }
                    }
                    if (!produced) break;
                    pcm.frameLength = produced;
#ifdef AETHERIA_VOICE_PROBE
                    float probePeak = 0;
                    double probeSum = 0;
                    uint64_t probeClipped = 0;
                    unsigned probeTrailing = 0;
                    for (unsigned i = 0; i < produced; ++i) {
                        float sample = destination[i];
                        float level = fabsf(sample);
                        if (level > probePeak) probePeak = level;
                        probeSum += double(sample) * sample;
                        if (level >= 32767.f / 32768.f) ++probeClipped;
                    }
                    for (unsigned i = produced; i > 0 && destination[i - 1] == 0; --i)
                        ++probeTrailing;
                    double probeRms = sqrt(probeSum / produced);
#endif
                    BOOL stillActive = NO;
                    @synchronized (self) {
                        stillActive = _active && run == _run && !_responseComplete;
                    }
                    if (stillActive) {
#ifdef AETHERIA_VOICE_PROBE
                        [self probeAudio:produced peak:probePeak rms:probeRms
                                 clipped:probeClipped trailing:probeTrailing];
#endif
                        emit(pcm);
                    } else produced = 0;
                }
                if (!produced || produced < maxFrames) break;
                BOOL more = NO;
                @synchronized (self) {
                    more = _active && run == _run && !_responseComplete;
                }
                if (!more) break;
            }
        }
        [self receiveNextForRun:run];
        return;
    }

    if ([type isEqual:@"response.audio.done"]) {
        BOOL fail = NO, skip = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (_responseComplete) skip = YES;
            else if (!_committed || _sawAudioDone || _sawResponseDone || _finishSent ||
                     _hasOdd || _audioBytes == 0) fail = YES;
            else {
                _sawAudioDone = YES;
                [self resetIdleTimerLockedForRun:run];
            }
        }
        if (fail) { [self failRun:run]; return; }
        if (skip) { [self receiveNextForRun:run]; return; }
        [self receiveNextForRun:run];
        return;
    }

    if ([type isEqual:@"response.done"]) {
        BOOL fail = NO, sendFinish = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (_responseComplete) {
                sendFinish = NO;
            } else if (!_committed || !_sawAudioDone || _sawResponseDone || _finishSent ||
                       _hasOdd || _audioBytes == 0) {
                fail = YES;
            } else {
                id response = event[@"response"];
                NSString *status = nil;
                if ([response isKindOfClass:NSDictionary.class]) {
                    id value = ((NSDictionary *)response)[@"status"];
                    if ([value isKindOfClass:NSString.class]) status = value;
                    id error = ((NSDictionary *)response)[@"error"];
                    if (error && error != NSNull.null) fail = YES;
                } else if ([event[@"status"] isKindOfClass:NSString.class]) {
                    status = event[@"status"];
                }
                if (!fail && status.length) {
                    NSString *lower = status.lowercaseString;
                    BOOL success = [lower isEqual:@"completed"] || [lower isEqual:@"succeeded"] ||
                                   [lower isEqual:@"success"] || [lower isEqual:@"done"];
                    if (!success) fail = YES;
                }
                if (!fail) {
                    _sawResponseDone = YES;
                    _responseComplete = YES;
                    _finishSent = YES;
                    NSTimeInterval cleanup = self.idleTimeout;
                    if (!(cleanup > 0) || !isfinite(cleanup)) cleanup = .5;
                    [self armTimerLocked:MIN(cleanup, .5) run:run total:NO];
                    sendFinish = YES;
                }
            }
        }
        if (fail) { [self failRun:run]; return; }
        if (sendFinish) {
            [self sendFinishForRun:run];
        }
        [self receiveNextForRun:run];
        return;
    }

    if ([type isEqual:@"session.finished"]) {
        BOOL success = NO, fail = NO;
        @synchronized (self) {
            if (!_active || run != _run) return;
            if (_responseComplete && _sawResponseDone && _finishSent && !_hasOdd && _audioBytes > 0)
                success = YES;
            else
                fail = YES;
        }
        if (fail) { [self failRun:run]; return; }
        if (success) [self succeedRun:run];
        return;
    }

    [self receiveNextForRun:run];
}

- (void)webSocketOpenedForRun:(uint64_t)run {
    @synchronized (self) {
        if (!_active || run != _run) return;
        _opened = YES;
    }
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"ws_open" status:nil bytes:0 frames:0];
#endif
    [self receiveNextForRun:run];
}

- (void)webSocketClosedForRun:(uint64_t)run code:(NSURLSessionWebSocketCloseCode)code {
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"ws_close" status:(code == 1000 ? @"normal" : @"other")
                bytes:0 frames:0];
#endif
    [self failRun:run];
}
- (void)taskCompletedForRun:(uint64_t)run error:(NSError *)error {
#ifdef AETHERIA_VOICE_PROBE
    [self probeObserve:@"task_callback" status:VoiceProbeErrorStatus(error)
                 bytes:0 frames:0];
#endif
    [self failRun:run];
}
#ifdef AETHERIA_VOICE_PROBE
- (void)sessionInvalidatedForRun:(uint64_t)run error:(nullable NSError *)error {
    (void)run;
    [self probeObserve:@"session_invalidated" status:VoiceProbeErrorStatus(error)
                 bytes:0 frames:0];
}
#endif
- (void)redirectRejectedForRun:(uint64_t)run { [self failRun:run]; }

- (void)handleChallenge:(NSURLAuthenticationChallenge *)challenge
      completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential *))completionHandler {
#ifdef AETHERIA_VOICE_TESTING
    NSString *expected = self.trustedTestCertificateSHA256.lowercaseString;
    NSString *host = challenge.protectionSpace.host.lowercaseString;
    SecTrustRef trust = challenge.protectionSpace.serverTrust;
    if (expected.length && trust &&
        [challenge.protectionSpace.authenticationMethod isEqual:NSURLAuthenticationMethodServerTrust] &&
        ([host isEqual:@"127.0.0.1"] || [host isEqual:@"localhost"] || [host isEqual:@"::1"])) {
        CFArrayRef chain = SecTrustCopyCertificateChain(trust);
        BOOL match = NO;
        if (chain && CFArrayGetCount(chain) > 0) {
            SecCertificateRef leaf = (SecCertificateRef)CFArrayGetValueAtIndex(chain, 0);
            NSData *certData = CFBridgingRelease(SecCertificateCopyData(leaf));
            unsigned char digest[CC_SHA256_DIGEST_LENGTH];
            CC_SHA256(certData.bytes, (CC_LONG)certData.length, digest);
            NSMutableString *hex = [NSMutableString stringWithCapacity:CC_SHA256_DIGEST_LENGTH * 2];
            for (unsigned i = 0; i < CC_SHA256_DIGEST_LENGTH; ++i)
                [hex appendFormat:@"%02x", digest[i]];
            // The test certificate is pinned by its exact SHA-256 and loopback
            // host; self-signed leaf evaluation is intentionally bypassed only
            // in the AETHERIA_VOICE_TESTING build.
            match = [hex isEqualToString:expected];
        }
        if (chain) CFRelease(chain);
        if (match) {
            completionHandler(NSURLSessionAuthChallengeUseCredential,
                              [NSURLCredential credentialForTrust:trust]);
            return;
        }
        completionHandler(NSURLSessionAuthChallengeCancelAuthenticationChallenge, nil);
        return;
    }
#endif
    completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
}

@end

@implementation BailianSessionDelegate
- (void)URLSession:(NSURLSession *)session webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask
    didOpenWithProtocol:(NSString *)protocol {
    [self.owner webSocketOpenedForRun:self.run];
}
- (void)URLSession:(NSURLSession *)session webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask
    didCloseWithCode:(NSURLSessionWebSocketCloseCode)closeCode reason:(NSData *)reason {
    [self.owner webSocketClosedForRun:self.run code:closeCode];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    didCompleteWithError:(NSError *)error {
    [self.owner taskCompletedForRun:self.run error:error];
}
#ifdef AETHERIA_VOICE_PROBE
- (void)URLSession:(NSURLSession *)session didBecomeInvalidWithError:(nullable NSError *)error {
    [self.owner sessionInvalidatedForRun:self.run error:error];
}
#endif
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
    completionHandler:(void (^)(NSURLRequest * _Nullable))completionHandler {
    completionHandler(nil);
    [self.owner redirectRejectedForRun:self.run];
}
- (void)URLSession:(NSURLSession *)session didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
    completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    [self.owner handleChallenge:challenge completionHandler:completionHandler];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
    completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    [self.owner handleChallenge:challenge completionHandler:completionHandler];
}
@end
