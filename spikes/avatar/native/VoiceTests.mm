// Offline provider tests. Compiles with AETHERIA_VOICE_KEY_INJECTION and
// AETHERIA_VOICE_TESTING; the product build has neither.
#import "Audio.mm"
#include "OfflinePlayback.inc"
#import "VoiceProvider.h"
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <memory>

#define REQUIRE(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition); \
        exit(1); \
    } \
} while (0)

static NSString *envString(NSString *name) {
    NSString *value = NSProcessInfo.processInfo.environment[name];
    return value.length ? value : nil;
}

static NSString *gMockURL;
static NSString *gMockCert;
static NSString *gMockLog;
static NSString *gTestKey;
static NSString *gFixtureText;
static NSString *gCSVPath;
static NSMutableString *gCSV;
static BOOL gCSVActive;
static double gLocalFullSeconds;

static AVAudioPCMBuffer *block(float level, unsigned frames = 240) {
    auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:frames];
    pcm.frameLength = frames;
    std::fill_n(pcm.floatChannelData[0], frames, level);
    return pcm;
}

static void waitUntil(BOOL (^condition)(void), double timeout = 8) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (!condition() && deadline.timeIntervalSinceNow > 0)
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.003]];
}

static void startTimeline(void) {
    if (!gCSVPath.length) return;
    gCSV = [NSMutableString stringWithString:@"time,mouthOpen,viseme\n"];
    gCSVActive = YES;
}
static void appendTimeline(double seconds, float open, unsigned viseme) {
    if (!gCSVActive) return;
    [gCSV appendFormat:@"%.5f,%.5f,%u\n", seconds, open, viseme];
}
static NSUInteger flushTimeline(void) {
    if (!gCSVPath.length || !gCSV) return 0;
    NSError *error = nil;
    REQUIRE([gCSV writeToFile:gCSVPath atomically:NO encoding:NSUTF8StringEncoding error:&error]);
    NSUInteger rows = [gCSV componentsSeparatedByString:@"\n"].count - 2;
    printf("timeline csv=%s rows=%lu\n", gCSVPath.UTF8String, (unsigned long)rows);
    gCSVActive = NO;
    return rows;
}

static NSArray<NSDictionary *> *mockEvents(void) {
    NSData *data = [NSData dataWithContentsOfFile:gMockLog];
    if (!data.length) return @[];
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    NSMutableArray *events = [NSMutableArray array];
    for (NSString *line in [text componentsSeparatedByString:@"\n"]) {
        if (!line.length) continue;
        id value = [NSJSONSerialization JSONObjectWithData:
            [line dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
        if ([value isKindOfClass:NSDictionary.class]) [events addObject:value];
    }
    return events;
}

static NSArray<NSDictionary *> *eventsForTag(NSString *tag) {
    NSArray<NSDictionary *> *all = mockEvents();
    NSMutableSet *ids = [NSMutableSet set];
    for (NSDictionary *event in all)
        if ([event[@"event"] isEqual:@"request"] && [event[@"tag"] isEqual:tag])
            [ids addObject:event[@"id"]];
    NSMutableArray *result = [NSMutableArray array];
    for (NSDictionary *event in all)
        if (event[@"id"] && [ids containsObject:event[@"id"]]) [result addObject:event];
    return result;
}

static NSDictionary *summaryForTag(NSString *tag) {
    NSDictionary *found = nil;
    for (NSDictionary *event in eventsForTag(tag))
        if ([event[@"event"] isEqual:@"summary"]) found = event;
    return found;
}

static NSURL *mockEndpoint(NSString *mode, NSString *tag) {
    REQUIRE(gMockURL.length);
    NSURLComponents *components = [NSURLComponents componentsWithString:gMockURL];
    REQUIRE(components);
    NSMutableArray<NSURLQueryItem *> *items = [components.queryItems mutableCopy] ?: [NSMutableArray array];
    [items addObject:[NSURLQueryItem queryItemWithName:@"mode" value:mode]];
    [items addObject:[NSURLQueryItem queryItemWithName:@"tag" value:tag]];
    components.queryItems = items;
    REQUIRE(components.URL);
    return components.URL;
}

static NSString *profilePath(NSString *tag) {
    return [@"/private/tmp/uaetheria-voice-profile-" stringByAppendingString:tag];
}

static BailianRealtimeSpeechProvider *makeProvider(NSString *text, NSString *mode,
                                                   NSString *tag, NSString *profile) {
    NSURL *endpoint = mockEndpoint(mode, tag);
    AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text profile:profile endpoint:endpoint];
    REQUIRE(consent);
    BailianRealtimeSpeechProvider *provider = [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent];
    REQUIRE(provider);
    REQUIRE([provider.keychainAccount isEqual:consent.keychainAccount]);
    provider.handshakeTimeout = 3;
    provider.idleTimeout = 3;
    provider.totalTimeout = 20;
    provider.trustedTestCertificateSHA256 = gMockCert;
    return provider;
}

static int freeLoopbackPort(void) {
    int descriptor = socket(AF_INET, SOCK_STREAM, 0);
    REQUIRE(descriptor >= 0);
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = 0;
    REQUIRE(bind(descriptor, (sockaddr *)&address, sizeof(address)) == 0);
    socklen_t size = sizeof(address);
    REQUIRE(getsockname(descriptor, (sockaddr *)&address, &size) == 0);
    int port = ntohs(address.sin_port);
    close(descriptor);
    return port;
}

struct PoseStats {
    unsigned shapeMask = 0;
    unsigned voiced = 0;
    unsigned silent = 0;
    unsigned poses = 0;
    unsigned zeroCallbacks = 0;
    float minOpen = 1;
    float maxOpen = 0;
    float lastOpen = -1;
    unsigned lastViseme = 0;
    double lastSeconds = 0;
    NSMutableSet *distinct = [NSMutableSet new];
};

static void attachStats(AudioEngine *audio, PoseStats *stats, BOOL timeline) {
    REQUIRE(NSThread.isMainThread);
    __weak AudioEngine *weak = audio;
    audio.onPose = ^(double seconds, float value) {
        REQUIRE(NSThread.isMainThread);
        REQUIRE(std::isfinite(seconds) && std::isfinite(value) && value >= 0 && value <= 1);
        AudioEngine *engine = weak;
        REQUIRE(engine);
        unsigned viseme = engine.viseme;
        REQUIRE(viseme <= 6);
        REQUIRE(value > 0 || viseme == 0);
        double previousSeconds = stats->lastSeconds;
        stats->poses++;
        stats->shapeMask |= 1u << viseme;
        stats->lastOpen = value;
        stats->lastViseme = viseme;
        stats->lastSeconds = seconds;
        if (value > 0) {
            stats->voiced++;
            stats->minOpen = std::min(stats->minOpen, value);
            stats->maxOpen = std::max(stats->maxOpen, value);
            [stats->distinct addObject:@(lroundf(value * 1000))];
        } else {
            stats->silent++;
            stats->zeroCallbacks++;
        }
        if (timeline) {
            double timelineTime = seconds;
            if (value == 0 && seconds == 0 && previousSeconds > 0) timelineTime = previousSeconds;
            appendTimeline(timelineTime, value, viseme);
        }
    };
}

@interface FixtureEngine : AudioEngine
@property (nonatomic) AudioDeviceID route;
@property (nonatomic, strong) OfflinePlayback *last;
@end

@implementation FixtureEngine
- (AudioPlayback *)makePlayback {
    self.last = [OfflinePlayback new];
    self.last.route = self.route;
    return self.last;
}
@end

static double measureLocalPlayback(NSString *text) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    NSUInteger revision = audio.speechRevision;
    [audio readReply:text];
    waitUntil(^{ return audio.speechRevision == revision + 2 && !audio.reading &&
                       audio.last && audio.last->clock->cancelled.load(); }, 8);
    REQUIRE(audio.last && audio.last->clock->cancelled.load());
    double seconds = audio.last->clock->playedSeconds();
    waitUntil(^{ return !((OfflinePlayback *)audio.last).offline.running; }, 3);
    return seconds;
}

@interface LateProvider : NSObject <AudioSpeechProvider>
@property (nonatomic, copy) AudioStream emit;
@property (nonatomic, copy) void (^failure)(void);
@property (nonatomic) BOOL stopped;
@end
@implementation LateProvider
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    self.emit = emit;
    emit(block(.25, 24000));
}
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit
          failure:(void (^)(void))failure {
    self.emit = emit;
    self.failure = failure;
    emit(block(.25, 24000));
}
- (void)cancel { self.stopped = YES; }
@end

@interface MidstreamProvider : NSObject <AudioSpeechProvider>
@property (nonatomic, copy) AudioStream emit;
@property (nonatomic, copy) void (^failure)(void);
@property (nonatomic) BOOL stopped;
@end
@implementation MidstreamProvider
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    self.emit = emit;
    emit(block(.25, 24000));
}
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit
          failure:(void (^)(void))failure {
    self.emit = emit;
    self.failure = failure;
    emit(block(.25, 24000));
}
- (void)cancel { self.stopped = YES; }
- (void)fail { if (self.failure) self.failure(); }
@end

@interface NilAccountProvider : NSObject <AudioSpeechProvider>
@property (nonatomic) int starts;
@end
@implementation NilAccountProvider
- (NSString *)keychainAccount { return nil; }
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    self.starts++;
}
- (void)cancel {}
@end

static void testQueueSafety(void) {
    Clock queue;
    queue.permissionUntil = UINT64_MAX;
    queue.volume = 1;
    REQUIRE(queue.push(block(.25, 4800)));
    REQUIRE(queue.readableFrames() == 4800);
    float out[240];
    queue.render(out, 240, 0);
    REQUIRE(queue.readableFrames() == 4560);
    REQUIRE(fabs(queue.playedSeconds() - .01) < 1e-6);
    uint64_t writtenBefore = queue.written.load();
    uint64_t consumedBefore = queue.consumed.load();
    float envelopeBefore = queue.envelope;
    queue.invalidate();
    REQUIRE(queue.cancelled.load());
    REQUIRE(queue.readableFrames() == 0);
    REQUIRE(queue.written.load() == writtenBefore);
    REQUIRE(queue.consumed.load() == consumedBefore);
    REQUIRE(queue.envelope == envelopeBefore);
    REQUIRE(!queue.push(block(.1)));
    REQUIRE(queue.written.load() == writtenBefore && queue.readableFrames() == 0);
    float zero[240];
    queue.render(zero, 240, 0);
    for (float sample : zero) REQUIRE(sample == 0);
    Clock::Pose pose;
    REQUIRE(!queue.latest(UINT64_MAX, pose));

    Clock flushed;
    flushed.permissionUntil = UINT64_MAX;
    flushed.volume = 1;
    REQUIRE(flushed.push(block(.25, 2400)));
    flushed.render(out, 240, 0);
    REQUIRE(fabs(out[0] - .25f) < 1e-6);
    REQUIRE(fabs(flushed.playedSeconds() - .01) < 1e-6);
    REQUIRE(flushed.readableFrames() > 0);
    flushed.flushUnplayed();
    REQUIRE(flushed.readableFrames() == 0);
    REQUIRE(flushed.push(block(.1, 240)));
    REQUIRE(flushed.readableFrames() == 240);
    flushed.render(out, 240, 0);
    for (float sample : out) REQUIRE(fabs(sample - .1f) < 1e-6);
    REQUIRE(flushed.readableFrames() == 0);
    REQUIRE(fabs(flushed.playedSeconds() - .02) < 1e-6);
    REQUIRE(flushed.latest(UINT64_MAX, pose) && fabs(pose.seconds - .02) < 1e-6);

    Clock limited;
    limited.permissionUntil = UINT64_MAX;
    limited.volume = 1;
    limited.backlogLimit.store(1);
    REQUIRE(!limited.push(block(.1, 240)));
    REQUIRE(limited.written.load() == 0 && limited.readableFrames() == 0);
    puts("PASS FIFO readable frames, flush, invalidate and backlog limit");
}

static void testKeychainBinding(void) {
    NSURL *official = BailianRealtimeSpeechProvider.officialEndpoint;
    REQUIRE([[official absoluteString] isEqual:
        @"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"]);
    REQUIRE([BailianRealtimeSpeechProvider.defaultVoice isEqual:@"Momo"]);
    REQUIRE(AudioSpeechCanonicalEndpoint(nil) == nil);
    REQUIRE(AudioSpeechCanonicalEndpoint([NSURL URLWithString:@"http://example.test/x"]) == nil);
    REQUIRE(AudioSpeechCanonicalEndpoint([NSURL URLWithString:@"wss://user:pw@example.test/x"]) == nil);
    REQUIRE(AudioSpeechCanonicalEndpoint([NSURL URLWithString:@"wss://example.test/x#f"]) == nil);
    NSURL *upper = [NSURL URLWithString:@"WSS://Example.TEST:443/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"];
    NSURL *lower = [NSURL URLWithString:@"wss://example.test/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"];
    REQUIRE([AudioSpeechCanonicalEndpoint(upper) isEqual:AudioSpeechCanonicalEndpoint(lower)]);
    NSString *account = AudioSpeechKeychainAccount(@"/private/tmp/voice-profile-a", official);
    REQUIRE(account.length > 20);
    REQUIRE([account isEqual:AudioSpeechKeychainAccount(@"/private/tmp/voice-profile-a", official)]);
    REQUIRE(![account isEqual:AudioSpeechKeychainAccount(@"/private/tmp/voice-profile-b", official)]);
    NSURL *other = [NSURL URLWithString:@"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=other"];
    REQUIRE(![account isEqual:AudioSpeechKeychainAccount(@"/private/tmp/voice-profile-a", other)]);
    REQUIRE(![account isEqual:AudioSpeechKeychainAccount(@"/private/tmp/voice-profile-a",
        [NSURL URLWithString:@"wss://dashscope.aliyuncs.com/api-ws/realtime?model=qwen3-tts-flash-realtime"])]);
    REQUIRE(AudioSpeechKeychainAccount(@"", official) == nil);
    REQUIRE([AudioSpeechConsent consentForText:@"x" profile:@"p"
        endpoint:[NSURL URLWithString:@"https://dashscope.aliyuncs.com/api-ws/v1/realtime"]] == nil);
    REQUIRE(AudioSpeechKeychainLoad([@"missing-" stringByAppendingString:NSUUID.UUID.UUIDString]) == nil);
    puts("PASS keychain binding derivation");
}

static void testRefusals(void) {
    NSUInteger baseline = mockEvents().count;
    NSString *text = gFixtureText;
    NSString *tag = @"refuse-mismatch";
    BailianRealtimeSpeechProvider *provider = makeProvider(text, @"normal", tag, profilePath(@"refuse"));
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    auto failures = std::make_shared<std::atomic<int>>(0);
    provider.trustedTestCertificateSHA256 = gMockCert;
    [provider startText:@"other text" rate:.5 key:key emit:^(AVAudioPCMBuffer *pcm) {}
               failure:^{ failures->fetch_add(1, std::memory_order_relaxed); }];
    waitUntil(^{ return failures->load(std::memory_order_relaxed) == 1; }, 2);
    REQUIRE(failures->load(std::memory_order_relaxed) == 1);
    REQUIRE(mockEvents().count == baseline);

    auto badKeyFailures = std::make_shared<std::atomic<int>>(0);
    NSData *badKey = [@"bad\nkey" dataUsingEncoding:NSUTF8StringEncoding];
    [provider startText:text rate:.5 key:badKey emit:^(AVAudioPCMBuffer *pcm) {}
               failure:^{ badKeyFailures->fetch_add(1, std::memory_order_relaxed); }];
    waitUntil(^{ return badKeyFailures->load(std::memory_order_relaxed) == 1; }, 2);
    REQUIRE(badKeyFailures->load(std::memory_order_relaxed) == 1);
    REQUIRE(mockEvents().count == baseline);

    // Engine account mismatch falls back to local AVSpeech without any HTTP.
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    NSUInteger requests = mockEvents().count;
    BailianRealtimeSpeechProvider *shortProvider =
        makeProvider(@"早上好。", @"normal", @"refuse-short", profilePath(@"refuse"));
    [audio readApprovedReply:@"早上好。" provider:shortProvider keychainAccount:@"wrong-account" key:key];
    waitUntil(^{ return !audio.reading && audio.last && audio.last->clock->cancelled.load(); }, 8);
    REQUIRE(audio.last && audio.last->clock->cancelled.load());
    REQUIRE(stats->poses > 0 && stats->voiced > 0);
    REQUIRE(mockEvents().count == requests);
    REQUIRE(audio.viseme == 0 && stats->lastOpen == 0 && stats->lastViseme == 0);
    REQUIRE(audio.last->clock->ended.load());

    // Missing Keychain item also falls back locally without a provider call.
    FixtureEngine *missing = [FixtureEngine new];
    missing.route = 1;
    missing.readReplies = YES;
    auto missingStatsOwner = std::make_unique<PoseStats>();
    PoseStats *missingStats = missingStatsOwner.get();
    attachStats(missing, missingStats, NO);
    [missing readApprovedReply:@"早上好。" provider:shortProvider
               keychainAccount:shortProvider.keychainAccount];
    waitUntil(^{ return !missing.reading && missing.last && missing.last->clock->cancelled.load(); }, 8);
    REQUIRE(missingStats->poses > 0 && missingStats->voiced > 0);
    REQUIRE(mockEvents().count == requests);
    REQUIRE(missing.viseme == 0 && missingStats->lastOpen == 0);

    // A provider that declares the optional account but returns nil is refused
    // before any Keychain/injected key load or provider call.
    FixtureEngine *nilAudio = [FixtureEngine new];
    nilAudio.route = 1;
    nilAudio.readReplies = YES;
    auto nilStatsOwner = std::make_unique<PoseStats>();
    PoseStats *nilStats = nilStatsOwner.get();
    attachStats(nilAudio, nilStats, NO);
    NilAccountProvider *nilProvider = [NilAccountProvider new];
    [nilAudio readApprovedReply:@"早上好。" provider:nilProvider
                keychainAccount:@"unused-account" key:key];
    waitUntil(^{ return !nilAudio.reading && nilAudio.last && nilAudio.last->clock->cancelled.load(); }, 8);
    REQUIRE(nilProvider.starts == 0);
    REQUIRE(nilStats->voiced > 0 && nilAudio.viseme == 0 && nilStats->lastOpen == 0);
    puts("PASS consent, invalid key and account gating (local fallback, 0 requests)");
}

static void testOneShotConsent(void) {
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger baseline = mockEvents().count;
    { // Cancel before start is permanent: no WSS is created and failure falls back.
        NSString *tag = @"cancel-before-start";
        BailianRealtimeSpeechProvider *provider =
            makeProvider(gFixtureText, @"normal", tag, profilePath(@"cancelled"));
        [provider cancel];
        auto failures = std::make_shared<std::atomic<int>>(0);
        [provider startText:gFixtureText rate:.5 key:key emit:^(AVAudioPCMBuffer *pcm) {}
                    failure:^{ failures->fetch_add(1, std::memory_order_relaxed); }];
        waitUntil(^{ return failures->load(std::memory_order_relaxed) == 1; }, 2);
        REQUIRE(failures->load(std::memory_order_relaxed) == 1);
        REQUIRE(eventsForTag(tag).count == 0);
        REQUIRE(mockEvents().count == baseline);
    }
    { // One consent/instance can start once; reuse and concurrent starts do not open WSS.
        NSString *tag = @"one-shot";
        BailianRealtimeSpeechProvider *provider =
            makeProvider(gFixtureText, @"error", tag, profilePath(@"oneshot"));
        auto firstFailures = std::make_shared<std::atomic<int>>(0);
        auto earlyReuseFailures = std::make_shared<std::atomic<int>>(0);
        auto laterReuseFailures = std::make_shared<std::atomic<int>>(0);
        [provider startText:gFixtureText rate:.5 key:key emit:^(AVAudioPCMBuffer *pcm) {}
                    failure:^{ firstFailures->fetch_add(1, std::memory_order_relaxed); }];
        [provider startText:gFixtureText rate:.5 key:key emit:^(AVAudioPCMBuffer *pcm) {}
                    failure:^{ earlyReuseFailures->fetch_add(1, std::memory_order_relaxed); }];
        waitUntil(^{ return firstFailures->load(std::memory_order_relaxed) == 1 &&
                            earlyReuseFailures->load(std::memory_order_relaxed) == 1; }, 5);
        REQUIRE(firstFailures->load(std::memory_order_relaxed) == 1 &&
                earlyReuseFailures->load(std::memory_order_relaxed) == 1);
        NSUInteger requests = 0;
        for (NSDictionary *event in eventsForTag(tag))
            if ([event[@"event"] isEqual:@"request"]) requests++;
        REQUIRE(requests == 1);
        [provider startText:gFixtureText rate:.5 key:key emit:^(AVAudioPCMBuffer *pcm) {}
                    failure:^{ laterReuseFailures->fetch_add(1, std::memory_order_relaxed); }];
        waitUntil(^{ return laterReuseFailures->load(std::memory_order_relaxed) == 1; }, 2);
        REQUIRE(laterReuseFailures->load(std::memory_order_relaxed) == 1);
        requests = 0;
        for (NSDictionary *event in eventsForTag(tag))
            if ([event[@"event"] isEqual:@"request"]) requests++;
        REQUIRE(requests == 1);
        REQUIRE(!provider.completed);
    }
    puts("PASS one-shot consent (cancel-before-start and reuse: no WSS)");
}

static void testFixtureStreaming(void) {
    startTimeline();
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, YES);
    NSString *tag = @"fixture-main";
    BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"normal", tag, profilePath(@"main"));
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:gFixtureText provider:provider
             keychainAccount:provider.keychainAccount key:key];
    REQUIRE(audio.reading);
    waitUntil(^{ return !audio.reading && audio.last && audio.last->clock->cancelled.load() &&
                       stats->poses > 10; }, 15);
    REQUIRE(audio.last && audio.last->clock->cancelled.load());
    REQUIRE(stats->shapeMask & 1u);
    REQUIRE((stats->shapeMask & 0x7c) == 0x7c);
    REQUIRE(stats->voiced > 20 && stats->silent > 0);
    REQUIRE(stats->maxOpen > .05f && stats->maxOpen - stats->minOpen > .05f);
    REQUIRE(stats->distinct.count > 8);
    REQUIRE(audio.speechRevision == revision + 2);
    REQUIRE(!audio.reading && audio.viseme == 0);
    REQUIRE(stats->lastOpen == 0 && stats->lastViseme == 0);
    REQUIRE(audio.last->clock->ended.load());
    REQUIRE(provider.completed);
    REQUIRE(provider.receivedAudioBytes > 10000);
    waitUntil(^{ return !((OfflinePlayback *)audio.last).offline.running; }, 3);
    REQUIRE(audio.last->clock->readableFrames() == 0);
    float silence[240];
    audio.last->clock->render(silence, 240, 0);
    for (float sample : silence) REQUIRE(sample == 0);

    waitUntil(^{ return summaryForTag(tag) != nil; }, 4);
    NSDictionary *summary = summaryForTag(tag);
    REQUIRE(summary != nil);
    REQUIRE([summary[@"update_ok"] boolValue]);
    REQUIRE([summary[@"append_ok"] boolValue]);
    REQUIRE([summary[@"commit_seen"] boolValue]);
    REQUIRE([summary[@"finish_seen"] boolValue]);
    REQUIRE(![summary[@"duplicate_event_id"] boolValue]);
    REQUIRE(![summary[@"missing_event_id"] boolValue]);
    REQUIRE([summary[@"sent_deltas"] integerValue] > 5);
    NSArray *events = summary[@"events"];
    NSUInteger update = [events indexOfObject:@"session.update"];
    NSUInteger append = [events indexOfObject:@"input_text_buffer.append"];
    NSUInteger commit = [events indexOfObject:@"input_text_buffer.commit"];
    NSUInteger finish = [events indexOfObject:@"session.finish"];
    REQUIRE(update != NSNotFound && append != NSNotFound && commit != NSNotFound && finish != NSNotFound);
    REQUIRE(update < append && append < commit && commit < finish);
    NSArray<NSDictionary *> *tagged = eventsForTag(tag);
    BOOL requestOK = NO;
    NSMutableSet<NSString *> *sentTypes = [NSMutableSet set];
    for (NSDictionary *event in tagged) {
        if ([event[@"event"] isEqual:@"request"]) {
            requestOK = [event[@"path"] isEqual:@"/api-ws/v1/realtime"] &&
                [event[@"method"] isEqual:@"GET"] &&
                [event[@"model"] isEqual:@"qwen3-tts-flash-realtime"] &&
                [event[@"auth_ok"] boolValue] && [event[@"upgrade_ok"] boolValue] &&
                [event[@"connection_ok"] boolValue] && [event[@"tag"] isEqual:tag];
        }
        if ([event[@"event"] isEqual:@"sent"]) [sentTypes addObject:event[@"type"]];
    }
    REQUIRE(requestOK);
    for (NSString *required in @[@"session.created", @"session.updated", @"response.audio.delta",
                                  @"response.audio.done", @"response.done", @"session.finished"])
        REQUIRE([sentTypes containsObject:required]);
    NSUInteger rows = flushTimeline();
    if (gCSVPath.length) REQUIRE(rows > 10);
    printf("fixture stream shapes=0x%x voiced=%u silent=%u peakOpen=%.3f min=%.3f unique=%lu\n",
           stats->shapeMask, stats->voiced, stats->silent, stats->maxOpen, stats->minOpen,
           (unsigned long)stats->distinct.count);
}

static void testInterruptAndNewSpeech(void) {
    NSString *profile = profilePath(@"interrupt");
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    double worstImmediate = 0, worstGraphStop = 0, worstClose = 0;
    for (int run = 0; run < 3; ++run) {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = [NSString stringWithFormat:@"interrupt-%d", run];
        BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"slow", tag, profile);
        NSUInteger revision = audio.speechRevision;
        [audio readApprovedReply:gFixtureText provider:provider
                 keychainAccount:provider.keychainAccount key:key];
        waitUntil(^{ return audio.reading && stats->poses > 0 && stats->voiced > 0 &&
                           audio.last && audio.last->clock->written.load() > 0; }, 6);
        REQUIRE(audio.reading && stats->voiced > 0);
        AudioPlayback *stream = audio.last;
        REQUIRE(stream->clock->written.load() > 0);
        uint64_t zeroBefore = stats->zeroCallbacks;
        double wallBefore = NSDate.date.timeIntervalSince1970;
        auto start = mach_absolute_time();
        [audio stop];
        double immediateMs = [AVAudioTime secondsForHostTime:mach_absolute_time() - start] * 1000;
        uint64_t watermark = stream->clock->written.load();
        worstImmediate = std::max(worstImmediate, immediateMs);
        REQUIRE(audio.speechRevision == revision + 2);
        REQUIRE(!audio.reading && audio.viseme == 0);
        REQUIRE(stats->zeroCallbacks == zeroBefore + 1);
        REQUIRE(stats->lastOpen == 0 && stats->lastViseme == 0);
        REQUIRE(stream->clock->cancelled.load());
        REQUIRE(stream->clock->readableFrames() == 0);
        waitUntil(^{ return !((OfflinePlayback *)stream).offline.running; }, 3);
        double graphStopMs = [AVAudioTime secondsForHostTime:mach_absolute_time() - start] * 1000;
        worstGraphStop = std::max(worstGraphStop, graphStopMs);
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05]];
        REQUIRE(stream->clock->written.load() == watermark);
        REQUIRE(stream->clock->readableFrames() == 0);
        REQUIRE(!stream->clock->push(block(.5)));
        REQUIRE(stream->clock->written.load() == watermark);
        REQUIRE(stream->clock->readableFrames() == 0);
        float output[240];
        stream->clock->render(output, 240, 0);
        for (float sample : output) REQUIRE(sample == 0);
        waitUntil(^{
            NSDictionary *summary = summaryForTag(tag);
            return summary != nil;
        }, 5);
        NSDictionary *summary = summaryForTag(tag);
        REQUIRE(summary != nil);
        double closedAt = [summary[@"ts"] doubleValue];
        double closeMs = std::max(0.0, (closedAt - wallBefore) * 1000);
        worstClose = std::max(worstClose, closeMs);
        printf("interrupt run=%d immediate-zero=%.3f graph-stop=%.3f ms ws-cancel=%.1f ms "
               "watermark=%llu\n", run, immediateMs, graphStopMs, closeMs,
               (unsigned long long)watermark);
    }
    printf("interrupt summary runs=3 worst-immediate=%.3f graph-stop=%.3f ms worst-ws-cancel=%.1f ms "
           "(offline manual render; physical hardware/output latency not measured)\n",
           worstImmediate, worstGraphStop, worstClose);

    // A new reply supersedes the old streaming provider and cancels its socket.
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    NSString *tag = @"newspeech";
    BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"slow", tag, profile);
    [audio readApprovedReply:gFixtureText provider:provider
             keychainAccount:provider.keychainAccount key:key];
    waitUntil(^{ return audio.reading && stats->voiced > 0; }, 6);
    REQUIRE(audio.reading);
    AudioPlayback *old = audio.last;
    NSUInteger oldRevision = audio.speechRevision;
    audio.onPose = nil;
    auto nextOwner = std::make_unique<PoseStats>();
    PoseStats *next = nextOwner.get();
    attachStats(audio, next, NO);
    [audio readReply:@"早上好。"];
    REQUIRE(audio.speechRevision == oldRevision + 2);
    REQUIRE(audio.reading);
    REQUIRE(old->clock->cancelled.load());
    REQUIRE(old->clock->readableFrames() == 0);
    waitUntil(^{ return !((OfflinePlayback *)old).offline.running; }, 3);
    float output[240];
    old->clock->render(output, 240, 0);
    for (float sample : output) REQUIRE(sample == 0);
    waitUntil(^{ return !audio.reading && next->poses > 0 && summaryForTag(tag) != nil; }, 12);
    REQUIRE(!audio.reading && next->voiced > 0);
    REQUIRE(audio.viseme == 0 && next->lastOpen == 0 && next->lastViseme == 0);
    REQUIRE(summaryForTag(tag) != nil);
    printf("new speech cancelled old provider (revision %lu -> %lu)\n",
           (unsigned long)oldRevision, (unsigned long)audio.speechRevision);

    // Late provider emit and failure after stop must be dropped by generation.
    FixtureEngine *lateAudio = [FixtureEngine new];
    lateAudio.route = 1;
    lateAudio.readReplies = YES;
    auto lateStatsOwner = std::make_unique<PoseStats>();
    PoseStats *lateStats = lateStatsOwner.get();
    attachStats(lateAudio, lateStats, NO);
    LateProvider *late = [LateProvider new];
    NSUInteger lateRevision = lateAudio.speechRevision;
    [lateAudio readApprovedReply:gFixtureText provider:late
                 keychainAccount:@"late-account" key:key];
    waitUntil(^{ return lateStats->voiced > 0 && lateAudio.reading; }, 4);
    [lateAudio stop];
    uint64_t watermark = lateAudio.last->clock->written.load();
    REQUIRE(late.stopped);
    REQUIRE(lateAudio.last->clock->readableFrames() == 0);
    late.emit(block(.5, 240));
    if (late.failure) late.failure();
    [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05]];
    REQUIRE(lateAudio.last->clock->written.load() == watermark);
    REQUIRE(lateAudio.last->clock->readableFrames() == 0);
    REQUIRE(lateAudio.speechRevision == lateRevision + 2);
    REQUIRE(!lateAudio.reading && lateAudio.viseme == 0);
    puts("PASS late packet and old revision dropped");
}

static void testMidstreamFailureFallback(void) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    MidstreamProvider *provider = [MidstreamProvider new];
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:@"早上好。" provider:provider
             keychainAccount:@"midstream-account" key:key];
    AudioPlayback *stream = audio.last;
    REQUIRE(stream);
    waitUntil(^{ return audio.reading && stream->clock->playedSeconds() > .12 && stats->voiced > 0; }, 5);
    double playedAtFailure = stream->clock->playedSeconds();
    REQUIRE(playedAtFailure > .10 && playedAtFailure < .80);
    [provider fail];
    provider.emit(block(.9, 2400));
    [provider fail];
    REQUIRE(provider.stopped);
    waitUntil(^{ return audio.speechRevision == revision + 2 && !audio.reading &&
                       stream->clock->cancelled.load() && stats->poses > 0; }, 10);
    double finalPlayed = stream->clock->playedSeconds();
    REQUIRE(stream->clock->readableFrames() == 0);
    REQUIRE(fabs(finalPlayed - gLocalFullSeconds) < .12);
    REQUIRE(finalPlayed < 1.2); // no queued cloud tail and no full local replay
    REQUIRE(audio.viseme == 0);
    REQUIRE(stats->lastOpen == 0 && stats->lastViseme == 0);
    waitUntil(^{ return !((OfflinePlayback *)stream).offline.running; }, 3);
    printf("midstream failure played-at-failure=%.3f final-played=%.3f local-full=%.3f\n",
           playedAtFailure, finalPlayed, gLocalFullSeconds);
    puts("PASS midstream failure discards unplayed cloud PCM and skips played local prefix");
}

static void verifyProviderSuccessMode(NSString *mode, NSString *tag, double idle) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, mode, tag, profilePath(tag));
    provider.idleTimeout = idle;
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:gFixtureText provider:provider
             keychainAccount:provider.keychainAccount key:key];
    waitUntil(^{ return !audio.reading && audio.last && audio.last->clock->cancelled.load() &&
                       stats->poses > 10; }, 15);
    REQUIRE(audio.last && audio.last->clock->cancelled.load());
    REQUIRE(provider.completed && provider.receivedAudioBytes > 10000);
    double played = audio.last->clock->playedSeconds();
    REQUIRE(played > 2.4 && played < 3.1); // fixture played once, no local re-read
    REQUIRE((stats->shapeMask & 0x7c) == 0x7c);
    REQUIRE(audio.speechRevision == revision + 2);
    REQUIRE(audio.viseme == 0 && stats->lastOpen == 0 && stats->lastViseme == 0);
    waitUntil(^{ return summaryForTag(tag) != nil; }, 5);
    REQUIRE(summaryForTag(tag) != nil);
    waitUntil(^{ return !((OfflinePlayback *)audio.last).offline.running; }, 3);
    REQUIRE(audio.last->clock->readableFrames() == 0);
    printf("provider cleanup mode=%s played=%.3f shapes=0x%x completed=1\n",
           mode.UTF8String, played, stats->shapeMask);
}

static void testProviderCompletionModes(void) {
    verifyProviderSuccessMode(@"done-close", @"done-close", 2);
    verifyProviderSuccessMode(@"done-hang", @"done-hang", .15);
    verifyProviderSuccessMode(@"done-hang", @"done-hang-default", 8);
    verifyProviderSuccessMode(@"single", @"single", 2);
}

static void testRealOrderStreaming(void) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    NSString *tag = @"realorder";
    BailianRealtimeSpeechProvider *provider =
        makeProvider(gFixtureText, @"real-order", tag, profilePath(tag));
    provider.idleTimeout = 8;
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:gFixtureText provider:provider
             keychainAccount:provider.keychainAccount key:key];
    waitUntil(^{ return !audio.reading && stats->poses > 10 && summaryForTag(tag) != nil; }, 15);
    REQUIRE(!audio.reading && audio.last && audio.last->clock->cancelled.load());
    REQUIRE(provider.completed && provider.receivedAudioBytes > 10000);
    REQUIRE(audio.last->clock->playedFrames() * 2 == provider.receivedAudioBytes);
    REQUIRE(audio.speechRevision == revision + 2);
    REQUIRE(stats->voiced > 0 && stats->maxOpen > .02f);
    REQUIRE((stats->shapeMask & 0x7c) == 0x7c);
    REQUIRE(audio.viseme == 0 && stats->lastOpen == 0 && stats->lastViseme == 0);
    waitUntil(^{ return !((OfflinePlayback *)audio.last).offline.running; }, 3);
    NSDictionary *summary = summaryForTag(tag);
    REQUIRE(summary != nil);
    REQUIRE([summary[@"update_ok"] boolValue] && [summary[@"append_ok"] boolValue]);
    REQUIRE([summary[@"commit_seen"] boolValue] && [summary[@"finish_seen"] boolValue]);
    REQUIRE([summary[@"real_metadata_ok"] boolValue]);
    REQUIRE(![summary[@"duplicate_event_id"] boolValue] && ![summary[@"missing_event_id"] boolValue]);
    NSMutableArray<NSString *> *sent = [NSMutableArray array];
    NSMutableArray<NSNumber *> *sizes = [NSMutableArray array];
    for (NSDictionary *event in eventsForTag(tag)) {
        if ([event[@"event"] isEqual:@"sent"]) [sent addObject:event[@"type"]];
        else if ([event[@"event"] isEqual:@"audio_delta"]) [sizes addObject:event[@"bytes"]];
    }
    NSMutableArray<NSString *> *expected = [NSMutableArray arrayWithArray:@[
        @"session.created", @"session.updated", @"input_text_buffer.committed",
        @"response.created", @"response.output_item.added", @"response.content_part.added"
    ]];
    NSUInteger deltas = [summary[@"sent_deltas"] unsignedIntegerValue];
    REQUIRE(deltas == sizes.count && deltas >= 3);
    for (NSUInteger i = 0; i < deltas; ++i) [expected addObject:@"response.audio.delta"];
    [expected addObjectsFromArray:@[
        @"response.audio.done", @"response.content_part.done",
        @"response.output_item.done", @"response.done", @"session.finished"
    ]];
    REQUIRE([sent isEqual:expected]);
    REQUIRE([sizes.lastObject unsignedLongLongValue] == 3840);
    BOOL saw15360 = NO, saw23040 = NO;
    unsigned long long total = 0;
    for (NSNumber *size in sizes) {
        unsigned long long value = [size unsignedLongLongValue];
        total += value;
        if (value == 15360) saw15360 = YES;
        if (value == 23040) saw23040 = YES;
    }
    REQUIRE(saw15360 && saw23040);
    REQUIRE(total == provider.receivedAudioBytes);
    printf("real-order sent=%lu deltas=%lu tail=%llu bytes=%llu played=%llu shapes=0x%x\n",
           (unsigned long)sent.count, (unsigned long)deltas,
           [sizes.lastObject unsignedLongLongValue], total,
           (unsigned long long)audio.last->clock->playedFrames(), stats->shapeMask);
    puts("PASS real protocol order and short-tail streaming");
}

static void testAudioGapPolicy(void) {
    // 500 ms inter-chunk gaps remain within the 1.25 s post-audio budget.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = @"gapok";
        BailianRealtimeSpeechProvider *provider =
            makeProvider(gFixtureText, @"gap-ok", tag, profilePath(tag));
        provider.idleTimeout = 8;
        NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
        [audio readApprovedReply:gFixtureText provider:provider
                 keychainAccount:provider.keychainAccount key:key];
        waitUntil(^{ return !audio.reading && stats->poses > 10 && summaryForTag(tag) != nil; }, 15);
        REQUIRE(provider.completed && !audio.reading);
        REQUIRE(provider.receivedAudioBytes == audio.last->clock->playedFrames() * 2);
        REQUIRE((stats->shapeMask & 0x7c) == 0x7c);
        REQUIRE(audio.viseme == 0 && stats->lastOpen == 0 && stats->lastViseme == 0);
        puts("PASS 500 ms gaps do not prematurely time out a normal stream");
    }
    // Default production gap budget applies after first valid audio, not 8 s.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = @"gapdefault";
        NSString *text = @"早上好。";
        BailianRealtimeSpeechProvider *provider =
            makeProvider(text, @"timeout-stream", tag, profilePath(tag));
        provider.idleTimeout = 8;
        NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
        auto start = mach_absolute_time();
        [audio readApprovedReply:text provider:provider
                 keychainAccount:provider.keychainAccount key:key];
        waitUntil(^{ return !audio.reading && stats->poses > 0 && audio.last &&
                           audio.last->clock->cancelled.load(); }, 8);
        double elapsed = [AVAudioTime secondsForHostTime:mach_absolute_time() - start] * 1000;
        REQUIRE(!audio.reading && !provider.completed);
        REQUIRE(stats->voiced > 0 && audio.viseme == 0 && stats->lastOpen == 0);
        REQUIRE(fabs(audio.last->clock->playedSeconds() - gLocalFullSeconds) < .12);
        REQUIRE(elapsed > 1200 && elapsed < 5000);
        printf("gap-timeout default local-finished=%.0f ms gap-budget=%.2f s\n",
               elapsed, provider.audioGapTimeout);
        puts("PASS post-audio gap timeout uses bounded default (not 8 s)");
    }
}

static void testLocalFallbackFade(void) {
    AVAudioPCMBuffer *ones = block(1.0f, 240);
    AudioPlayback *normal = [AudioPlayback new];
    normal->clock->volume = 1;
    normal->clock->permissionUntil = UINT64_MAX;
    [normal acceptLocal:ones generation:0];
    float plain[240];
    normal->clock->render(plain, 240, 0);
    for (float sample : plain) REQUIRE(fabsf(sample - 1.0f) < 1e-6f);
    [normal cancel];

    AudioPlayback *fade = [AudioPlayback new];
    fade->clock->volume = 1;
    fade->clock->permissionUntil = UINT64_MAX;
    [fade testArmLocalFallbackFadeWithSkipFrames:100];
    [fade acceptLocal:ones generation:0];
    float out[240];
    fade->clock->render(out, 240, 0);
    const double total = 120; // round(24000 * .005)
    REQUIRE(fabsf(out[0]) < 1e-6f);
    REQUIRE(fabs(out[1] - 1.0 / total) < 1e-5);
    REQUIRE(fabs(out[119] - 119.0 / total) < 1e-5);
    REQUIRE(fabsf(out[120] - 1.0f) < 1e-6f);
    REQUIRE(fabsf(out[139] - 1.0f) < 1e-6f);
    REQUIRE(out[140] == 0);
    [fade cancel];
    puts("PASS local fallback prefix skip + 5 ms fade-in, normal path unchanged");
}

static void testBackpressure(void) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    NSString *tag = @"backpressure";
    BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"delay", tag, profilePath(@"pressure"));
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    [audio readApprovedReply:gFixtureText provider:provider
             keychainAccount:provider.keychainAccount key:key];
    REQUIRE(audio.last);
    AudioPlayback *stream = audio.last;
    stream->clock->backlogLimit.store(1);
    waitUntil(^{ return stream->clock->cancelled.load() && !audio.reading; }, 6);
    REQUIRE(stream->clock->cancelled.load() && !audio.reading);
    REQUIRE(stats->zeroCallbacks == 1);
    REQUIRE(stats->lastOpen == 0 && stats->lastViseme == 0 && audio.viseme == 0);
    REQUIRE(stream->clock->readableFrames() == 0);
    waitUntil(^{ return !((OfflinePlayback *)stream).offline.running; }, 3);
    float output[240];
    stream->clock->render(output, 240, 0);
    for (float sample : output) REQUIRE(sample == 0);
    waitUntil(^{ return summaryForTag(tag) != nil; }, 5);
    REQUIRE(summaryForTag(tag) != nil);
    puts("PASS FIFO backpressure cancels provider and leaves no tail");
}

static void verifyFallbackMode(NSString *mode, NSString *tag, double handshake, double idle,
                               BOOL expectRequest, BOOL expectSummary) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    auto statsOwner = std::make_unique<PoseStats>();
    PoseStats *stats = statsOwner.get();
    attachStats(audio, stats, NO);
    NSString *text = @"早上好。";
    BailianRealtimeSpeechProvider *provider = makeProvider(text, mode, tag, profilePath(@"fallback"));
    provider.handshakeTimeout = handshake;
    provider.idleTimeout = idle;
    provider.totalTimeout = 6;
    NSData *key = [gTestKey dataUsingEncoding:NSUTF8StringEncoding];
    NSUInteger revision = audio.speechRevision;
    auto start = mach_absolute_time();
    [audio readApprovedReply:text provider:provider
             keychainAccount:provider.keychainAccount key:key];
    waitUntil(^{ return !audio.reading && audio.last && audio.last->clock->cancelled.load() &&
                       stats->poses > 0; }, 10);
    double elapsed = [AVAudioTime secondsForHostTime:mach_absolute_time() - start] * 1000;
    REQUIRE(audio.last && audio.last->clock->cancelled.load());
    REQUIRE(stats->poses > 0 && stats->voiced > 0);
    REQUIRE(stats->maxOpen > .02f);
    REQUIRE(audio.speechRevision == revision + 2);
    REQUIRE(!audio.reading && audio.viseme == 0);
    REQUIRE(stats->lastOpen == 0 && stats->lastViseme == 0);
    REQUIRE(audio.last->clock->ended.load());
    REQUIRE(!provider.completed);
    double finalPlayed = audio.last->clock->playedSeconds();
    REQUIRE(fabs(finalPlayed - gLocalFullSeconds) < .12);
    REQUIRE(finalPlayed < 2.0);
    if (expectRequest) {
        waitUntil(^{ return !expectSummary || summaryForTag(tag) != nil; }, 5);
        NSArray<NSDictionary *> *events = eventsForTag(tag);
        BOOL request = NO;
        for (NSDictionary *event in events)
            if ([event[@"event"] isEqual:@"request"]) request = YES;
        REQUIRE(request);
        if (expectSummary) REQUIRE(summaryForTag(tag) != nil);
    } else {
        REQUIRE(eventsForTag(tag).count == 0);
    }
    printf("fallback mode=%s tag=%s local-finished=%.0f ms played=%.3f\n",
           mode.UTF8String, tag.UTF8String, elapsed, finalPlayed);
}

static void testFallbacks(void) {
    // Wrong key returns HTTP 401 from the mock; local AVSpeech recovers.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = @"wrongkey";
        NSString *text = @"早上好。";
        BailianRealtimeSpeechProvider *provider = makeProvider(text, @"normal", tag, profilePath(@"wrongkey"));
        [audio readApprovedReply:text provider:provider
                 keychainAccount:provider.keychainAccount key:[@"wrong-canary-key" dataUsingEncoding:NSUTF8StringEncoding]];
        waitUntil(^{ return !audio.reading && stats->poses > 0 && audio.last && audio.last->clock->cancelled.load(); }, 10);
        REQUIRE(stats->voiced > 0 && audio.viseme == 0 && stats->lastOpen == 0);
        REQUIRE(summaryForTag(tag) == nil);
        NSArray<NSDictionary *> *events = eventsForTag(tag);
        BOOL reject = NO;
        for (NSDictionary *event in events)
            if ([event[@"event"] isEqual:@"request"] && ![event[@"auth_ok"] boolValue]) reject = YES;
        REQUIRE(reject);
        puts("PASS wrong key HTTP reject -> local AVSpeech");
    }
    verifyFallbackMode(@"error", @"error", 1, 1, YES, YES);
    verifyFallbackMode(@"error-mid", @"errormid", 1, 1, YES, YES);
    verifyFallbackMode(@"abort", @"abort", 1, 1, YES, YES);
    verifyFallbackMode(@"odd-tail", @"oddtail", 2, 2, YES, YES);
    verifyFallbackMode(@"badaudio", @"badaudio", 1, 1, YES, YES);
    verifyFallbackMode(@"badjson", @"badjson", 1, 1, YES, YES);
    verifyFallbackMode(@"done-failed", @"done-failed", 2, 2, YES, YES);
    verifyFallbackMode(@"done-no-audio-done", @"done-no-audio-done", 2, 2, YES, YES);
    verifyFallbackMode(@"bad-done-order", @"bad-done-order", 2, 2, YES, YES);
    verifyFallbackMode(@"early-delta", @"early-delta", 2, 2, YES, YES);
    verifyFallbackMode(@"reject", @"reject", 2, 2, YES, NO);
    {
        NSUInteger redirected = 0;
        for (NSDictionary *event in mockEvents())
            if ([event[@"event"] isEqual:@"redirected_request"]) redirected++;
        REQUIRE(redirected == 0);
    }
    verifyFallbackMode(@"redirect", @"redirect", 2, 2, YES, NO);
    {
        NSUInteger redirected = 0;
        for (NSDictionary *event in mockEvents())
            if ([event[@"event"] isEqual:@"redirected_request"]) redirected++;
        REQUIRE(redirected == 0);
    }
    verifyFallbackMode(@"timeout-handshake", @"timeout-handshake", .25, 1, YES, YES);
    verifyFallbackMode(@"timeout-stream", @"timeout-stream", 1, .25, YES, YES);
    verifyFallbackMode(@"hang-handshake", @"hang-handshake", .25, 1, YES, NO);

    // Odd-sized base64 deltas across the whole fixture must still decode cleanly.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = @"odd";
        BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"odd", tag, profilePath(@"odd"));
        [audio readApprovedReply:gFixtureText provider:provider
                 keychainAccount:provider.keychainAccount key:[gTestKey dataUsingEncoding:NSUTF8StringEncoding]];
        waitUntil(^{ return !audio.reading && stats->poses > 10 && summaryForTag(tag) != nil; }, 15);
        REQUIRE((stats->shapeMask & 0x7c) == 0x7c);
        REQUIRE(stats->maxOpen > .05f && audio.viseme == 0 && stats->lastOpen == 0);
        REQUIRE(summaryForTag(tag) != nil && [summaryForTag(tag)[@"update_ok"] boolValue]);
        REQUIRE(provider.completed && provider.receivedAudioBytes > 10000);
        puts("PASS odd chunk carry across base64 deltas");
    }

    // Offline closed loopback port: connection failure falls back to local.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        int port = freeLoopbackPort();
        NSURL *endpoint = [NSURL URLWithString:[NSString stringWithFormat:
            @"wss://127.0.0.1:%d/api-ws/v1/realtime?model=qwen3-tts-flash-realtime&mode=offline&tag=offline", port]];
        NSString *text = @"早上好。";
        AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text profile:profilePath(@"offline") endpoint:endpoint];
        REQUIRE(consent);
        BailianRealtimeSpeechProvider *provider = [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent];
        provider.handshakeTimeout = 1;
        provider.idleTimeout = 1;
        provider.totalTimeout = 4;
        auto start = mach_absolute_time();
        [audio readApprovedReply:text provider:provider
                 keychainAccount:provider.keychainAccount key:[gTestKey dataUsingEncoding:NSUTF8StringEncoding]];
        waitUntil(^{ return !audio.reading && stats->poses > 0 && audio.last && audio.last->clock->cancelled.load(); }, 10);
        double ms = [AVAudioTime secondsForHostTime:mach_absolute_time() - start] * 1000;
        REQUIRE(stats->voiced > 0 && audio.viseme == 0 && stats->lastOpen == 0);
        printf("PASS offline fallback local-finished=%.0f ms\n", ms);
    }

    // Provider approval mismatch never opens a socket; local fallback plays.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSString *tag = @"approval-mismatch";
        BailianRealtimeSpeechProvider *provider = makeProvider(gFixtureText, @"normal", tag, profilePath(@"approval"));
        [audio readApprovedReply:@"早上好。" provider:provider
                 keychainAccount:provider.keychainAccount key:[gTestKey dataUsingEncoding:NSUTF8StringEncoding]];
        waitUntil(^{ return !audio.reading && stats->poses > 0 && audio.last && audio.last->clock->cancelled.load(); }, 10);
        REQUIRE(stats->voiced > 0 && eventsForTag(tag).count == 0);
        puts("PASS per-text approval mismatch -> local fallback, 0 requests");
    }

    // Local readReply is strictly local and never touches the network.
    {
        FixtureEngine *audio = [FixtureEngine new];
        audio.route = 1;
        audio.readReplies = YES;
        auto statsOwner = std::make_unique<PoseStats>();
        PoseStats *stats = statsOwner.get();
        attachStats(audio, stats, NO);
        NSUInteger before = mockEvents().count;
        [audio readReply:@"早上好。"];
        waitUntil(^{ return !audio.reading && stats->poses > 0 && audio.last && audio.last->clock->cancelled.load(); }, 8);
        REQUIRE(stats->voiced > 0 && mockEvents().count == before);
        puts("PASS readReply local only (0 network requests)");
    }
}

int main() {
    @autoreleasepool {
        gMockURL = envString(@"AETHERIA_VOICE_MOCK_URL");
        gMockCert = envString(@"AETHERIA_VOICE_MOCK_CERT_SHA256");
        gMockLog = envString(@"AETHERIA_VOICE_MOCK_LOG");
        gTestKey = envString(@"AETHERIA_VOICE_TEST_KEY");
        gFixtureText = envString(@"AETHERIA_VOICE_FIXTURE_TEXT") ?: @"妈妈，米，乌，鹅，波。";
        gCSVPath = envString(@"AETHERIA_MOUTH_CSV");
        REQUIRE(gMockURL && gMockCert && gMockLog && gTestKey);
        REQUIRE(AudioEngine.chineseVoice != nil);
        gLocalFullSeconds = measureLocalPlayback(@"早上好。");
        REQUIRE(gLocalFullSeconds > .1 && gLocalFullSeconds < 1.2);
        printf("local fallback baseline played=%.3f\n", gLocalFullSeconds);
        testQueueSafety();
        testKeychainBinding();
        testRefusals();
        testOneShotConsent();
        testLocalFallbackFade();
        testRealOrderStreaming();
        testAudioGapPolicy();
        testFixtureStreaming();
        testInterruptAndNewSpeech();
        testMidstreamFailureFallback();
        testProviderCompletionModes();
        testBackpressure();
        testFallbacks();
        puts("PASS offline voice provider");
    }
    return 0;
}
