// Standalone offline tests. Compile this translation unit alone to exercise
// the private render loop without exporting fixture controls in the app.
#import "Audio.mm"
#include "../../avatar-studio/adapters/metal/Motion.hpp"
#include <cassert>

static AVAudioPCMBuffer *block(float level, unsigned frames = 240) {
    auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:frames];
    pcm.frameLength = frames;
    std::fill_n(pcm.floatChannelData[0], frames, level);
    return pcm;
}

static void curve() {
    Clock c;
    c.permissionUntil = UINT64_MAX;
    c.volume = 1;
    float samples[240];
    Clock::Pose pose;
    unsigned index = 0;
    auto step = [&](float level) {
        assert(c.push(block(level)));
        auto host = uint64_t(++index*c.ticksPerSecond*.01);
        c.render(samples, 240, host);
        assert(!c.latest(host, pose)); // don't publish before presentation
        assert(c.latest(UINT64_MAX, pose));
        assert(fabs(pose.seconds - index*.01) < 1e-6);
        assert(pose.open >= 0 && pose.open <= 1);
        printf("t=%.2f rms=%.4f mouth=%.4f\n", pose.seconds, level, pose.open);
        return pose.open;
    };
    assert(step(0) == 0 && step(.001) == 0);
    float low = step(.02), high = step(.3), peak = step(.3), falling = step(.02);
    assert(0 < low && low < high && high < peak && peak > falling && falling > low);
    assert(step(0) == 0);
    c.volume = .5;
    step(.08);
    assert(fabs(samples[0]-.04) < .00001);
    c.render(samples, 240, 0);
    assert(c.latest(UINT64_MAX, pose) && pose.open == 0 && pose.seconds == .08);
    c.permissionUntil = 1;
    assert(c.push(block(.1)));
    c.render(samples, 240, 0);
    assert(c.cancelled && std::all_of(samples, samples+240, [](float x){return !x;}));
    for (auto cue : {AudioCueTouch, AudioCueInvitation, AudioCueRemembered, AudioCueCharacter}) {
        Clock s;
        s.permissionUntil = UINT64_MAX;
        s.volume = 1;
        s.speech = false;
        assert(s.push(chime(cue)));
        float max = 0;
        while (s.consumed < s.written) {
            s.render(samples, 240, 0);
            for (float x : samples) max = std::max(max, fabsf(x));
            assert(s.latest(UINT64_MAX, pose) && pose.open == 0);
        }
        assert(max > .01 && max < .07);
    }
}

static void queue() {
    Clock c;
    c.permissionUntil = UINT64_MAX;
    c.volume = 1;
    assert(c.push(block(.2, 4800)));
    assert(c.readableFrames() == 4800);
    float out[240];
    c.render(out, 240, 0);
    assert(c.readableFrames() == 4560);
    assert(fabs(c.playedSeconds() - .01) < 1e-6);
    uint64_t written = c.written.load(), consumed = c.consumed.load();
    float envelope = c.envelope;
    c.invalidate();
    assert(c.cancelled.load() && c.readableFrames() == 0);
    assert(c.written.load() == written && c.consumed.load() == consumed);
    assert(c.envelope == envelope);
    assert(!c.push(block(.1)) && c.written.load() == written && c.readableFrames() == 0);
    Clock::Pose pose;
    assert(!c.latest(UINT64_MAX, pose));
    c.render(out, 240, 0);
    for (float sample : out) assert(sample == 0);

    Clock f;
    f.permissionUntil = UINT64_MAX;
    f.volume = 1;
    assert(f.push(block(.25, 2400)));
    f.render(out, 240, 0);
    assert(fabs(out[0] - .25f) < 1e-6 && fabs(f.playedSeconds() - .01) < 1e-6);
    f.flushUnplayed();
    assert(f.readableFrames() == 0);
    assert(f.push(block(.1, 240)) && f.readableFrames() == 240);
    f.render(out, 240, 0);
    for (float sample : out) assert(fabs(sample - .1f) < 1e-6);
    assert(f.readableFrames() == 0 && fabs(f.playedSeconds() - .02) < 1e-6);
    assert(f.latest(UINT64_MAX, pose) && fabs(pose.seconds - .02) < 1e-6);

    Clock limited;
    limited.permissionUntil = UINT64_MAX;
    limited.volume = 1;
    limited.backlogLimit.store(1);
    assert(!limited.push(block(.1, 240)));
    assert(limited.written.load() == 0 && limited.readableFrames() == 0);
}

static void fade() {
    Clock c;
    c.permissionUntil = UINT64_MAX;
    c.volume = 1;
    assert(c.push(block(.8f, 4800)));
    float out[240];
    c.render(out, 240, 0);
    assert(fabs(out[0] - .8f) < 1e-6 && fabs(out[239] - .8f) < 1e-6);
    uint64_t playedBefore = c.playedFrames();
    uint64_t writtenBefore = c.written.load();
    c.cancelWithFade();
    assert(c.cancelled.load() && c.readableFrames() == 0);
    Clock::Pose pose;
    assert(!c.latest(UINT64_MAX, pose));
    c.render(out, 240, 0);
    const unsigned total = unsigned(std::lround(24000 * AudioPlaybackFadeSeconds));
    assert(total >= 72 && total <= 120);
    assert(fabs(out[0] - .8f) < 1e-6); // continuous at the stop boundary
    float maxStep = 0;
    for (unsigned i = 1; i < total; ++i) {
        assert(out[i] <= out[i - 1] + 1e-7f);
        maxStep = std::max(maxStep, fabsf(out[i] - out[i - 1]));
    }
    assert(out[total - 1] == 0);
    for (unsigned i = total; i < 240; ++i) assert(out[i] == 0);
    assert(maxStep <= .8f / float(total - 1) + 1e-6f);
    assert(c.playedFrames() == playedBefore);
    assert(c.written.load() == writtenBefore && c.readableFrames() == 0);
    c.render(out, 240, 0);
    for (float sample : out) assert(sample == 0);
    assert(!c.push(block(.2f)));

    Clock hard;
    hard.permissionUntil = UINT64_MAX;
    hard.volume = 1;
    assert(hard.push(block(.8f, 2400)));
    hard.render(out, 240, 0);
    hard.invalidate();
    hard.render(out, 240, 0);
    for (float sample : out) assert(sample == 0);
    assert(!hard.push(block(.2f)) && hard.readableFrames() == 0);

    // Switch boundary: old fade tail ends at zero and the new stream is independent.
    Clock next;
    next.permissionUntil = UINT64_MAX;
    next.volume = 1;
    assert(next.push(block(.25f, 240)));
    next.render(out, 240, 0);
    assert(fabs(out[0] - .25f) < 1e-6f && fabs(out[239] - .25f) < 1e-6f);
    for (float sample : out) assert(std::isfinite(sample) && fabsf(sample) <= .25f);

    // Negative sample fading across multiple 40-frame render callbacks.
    Clock negative;
    negative.permissionUntil = UINT64_MAX;
    negative.volume = 1;
    assert(negative.push(block(-.8f, 2400)));
    negative.render(out, 240, 0);
    assert(fabsf(out[239] - (-.8f)) < 1e-6f);
    uint64_t negPlayed = negative.playedFrames();
    negative.cancelWithFade();
    assert(negative.cancelled.load() && negative.readableFrames() == 0);
    float previous = -.8f;
    float maxNegStep = 0;
    unsigned frames = 0;
    while (frames < total) {
        float chunk[40];
        negative.render(chunk, 40, 0);
        for (unsigned i = 0; i < 40 && frames < total; ++i, ++frames) {
            if (frames == 0) assert(chunk[i] == previous);
            assert(chunk[i] >= previous - 1e-7f); // negative -> approaches zero monotonically
            maxNegStep = std::max(maxNegStep, fabsf(chunk[i] - previous));
            previous = chunk[i];
        }
    }
    assert(previous == 0);
    assert(maxNegStep <= .8f / float(total - 1) + 1e-6f);
    assert(negative.playedFrames() == negPlayed && negative.readableFrames() == 0);
    for (int i = 0; i < 4; ++i) {
        negative.render(out, 240, 0);
        for (float sample : out) assert(sample == 0);
    }
    puts("PASS 5 ms stop fade ramp, continuous boundary, negative cross-callback ramp, "
         "silent tail and next-stream isolation");
}

#include "OfflinePlayback.inc"

@interface FixtureEngine : AudioEngine
@property(nonatomic) AudioDeviceID route;
@property(nonatomic, strong) OfflinePlayback *last;
@end
@implementation FixtureEngine
- (AudioPlayback *)makePlayback {
    self.last = [OfflinePlayback new];
    self.last.route = self.route;
    return self.last;
}
@end

static void until(BOOL (^condition)(void)) {
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:6];
    while (!condition() && end.timeIntervalSinceNow > 0)
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.002]];
    assert(condition());
}

@interface ProbeProvider : NSObject<AudioSpeechProvider>
@property(atomic, strong) NSData *expected;
@property(atomic, copy) AudioStream emit;
@property(atomic) BOOL stopped;
@end
@implementation ProbeProvider
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    assert([key isEqual:self.expected] && [text isEqual:@"fixture"] && rate == .4f);
    self.emit = emit;
    emit(block(.25, 24000));
    emit(block(.2, 24000));
}
- (void)cancel { self.stopped = YES; }
@end

static void exercise() {
    assert(focusAllowsAudio(INFocusStatusAuthorizationStatusAuthorized, @NO));
    assert(!focusAllowsAudio(INFocusStatusAuthorizationStatusDenied, @NO));
    assert(!focusAllowsAudio(INFocusStatusAuthorizationStatusAuthorized, nil));
    assert(!focusAllowsAudio(INFocusStatusAuthorizationStatusAuthorized, @YES));
    FixtureEngine *audio = [FixtureEngine new];
    __block float open = 0, peak = 0;
    __block unsigned shapes=0;
    __block unsigned voiced = 0, silent = 0;
    Motion motion{};
    motion.stage.index = @{};
    Motion *track = &motion;
    __weak AudioEngine *weak = audio;
    audio.onPose = ^(double t, float value) {
        assert(NSThread.isMainThread && value >= 0 && value <= 1);
        Pose pose;
        track->next(t, {}, pose, static_cast<double>(value), weak.reading);
        assert(pose.open == value);
        assert(weak.viseme<=6 && (value || !weak.viseme));
        shapes |= 1u<<weak.viseme;
        if (value > 0) ++voiced;
        else ++silent;
        open = value;
        peak = std::max(peak, value);
    };
    [audio playCue:AudioCueTouch];
    [audio readReply:@"默认关闭"];
    assert(!audio.last);
    audio.feedback = audio.readReplies = YES;
    audio.quiet = YES;
    [audio playCue:AudioCueInvitation];
    audio.quiet = NO;
    audio.muted = YES;
    [audio playCue:AudioCueRemembered];
    audio.muted = NO;
    audio.volume = 0;
    [audio playCue:AudioCueCharacter];
    assert(!audio.last);
    audio.volume = .35f;
    [audio readReply:@"无输出设备"];
    until(^BOOL{ return audio.last->clock->cancelled.load(); });
    assert(!audio.last.offline && !peak);
    [audio stop];
    for (AudioCue cue : {AudioCueTouch, AudioCueInvitation, AudioCueRemembered, AudioCueCharacter}) {
        auto last = audio.last;
        audio.quiet = YES;
        [audio playCue:cue];
        audio.quiet = NO;
        audio.muted = YES;
        [audio playCue:cue];
        audio.muted = NO;
        assert(audio.last == last);
    }
    audio.route = 1;
    [audio playCue:AudioCueTouch];
    until(^BOOL{ return audio.last.peak > 0; });
    assert(!peak);
    audio.last.route = 0;
    until(^BOOL{ return audio.last->clock->cancelled.load(); });
    [audio stop];
    audio.rate = .4;
    if (AudioEngine.chineseVoice) {
        voiced = silent = 0;
        [audio readReply:@"早上好。"];
        assert(audio.reading);
        until(^BOOL{ return audio.last->clock->cancelled.load(); });
        assert(audio.last.peak > 0 && peak > 0 && audio.last->clock->ended);
        assert(voiced && silent);
        printf("speech motion voiced=%u silent=%u\n", voiced, silent);
        printf("native speech hz=%.0f pcmPeak=%.4f mouthPeak=%.4f\n",
               audio.last->clock->hz, audio.last.peak, peak);
        [audio stop];
        assert(!audio.viseme);
        shapes=0;
        [audio readReply:@"妈妈，米，乌，鹅，波。"];
        until(^BOOL{ return !audio.reading; });
        assert(!audio.viseme && !open && (shapes&1));
        printf("native PCM shape mask=0x%x\n", shapes);
        if ([AudioEngine.chineseVoice.identifier isEqual:@"com.apple.voice.compact.zh-CN.Tingting"])
            assert(shapes==127);
    } else puts("SKIP no installed Chinese voice");

    NSString *account = NSUUID.UUID.UUIDString;
    ProbeProvider *probe = [ProbeProvider new];
    [audio readApprovedReply:@"fixture" provider:probe keychainAccount:account];
    until(^BOOL{ return audio.last->clock->cancelled.load(); });
    assert(!probe.emit);
    probe.expected = [[@"audio-secret-canary-" stringByAppendingString:NSUUID.UUID.UUIDString]
                      dataUsingEncoding:NSUTF8StringEncoding];
    NSMutableDictionary *item = [speechItem(account) mutableCopy];
    item[(__bridge id)kSecValueData] = probe.expected;
    assert(SecItemAdd((__bridge CFDictionaryRef)item, nullptr) == errSecSuccess);
    for (int i = 0; i < 5; ++i) {
        probe = [ProbeProvider new];
        probe.expected = item[(__bridge id)kSecValueData];
        [audio readApprovedReply:@"fixture" provider:probe keychainAccount:account];
        until(^BOOL{ return open > 0; });
        auto stream = audio.last;
        assert(stream->clock->written.load() > 0);
        NSUInteger revision = audio.speechRevision;
        [audio playCue:AudioCueTouch];
        assert(audio.speechRevision==revision);
        assert(audio.last == stream);
        auto start = mach_absolute_time();
        switch (i) {
            case 0: [audio stop]; break;
            case 1: audio.quiet = YES; break;
            case 2: audio.muted = YES; break;
            case 3: audio.readReplies = NO; break;
            case 4: stream.route = 0; break;
        }
        double setter = [AVAudioTime secondsForHostTime:mach_absolute_time()-start]*1000;
        until(^BOOL{ return probe.stopped && !open && !stream.offline.running; });
        double ms = [AVAudioTime secondsForHostTime:mach_absolute_time()-start]*1000;
        if (i == 4)
            printf("interrupt %d device-loss setter=%.3f ms graph-stop=%.3f ms frames=%llu\n",
                   i, setter, ms, (unsigned long long)stream->clock->written.load());
        else
            printf("interrupt %d immediate-zero=%.3f ms graph-stop=%.3f ms frames=%llu\n",
                   i, setter, ms, (unsigned long long)stream->clock->written.load());
        assert(!audio.reading && ms <= 50);
        assert(audio.speechRevision==revision+1 && !audio.viseme);
        assert(stream->clock->readableFrames() == 0);
        auto watermark = stream->clock->written.load();
        probe.emit(block(.5));
        assert(stream->clock->written == watermark && stream->clock->readableFrames() == 0);
        float out[240];
        stream->clock->render(out, 240, 0);
        for (float sample : out) assert(sample == 0);
        audio.quiet = audio.muted = NO;
        audio.readReplies = YES;
    }
    puts("interrupt boundary: FIFO output is zero on the next render call; "
         "graph-stop includes worker teardown; physical device quantum is not measured offline");
    assert(SecItemDelete((__bridge CFDictionaryRef)speechItem(account)) == errSecSuccess);
    assert(!speechKey(account));

    NSString *boundProfile = [@"/private/tmp/uaetheria-audio-test-" stringByAppendingString:NSUUID.UUID.UUIDString];
    NSURL *boundEndpoint = [NSURL URLWithString:
        @"wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"];
    NSString *boundAccount = AudioSpeechKeychainAccount(boundProfile, boundEndpoint);
    assert(boundAccount.length && !AudioSpeechKeychainLoad(boundAccount));
    NSData *boundKey = [@"dashscope-voice-canary-" dataUsingEncoding:NSUTF8StringEncoding];
    NSError *keyError = nil;
    assert(AudioSpeechKeychainSave(boundKey, boundAccount, &keyError));
    assert([AudioSpeechKeychainLoad(boundAccount) isEqual:boundKey]);
    NSData *replacement = [@"dashscope-voice-canary-replacement" dataUsingEncoding:NSUTF8StringEncoding];
    assert(AudioSpeechKeychainSave(replacement, boundAccount, &keyError));
    assert([AudioSpeechKeychainLoad(boundAccount) isEqual:replacement]);
    assert(AudioSpeechKeychainDelete(boundAccount, &keyError));
    assert(!AudioSpeechKeychainLoad(boundAccount));
    assert(AudioSpeechKeychainDelete(boundAccount, &keyError));
}

static void clauses() {
    SpeechClause c;
    assert(!c.take(@"mock", NO).count);
    assert([c.take(@"mock", YES) isEqual:@[@"mock"]]);
    c = {};
    assert(!c.take(@"价格 3.", NO).count);
    assert(!c.take(@"价格 3.14...", NO).count);
    NSArray *mixed = @[@"价格 3.14... 好的。”", @"Next.", @"明天见！"];
    assert([c.take(@"价格 3.14... 好的。” Next. 明天见！尾巴", NO) isEqual:mixed]);
    assert([c.take(@"价格 3.14... 好的。” Next. 明天见！尾巴", YES) isEqual:@[@"尾巴"]]);
    c = {};
    assert(!c.take(@"你好，今天天气", NO).count);
    assert([c.take(@"你好，今天天气很好可以散步，稍后", NO) isEqual:@[@"你好，今天天气很好可以散步，"]]);
    c = {};
    assert(!c.take(@"！。好？", NO).count);
    assert([c.take(@"！。好？好的；", NO) isEqual:@[@"！。好？好的；"]]);
    assert(!c.take(@"！。好？好的；」  ", YES).count);
    puts("PASS mixed prefix, decimals, ellipsis, soft break and unfinished mock");
}

static void streaming() {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    __block float mouth = 0;
    audio.onPose = ^(double seconds, float value) { mouth = value; };
    [audio streamReplyPrefix:@"mock" turn:@"a" final:NO];
    assert(!audio.last && !audio.speechRevision);
    [audio streamReplyPrefix:@"早上好。今天" turn:@"a" final:NO];
    auto first = audio.last;
    until(^BOOL{ return audio.viseme && mouth > 0; });
    assert(audio.speechRevision == 1 && audio.reading);
    until(^BOOL{ return !first->clock->readableFrames(); });
    uint64_t frames = first->clock->playedFrames();
    assert(frames && !first->clock->ended);
    [audio streamReplyPrefix:@"早上好。今天好吗？" turn:@"a" final:NO];
    [audio streamReplyPrefix:@"早上好。今天好吗？再见" turn:@"a" final:YES];
    assert(audio.last == first && audio.speechRevision == 1);
    until(^BOOL{ return !audio.reading; });
    assert(first->clock->playedFrames() > frames && first->clock->ended);
    assert(!mouth && !audio.viseme && audio.speechRevision == 2);
    [audio streamReplyPrefix:@"你好。还有一句。再来。" turn:@"b" final:NO];
    until(^BOOL{ return audio.viseme && mouth > 0; });
    [audio stop];
    [audio streamReplyPrefix:@"你好。还有一句。再来。晚到" turn:@"b" final:YES];
    assert(!audio.reading && !mouth && !audio.viseme && audio.speechRevision == 4);
    [audio streamReplyPrefix:@"正确。尾巴" turn:@"c" final:NO];
    auto original = audio.last;
    [audio streamReplyPrefix:@"正确。改写" turn:@"c" final:NO];
    assert(audio.last == original);
    [audio streamReplyPrefix:@"替换前文。" turn:@"c" final:YES];
    assert(audio.last != original && original->clock->cancelled);
    [audio stop];
    for (NSString *key in @[@"route", @"sleep"]) {
        [audio streamReplyPrefix:@"你好，世界。" turn:key final:NO];
        until(^BOOL{ return audio.viseme && mouth > 0; });
        auto graph = audio.last.offline;
        [NSNotificationCenter.defaultCenter postNotificationName:AVAudioEngineConfigurationChangeNotification
                                                          object:first.offline];
        assert(audio.reading);
        double start = audioMonoSeconds();
        if ([key isEqual:@"route"])
            [NSNotificationCenter.defaultCenter postNotificationName:AVAudioEngineConfigurationChangeNotification
                                                              object:graph];
        else
            [NSWorkspace.sharedWorkspace.notificationCenter postNotificationName:NSWorkspaceWillSleepNotification
                                                                            object:nil];
        until(^BOOL{ return !audio.reading && !graph.running; });
        double ms = (audioMonoSeconds()-start)*1000;
        printf("output %s recovery %.3f ms\n",key.UTF8String,ms);
        assert(ms < 50 && !mouth && !audio.viseme);
    }
    [audio readReply:@"恢复"];
    until(^BOOL{ return audio.viseme && mouth > 0; });
    [audio stop];
    puts("PASS incremental playback, one graph, +1/+2, rewrite, cancellation and restart");
}

int main() {
    @autoreleasepool {
        clauses();
        streaming();
        curve();
        queue();
        fade();
        exercise();
        puts("PASS offline audio");
    }
}
