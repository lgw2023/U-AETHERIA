#import "Audio.h"
#import <CoreAudio/CoreAudio.h>
#import <Intents/Intents.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#ifdef AETHERIA_VOICE_SPEAKER_TEST
#import <AudioUnit/AudioUnit.h>
#endif
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstring>
#include <memory>
#include <mutex>
#include <mach/mach_time.h>
#include <vector>

#include "SpeechShape.hpp"
#include "SpeechClause.hpp"
#include "AudioEvents.hpp"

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

double audioMonoSeconds() {
    static const double scale = [] {
        mach_timebase_info_data_t info = {};
        mach_timebase_info(&info);
        return double(info.numer) / double(info.denom) / 1e9;
    }();
    return double(mach_absolute_time()) * scale;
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
    if (!account.length) return nil;
    return @{(__bridge id)kSecClass:(__bridge id)kSecClassGenericPassword,
             (__bridge id)kSecAttrService:@"org.uaetheria.native.speech",
             (__bridge id)kSecAttrAccount:account, (__bridge id)kSecAttrSynchronizable:@NO};
}

NSData *speechKey(NSString *account) {
    if (!account.length) return nil;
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
}

double const AudioPlaybackFadeSeconds = .005;

static BOOL queryOutputHardwareForDevice(AudioDeviceID device, AudioOutputHardwareInfo *info) {
    memset(info, 0, sizeof(*info));
    constexpr auto global = kAudioObjectPropertyScopeGlobal;
    constexpr auto output = kAudioDevicePropertyScopeOutput;
    constexpr auto element = kAudioObjectPropertyElementMain;
    if (!device) return NO;
    info->available = YES;
    info->deviceID = device;
    Float64 rate = 0;
    if (!readProperty(device, kAudioDevicePropertyNominalSampleRate, global, rate) ||
        !(rate > 0)) return NO;
    info->sampleRate = rate;
    UInt32 frames = 0;
    if (!readProperty(device, kAudioDevicePropertyBufferFrameSize, output, frames))
        readProperty(device, kAudioDevicePropertyBufferFrameSize, global, frames);
    info->bufferFrames = frames;
    AudioValueRange bufferRange = {};
    if (!readProperty(device, kAudioDevicePropertyBufferFrameSizeRange, output, bufferRange))
        readProperty(device, kAudioDevicePropertyBufferFrameSizeRange, global, bufferRange);
    if (bufferRange.mMinimum > 0)
        info->bufferRangeMinFrames = UInt32(std::ceil(bufferRange.mMinimum));
    if (bufferRange.mMaximum > 0)
        info->bufferRangeMaxFrames = UInt32(std::floor(bufferRange.mMaximum));
    UInt32 safety = 0, latency = 0;
    readProperty(device, kAudioDevicePropertySafetyOffset, output, safety, true);
    readProperty(device, kAudioDevicePropertyLatency, output, latency, true);
    info->safetyOffsetFrames = safety;
    info->deviceLatencyFrames = latency;
    UInt32 count = 0, maxLatency = 0, sumLatency = 0;
    AudioObjectPropertyAddress streamsAddress{kAudioDevicePropertyStreams, output, element};
    UInt32 size = 0;
    if (AudioObjectGetPropertyDataSize(device, &streamsAddress, 0, nullptr, &size) == noErr &&
        size >= sizeof(AudioStreamID)) {
        std::vector<AudioStreamID> streams(size / sizeof(AudioStreamID));
        if (AudioObjectGetPropertyData(device, &streamsAddress, 0, nullptr, &size,
                                       streams.data()) == noErr) {
            count = UInt32(size / sizeof(AudioStreamID));
            for (AudioStreamID stream : streams) {
                UInt32 streamLatency = 0;
                if (readProperty(stream, kAudioStreamPropertyLatency, global, streamLatency, true)) {
                    maxLatency = std::max(maxLatency, streamLatency);
                    sumLatency += streamLatency;
                }
            }
        }
    }
    info->streamCount = count;
    info->streamLatencyFrames = maxLatency;
    info->streamLatencySumFrames = sumLatency;
    auto ms = [rate](UInt32 frameCount) { return double(frameCount) / rate * 1000.0; };
    info->bufferMs = ms(frames);
    info->bufferRangeMinMs = ms(info->bufferRangeMinFrames);
    info->bufferRangeMaxMs = ms(info->bufferRangeMaxFrames);
    info->safetyOffsetMs = ms(safety);
    info->deviceLatencyMs = ms(latency);
    info->streamLatencyMs = ms(maxLatency);
    info->streamLatencySumMs = ms(sumLatency);
    // Buffer, safety offset, device latency and one stream path are distinct
    // HAL properties; AVAudioEngine presentation latency is reported separately
    // and never added on top of this path.
    info->coreAudioPathMs = info->bufferMs + info->safetyOffsetMs +
                            info->deviceLatencyMs + info->streamLatencyMs;
    return YES;
}

BOOL AudioQueryOutputHardware(uint32_t deviceID, AudioOutputHardwareInfo *info) {
    if (!info) return NO;
    return queryOutputHardwareForDevice(AudioDeviceID(deviceID), info);
}

BOOL AudioQueryDefaultOutputHardware(AudioOutputHardwareInfo *info) {
    if (!info) return NO;
    AudioDeviceID device = 0;
    if (!readProperty(kAudioObjectSystemObject, kAudioHardwarePropertyDefaultOutputDevice,
                      kAudioObjectPropertyScopeGlobal, device) || !device) {
        memset(info, 0, sizeof(*info));
        return NO;
    }
    return queryOutputHardwareForDevice(device, info);
}

#ifdef AETHERIA_VOICE_SPEAKER_TEST
struct SpeakerRenderMetrics {
    std::atomic<uint64_t> renderCallbacks{0};
    std::atomic<uint64_t> renderFrames{0};
    std::atomic<uint64_t> fadeCallbacks{0};
    std::atomic<uint64_t> fadeFrames{0};
    std::atomic<float> fadeFirst{0};
    std::atomic<float> fadeLast{0};
    std::atomic<float> fadeMaxStep{0};
    std::atomic<uint64_t> postFadeSilentFrames{0};
    std::atomic<uint64_t> postFadeNonZeroFrames{0};
    std::atomic<uint64_t> postFadeCallbacks{0};
    std::atomic<bool> fadeStarted{false};
    std::atomic<bool> fadeCompleted{false};
    std::atomic<int> activePlaybacks{0};
    void reset() {
        renderCallbacks.store(0, std::memory_order_relaxed);
        renderFrames.store(0, std::memory_order_relaxed);
        fadeCallbacks.store(0, std::memory_order_relaxed);
        fadeFrames.store(0, std::memory_order_relaxed);
        fadeFirst.store(0, std::memory_order_relaxed);
        fadeLast.store(0, std::memory_order_relaxed);
        fadeMaxStep.store(0, std::memory_order_relaxed);
        postFadeSilentFrames.store(0, std::memory_order_relaxed);
        postFadeNonZeroFrames.store(0, std::memory_order_relaxed);
        postFadeCallbacks.store(0, std::memory_order_relaxed);
        fadeStarted.store(false, std::memory_order_release);
        fadeCompleted.store(false, std::memory_order_release);
    }
};

static BOOL audioDeviceHasOutput(AudioDeviceID device) {
    AudioObjectPropertyAddress address{kAudioDevicePropertyStreams, kAudioDevicePropertyScopeOutput,
                                       kAudioObjectPropertyElementMain};
    UInt32 size = 0;
    return AudioObjectGetPropertyDataSize(device, &address, 0, nullptr, &size) == noErr &&
           size >= sizeof(AudioStreamID);
}

static BOOL audioDeviceDataSource(AudioDeviceID device, uint32_t *source) {
    UInt32 value = 0;
    if (!source || !readProperty(device, kAudioDevicePropertyDataSource,
                                 kAudioDevicePropertyScopeOutput, value)) return NO;
    *source = uint32_t(value);
    return YES;
}

static BOOL speakerFocusKnownAllowed() {
    INFocusStatusCenter *center = INFocusStatusCenter.defaultCenter;
    INFocusStatusAuthorizationStatus status = center.authorizationStatus;
    if (status == INFocusStatusAuthorizationStatusDenied ||
        status == INFocusStatusAuthorizationStatusRestricted) return NO;
    if (status == INFocusStatusAuthorizationStatusAuthorized)
        return [center.focusStatus.isFocused isEqual:@NO];
    // NotDetermined: explicit host test mode does not request TCC.
    return YES;
}

BOOL AudioFindBuiltInSpeakerOutput(uint32_t *deviceID) {
    if (deviceID) *deviceID = 0;
    AudioObjectPropertyAddress devicesAddress{kAudioHardwarePropertyDevices,
                                              kAudioObjectPropertyScopeGlobal,
                                              kAudioObjectPropertyElementMain};
    UInt32 size = 0;
    if (AudioObjectGetPropertyDataSize(kAudioObjectSystemObject, &devicesAddress, 0, nullptr,
                                       &size) != noErr || size < sizeof(AudioDeviceID)) return NO;
    std::vector<AudioDeviceID> devices(size / sizeof(AudioDeviceID));
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &devicesAddress, 0, nullptr, &size,
                                   devices.data()) != noErr) return NO;
    for (AudioDeviceID device : devices) {
        UInt32 transport = 0, alive = 0, source = 0;
        if (!readProperty(device, kAudioDevicePropertyTransportType, kAudioObjectPropertyScopeGlobal, transport) ||
            transport != kAudioDeviceTransportTypeBuiltIn ||
            !readProperty(device, kAudioDevicePropertyDeviceIsAlive, kAudioObjectPropertyScopeGlobal, alive) ||
            !alive || !audioDeviceHasOutput(device) ||
            !audioDeviceDataSource(device, &source) || source != 0x6973706B) continue;
        if (deviceID) *deviceID = device;
        return YES;
    }
    return NO;
}

static BOOL speakerOutputRouteUsable(uint32_t deviceID, BOOL silent,
                                     BOOL *mutedOut, double *volumeOut) {
    if (!deviceID || !speakerFocusKnownAllowed()) return NO;
    AudioDeviceID device = AudioDeviceID(deviceID);
    UInt32 transport = 0, alive = 0, muted = 0;
    Float32 volume = 0;
    uint32_t source = 0;
    constexpr auto global = kAudioObjectPropertyScopeGlobal;
    constexpr auto output = kAudioDevicePropertyScopeOutput;
    if (!readProperty(device, kAudioDevicePropertyTransportType, global, transport) ||
        transport != kAudioDeviceTransportTypeBuiltIn ||
        !readProperty(device, kAudioDevicePropertyDeviceIsAlive, global, alive) || !alive ||
        !audioDeviceHasOutput(device) ||
        !audioDeviceDataSource(device, &source) || source != 0x6973706B ||
        !readProperty(device, kAudioDevicePropertyMute, output, muted) ||
        !readProperty(device, kAudioHardwareServiceDeviceProperty_VirtualMainVolume, output,
                      volume)) return NO;
    if (silent) {
        if (!muted && volume > 0) return NO;
    } else if (muted || !(volume > 0)) return NO;
    if (mutedOut) *mutedOut = muted ? YES : NO;
    if (volumeOut) *volumeOut = double(volume);
    return YES;
}

BOOL AudioSpeakerOutputUsable(uint32_t deviceID) {
    return speakerOutputRouteUsable(deviceID, NO, nullptr, nullptr);
}

BOOL AudioSpeakerOutputSilentUsable(uint32_t deviceID, BOOL *muted, double *volume) {
    return speakerOutputRouteUsable(deviceID, YES, muted, volume);
}

BOOL AudioSetGraphOutputDevice(AVAudioEngine *graph, uint32_t deviceID) {
    if (!graph || !deviceID) return NO;
    @try {
        AudioUnit unit = graph.outputNode.audioUnit;
        if (!unit) return NO;
        AudioDeviceID device = AudioDeviceID(deviceID);
        OSStatus status = AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice,
                                               kAudioUnitScope_Global, 0, &device, sizeof(device));
        if (status != noErr) return NO;
        AudioDeviceID readBack = 0;
        UInt32 size = sizeof(readBack);
        status = AudioUnitGetProperty(unit, kAudioOutputUnitProperty_CurrentDevice,
                                      kAudioUnitScope_Global, 0, &readBack, &size);
        return status == noErr && size == sizeof(readBack) && readBack == device;
    } @catch (NSException *) {
        return NO;
    }
}
#endif

NSString *AudioSpeechCanonicalEndpoint(NSURL *endpoint) {
    if (!endpoint || !endpoint.absoluteString.length) return nil;
    NSURLComponents *components = [NSURLComponents componentsWithURL:endpoint resolvingAgainstBaseURL:NO];
    if (!components) return nil;
    NSString *scheme = components.scheme.lowercaseString;
    if (!([scheme isEqual:@"wss"] || [scheme isEqual:@"https"])) return nil;
    if (!components.host.length || components.user.length || components.password.length ||
        components.fragment.length) return nil;
    NSNumber *port = components.port;
    if (port && (port.integerValue <= 0 || port.integerValue > 65535)) return nil;
    NSString *host = components.host.lowercaseString;
    if ([host rangeOfString:@":"].location != NSNotFound && ![host hasPrefix:@"["])
        host = [NSString stringWithFormat:@"[%@]", host];
    NSString *path = components.percentEncodedPath.length ? components.percentEncodedPath : @"/";
    if (![path hasPrefix:@"/"]) return nil;
    NSString *query = components.percentEncodedQuery
        ? [@"?" stringByAppendingString:components.percentEncodedQuery] : @"";
    NSInteger defaultPort = 443;
    NSString *portText = port && port.integerValue != defaultPort
        ? [NSString stringWithFormat:@":%ld", (long)port.integerValue] : @"";
    NSString *canonical = [NSString stringWithFormat:@"%@://%@%@%@%@", scheme, host, portText, path, query];
    if ([canonical rangeOfCharacterFromSet:NSCharacterSet.newlineCharacterSet].location != NSNotFound ||
        [canonical rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return nil;
    return canonical;
}

NSString *AudioSpeechKeychainAccount(NSString *profileRoot, NSURL *endpoint) {
    if (!profileRoot.length) return nil;
    NSString *canonical = AudioSpeechCanonicalEndpoint(endpoint);
    if (!canonical) return nil;
    NSString *profile = profileRoot.stringByResolvingSymlinksInPath;
    NSData *profileBytes = [profile dataUsingEncoding:NSUTF8StringEncoding];
    NSData *endpointBytes = [canonical dataUsingEncoding:NSUTF8StringEncoding];
    if (!profileBytes || !endpointBytes) return nil;
    NSMutableData *material = [NSMutableData dataWithCapacity:profileBytes.length + 1 + endpointBytes.length];
    [material appendData:profileBytes];
    const unsigned char separator = 0;
    [material appendBytes:&separator length:1];
    [material appendData:endpointBytes];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(material.bytes, (CC_LONG)material.length, digest);
    return [[NSData dataWithBytes:digest length:sizeof digest] base64EncodedStringWithOptions:0];
}

NSData *AudioSpeechKeychainLoad(NSString *account) {
    return speechKey(account);
}

BOOL AudioSpeechKeychainSave(NSData *keyData, NSString *account, NSError **error) {
    if (!keyData.length || !account.length) {
        if (error) *error = [NSError errorWithDomain:NSPOSIXErrorDomain code:EINVAL userInfo:nil];
        return NO;
    }
    NSDictionary *query = speechItem(account);
    OSStatus status = SecItemUpdate((__bridge CFDictionaryRef)query,
        (__bridge CFDictionaryRef)@{(__bridge id)kSecValueData:keyData});
    if (status == errSecItemNotFound) {
        NSMutableDictionary *item = [query mutableCopy];
        item[(__bridge id)kSecValueData] = keyData;
        status = SecItemAdd((__bridge CFDictionaryRef)item, nullptr);
    }
    if (status != errSecSuccess && error)
        *error = [NSError errorWithDomain:NSOSStatusErrorDomain code:status userInfo:nil];
    return status == errSecSuccess;
}

BOOL AudioSpeechKeychainDelete(NSString *account, NSError **error) {
    if (!account.length) {
        if (error) *error = [NSError errorWithDomain:NSPOSIXErrorDomain code:EINVAL userInfo:nil];
        return NO;
    }
    OSStatus status = SecItemDelete((__bridge CFDictionaryRef)speechItem(account));
    if (status == errSecItemNotFound) return YES;
    if (status != errSecSuccess && error)
        *error = [NSError errorWithDomain:NSOSStatusErrorDomain code:status userInfo:nil];
    return status == errSecSuccess;
}

namespace {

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
    std::atomic<uint64_t> written{0}, consumed{0}, floor{0}, played{0};
    std::atomic<unsigned> backlogLimit{capacity};
    std::atomic<bool> cancelled{false}, ended{false};
    std::atomic<bool> fadeRequested{false};
    std::atomic<float> volume{0};
    std::atomic<uint64_t> permissionUntil{0};
    std::array<Pose, 128> poses;
    std::atomic<unsigned> published{0}, delivered{0};
    double hz = 0, ticksPerSecond = [AVAudioTime hostTimeForSeconds:1];
    std::unique_ptr<SpeechShape> shapes;
    std::mutex publishLock;
    bool speech = true;
    unsigned window = 0;
    double squares = 0;
    float envelope = 0;
    float lastOutput = 0, fadeLast = 0;
    unsigned fadeRemaining = 0, fadeTotal = 0;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    SpeakerRenderMetrics *metrics = nullptr;
    float metricsPrevSample = 0;
    bool metricsHasPrev = false;
#endif

    uint64_t readableFrames() const {
        if (cancelled.load(std::memory_order_acquire)) return 0;
        uint64_t end = written.load(std::memory_order_acquire);
        uint64_t pos = consumed.load(std::memory_order_acquire);
        uint64_t discard = floor.load(std::memory_order_acquire);
        if (pos < discard) pos = discard;
        return end > pos ? end - pos : 0;
    }
    uint64_t playedFrames() const { return played.load(std::memory_order_acquire); }
    double playedSeconds() const {
        uint64_t frames = played.load(std::memory_order_acquire);
        double rate = hz;
        return rate > 0 ? double(frames) / rate : 0;
    }
    void flushUnplayed() {
        std::lock_guard<std::mutex> guard(publishLock);
        floor.store(written.load(std::memory_order_acquire), std::memory_order_release);
    }
    void invalidate() {
        std::lock_guard<std::mutex> guard(publishLock);
        fadeRequested.store(false, std::memory_order_release);
        floor.store(written.load(std::memory_order_acquire), std::memory_order_release);
        cancelled.store(true, std::memory_order_release);
    }
    void cancelWithFade() {
        std::lock_guard<std::mutex> guard(publishLock);
        floor.store(written.load(std::memory_order_acquire), std::memory_order_release);
        fadeRequested.store(true, std::memory_order_release);
        cancelled.store(true, std::memory_order_release);
    }
    void emitFade(float *out, unsigned count, double rate, float seed) {
        if (!(rate > 0)) {
            std::fill_n(out, count, 0.f);
            lastOutput = 0;
            return;
        }
        if (fadeTotal == 0) {
            fadeTotal = std::max(1u, unsigned(std::lround(rate * AudioPlaybackFadeSeconds)));
            fadeRemaining = fadeTotal;
            fadeLast = seed;
        }
        unsigned i = 0;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        unsigned before = fadeRemaining;
        float previous = metricsHasPrev ? metricsPrevSample : seed;
        float localMaxStep = 0;
#endif
        for (; i < count && fadeRemaining > 0; ++i) {
            float gain = fadeTotal > 1
                ? float(fadeRemaining - 1) / float(fadeTotal - 1) : 0.f;
            out[i] = fadeLast * gain;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
            float step = fabsf(out[i] - previous);
            if (step > localMaxStep) localMaxStep = step;
            previous = out[i];
#endif
            --fadeRemaining;
        }
        for (; i < count; ++i) out[i] = 0.f;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        if (metrics) {
            unsigned produced = before - fadeRemaining;
            if (produced > 0) {
                if (!metrics->fadeStarted.exchange(true, std::memory_order_acq_rel))
                    metrics->fadeFirst.store(out[0], std::memory_order_release);
                metrics->fadeCallbacks.fetch_add(1, std::memory_order_relaxed);
                metrics->fadeFrames.fetch_add(produced, std::memory_order_relaxed);
                float observed = metrics->fadeMaxStep.load(std::memory_order_relaxed);
                while (localMaxStep > observed &&
                       !metrics->fadeMaxStep.compare_exchange_weak(observed, localMaxStep,
                            std::memory_order_acq_rel, std::memory_order_relaxed)) {}
                metrics->fadeLast.store(previous, std::memory_order_release);
                if (fadeRemaining == 0)
                    metrics->fadeCompleted.store(true, std::memory_order_release);
                metricsPrevSample = previous;
                metricsHasPrev = true;
            }
            if (fadeRemaining == 0) {
                unsigned zeroTail = count - produced;
                if (zeroTail) {
                    metrics->postFadeSilentFrames.fetch_add(zeroTail, std::memory_order_relaxed);
                    if (produced == 0)
                        metrics->postFadeCallbacks.fetch_add(1, std::memory_order_relaxed);
                }
            }
        }
#endif
        lastOutput = count ? out[count - 1] : lastOutput;
    }

    bool push(AVAudioPCMBuffer *pcm) {
        auto n = pcm.frameLength;
        if (!pcm.floatChannelData || pcm.format.channelCount != 1 ||
            !(pcm.format.sampleRate >= 8000 && pcm.format.sampleRate <= 96000)) return false;
        if (ended.load(std::memory_order_acquire) || cancelled.load(std::memory_order_acquire))
            return false;
        uint64_t start = written.load(std::memory_order_acquire);
        uint64_t pos = consumed.load(std::memory_order_acquire);
        uint64_t discard = floor.load(std::memory_order_acquire);
        uint64_t logical = discard > pos ? discard : pos;
        unsigned limit = std::min(backlogLimit.load(std::memory_order_relaxed), capacity);
        uint64_t backlog = start >= logical ? start - logical : 0;
        if (backlog > limit || n > limit - backlog) return false;
        uint64_t physical = start >= pos ? start - pos : 0;
        if (physical > capacity || n > capacity - physical) return false;
        uint64_t discardAtStart = discard;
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
        std::lock_guard<std::mutex> guard(publishLock);
        if (ended.load(std::memory_order_acquire) || cancelled.load(std::memory_order_acquire) ||
            floor.load(std::memory_order_acquire) != discardAtStart) return false;
        written.store(start + n, std::memory_order_release);
        return true;
    }

    void render(float *out, unsigned count, uint64_t host) {
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        if (metrics) {
            metrics->renderCallbacks.fetch_add(1, std::memory_order_relaxed);
            metrics->renderFrames.fetch_add(count, std::memory_order_relaxed);
        }
#endif
        if (cancelled.load(std::memory_order_acquire)) {
            if (fadeRequested.load(std::memory_order_acquire)) emitFade(out, count, hz, lastOutput);
            else {
                std::fill_n(out, count, 0.f);
                lastOutput = 0;
            }
            return;
        }
        // Fail closed if the system-policy polling queue stalls during playback.
        auto deadline = permissionUntil.load(std::memory_order_acquire);
        if (!deadline) { // Device startup can span several render cycles.
            std::fill_n(out, count, 0.f);
            return;
        }
        if (mach_absolute_time() > deadline) {
            fadeRequested.store(false, std::memory_order_release);
            cancelled.store(true, std::memory_order_release);
            floor.store(written.load(std::memory_order_acquire), std::memory_order_release);
            std::fill_n(out, count, 0.f);
            return;
        }
        // Publish order in push(): hz/fifo/shapes are initialized before the
        // release store of written, so acquire written before reading hz.
        uint64_t end = written.load(std::memory_order_acquire);
        double rate = end ? hz : 0;
        if (!(rate > 0)) {
            std::fill_n(out, count, 0.f);
            return;
        }
        uint64_t pos = consumed.load(std::memory_order_acquire);
        uint64_t discard = floor.load(std::memory_order_acquire);
        if (pos < discard) pos = discard;
        uint64_t playedFrames = played.load(std::memory_order_acquire);
        float gain = volume.load();
        for (unsigned i = 0; i < count; ++i) {
            if (cancelled.load(std::memory_order_acquire)) {
                consumed.store(pos, std::memory_order_release);
                played.store(playedFrames, std::memory_order_release);
                if (fadeRequested.load(std::memory_order_acquire))
                    emitFade(out + i, count - i, rate, i > 0 ? out[i - 1] : lastOutput);
                else {
                    std::fill_n(out + i, count - i, 0.f);
                    lastOutput = 0;
                }
                return;
            }
            bool active = pos < end;
            float x = active ? fifo[pos++%capacity] * gain : 0;
            out[i] = x;
            lastOutput = x;
            if (active) ++playedFrames;
            squares += x*x;
            if (++window < rate*.01) continue;
            float rms = sqrt(squares/window);
            float target = std::clamp((rms-.003f)/.085f, 0.f, 1.f);
            envelope += (target-envelope)*(target > envelope ? .55f : .23f);
            // Gate immediately on silent windows, preserve release on falling speech.
            if (target == 0) envelope = 0;
            unsigned head = published.load();
            if (head-delivered.load() < poses.size()) {
                poses[head%poses.size()] = {host + uint64_t(i*ticksPerSecond/rate),
                    double(playedFrames)/rate, speech && !cancelled.load(std::memory_order_relaxed) ? envelope : 0.f,
                    shapes && envelope>0 && !cancelled.load(std::memory_order_relaxed) ?
                        unsigned(shapes->tags[(pos/shapes->hop)%SpeechShape::blocks]) : 0u};
                published = head+1;
            }
            squares = window = 0;
        }
        consumed.store(pos, std::memory_order_release);
        played.store(playedFrames, std::memory_order_release);
    }

    bool latest(uint64_t now, Pose &pose) {
        if (cancelled.load(std::memory_order_acquire)) return false;
        unsigned first = delivered.load(), cursor = first;
        while (cursor != published && poses[cursor%poses.size()].when <= now)
            pose = poses[cursor++%poses.size()];
        delivered = cursor;
        return first != cursor;
    }
};
}

// Local AVSpeech fallback after provider PCM may already have fixed the
// playback clock. Keep phase across callbacks so the replacement stays seeded.
struct LinearPCMResampler {
    double sourceRate, targetRate, position;
    int64_t base;
    float previous;
    bool hasPrevious;
    void reset() { sourceRate = targetRate = position = 0; base = 0; previous = 0; hasPrevious = false; }
    AVAudioPCMBuffer *process(AVAudioPCMBuffer *input, double target) {
        double source = input.format.sampleRate;
        if (!(source > 0) || source == target) return input;
        if (sourceRate != source || targetRate != target) {
            reset();
            sourceRate = source;
            targetRate = target;
        }
        unsigned frames = input.frameLength;
        if (!frames || input.format.channelCount != 1 || !input.floatChannelData) return nil;
        const float *x = input.floatChannelData[0];
        auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:target channels:1];
        NSUInteger capacity = (NSUInteger)ceil(frames * target / source) + 4;
        auto output = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:capacity];
        if (!output) return nil;
        float *y = output.floatChannelData[0];
        unsigned count = 0;
        double ratio = target / source;
        while (count < capacity) {
            double at = position;
            int64_t index = (int64_t)floor(at);
            double fraction = at - index;
            float sample = 0;
            if (index < base) {
                if (!hasPrevious || index != base - 1) break;
                sample = fraction == 0 ? previous : previous * (1 - fraction) + x[0] * fraction;
            } else {
                int64_t offset = index - base;
                if (offset >= (int64_t)frames) break;
                if (fraction == 0) sample = x[offset];
                else {
                    if (offset + 1 >= (int64_t)frames) break;
                    sample = x[offset] * (1 - fraction) + x[offset + 1] * fraction;
                }
            }
            y[count++] = sample;
            position += 1.0 / ratio;
        }
        base += frames;
        previous = x[frames - 1];
        hasPrevious = true;
        if (!count) return nil;
        output.frameLength = count;
        return output;
    }
};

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
#ifdef AETHERIA_VOICE_KEY_INJECTION
- (void)synthesizeInjected:(NSString *)text rate:(float)rate provider:(id<AudioSpeechProvider>)provider
                   account:(NSString *)account key:(NSData *)key;
#endif
- (void)accept:(AVAudioPCMBuffer *)pcm generation:(uint64_t)generation;
- (void)acceptLocal:(AVAudioPCMBuffer *)pcm generation:(uint64_t)generation;
- (void)startLocalSynth:(uint64_t)generation;
- (void)appendClauses:(NSArray<NSString *> *)clauses rate:(float)rate final:(BOOL)final;
- (void)pumpClauses;
- (void)providerFailed:(uint64_t)generation;
- (void)cancelProvider;
- (void)cancel;
- (NSTimeInterval)outputStopBudgetSeconds;
- (NSTimeInterval)outputDrainDelaySeconds;
- (BOOL)usesPhysicalOutput;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
- (void)attachSpeakerMetrics:(std::shared_ptr<SpeakerRenderMetrics>)metrics;
- (BOOL)verifySpeakerRoute;
- (AudioUnit)outputAudioUnitForTest;
- (BOOL)monitorOutputSilence;
- (float)testMixerOutputVolume;
#endif
#ifdef AETHERIA_VOICE_TESTING
- (void)testArmLocalFallbackFadeWithSkipFrames:(uint64_t)skipFrames;
#endif
#ifdef AETHERIA_VOICE_PROBE
@property (nonatomic, copy) void (^probeFallback)(uint64_t playedFrames,
    uint64_t discardedFrames, uint64_t skipFrames, double hz);
@property (nonatomic, copy) void (^probeClosed)(void);
#endif
@end

@implementation AudioPlayback {
    AVAudioEngine *_graph;
    AudioEvents _events;
    NSMutableArray<NSString *> *_clauses;
    BOOL _sealed, _producing;
    AVSpeechSynthesizer *_synth;
    id<AudioSpeechProvider> _provider;
    dispatch_source_t _timer;
    AudioDeviceID _device;
    uint64_t _progress;
    double _lastTime;
    BOOL _closed;
    NSString *_speechText;
    float _speechRate;
    uint64_t _generation;
    LinearPCMResampler _resampler;
    std::mutex _producerLock;
    uint64_t _skipFramesRemaining;
    BOOL _fadeInPending;
    unsigned _fadeInRemaining, _fadeInTotal;
    std::atomic<bool> _cancelScheduled;
    std::atomic<double> _cachedStopBudget;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    std::shared_ptr<SpeakerRenderMetrics> _speakerMetrics;
    BOOL _metricsCounted;
#endif
#ifdef AETHERIA_VOICE_KEY_INJECTION
    NSData *_injectedKey;
#endif
}

- (instancetype)init {
    if ((self = [super init])) {
        clock = std::make_shared<Clock>();
        worker = dispatch_queue_create("org.uaetheria.audio", DISPATCH_QUEUE_SERIAL);
        _generation = 0;
        _speechRate = 0;
        _resampler = {};
        _skipFramesRemaining = 0;
        _fadeInPending = NO;
        _fadeInRemaining = _fadeInTotal = 0;
        _cancelScheduled.store(false);
        _cachedStopBudget.store(0);
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        _metricsCounted = NO;
#endif
    }
    return self;
}

- (AudioDeviceID)device { return audibleDevice(); }
- (BOOL)usesPhysicalOutput { return YES; }

- (void)close {
    BOOL already = NO;
    @synchronized (self) {
        already = _closed;
        if (!already) {
            _closed = YES;
            _clauses = nil;
            ++_generation;
            _speechText = nil;
        }
    }
    if (already) return;
    _events.clear();
    clock->invalidate();
    if (_timer) dispatch_source_cancel(_timer);
    [_graph stop];
#ifdef AETHERIA_VOICE_PROBE
    if (self.probeClosed) self.probeClosed();
#endif
    [_synth stopSpeakingAtBoundary:AVSpeechBoundaryImmediate];
    [self cancelProvider];
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    if (_metricsCounted && _speakerMetrics) {
        _metricsCounted = NO;
        _speakerMetrics->activePlaybacks.fetch_sub(1, std::memory_order_acq_rel);
    }
#endif
    if (finished) dispatch_async(dispatch_get_main_queue(), finished);
}

- (void)dealloc {
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    if (_metricsCounted && _speakerMetrics) {
        _metricsCounted = NO;
        _speakerMetrics->activePlaybacks.fetch_sub(1, std::memory_order_acq_rel);
    }
#endif
}

#ifdef AETHERIA_VOICE_SPEAKER_TEST
- (void)attachSpeakerMetrics:(std::shared_ptr<SpeakerRenderMetrics>)metrics {
    _speakerMetrics = metrics;
    if (!metrics) return;
    clock->metrics = metrics.get();
    if (!_metricsCounted) {
        _metricsCounted = YES;
        metrics->activePlaybacks.fetch_add(1, std::memory_order_acq_rel);
    }
}
- (BOOL)verifySpeakerRoute { return YES; }
- (AudioUnit)outputAudioUnitForTest {
    return _graph ? _graph.outputNode.audioUnit : nullptr;
}
- (BOOL)monitorOutputSilence { return NO; }
- (float)testMixerOutputVolume {
    return _graph ? _graph.mainMixerNode.outputVolume : 0.f;
}
#endif

- (void)cancelProvider {
    id<AudioSpeechProvider> provider = nil;
    @synchronized (self) {
        provider = _provider;
        _provider = nil;
    }
    [provider cancel];
}

- (NSTimeInterval)outputStopBudgetSeconds {
    if (![self usesPhysicalOutput] || !clock || clock->playedFrames() == 0) return 0;
    double cached = _cachedStopBudget.load(std::memory_order_acquire);
    if (cached > 0) return cached;
    AudioOutputHardwareInfo info = {};
    if (!AudioQueryDefaultOutputHardware(&info) || !info.available)
        return AudioPlaybackFadeSeconds + .01; // conservative fallback quantum
    double path = std::clamp(info.coreAudioPathMs / 1000.0, 0.0, .25);
    double quantum = std::clamp(info.bufferMs / 1000.0, 0.0, .1);
    return AudioPlaybackFadeSeconds + path + quantum;
}

- (NSTimeInterval)outputDrainDelaySeconds {
    double budget = [self outputStopBudgetSeconds];
    return budget > 0 ? budget + .002 : 0;
}

- (void)cancel {
    @synchronized (self) {
        [_clauses removeAllObjects];
        _sealed = YES;
    }
    if (![self usesPhysicalOutput]) {
        @synchronized (self) {
            if (_closed) return;
            ++_generation;
        }
        clock->invalidate();
        [self cancelProvider];
        AudioPlayback *keepAlive = self;
        dispatch_async(worker, ^{ [keepAlive close]; });
        return;
    }
    BOOL schedule = NO;
    @synchronized (self) {
        if (_closed) return;
        ++_generation;
        if (!_cancelScheduled.load()) {
            _cancelScheduled.store(true);
            schedule = YES;
        }
    }
    clock->cancelWithFade();
    [self cancelProvider];
    if (schedule) {
        NSTimeInterval delay = std::max(.012, [self outputDrainDelaySeconds]);
        AudioPlayback *keepAlive = self;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)),
                       worker, ^{ [keepAlive close]; });
    }
}

- (void)accept:(AVAudioPCMBuffer *)pcm {
    uint64_t generation;
    @synchronized (self) { generation = _generation; }
    [self accept:pcm generation:generation];
}

- (void)accept:(AVAudioPCMBuffer *)pcm generation:(uint64_t)generation {
    @synchronized (self) {
        if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
    }
    BOOL failed = NO;
    {
        std::lock_guard<std::mutex> guard(_producerLock);
        @synchronized (self) {
            if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
            if (!pcm || !pcm.frameLength) {
                clock->ended = true;
                return;
            }
        }
        if (!clock->push(pcm)) {
            @synchronized (self) {
                failed = !_closed && !clock->cancelled && !clock->ended && generation == _generation;
            }
        }
    }
    if (failed) [self cancel];
}

- (void)acceptLocal:(AVAudioPCMBuffer *)pcm generation:(uint64_t)generation {
    @synchronized (self) {
        if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
    }
    BOOL failed = NO;
    {
        std::lock_guard<std::mutex> guard(_producerLock);
        @synchronized (self) {
            if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
            if (!pcm || !pcm.frameLength) {
                if (_clauses) {
                    // Retire this callback before letting a later append or
                    // an already scheduled pump start the next utterance.
                    ++_generation;
                    _producing = NO;
                    _speechText = nil;
                    dispatch_async(worker, ^{ [self pumpClauses]; });
                    return;
                }
                clock->ended = true;
                return;
            }
        }
        AVAudioPCMBuffer *ready = pcm;
        if (clock->hz > 0 && pcm.format.channelCount == 1 && pcm.format.sampleRate != clock->hz)
            ready = _resampler.process(pcm, clock->hz);
        if (!ready || !ready.frameLength) return;
        if (_skipFramesRemaining > 0) {
            unsigned drop = (unsigned)std::min<uint64_t>(_skipFramesRemaining, ready.frameLength);
            _skipFramesRemaining -= drop;
            if (drop >= ready.frameLength) return;
            unsigned remaining = ready.frameLength - drop;
            AVAudioPCMBuffer *sliced = [[AVAudioPCMBuffer alloc] initWithPCMFormat:ready.format
                                                                    frameCapacity:remaining];
            if (!sliced || !ready.floatChannelData || !sliced.floatChannelData) return;
            sliced.frameLength = remaining;
            memcpy(sliced.floatChannelData[0], ready.floatChannelData[0] + drop,
                   remaining * sizeof(float));
            ready = sliced;
        }
        if (_fadeInPending) {
            _fadeInPending = NO;
            double rate = clock->hz > 0 ? clock->hz : ready.format.sampleRate;
            _fadeInTotal = std::max(1u, unsigned(std::lround(rate * .005)));
            _fadeInRemaining = _fadeInTotal;
        }
        if (_fadeInRemaining > 0 && ready.floatChannelData && ready.floatChannelData[0]) {
            float *samples = ready.floatChannelData[0];
            for (unsigned i = 0; i < ready.frameLength && _fadeInRemaining > 0; ++i) {
                float gain = 1.f - float(_fadeInRemaining) / float(_fadeInTotal);
                samples[i] *= gain;
                --_fadeInRemaining;
            }
        }
        if (!clock->push(ready)) {
            @synchronized (self) {
                failed = !_closed && !clock->cancelled && !clock->ended && generation == _generation;
            }
        }
    }
    if (failed) [self cancel];
}

#ifdef AETHERIA_VOICE_TESTING
- (void)testArmLocalFallbackFadeWithSkipFrames:(uint64_t)skipFrames {
    std::lock_guard<std::mutex> guard(_producerLock);
    _skipFramesRemaining = skipFrames;
    _fadeInPending = YES;
    _fadeInRemaining = _fadeInTotal = 0;
}
#endif

- (void)appendClauses:(NSArray<NSString *> *)clauses rate:(float)rate final:(BOOL)final {
    @synchronized (self) {
        if (_closed || _sealed || clock->cancelled) return;
        if (!_clauses) _clauses = [NSMutableArray array];
        [_clauses addObjectsFromArray:clauses];
        _speechRate = rate;
        _sealed = final;
    }
    dispatch_async(worker, ^{ [self pumpClauses]; });
}

- (void)pumpClauses {
    uint64_t generation;
    @synchronized (self) {
        if (_closed || clock->cancelled || _producing) return;
        if (!_clauses.count) {
            if (_sealed) clock->ended = true;
            return;
        }
        _producing = YES;
        _speechText = _clauses.firstObject;
        [_clauses removeObjectAtIndex:0];
        generation = ++_generation;
    }
    _progress = mach_absolute_time();
    [self startLocalSynth:generation];
}

- (void)startLocalSynth:(uint64_t)generation {
    if (clock->cancelled || clock->ended) return;
    AVSpeechSynthesisVoice *voice = AudioEngine.chineseVoice;
    if (!voice) return [self close];
    NSString *text = nil;
    float rate = 0;
    @synchronized (self) {
        if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
        text = _speechText;
        rate = _speechRate;
    }
    if (!text.length) return [self close];
    AVSpeechUtterance *utterance = [AVSpeechUtterance speechUtteranceWithString:text];
    utterance.voice = voice;
    utterance.rate = rate;
    if (!_synth) _synth = [AVSpeechSynthesizer new];
    __weak AudioPlayback *weak = self;
    [_synth writeUtterance:utterance toBufferCallback:^(AVAudioBuffer *buffer) {
        AudioPlayback *playback = weak;
        if (!playback) return;
        AVAudioPCMBuffer *pcm = [buffer isKindOfClass:AVAudioPCMBuffer.class] ? (AVAudioPCMBuffer *)buffer : nil;
        [playback acceptLocal:pcm generation:generation];
    }];
}

- (void)providerFailed:(uint64_t)generation {
    id<AudioSpeechProvider> provider = nil;
    uint64_t localGeneration = 0;
#ifdef AETHERIA_VOICE_PROBE
    void (^probeFallback)(uint64_t, uint64_t, uint64_t, double) = self.probeFallback;
    uint64_t probePlayed = 0, probeDiscarded = 0, probeSkip = 0;
    double probeHz = 0;
#endif
    {
        std::lock_guard<std::mutex> guard(_producerLock);
        @synchronized (self) {
            if (_closed || clock->cancelled || clock->ended || generation != _generation) return;
#ifdef AETHERIA_VOICE_PROBE
            probeDiscarded = clock->readableFrames();
#endif
            clock->flushUnplayed();
            _skipFramesRemaining = clock->playedFrames();
            _fadeInPending = YES;
            _fadeInRemaining = _fadeInTotal = 0;
#ifdef AETHERIA_VOICE_PROBE
            probePlayed = clock->playedFrames();
            probeSkip = _skipFramesRemaining;
            probeHz = clock->hz;
#endif
            localGeneration = ++_generation;
            provider = _provider;
            _provider = nil;
            _resampler = {};
        }
    }
#ifdef AETHERIA_VOICE_PROBE
    if (probeFallback) probeFallback(probePlayed, probeDiscarded, probeSkip, probeHz);
#endif
    [provider cancel];
    dispatch_async(worker, ^{ [self startLocalSynth:localGeneration]; });
}

- (void)synthesize:(NSString *)text rate:(float)rate provider:(id<AudioSpeechProvider>)provider
           account:(NSString *)account {
    uint64_t generation;
    {
        std::lock_guard<std::mutex> guard(_producerLock);
        @synchronized (self) {
            if (_closed || clock->cancelled) return [self close];
            _speechText = [text copy];
            _speechRate = rate;
            _resampler = {};
            _skipFramesRemaining = 0;
            _fadeInPending = NO;
            _fadeInRemaining = _fadeInTotal = 0;
            generation = ++_generation;
        }
    }
    if (!provider) return [self startLocalSynth:generation];
    BOOL accountMatches = YES;
    if ([provider respondsToSelector:@selector(keychainAccount)]) {
        NSString *expected = ((id<AudioSpeechProvider>)provider).keychainAccount;
        if (!expected.length || ![expected isEqual:account]) accountMatches = NO;
    }
    if (!accountMatches) return [self startLocalSynth:generation];
    NSData *key = nil;
#ifdef AETHERIA_VOICE_KEY_INJECTION
    @synchronized (self) {
        key = _injectedKey;
        _injectedKey = nil;
    }
#endif
    if (!key) key = speechKey(account);
    if (!key.length || self.device != _device || clock->cancelled)
        return [self startLocalSynth:generation];
    __weak AudioPlayback *weak = self;
    AudioStream emit = ^(AVAudioPCMBuffer *pcm) { [weak accept:pcm generation:generation]; };
    BOOL canStart = NO;
    @synchronized (self) {
        if (!_closed && !clock->cancelled) {
            _provider = provider;
            canStart = YES;
        }
    }
    if (!canStart) return [self close];
    if ([provider respondsToSelector:@selector(startText:rate:key:emit:failure:)]) {
        void (^failure)(void) = ^{ [weak providerFailed:generation]; };
        [provider startText:text rate:rate key:key emit:emit failure:failure];
    } else {
        [provider startText:text rate:rate key:key emit:emit];
    }
    BOOL stale = NO;
    @synchronized (self) {
        stale = _closed || clock->cancelled || generation != _generation;
    }
    if (stale) {
        [provider cancel];
        @synchronized (self) {
            if (_provider == provider) _provider = nil;
        }
    }
}

#ifdef AETHERIA_VOICE_KEY_INJECTION
- (void)synthesizeInjected:(NSString *)text rate:(float)rate provider:(id<AudioSpeechProvider>)provider
                   account:(NSString *)account key:(NSData *)key {
    @synchronized (self) { _injectedKey = [key copy]; }
    [self synthesize:text rate:rate provider:provider account:account];
}
#endif

- (AVAudioEngine *)graphForFormat:(AVAudioFormat *)format {
    AVAudioEngine *graph = [AVAudioEngine new];
    return [graph.outputNode outputFormatForBus:0].channelCount ? graph : nil;
}

- (void)interrupted {
    clock->invalidate();
    dispatch_async(worker, ^{ [self close]; });
}

- (BOOL)startGraph {
    auto state = clock;
    BOOL physical = [self usesPhysicalOutput];
    AudioOutputHardwareInfo info = {};
    double preCoreMs = 0, preQuantumMs = 0;
    if (physical) {
        if (self.device != _device) return NO;
        if (AudioQueryOutputHardware(uint32_t(_device), &info) && info.available) {
            preCoreMs = info.coreAudioPathMs;
            preQuantumMs = info.bufferMs;
        }
        // Establish a valid stop policy before any render callback starts.
        double policyCoreMs = preCoreMs > 0 ? preCoreMs : 10.0;
        _cachedStopBudget.store(AudioPlaybackFadeSeconds +
            std::clamp(policyCoreMs / 1000.0, 0.0, .25) +
            std::clamp(preQuantumMs / 1000.0, 0.0, .1), std::memory_order_release);
    }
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
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        if ([self monitorOutputSilence]) {
            _graph.mainMixerNode.outputVolume = 0.f;
            if (_graph.mainMixerNode.outputVolume != 0.f) return NO;
        }
#endif
        [_graph attachNode:source];
        [_graph connect:source to:_graph.mainMixerNode format:format];
        if (state->cancelled || self.device != _device) return NO;
        if (![_graph startAndReturnError:nil] || self.device != _device || state->cancelled) return NO;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        if ([self monitorOutputSilence]) _graph.mainMixerNode.outputVolume = 0.f;
        if (![self verifySpeakerRoute]) return NO;
#endif
        if (physical) {
            double engineMs = std::max(_graph.outputNode.presentationLatency,
                                       _graph.outputNode.outputPresentationLatency) * 1000.0;
            double hardwareMs = std::max(preCoreMs > 0 ? preCoreMs : 10.0, engineMs);
            _cachedStopBudget.store(AudioPlaybackFadeSeconds +
                std::clamp(hardwareMs / 1000.0, 0.0, .25) +
                std::clamp(preQuantumMs / 1000.0, 0.0, .1), std::memory_order_release);
        }
        __weak AudioPlayback *weak = self;
        _events.watchDevice(_graph, ^{ [weak interrupted]; });
        state->permissionUntil = mach_absolute_time() + uint64_t(.04 * state->ticksPerSecond);
        return YES;
    } @catch (NSException *) {
        // Hot-unplug between format negotiation and graph start.
        return NO;
    }
}

- (void)tick {
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    if ([self monitorOutputSilence] && [self testMixerOutputVolume] != 0.f)
        return [self close];
#endif
    if (clock->cancelled || self.device != _device) {
        if (clock->cancelled && _cancelScheduled.load() && self.device == _device) return;
        return [self close];
    }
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
    bool drained = clock->ended && clock->readableFrames() == 0;
    @synchronized (self) {
        if (_clauses && !_sealed && !_producing && !_clauses.count) return;
    }
    if (now-_progress > (drained ? .08 : 15.) * clock->ticksPerSecond) [self close];
}

- (void)begin:(dispatch_block_t)produce {
    dispatch_async(worker, ^{
        if (self->clock->cancelled || !(self->_device = self.device)) return [self close];
        self->_progress = mach_absolute_time();
        self->_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, self->worker);
        __weak AudioPlayback *weak = self;
        self->_events.watchSleep(^{ [weak interrupted]; });
        dispatch_source_set_event_handler(self->_timer, ^{ [weak tick]; });
        dispatch_source_set_timer(self->_timer, DISPATCH_TIME_NOW, 10*NSEC_PER_MSEC, NSEC_PER_MSEC);
        dispatch_resume(self->_timer);
        produce();
    });
}
@end

#ifdef AETHERIA_VOICE_SPEAKER_TEST
// Host-only explicit physical target. Uses the production AudioPlayback
// render/fade/interrupt path; only device selection and graph routing differ.
@interface SpeakerTestPlayback : AudioPlayback
@property (atomic) AudioDeviceID route;
@property (atomic) BOOL silentRender;
@end
@implementation SpeakerTestPlayback
- (AudioDeviceID)device {
    return speakerOutputRouteUsable(self.route, self.silentRender, nullptr, nullptr) ?
           self.route : 0;
}
- (BOOL)verifySpeakerRoute {
    AudioUnit unit = [self outputAudioUnitForTest];
    if (!unit) return NO;
    AudioDeviceID readBack = 0;
    UInt32 size = sizeof(readBack);
    OSStatus status = AudioUnitGetProperty(unit, kAudioOutputUnitProperty_CurrentDevice,
                                           kAudioUnitScope_Global, 0, &readBack, &size);
    if (status != noErr || size != sizeof(readBack) || readBack != self.route) return NO;
    if (!speakerOutputRouteUsable(self.route, self.silentRender, nullptr, nullptr)) return NO;
    if (self.silentRender && [self testMixerOutputVolume] != 0.f) return NO;
    return YES;
}
- (BOOL)monitorOutputSilence { return self.silentRender; }
- (AVAudioEngine *)graphForFormat:(AVAudioFormat *)format {
    AVAudioEngine *graph = [AVAudioEngine new];
    if (!AudioSetGraphOutputDevice(graph, self.route)) return nil;
    if (self.silentRender) {
        graph.mainMixerNode.outputVolume = 0.f;
        if (graph.mainMixerNode.outputVolume != 0.f) return nil;
    }
    if (![graph.outputNode outputFormatForBus:0].channelCount) return nil;
    return graph;
}
@end
#endif

#if (defined(STAGE_AUDIT) && defined(PORTRAIT_AUDIT)) || (defined(PET_INSTRUMENTATION) && defined(AETHERIA_SIDE_DOCK))
#include <cassert>
#include "OfflinePlayback.inc"
#endif

@implementation AudioEngine {
    AudioPlayback *_current;
    NSString *_streamTurn, *_streamPrefix;
    SpeechClause _cursor;
    BOOL _streamClosed, _streamStarted;
    NSTimeInterval _residualUntil;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    uint32_t _speakerOutputDeviceID;
    BOOL _speakerSilentRender;
    std::shared_ptr<SpeakerRenderMetrics> _speakerMetrics;
#endif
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
        _residualUntil = 0;
#ifdef AETHERIA_VOICE_SPEAKER_TEST
        _speakerOutputDeviceID = 0;
        _speakerSilentRender = NO;
        _speakerMetrics = std::make_shared<SpeakerRenderMetrics>();
#endif
    }
    return self;
}
- (void)dealloc { [_current cancel]; }

- (BOOL)reading { return _current && _current->clock->speech; }

- (NSTimeInterval)stopWithResidualBudget {
    if (_streamTurn) {
        _streamClosed = YES;
        _streamPrefix = nil;
        _cursor = {};
    }
    AudioPlayback *old = _current;
    _current = nil;
    BOOL speech = old && old->clock->speech;
    if (speech) ++_speechRevision;
    _viseme = 0;
    if (speech && old->clock->playedFrames() > 0 && !old->clock->cancelled.load()) {
        NSTimeInterval candidate = audioMonoSeconds() + [old outputStopBudgetSeconds];
        if (candidate > _residualUntil) _residualUntil = candidate;
    }
    [old cancel];
    if (_onPose && speech) _onPose(0, 0);
    NSTimeInterval remaining = _residualUntil - audioMonoSeconds();
    return remaining > 0 ? remaining : 0;
}
- (void)stop { [self stopWithResidualBudget]; }
- (void)setQuiet:(BOOL)value { _quiet = value; if (value) [self stop]; }
- (void)setMuted:(BOOL)value { _muted = value; if (value) [self stop]; }
- (void)setReadReplies:(BOOL)value {
    _readReplies = value;
    if (!value && (self.reading || (_streamTurn && !_streamClosed))) [self stop];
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
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    if (_speakerOutputDeviceID) {
        SpeakerTestPlayback *item = [SpeakerTestPlayback new];
        item.route = _speakerOutputDeviceID;
        item.silentRender = _speakerSilentRender;
        return item;
    }
#endif
#if (defined(STAGE_AUDIT) && defined(PORTRAIT_AUDIT)) || (defined(PET_INSTRUMENTATION) && defined(AETHERIA_SIDE_DOCK))
#if !defined(STAGE_AUDIT) || !defined(PORTRAIT_AUDIT)
    if (!NSProcessInfo.processInfo.environment[@"NATIVE_EXERCISE"]) return [AudioPlayback new];
#endif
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
#ifdef AETHERIA_VOICE_SPEAKER_TEST
    [item attachSpeakerMetrics:_speakerMetrics];
#endif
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
    if (_streamTurn && !_streamClosed) return;
    AudioPlayback *item = [self prepare:NO];
    [item begin:^{ [item accept:chime(cue)]; [item accept:nil]; }];
}

- (void)streamReplyPrefix:(NSString *)prefix turn:(NSString *)turnKey final:(BOOL)final {
    if (!turnKey.length || !_readReplies || _quiet || _muted || !_volume) return;
    BOOL same = [_streamTurn isEqualToString:turnKey];
    if (same && _streamClosed) return;
    SpeechClause next = _cursor;
    BOOL started = same && _streamStarted;
    auto unchanged = [&](NSUInteger length) {
        if (length > prefix.length || length > _streamPrefix.length) return false;
        // Compare literal UTF-16 spans. Canonically equivalent NSStrings
        // can have different lengths and therefore different cursor offsets.
        return CFStringCompareWithOptions((__bridge CFStringRef)prefix,
            (__bridge CFStringRef)(length == _streamPrefix.length ? _streamPrefix :
                [_streamPrefix substringToIndex:length]), CFRangeMake(0,length), 0) == kCFCompareEqualTo;
    };
    if (!same || !unchanged(_streamPrefix.length)) {
        // Rewriting only the unsent tail must not replay a spoken clause.
        BOOL keep = started && unchanged(next.consumed);
        if (!keep && _streamStarted && !_streamClosed) [self stop];
        started = keep;
        next = {};
        if (keep) next.scanned = next.consumed = _cursor.consumed;
    }
    NSArray *clauses = next.take(prefix, final);
    if (!started && clauses.count) {
        AudioPlayback *item = [self prepare:YES];
        if (!item) return;
        [item begin:^{}];
        started = YES;
    }
    _streamTurn = [turnKey copy];
    _streamPrefix = final ? nil : [prefix copy];
    _streamClosed = final;
    _streamStarted = started;
    _cursor = next;
    if (started && (clauses.count || final)) [_current appendClauses:clauses rate:_rate final:final];
}

- (void)readReply:(NSString *)text {
    [self speak:text provider:nil account:nil];
}
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account {
    [self speak:text provider:(provider && account.length ? provider : nil) account:account];
}
#ifdef AETHERIA_VOICE_KEY_INJECTION
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account key:(NSData *)key {
    if (!text.length) return;
    AudioPlayback *item = [self prepare:YES];
    if (!item) return;
    float rate = _rate;
    NSString *input = [text copy], *scope = [account copy];
    NSData *injected = [key copy];
    [item begin:^{
        [item synthesizeInjected:input rate:rate provider:provider account:scope key:injected];
    }];
}
#endif
- (void)speak:(NSString *)text provider:(id<AudioSpeechProvider>)provider account:(NSString *)account {
    if (!text.length) return;
    AudioPlayback *item = [self prepare:YES];
    if (!item) return;
    float rate = _rate;
    NSString *input = [text copy], *scope = [account copy];
    [item begin:^{ [item synthesize:input rate:rate provider:provider account:scope]; }];
}
#ifdef AETHERIA_VOICE_SPEAKER_TEST
- (BOOL)selectSpeakerOutputDeviceID:(uint32_t)deviceID {
    return [self selectSpeakerOutputDeviceID:deviceID silentRender:NO];
}
- (BOOL)selectSpeakerOutputDeviceID:(uint32_t)deviceID silentRender:(BOOL)silentRender {
    if (silentRender) {
        if (!AudioSpeakerOutputSilentUsable(deviceID, nullptr, nullptr)) return NO;
    } else if (!AudioSpeakerOutputUsable(deviceID)) return NO;
    _speakerOutputDeviceID = deviceID;
    _speakerSilentRender = silentRender;
    return YES;
}
- (uint32_t)speakerOutputDeviceID { return _speakerOutputDeviceID; }
- (void)resetSpeakerRenderMetrics {
    if (_speakerMetrics) _speakerMetrics->reset();
}
- (NSUInteger)activeSpeakerPlaybacks {
    return _speakerMetrics ? NSUInteger(_speakerMetrics->activePlaybacks.load(std::memory_order_acquire)) : 0;
}
- (NSDictionary<NSString *, NSNumber *> *)speakerRenderMetrics {
    if (!_speakerMetrics) return @{};
    return @{
        @"render_callbacks": @((unsigned long long)_speakerMetrics->renderCallbacks.load()),
        @"render_frames": @((unsigned long long)_speakerMetrics->renderFrames.load()),
        @"fade_callbacks": @((unsigned long long)_speakerMetrics->fadeCallbacks.load()),
        @"fade_frames": @((unsigned long long)_speakerMetrics->fadeFrames.load()),
        @"fade_first": @(_speakerMetrics->fadeFirst.load()),
        @"fade_last": @(_speakerMetrics->fadeLast.load()),
        @"fade_max_step": @(_speakerMetrics->fadeMaxStep.load()),
        @"post_fade_silent_frames": @((unsigned long long)_speakerMetrics->postFadeSilentFrames.load()),
        @"post_fade_nonzero_frames": @((unsigned long long)_speakerMetrics->postFadeNonZeroFrames.load()),
        @"post_fade_callbacks": @((unsigned long long)_speakerMetrics->postFadeCallbacks.load()),
        @"fade_started": @(_speakerMetrics->fadeStarted.load() ? YES : NO),
        @"fade_completed": @(_speakerMetrics->fadeCompleted.load() ? YES : NO),
        @"active_playbacks": @((long long)_speakerMetrics->activePlaybacks.load())
    };
}
#endif
@end
