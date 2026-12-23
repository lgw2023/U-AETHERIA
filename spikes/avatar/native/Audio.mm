#import "Audio.h"
#import <CoreAudio/CoreAudio.h>
#import <Intents/Intents.h>
#import <Security/Security.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <memory>
#include <mach/mach_time.h>

#include "SpeechShape.hpp"

namespace {
template<typename T>
bool readProperty(AudioObjectID object, AudioObjectPropertySelector selector,
                  AudioObjectPropertyScope scope, T &value, bool optional = false) {
    AudioObjectPropertyAddress address{selector, scope, kAudioObjectPropertyElementMain};
    UInt32 size = sizeof(value);
    if (!AudioObjectHasProperty(object, &address)) return optional;
    return AudioObjectGetPropertyData(object, &address, 0, nullptr, &size, &value) == noErr
        && size == sizeof(value);
}

bool focusAllowsAudio(INFocusStatusAuthorizationStatus status, NSNumber *focused) {
    return status == INFocusStatusAuthorizationStatusAuthorized && [focused isEqual:@NO];
}

AudioDeviceID audibleDevice() {
    INFocusStatusCenter *center = INFocusStatusCenter.defaultCenter;
    if (!focusAllowsAudio(center.authorizationStatus, center.focusStatus.isFocused)) return 0;
    AudioDeviceID device = 0;
    UInt32 alive = 0, muted = 0;
    Float32 volume = 1;
    constexpr auto global = kAudioObjectPropertyScopeGlobal;
    constexpr auto output = kAudioDevicePropertyScopeOutput;
    if (!readProperty(kAudioObjectSystemObject, kAudioHardwarePropertyDefaultOutputDevice, global, device)
        || !device || !readProperty(device, kAudioDevicePropertyDeviceIsAlive, global, alive) || !alive
        || !readProperty(device, kAudioDevicePropertyMute, output, muted, true) || muted
        || !readProperty(device, kAudioHardwareServiceDeviceProperty_VirtualMainVolume, output, volume, true)
        || !(volume > 0)) return 0;
    return device;
}

NSDictionary *speechItem(NSString *account) {
    return @{(__bridge id)kSecClass:(__bridge id)kSecClassGenericPassword,
             (__bridge id)kSecAttrService:@"org.uaetheria.native.speech",
             (__bridge id)kSecAttrAccount:account, (__bridge id)kSecAttrSynchronizable:@NO};
}

NSData *speechKey(NSString *account) {
    NSMutableDictionary *query = [speechItem(account) mutableCopy];
    query[(__bridge id)kSecReturnData] = @YES;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    query[(__bridge id)kSecUseAuthenticationUI] = (__bridge id)kSecUseAuthenticationUIFail;
#pragma clang diagnostic pop
    CFTypeRef result = nullptr;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &result);
    return status == errSecSuccess ? CFBridgingRelease(result) : nil;
}

AVAudioPCMBuffer *chime(AudioCue cue) {
    // Soft attack, exponential ring and silent tail. No samples on disk.
    static constexpr float tones[][2] = {{523, 0}, {523, 659}, {659, 784}, {587, 440}};
    if (cue > AudioCueCharacter) return nil;
    auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
    unsigned count = cue == AudioCueTouch ? 1920 : 4320;
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:count];
    pcm.frameLength = count;
    for (unsigned i = 0; i < count; ++i) {
        double t = i / 24000.;
        auto note = [](double t, float hz) {
            return t < 0 ? 0. : .055 * (1-exp(-500*t)) * exp(-34*t) * sin(2*M_PI*hz*t);
        };
        pcm.floatChannelData[0][i] = (note(t, tones[cue][0]) + note(t-.06, tones[cue][1]))
            * std::min(1., (count-i)/240.);
    }
    return pcm;
}

// Single producer / single consumer. Only the source node advances the clock.
// All allocations, framework calls and UI notifications stay off its render path.
struct Clock {
    struct Pose { uint64_t when; double seconds; float open; unsigned shape; };
    static constexpr unsigned capacity = 1 << 22;
    std::unique_ptr<float[]> fifo;
    std::atomic<uint64_t> written{0}, consumed{0};
    std::atomic<bool> cancelled{false}, ended{false};
    std::atomic<float> volume{0};
    std::atomic<uint64_t> permissionUntil{0};
    std::array<Pose, 128> poses;
    std::atomic<unsigned> published{0}, delivered{0};
    double hz = 0, ticksPerSecond = [AVAudioTime hostTimeForSeconds:1];
    std::unique_ptr<SpeechShape> shapes;
    bool speech = true;
    unsigned window = 0;
    double squares = 0;
    float envelope = 0;

    bool push(AVAudioPCMBuffer *pcm) {
        auto n = pcm.frameLength;
        auto start = written.load();
        if (ended || cancelled || !pcm.floatChannelData || pcm.format.channelCount != 1 ||
            !(pcm.format.sampleRate >= 8000 && pcm.format.sampleRate <= 96000) ||
            n > capacity - (start - consumed.load())) return false;
        if (!hz) {
            hz = pcm.format.sampleRate;
            if (speech) {
                shapes=std::make_unique<SpeechShape>();
                shapes->configure(hz);
            }
            fifo.reset(new float[speech ? capacity : n]);
        } else if (!speech) return false;
        if (hz != pcm.format.sampleRate) return false;
        for (unsigned i = 0; i < n; ++i) {
            float x = pcm.floatChannelData[0][i];
            fifo[(start+i)%capacity] = std::isfinite(x) ? std::clamp(x, -1.f, 1.f) : 0;
        }
        // Publish only completed windows. A short final buffer cannot
        // overwrite the previous tag or race a partially consumed hop.
        if (shapes) {
            unsigned hop=shapes->hop;
            for (uint64_t b=start/hop+1; b<=(start+n)/hop; ++b)
                shapes->tags[b%SpeechShape::blocks]=shapes->classify(fifo.get(),capacity,b*hop);
        }
        written = start+n;
        return true;
    }

    void render(float *out, unsigned count, uint64_t host) {
        // Fail closed if the system-policy polling queue stalls during playback.
        auto deadline = permissionUntil.load();
        if (!deadline) { // Device startup can span several render cycles.
            std::fill_n(out, count, 0.f);
            return;
        }
        if (mach_absolute_time() > deadline) cancelled = true;
        uint64_t pos = consumed.load(), end = written.load();
        float gain = volume.load();
        for (unsigned i = 0; i < count; ++i) {
            bool active = pos < end && !cancelled;
            float x = active ? fifo[pos++%capacity] * gain : 0;
            out[i] = x;
            squares += x*x;
            if (++window < hz*.01) continue;
            float rms = sqrt(squares/window);
            float target = std::clamp((rms-.003f)/.085f, 0.f, 1.f);
            envelope += (target-envelope)*(target > envelope ? .55f : .23f);
            // Gate immediately on silent windows, preserve release on falling speech.
            if (target == 0) envelope = 0;
            unsigned head = published.load();
            if (head-delivered.load() < poses.size()) {
                poses[head%poses.size()] = {host + uint64_t(i*ticksPerSecond/hz),
                    pos/hz, speech && !cancelled ? envelope : 0.f,
                    shapes && envelope>0 && !cancelled ?
                        unsigned(shapes->tags[(pos/shapes->hop)%SpeechShape::blocks]) : 0u};
                published = head+1;
            }
            squares = window = 0;
        }
        consumed = pos;
        if (cancelled) std::fill_n(out, count, 0.f);
    }

    bool latest(uint64_t now, Pose &pose) {
        unsigned first = delivered.load(), cursor = first;
        while (cursor != published && poses[cursor%poses.size()].when <= now)
            pose = poses[cursor++%poses.size()];
        delivered = cursor;
        return first != cursor;
    }
};
}

// One cancellable stream. The host can revoke it synchronously even during
// device setup or synthesis. Never wait for teardown on the chat thread.
@interface AudioPlayback : NSObject {
@public
    std::shared_ptr<Clock> clock;
    dispatch_queue_t worker;
    void (^pose)(double, float, unsigned);
    dispatch_block_t finished;
}
- (void)begin:(dispatch_block_t)produce;
- (void)accept:(AVAudioPCMBuffer *)pcm;
- (void)synthesize:(NSString *)text rate:(float)rate provider:(id<AudioSpeechProvider>)provider
           account:(NSString *)account;
- (void)cancel;
@end

@implementation AudioPlayback {
    AVAudioEngine *_graph;
    AVSpeechSynthesizer *_synth;
    id<AudioSpeechProvider> _provider;
    dispatch_source_t _timer;
    AudioDeviceID _device;
    uint64_t _progress;
    double _lastTime;
    BOOL _closed;
}

- (instancetype)init {
    if ((self = [super init])) {
        clock = std::make_shared<Clock>();
        worker = dispatch_queue_create("org.uaetheria.audio", DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (AudioDeviceID)device { return audibleDevice(); }

- (void)close {
    if (_closed) return;
    _closed = YES;
    clock->cancelled = true;
    if (_timer) dispatch_source_cancel(_timer);
    [_graph stop];
    [_synth stopSpeakingAtBoundary:AVSpeechBoundaryImmediate];
    [_provider cancel];
    if (finished) dispatch_async(dispatch_get_main_queue(), finished);
}

- (void)cancel {
    clock->cancelled = true;
    dispatch_async(worker, ^{ [self close]; });
}

- (void)accept:(AVAudioPCMBuffer *)pcm {
    // AVSpeech can reuse the buffer on return. Copy it before leaving the callback.
    @synchronized (self) {
        if (clock->cancelled || clock->ended) return;
        if (!pcm.frameLength) clock->ended = true;
        else if (!clock->push(pcm)) [self cancel];
    }
}

- (void)synthesize:(NSString *)text rate:(float)rate provider:(id<AudioSpeechProvider>)provider
           account:(NSString *)account {
    __weak AudioPlayback *weak = self;
    AudioStream emit = ^(AVAudioPCMBuffer *pcm) { [weak accept:pcm]; };
    if (provider) {
        NSData *key = speechKey(account);
        if (!key.length || self.device != _device || clock->cancelled) return [self close];
        _provider = provider;
        [provider startText:text rate:rate key:key emit:emit];
        return;
    }
    AVSpeechSynthesisVoice *voice = AudioEngine.chineseVoice;
    if (!voice || clock->cancelled) return [self close];
    AVSpeechUtterance *utterance = [AVSpeechUtterance speechUtteranceWithString:text];
    utterance.voice = voice;
    utterance.rate = rate;
    _synth = [AVSpeechSynthesizer new];
    [_synth writeUtterance:utterance toBufferCallback:^(AVAudioBuffer *buffer) {
        emit([buffer isKindOfClass:AVAudioPCMBuffer.class] ? (AVAudioPCMBuffer *)buffer : nil);
    }];
}

- (AVAudioEngine *)graphForFormat:(AVAudioFormat *)format {
    AVAudioEngine *graph = [AVAudioEngine new];
    return [graph.outputNode outputFormatForBus:0].channelCount ? graph : nil;
}

- (BOOL)startGraph {
    auto state = clock;
    auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:state->hz channels:1];
    auto source = [[AVAudioSourceNode alloc] initWithFormat:format renderBlock:
        ^OSStatus(BOOL *silent, const AudioTimeStamp *stamp, AVAudioFrameCount count, AudioBufferList *data) {
            uint64_t now = stamp->mFlags & kAudioTimeStampHostTimeValid ? stamp->mHostTime : mach_absolute_time();
            state->render((float *)data->mBuffers[0].mData, count, now);
            return noErr;
        }];
    @try {
        _graph = [self graphForFormat:format];
        if (!_graph) return NO;
        [_graph attachNode:source];
        [_graph connect:source to:_graph.mainMixerNode format:format];
        if (state->cancelled || self.device != _device) return NO;
        if (![_graph startAndReturnError:nil] || self.device != _device || state->cancelled) return NO;
        state->permissionUntil = mach_absolute_time() + uint64_t(.04 * state->ticksPerSecond);
        return YES;
    } @catch (NSException *) {
        // Hot-unplug between format negotiation and graph start.
        return NO;
    }
}

- (void)tick {
    if (clock->cancelled || self.device != _device) return [self close];
    uint64_t now = mach_absolute_time();
    if (_graph) clock->permissionUntil = now + uint64_t(.04 * clock->ticksPerSecond);
    if (!_graph && clock->written && ![self startGraph]) return [self close];
    if (_graph && !_graph.running) return [self close];
    Clock::Pose sample;
    if (clock->latest(now, sample)) {
        if (sample.seconds != _lastTime) {
            _lastTime = sample.seconds;
            _progress = now;
        }
        if (pose && clock->speech) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!self->clock->cancelled) self->pose(sample.seconds, sample.open, sample.shape);
            });
        }
    }
    // Allow the last hardware quantum to drain. Abandon a stalled source.
    bool drained = clock->ended && (!clock->written ||
        (_lastTime > 0 && _lastTime == clock->written.load()/clock->hz));
    if (now-_progress > (drained ? .08 : 15.) * clock->ticksPerSecond) [self close];
}

- (void)begin:(dispatch_block_t)produce {
    dispatch_async(worker, ^{
        if (self->clock->cancelled || !(self->_device = self.device)) return [self close];
        self->_progress = mach_absolute_time();
        self->_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, self->worker);
        __weak AudioPlayback *weak = self;
        dispatch_source_set_event_handler(self->_timer, ^{ [weak tick]; });
        dispatch_source_set_timer(self->_timer, DISPATCH_TIME_NOW, 10*NSEC_PER_MSEC, NSEC_PER_MSEC);
        dispatch_resume(self->_timer);
        produce();
    });
}
@end

#if defined(STAGE_AUDIT) && defined(PORTRAIT_AUDIT)
#include <cassert>
#include "OfflinePlayback.inc"
#endif

@implementation AudioEngine {
    AudioPlayback *_current;
}
+ (AVSpeechSynthesisVoice *)chineseVoice {
    AVSpeechSynthesisVoice *fallback = nil;
    for (AVSpeechSynthesisVoice *voice in AVSpeechSynthesisVoice.speechVoices) {
        if (![voice.identifier hasPrefix:@"com.apple.voice."] || ![voice.language hasPrefix:@"zh-"]) continue;
        if ([voice.language isEqual:@"zh-CN"]) return voice;
        if (!fallback) fallback = voice;
    }
    return fallback;
}

+ (void)requestFocusAccess:(void (^)(BOOL))completion {
    [INFocusStatusCenter.defaultCenter requestAuthorizationWithCompletionHandler:
        ^(INFocusStatusAuthorizationStatus status) {
            dispatch_async(dispatch_get_main_queue(), ^{ completion(status == INFocusStatusAuthorizationStatusAuthorized); });
        }];
}

- (instancetype)init {
    if ((self = [super init])) {
        _volume = .35f;
        _rate = AVSpeechUtteranceDefaultSpeechRate;
    }
    return self;
}
- (void)dealloc { [_current cancel]; }

- (BOOL)reading { return _current && _current->clock->speech; }

- (void)stop {
    AudioPlayback *old = _current;
    _current = nil;
    if (old && old->clock->speech) ++_speechRevision;
    _viseme = 0;
    [old cancel];
    if (_onPose && old && old->clock->speech) _onPose(0, 0);
}
- (void)setQuiet:(BOOL)value { _quiet = value; if (value) [self stop]; }
- (void)setMuted:(BOOL)value { _muted = value; if (value) [self stop]; }
- (void)setReadReplies:(BOOL)value {
    _readReplies = value;
    if (!value && _current && _current->clock->speech) [self stop];
}
- (void)setFeedback:(BOOL)value {
    _feedback = value;
    if (!value && _current && !_current->clock->speech) [self stop];
}
- (void)setVolume:(float)value {
    _volume = std::isfinite(value) ? std::clamp(value, 0.f, 1.f) : 0;
    if (!_volume) [self stop];
    else if (_current) _current->clock->volume = _volume;
}
- (void)setRate:(float)value {
    _rate = std::isfinite(value) ? std::clamp(value, AVSpeechUtteranceMinimumSpeechRate,
        AVSpeechUtteranceMaximumSpeechRate) : AVSpeechUtteranceDefaultSpeechRate;
}

- (AudioPlayback *)makePlayback {
#if defined(STAGE_AUDIT) && defined(PORTRAIT_AUDIT)
    OfflinePlayback *item = [OfflinePlayback new];
    item.route = 1;
    return item;
#else
    return [AudioPlayback new];
#endif
}

- (AudioPlayback *)prepare:(BOOL)speech {
    if (_quiet || _muted || !_volume || (speech ? !_readReplies : (!_feedback || _current))) return nil;
    [self stop];
    AudioPlayback *item = _current = [self makePlayback];
    item->clock->volume = _volume;
    item->clock->speech = speech;
    if (speech) ++_speechRevision;
    __weak AudioEngine *weak = self;
    __weak AudioPlayback *expected = item;
    item->pose = ^(double seconds, float open, unsigned shape) {
        AudioEngine *engine = weak;
        if (engine && engine->_current == expected) {
            engine->_viseme = shape;
            if (engine.onPose) engine.onPose(seconds, open);
        }
    };
    item->finished = ^{
        AudioEngine *engine = weak;
        if (engine && engine->_current == expected) [engine stop];
    };
    return item;
}

- (void)playCue:(AudioCue)cue {
    AudioPlayback *item = [self prepare:NO];
    [item begin:^{ [item accept:chime(cue)]; [item accept:nil]; }];
}

- (void)readReply:(NSString *)text {
    [self speak:text provider:nil account:nil];
}
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account {
    if (provider && account.length) [self speak:text provider:provider account:account];
}
- (void)speak:(NSString *)text provider:(id<AudioSpeechProvider>)provider account:(NSString *)account {
    if (!text.length) return;
    AudioPlayback *item = [self prepare:YES];
    if (!item) return;
    float rate = _rate;
    NSString *input = [text copy], *scope = [account copy];
    [item begin:^{ [item synthesize:input rate:rate provider:provider account:scope]; }];
}
@end
