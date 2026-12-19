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

@interface OfflinePlayback : AudioPlayback
@property(atomic) AudioDeviceID route;
@property(atomic, strong) AVAudioEngine *offline;
@property(atomic) float peak;
@end
@implementation OfflinePlayback
- (AudioDeviceID)device { return self.route; }
- (AVAudioEngine *)graphForFormat:(AVAudioFormat *)format {
    self.offline = [AVAudioEngine new];
    assert([self.offline enableManualRenderingMode:AVAudioEngineManualRenderingModeOffline
        format:format maximumFrameCount:1024 error:nil]);
    return self.offline;
}
- (void)tick {
    [super tick];
    if (!self.offline.running) return;
    auto format = self.offline.manualRenderingFormat;
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:1024];
    auto result = [self.offline renderOffline:ceil(format.sampleRate*.01) toBuffer:pcm error:nil];
    assert(result == AVAudioEngineManualRenderingStatusSuccess);
    float peak = self.peak;
    for (unsigned i = 0; i < pcm.frameLength; i++) peak = std::max(peak, fabsf(pcm.floatChannelData[0][i]));
    self.peak = peak;
}
@end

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
        [audio playCue:AudioCueTouch];
        assert(audio.last == stream);
        auto start = mach_absolute_time();
        switch (i) {
            case 0: [audio stop]; break;
            case 1: audio.quiet = YES; break;
            case 2: audio.muted = YES; break;
            case 3: audio.readReplies = NO; break;
            case 4: stream.route = 0; break;
        }
        until(^BOOL{ return probe.stopped && !open && !stream.offline.running; });
        double ms = [AVAudioTime secondsForHostTime:mach_absolute_time()-start]*1000;
        printf("interrupt %d through graph stop %.3f ms\n", i, ms);
        assert(!audio.reading && ms <= 50);
        auto before = stream->clock->written.load();
        probe.emit(block(.5));
        assert(stream->clock->written == before);
        float out[240];
        stream->clock->render(out, 240, 0);
        for (float sample : out) assert(sample == 0);
        audio.quiet = audio.muted = NO;
        audio.readReplies = YES;
    }
    assert(SecItemDelete((__bridge CFDictionaryRef)speechItem(account)) == errSecSuccess);
    assert(!speechKey(account));
}

int main() {
    @autoreleasepool {
        curve();
        exercise();
        puts("PASS offline audio");
    }
}
