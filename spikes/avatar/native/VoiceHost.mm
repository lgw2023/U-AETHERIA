// Standalone explicit host for voice-loop hardware, authorization, fixed-corpus
// Momo ASR and real-device duplex measurements. Only explicit modes touch the
// microphone, speaker, Speech authorization or the process environment key.
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <Speech/Speech.h>
#import <Intents/Intents.h>
#import "VoiceInput.h"
#import "Audio.h"
#import "VoiceProvider.h"
#include <atomic>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <mach/mach_time.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

static double hostMono(void) {
    static double scale = 0;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        mach_timebase_info_data_t info = {};
        mach_timebase_info(&info);
        scale = double(info.numer) / double(info.denom) / 1e9;
    });
    return double(mach_absolute_time()) * scale;
}

static void hostPump(double seconds) {
    [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
}

static BOOL hostWaitUntil(double timeout, BOOL (^condition)(void)) {
    double deadline = hostMono() + timeout;
    while (hostMono() < deadline) {
        if (condition()) return YES;
        hostPump(.002);
    }
    return condition();
}

static const char *hostStateName(VoiceInputState state) {
    switch (state) {
        case VoiceInputStateRequestingPermission: return "requestingPermission";
        case VoiceInputStateListening: return "listening";
        case VoiceInputStateTranscribing: return "transcribing";
        case VoiceInputStateError: return "error";
        default: return "idle";
    }
}

static void printState(VoiceInputController *controller) {
#ifdef AETHERIA_VOICE_TESTING
    printf("state=%s error=%ld micAuth=%ld speechAuth=%ld mic=%d onDevice=%d "
           "asrDomain=%s asrCode=%ld\n",
           hostStateName(controller.state), (long)controller.lastError,
           (long)controller.microphoneAuthorization, (long)controller.speechAuthorization,
           controller.microphoneAvailable, controller.onDeviceRecognitionSupported,
           controller.lastASRErrorDomain.UTF8String, (long)controller.lastASRErrorCode);
#else
    printf("state=%s error=%ld micAuth=%ld speechAuth=%ld mic=%d onDevice=%d\n",
           hostStateName(controller.state), (long)controller.lastError,
           (long)controller.microphoneAuthorization, (long)controller.speechAuthorization,
           controller.microphoneAvailable, controller.onDeviceRecognitionSupported);
#endif
    fflush(stdout);
}

static BOOL hostUsageOK(void) {
    NSDictionary *info = NSBundle.mainBundle.infoDictionary;
    NSString *microphone = info[@"NSMicrophoneUsageDescription"];
    NSString *speech = info[@"NSSpeechRecognitionUsageDescription"];
    return [microphone isKindOfClass:NSString.class] && microphone.length > 0 &&
           [speech isKindOfClass:NSString.class] && speech.length > 0;
}

static NSString *hostReadKeyFromStdin(void) {
    static BOOL consumed = NO;
    if (consumed) return nil;
    consumed = YES;
    struct stat info = {};
    if (fstat(STDIN_FILENO, &info) != 0 || !S_ISFIFO(info.st_mode) ||
        isatty(STDIN_FILENO)) return nil;
    const NSUInteger limit = 4096;
    const NSUInteger readLimit = limit + 2; // allow optional trailing CR/LF
    NSMutableData *data = [NSMutableData dataWithCapacity:256];
    char buffer[256] = {};
    for (;;) {
        ssize_t count = read(STDIN_FILENO, buffer, sizeof(buffer));
        if (count < 0) {
            if (errno == EINTR) continue;
            memset(buffer, 0, sizeof(buffer));
            if (data.length) memset(data.mutableBytes, 0, data.length);
            return nil;
        }
        if (count == 0) break;
        if (data.length + NSUInteger(count) > readLimit) {
            memset(buffer, 0, sizeof(buffer));
            if (data.length) memset(data.mutableBytes, 0, data.length);
            return nil;
        }
        [data appendBytes:buffer length:NSUInteger(count)];
    }
    memset(buffer, 0, sizeof(buffer));
    const uint8_t *bytes = (const uint8_t *)data.bytes;
    NSUInteger length = data.length;
    while (length > 0 && (bytes[length - 1] == '\n' || bytes[length - 1] == '\r')) --length;
    if (length == 0 || length > limit) {
        if (data.length) memset(data.mutableBytes, 0, data.length);
        return nil;
    }
    for (NSUInteger i = 0; i < length; ++i) {
        uint8_t byte = bytes[i];
        if (byte == 0 || byte == '\n' || byte == '\r' || byte == 0x7f || byte < 0x20) {
            if (data.length) memset(data.mutableBytes, 0, data.length);
            return nil;
        }
    }
    NSString *key = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
    if (data.length) memset(data.mutableBytes, 0, data.length);
    return key.length ? key : nil;
}

static NSString *hostEnvironmentKey(BOOL keyFromStdin) {
    if (keyFromStdin) return hostReadKeyFromStdin();
    NSString *key = NSProcessInfo.processInfo.environment[@"dashscope_api_key"];
    return key.length ? key : nil;
}

static void hostPrintMissingKey(BOOL keyFromStdin) {
    if (keyFromStdin)
        fprintf(stderr, "FAIL missing or invalid key on stdin (FIFO, max 4096 bytes, optional trailing newline)\n");
    else
        fprintf(stderr, "FAIL missing dashscope_api_key in process environment\n");
}

static BailianRealtimeSpeechProvider *hostProviderForText(NSString *text) {
    NSURL *endpoint = [BailianRealtimeSpeechProvider officialEndpoint];
    AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text
        profile:@"voice-host-explicit" endpoint:endpoint];
    return consent ? [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent] : nil;
}

static BOOL hostOutputAuthorized(void) {
    return INFocusStatusCenter.defaultCenter.authorizationStatus ==
           INFocusStatusAuthorizationStatusAuthorized;
}

static const float kHostSpeakerGain = .08f; // audible but low; never touches system volume

typedef struct {
    unsigned long long renderCallbacks;
    unsigned long long renderFrames;
    unsigned long long fadeCallbacks;
    unsigned long long fadeFrames;
    double fadeFirst;
    double fadeLast;
    double fadeMaxStep;
    unsigned long long postFadeSilentFrames;
    unsigned long long postFadeNonZeroFrames;
    unsigned long long postFadeCallbacks;
    int fadeStarted;
    int fadeCompleted;
    int activePlaybacks;
} HostFadeMetrics;

static HostFadeMetrics hostReadFadeMetrics(AudioEngine *audio) {
    NSDictionary<NSString *, NSNumber *> *m = [audio speakerRenderMetrics];
    HostFadeMetrics value = {};
    value.renderCallbacks = m[@"render_callbacks"].unsignedLongLongValue;
    value.renderFrames = m[@"render_frames"].unsignedLongLongValue;
    value.fadeCallbacks = m[@"fade_callbacks"].unsignedLongLongValue;
    value.fadeFrames = m[@"fade_frames"].unsignedLongLongValue;
    value.fadeFirst = m[@"fade_first"].doubleValue;
    value.fadeLast = m[@"fade_last"].doubleValue;
    value.fadeMaxStep = m[@"fade_max_step"].doubleValue;
    value.postFadeSilentFrames = m[@"post_fade_silent_frames"].unsignedLongLongValue;
    value.postFadeNonZeroFrames = m[@"post_fade_nonzero_frames"].unsignedLongLongValue;
    value.postFadeCallbacks = m[@"post_fade_callbacks"].unsignedLongLongValue;
    value.fadeStarted = m[@"fade_started"].boolValue ? 1 : 0;
    value.fadeCompleted = m[@"fade_completed"].boolValue ? 1 : 0;
    value.activePlaybacks = m[@"active_playbacks"].intValue;
    return value;
}

static BOOL hostFadeRendered(HostFadeMetrics m) {
    return m.renderCallbacks > 0 && m.fadeCallbacks > 0 && m.fadeFrames > 0 && m.fadeCompleted;
}

static void hostPrintFadeSnapshot(const char *mode, HostFadeMetrics m, float hostGain,
                                  BOOL silentRender, BOOL deviceMuted, double deviceVolume) {
    printf("duplex-fade mode=%s render_callbacks=%llu render_frames=%llu "
           "fade_callbacks=%llu fade_frames=%llu fade_first=%.7f "
           "fade_last=%.7f fade_max_step=%.7f post_fade_silent_frames=%llu "
           "post_fade_nonzero_frames=%llu post_fade_callbacks=%llu fade_started=%d "
           "fade_completed=%d active_playbacks=%d host_gain=%.3f silent_render=%d "
           "device_muted=%d device_volume=%.3f mixer_output_volume=0.000 "
           "observation=software_render_graph physical_delivery=unverified "
           "acoustic_result=unverified\n",
           mode, m.renderCallbacks, m.renderFrames, m.fadeCallbacks, m.fadeFrames,
           m.fadeFirst, m.fadeLast, m.fadeMaxStep,
           m.postFadeSilentFrames, m.postFadeNonZeroFrames, m.postFadeCallbacks,
           m.fadeStarted, m.fadeCompleted, m.activePlaybacks, hostGain,
           silentRender ? 1 : 0, deviceMuted ? 1 : 0, deviceVolume);
    fflush(stdout);
}

static BOOL hostWaitAudioDrain(AudioEngine *audio, double timeout, double *elapsedMs) {
    double start = hostMono();
    BOOL complete = hostWaitUntil(timeout, ^{ return [audio activeSpeakerPlaybacks] == 0; });
    if (elapsedMs) *elapsedMs = (hostMono() - start) * 1000.0;
    return complete;
}

static BOOL hostSpeakerRoutingVerified(uint32_t deviceID) {
    AVAudioEngine *probe = [AVAudioEngine new];
    return AudioSetGraphOutputDevice(probe, deviceID);
}

static NSString *hostConfigureOutput(AudioEngine *audio, BOOL speakerMode,
                                     BOOL silentRender, float *gain, uint32_t *deviceID,
                                     BOOL *deviceMutedOut, double *deviceVolumeOut) {
    if (silentRender && !speakerMode)
        return @"--silent-render requires --speaker";
    if (speakerMode) {
        uint32_t selected = 0;
        if (!AudioFindBuiltInSpeakerOutput(&selected) || !selected)
            return @"speaker target not found (built-in speaker only, headphones excluded)";
        BOOL muted = NO;
        double volume = 0;
        if (silentRender) {
            if (!AudioSpeakerOutputSilentUsable(selected, &muted, &volume))
                return @"silent-render requires muted/zero-volume built-in speaker";
        } else if (!AudioSpeakerOutputUsable(selected)) {
            return @"speaker output unavailable (muted, volume zero, device lost, or Focus forbidden)";
        }
        if (!hostSpeakerRoutingVerified(selected))
            return @"speaker routing readback failed";
        if (![audio selectSpeakerOutputDeviceID:selected silentRender:silentRender ? YES : NO])
            return @"speaker output unavailable";
        if (gain) *gain = kHostSpeakerGain;
        if (deviceID) *deviceID = selected;
        if (deviceMutedOut) *deviceMutedOut = muted;
        if (deviceVolumeOut) *deviceVolumeOut = volume;
        return nil;
    }
    if (!hostOutputAuthorized())
        return @"output Focus authorization required (use --speaker for explicit built-in speaker test)";
    if (gain) *gain = .35f;
    if (deviceID) *deviceID = 0;
    if (deviceMutedOut) *deviceMutedOut = NO;
    if (deviceVolumeOut) *deviceVolumeOut = 0;
    return nil;
}

// MARK: - Hardware mode

static int runHardware(BOOL speaker) {
    AudioOutputHardwareInfo hw = {};
    uint32_t selectedSpeaker = 0;
    BOOL speakerUsable = NO;
    BOOL queried = NO;
    if (speaker) {
        if (!AudioFindBuiltInSpeakerOutput(&selectedSpeaker) || !selectedSpeaker) {
            fprintf(stderr, "FAIL speaker target not found (built-in speaker only, headphones excluded)\n");
            return 4;
        }
        speakerUsable = AudioSpeakerOutputUsable(selectedSpeaker);
        queried = AudioQueryOutputHardware(selectedSpeaker, &hw);
    } else {
        queried = AudioQueryDefaultOutputHardware(&hw);
    }
    AVAudioEngine *engine = [AVAudioEngine new];
    BOOL routingReadback = NO;
    if (speaker) routingReadback = AudioSetGraphOutputDevice(engine, selectedSpeaker);
    if (speaker && !routingReadback) {
        fprintf(stderr, "FAIL speaker routing readback failed\n");
        return 4;
    }
    AVAudioFormat *outputFormat = [engine.outputNode outputFormatForBus:0];
    double engineRate = outputFormat ? outputFormat.sampleRate : 0;
    unsigned engineChannels = outputFormat ? outputFormat.channelCount : 0;
    BOOL started = NO;
    double presentation = 0, outputPresentation = 0, engineLatency = 0, mixerPresentation = 0;
    if (engineRate > 0 && engineChannels > 0) {
        AVAudioFormat *sourceFormat = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:engineRate channels:1];
        AVAudioSourceNode *source = [[AVAudioSourceNode alloc] initWithFormat:sourceFormat
            renderBlock:^OSStatus(BOOL *silent, const AudioTimeStamp *stamp, AVAudioFrameCount frames,
                                  AudioBufferList *data) {
                (void)stamp;
                (void)frames;
                if (data) {
                    for (UInt32 i = 0; i < data->mNumberBuffers; ++i)
                        if (data->mBuffers[i].mData)
                            memset(data->mBuffers[i].mData, 0, data->mBuffers[i].mDataByteSize);
                }
                if (silent) *silent = YES;
                return noErr;
            }];
        @try {
            [engine attachNode:source];
            [engine connect:source to:engine.mainMixerNode format:sourceFormat];
            [engine prepare];
            NSError *error = nil;
            if ([engine startAndReturnError:&error]) {
                started = YES;
                presentation = engine.outputNode.presentationLatency;
                outputPresentation = engine.outputNode.outputPresentationLatency;
                engineLatency = engine.outputNode.latency;
                mixerPresentation = engine.mainMixerNode.outputPresentationLatency;
                [engine stop];
            }
        } @catch (NSException *) {
            started = NO;
        }
    }
    engineRate = outputFormat ? outputFormat.sampleRate : engineRate;
    engineChannels = outputFormat ? outputFormat.channelCount : engineChannels;
    double corePathMs = queried && hw.available ? hw.coreAudioPathMs : 0;
    double enginePathMs = started ? std::max(presentation, outputPresentation) * 1000.0 : 0;
    double hardwareBudgetMs = std::max(corePathMs, enginePathMs);
    double fadeMs = AudioPlaybackFadeSeconds * 1000.0;
    double quantumMs = hw.available ? hw.bufferMs : 0;
    double stopToSilenceMs = fadeMs + hardwareBudgetMs + quantumMs;
    printf("hardware speaker_mode=%d speaker_device_id=%u speaker_usable=%d routing_readback=%d "
           "available=%d device_id=%u sample_rate=%.2f buffer_frames=%u buffer_ms=%.3f "
           "buffer_range_min_frames=%u buffer_range_max_frames=%u "
           "buffer_range_min_ms=%.3f buffer_range_max_ms=%.3f "
           "safety_offset_frames=%u safety_offset_ms=%.3f device_latency_frames=%u device_latency_ms=%.3f "
           "stream_count=%u stream_latency_frames=%u stream_latency_ms=%.3f stream_latency_sum_frames=%u "
           "stream_latency_sum_ms=%.3f coreaudio_path_ms=%.3f engine_started=%d engine_output_sample_rate=%.2f "
           "engine_output_channels=%u engine_presentation_latency_ms=%.3f "
           "engine_output_presentation_latency_ms=%.3f engine_latency_ms=%.3f "
           "engine_mixer_presentation_latency_ms=%.3f budget_path=max_coreaudio_engine "
           "hardware_budget_ms=%.3f callback_quantum_ms=%.3f fade_ms=%.3f "
           "stop_to_silence_budget_ms=%.3f\n",
           speaker ? 1 : 0, selectedSpeaker, speakerUsable ? 1 : 0, routingReadback ? 1 : 0,
           (queried && hw.available) ? 1 : 0, hw.deviceID, hw.sampleRate, hw.bufferFrames, hw.bufferMs,
           hw.bufferRangeMinFrames, hw.bufferRangeMaxFrames, hw.bufferRangeMinMs, hw.bufferRangeMaxMs,
           hw.safetyOffsetFrames, hw.safetyOffsetMs, hw.deviceLatencyFrames, hw.deviceLatencyMs,
           hw.streamCount, hw.streamLatencyFrames, hw.streamLatencyMs, hw.streamLatencySumFrames,
           hw.streamLatencySumMs, hw.coreAudioPathMs, started ? 1 : 0, engineRate, engineChannels,
           presentation * 1000.0, outputPresentation * 1000.0, engineLatency * 1000.0,
           mixerPresentation * 1000.0, hardwareBudgetMs, quantumMs, fadeMs, stopToSilenceMs);
    fflush(stdout);
    if (!(queried && hw.available) && !started) {
        fprintf(stderr, "FAIL hardware output query unavailable\n");
        return 4;
    }
    return 0;
}

// MARK: - Explicit Speech authorization

static int runAuthorizeSpeech(void) {
    NSDictionary *info = NSBundle.mainBundle.infoDictionary;
    id speechUsage = info[@"NSSpeechRecognitionUsageDescription"];
    if (![speechUsage isKindOfClass:NSString.class] || !((NSString *)speechUsage).length) {
        fprintf(stderr, "FAIL missing NSSpeechRecognitionUsageDescription\n");
        return 3;
    }
    SFSpeechRecognizerAuthorizationStatus before = [SFSpeechRecognizer authorizationStatus];
    if (before == SFSpeechRecognizerAuthorizationStatusAuthorized) {
        printf("speechAuth=%ld requested=0\n", (long)before);
        return 0;
    }
    if (before == SFSpeechRecognizerAuthorizationStatusDenied ||
        before == SFSpeechRecognizerAuthorizationStatusRestricted) {
        printf("speechAuth=%ld requested=0\n", (long)before);
        return 4;
    }
    __block BOOL done = NO;
    __block SFSpeechRecognizerAuthorizationStatus after = before;
    [SFSpeechRecognizer requestAuthorization:^(SFSpeechRecognizerAuthorizationStatus status) {
        dispatch_async(dispatch_get_main_queue(), ^{
            after = status;
            done = YES;
        });
    }];
    BOOL waited = hostWaitUntil(180, ^{ return done; });
    printf("speechAuth=%ld requested=1 waited=%d\n", (long)after, waited ? 1 : 0);
    if (!waited) return 5;
    return after == SFSpeechRecognizerAuthorizationStatusAuthorized ? 0 : 4;
}

// MARK: - Explicit microphone-only cycle (no speaker, Focus, audio engine or key)

static int runMicCycle(double seconds) {
    if (!hostUsageOK()) {
        fprintf(stderr, "FAIL missing usage descriptions\n");
        return 3;
    }
    VoiceInputController *probe = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
    if (probe.microphoneAuthorization != AVAuthorizationStatusAuthorized ||
        probe.speechAuthorization != SFSpeechRecognizerAuthorizationStatusAuthorized) {
        fprintf(stderr, "FAIL mic-cycle requires already-authorized microphone and speech\n");
        return 4;
    }
    if (!probe.onDeviceRecognitionSupported) {
        fprintf(stderr, "FAIL on-device speech recognition unavailable\n");
        return 4;
    }
    double hold = seconds > 0 ? std::clamp(seconds, .6, 5.0) : 1.2;
    VoiceInputController *voice = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
    voice.maximumListeningDuration = 30;
    voice.transcriptionTimeout = 12;
    __block int captureStarts = 0, firstBuffers = 0, partialEvents = 0;
    __block int finalEvents = 0, finalNonempty = 0;
    __block int stateTerminal = 0; // 1 idle, 2 error
    __block NSInteger terminalError = 0;
    __block double releaseMono = -1;
    voice.onCaptureStarted = ^{ captureStarts++; };
    voice.onFirstCaptureBuffer = ^{ firstBuffers++; };
    voice.onStateChange = ^(VoiceInputController *controller) {
        if (controller.state == VoiceInputStateIdle && releaseMono >= 0) {
            stateTerminal = 1;
        } else if (controller.state == VoiceInputStateError) {
            stateTerminal = 2;
            terminalError = controller.lastError;
        }
    };
    voice.onTranscript = ^(NSString *text, BOOL isFinal) {
        if (isFinal) {
            finalEvents++;
            if (text.length) finalNonempty++;
        } else {
            partialEvents++;
        }
    };
    auto waitListening = ^BOOL{
        return hostWaitUntil(3.0, ^{
            return voice.state == VoiceInputStateListening || voice.state == VoiceInputStateError;
        });
    };

    // 1) Press, hold silence, release, wait for a terminal result.
    stateTerminal = 0;
    terminalError = 0;
    releaseMono = -1;
    int cap0 = captureStarts, first0 = firstBuffers, part0 = partialEvents;
    int fin0 = finalEvents, non0 = finalNonempty;
    [voice press];
    BOOL open = waitListening() && voice.state == VoiceInputStateListening;
    if (!open) {
        [voice cancel];
        fprintf(stderr, "FAIL mic-cycle press capture open error=%ld\n", (long)voice.lastError);
        return 4;
    }
    hostWaitUntil(hold, ^{ return NO; });
    releaseMono = hostMono();
    [voice releasePushToTalk];
    hostWaitUntil(14.0, ^{ return stateTerminal != 0; });
    int pttCap = captureStarts - cap0, pttFirst = firstBuffers - first0;
    int pttParts = partialEvents - part0, pttFinal = finalEvents - fin0;
    int pttNonempty = finalNonempty - non0;
    const char *pttOutcome = "asr_fault";
    if (pttFinal > 0 && pttNonempty > 0) pttOutcome = "transcript";
    else if (pttParts > 0) pttOutcome = "transcript";
    else if (stateTerminal == 2 && terminalError == VoiceInputErrorEmptyTranscript)
        pttOutcome = "no_speech";
    else if (stateTerminal == 2) pttOutcome = "asr_fault";
    else if (stateTerminal == 1 && pttFinal > 0 && pttNonempty == 0)
        pttOutcome = "no_speech";
    BOOL pttTiming = pttCap > 0 && pttFirst > 0;
    BOOL pttOK = pttTiming && stateTerminal != 0 && !strcmp(pttOutcome, "no_speech");
    printf("mic-cycle phase=press_release_silence hold_ms=%.1f capture_started=%d "
           "first_frame=%d partial_events=%d final_events=%d final_nonempty=%d terminal=%d "
           "asr_error=%ld outcome=%s timing_ok=%d\n",
           hold * 1000.0, pttCap, pttFirst, pttParts, pttFinal, pttNonempty, stateTerminal,
           (long)terminalError, pttOutcome, pttTiming ? 1 : 0);
    fflush(stdout);

    // 2) Press, observe capture/first frame, cancel.
    stateTerminal = 0;
    terminalError = 0;
    releaseMono = -1;
    cap0 = captureStarts;
    first0 = firstBuffers;
    part0 = partialEvents;
    fin0 = finalEvents;
    non0 = finalNonempty;
    [voice press];
    BOOL cancelOpen = waitListening() && voice.state == VoiceInputStateListening;
    if (!cancelOpen) {
        [voice cancel];
        fprintf(stderr, "FAIL mic-cycle cancel capture open error=%ld\n", (long)voice.lastError);
        return 4;
    }
    hostWaitUntil(.6, ^{ return firstBuffers > first0; });
    releaseMono = hostMono();
    [voice cancel];
    int cCap = captureStarts - cap0, cFirst = firstBuffers - first0;
    int cParts = partialEvents - part0, cFinal = finalEvents - fin0;
    int cNonempty = finalNonempty - non0;
    BOOL cancelClean = voice.state == VoiceInputStateIdle && !voice.isCapturing;
    BOOL cancelTiming = cCap > 0 && cFirst > 0;
    BOOL cancelOK = cancelClean && cancelTiming && cFinal == 0;
    printf("mic-cycle phase=cancel capture_started=%d first_frame=%d partial_events=%d "
           "final_count=%d final_nonempty=%d clean=%d timing_ok=%d terminal_state=%s error=%ld\n",
           cCap, cFirst, cParts, cFinal, cNonempty, cancelClean ? 1 : 0,
           cancelTiming ? 1 : 0, hostStateName(voice.state), (long)voice.lastError);
    fflush(stdout);

    // 3) Three short press/release cycles with immediate re-press while transcribing.
    stateTerminal = 0;
    terminalError = 0;
    releaseMono = -1;
    cap0 = captureStarts;
    first0 = firstBuffers;
    part0 = partialEvents;
    fin0 = finalEvents;
    non0 = finalNonempty;
    int cycles = 3;
    BOOL cycleOK = YES;
    for (int cycle = 0; cycle < cycles; ++cycle) {
        int capBefore = captureStarts;
        int firstBefore = firstBuffers;
        [voice press];
        BOOL started = waitListening() && voice.state == VoiceInputStateListening;
        if (!started) {
            cycleOK = NO;
            break;
        }
        if (captureStarts <= capBefore) cycleOK = NO;
        hostWaitUntil(.35, ^{ return firstBuffers > firstBefore; });
        hostWaitUntil(.10, ^{ return NO; });
        releaseMono = hostMono();
        [voice releasePushToTalk];
        if (cycle + 1 < cycles) hostPump(.03);
    }
    hostWaitUntil(14.0, ^{ return stateTerminal != 0 || finalEvents > fin0; });
    int sCap = captureStarts - cap0, sFirst = firstBuffers - first0;
    int sParts = partialEvents - part0, sFinal = finalEvents - fin0;
    int sNonempty = finalNonempty - non0;
    const char *shortOutcome = "asr_fault";
    if (sFinal > 0 && sNonempty > 0) shortOutcome = "transcript";
    else if (sParts > 0) shortOutcome = "transcript";
    else if (stateTerminal == 2 && terminalError == VoiceInputErrorEmptyTranscript)
        shortOutcome = "no_speech";
    else if (stateTerminal == 2) shortOutcome = "asr_fault";
    else if (stateTerminal == 1 && sFinal > 0 && sNonempty == 0)
        shortOutcome = "no_speech";
    BOOL shortTerminal = stateTerminal != 0 || sFinal > 0;
    BOOL shortTiming = sCap >= cycles && sFirst > 0;
    BOOL shortOK = cycleOK && shortTerminal && shortTiming && !strcmp(shortOutcome, "no_speech");
    printf("mic-cycle phase=short cycles=%d capture_started=%d first_frame=%d "
           "partial_events=%d final_events=%d final_nonempty=%d terminal=%d asr_error=%ld "
           "outcome=%s cycles_ok=%d timing_ok=%d\n",
           cycles, sCap, sFirst, sParts, sFinal, sNonempty, stateTerminal,
           (long)terminalError, shortOutcome, cycleOK ? 1 : 0, shortTiming ? 1 : 0);
    fflush(stdout);
    [voice cancel];
    if (!pttOK || !cancelOK || !shortOK) {
        fprintf(stderr, "FAIL mic-cycle incomplete or unexpected transcript/fault outcome\n");
        return 4;
    }
    puts("PASS mic-cycle counts only (no transcript text printed)");
    return 0;
}

// MARK: - CER normalization (NFKC, lowercase, keep letters+digits, drop whitespace/punctuation/symbols)

static NSArray<NSString *> *hostNormUnits(NSString *text) {
    NSString *normalized = [text ?: @"" precomposedStringWithCompatibilityMapping].lowercaseString;
    NSMutableArray<NSString *> *units = [NSMutableArray array];
    NSCharacterSet *letters = [NSCharacterSet letterCharacterSet];
    NSCharacterSet *digits = [NSCharacterSet decimalDigitCharacterSet];
    [normalized enumerateSubstringsInRange:NSMakeRange(0, normalized.length)
                                   options:NSStringEnumerationByComposedCharacterSequences
                                usingBlock:^(NSString *substring, NSRange range, NSRange enclosing, BOOL *stop) {
        (void)range; (void)enclosing; (void)stop;
        if (!substring.length) return;
        if ([substring rangeOfCharacterFromSet:letters].location != NSNotFound ||
            [substring rangeOfCharacterFromSet:digits].location != NSNotFound)
            [units addObject:substring];
    }];
    return units;
}

static NSUInteger hostEditDistance(NSArray<NSString *> *ref, NSArray<NSString *> *hyp) {
    NSUInteger n = ref.count, m = hyp.count;
    std::vector<NSUInteger> previous(m + 1), current(m + 1);
    for (NSUInteger j = 0; j <= m; ++j) previous[j] = j;
    for (NSUInteger i = 1; i <= n; ++i) {
        current[0] = i;
        for (NSUInteger j = 1; j <= m; ++j) {
            NSUInteger cost = [ref[i - 1] isEqualToString:hyp[j - 1]] ? 0 : 1;
            current[j] = std::min({previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost});
        }
        previous.swap(current);
    }
    return previous[m];
}

// MARK: - Fixed-corpus real Momo to on-device SFSpeech input path

@interface HostPcmCollector : NSObject
@property (nonatomic, readonly) BOOL ended;
@property (nonatomic, readonly) BOOL failed;
@property (nonatomic, readonly) NSUInteger totalFrames;
- (void)appendBuffer:(AVAudioPCMBuffer *)pcm;
- (void)fail;
- (NSArray<AVAudioPCMBuffer *> *)buffers;
@end
@implementation HostPcmCollector {
    NSMutableArray<AVAudioPCMBuffer *> *_buffers;
    NSUInteger _frames;
    BOOL _ended, _failed;
}
- (instancetype)init {
    if ((self = [super init])) _buffers = [NSMutableArray array];
    return self;
}
- (void)appendBuffer:(AVAudioPCMBuffer *)pcm {
    @synchronized (self) {
        if (_ended || _failed) return;
        if (!pcm || !pcm.frameLength) {
            _ended = YES;
            return;
        }
        if (pcm.format.channelCount != 1 || pcm.format.sampleRate != 24000 ||
            !pcm.floatChannelData) {
            _failed = YES;
            return;
        }
        [_buffers addObject:pcm];
        _frames += pcm.frameLength;
    }
}
- (void)fail { @synchronized (self) { _failed = YES; } }
- (BOOL)ended { @synchronized (self) { return _ended; } }
- (BOOL)failed { @synchronized (self) { return _failed; } }
- (NSUInteger)totalFrames { @synchronized (self) { return _frames; } }
- (NSArray<AVAudioPCMBuffer *> *)buffers { @synchronized (self) { return [_buffers copy]; } }
@end

static NSArray<AVAudioPCMBuffer *> *hostSliceForRealtimeFeed(NSArray<AVAudioPCMBuffer *> *buffers) {
    const AVAudioFrameCount framesPerSlice = 480; // 20 ms at 24 kHz
    NSMutableArray<AVAudioPCMBuffer *> *slices = [NSMutableArray array];
    for (AVAudioPCMBuffer *buffer in buffers) {
        if (!buffer.floatChannelData || !buffer.floatChannelData[0]) return nil;
        AVAudioFrameCount offset = 0;
        while (offset < buffer.frameLength) {
            AVAudioFrameCount count = MIN(framesPerSlice, buffer.frameLength - offset);
            AVAudioPCMBuffer *slice = [[AVAudioPCMBuffer alloc] initWithPCMFormat:buffer.format
                                                                   frameCapacity:count];
            if (!slice || !slice.floatChannelData || !slice.floatChannelData[0]) return nil;
            slice.frameLength = count;
            memcpy(slice.floatChannelData[0], buffer.floatChannelData[0] + offset,
                   count * sizeof(float));
            [slices addObject:slice];
            offset += count;
        }
    }
    return slices;
}

static int runMomoASR(BOOL keyFromStdin) {
    if (!hostUsageOK()) {
        fprintf(stderr, "FAIL missing usage descriptions\n");
        return 3;
    }
    VoiceInputController *probe = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
    if (probe.speechAuthorization != SFSpeechRecognizerAuthorizationStatusAuthorized) {
        fprintf(stderr, "FAIL speech authorization required (run --authorize-speech first)\n");
        return 4;
    }
    if (!probe.onDeviceRecognitionSupported) {
        fprintf(stderr, "FAIL on-device speech recognition unavailable\n");
        return 4;
    }
    NSString *key = hostEnvironmentKey(keyFromStdin);
    if (!key.length) {
        hostPrintMissingKey(keyFromStdin);
        return 2;
    }
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    NSArray<NSDictionary *> *phrases = @[
        @{@"name": @"short", @"text": @"妈妈，米，乌，鹅，波。"},
        @{@"name": @"dialogue", @"text": @"今天天气很好，我们一起看看窗外的蓝天和白云吧。你想先去公园散步，还是留在家里读一会儿书呢？"},
        @{@"name": @"mixed", @"text": @"请记录编号 2025，时间下午 3 点 45 分，文件名叫 Voice Loop V2，确认后回复 OK。"}
    ];
    for (NSDictionary *phrase in phrases) {
        NSString *name = phrase[@"name"];
        NSString *reference = phrase[@"text"];
        BailianRealtimeSpeechProvider *provider = hostProviderForText(reference);
        if (!provider) {
            fprintf(stderr, "FAIL momo-asr provider setup\n");
            return 4;
        }
        HostPcmCollector *collector = [HostPcmCollector new];
        double providerStartMono = hostMono();
        [provider startText:reference rate:.5f key:keyData
            emit:^(AVAudioPCMBuffer *pcm) { [collector appendBuffer:pcm]; }
            failure:^{ [collector fail]; }];
        BOOL done = hostWaitUntil(90, ^{ return collector.ended || collector.failed; });
        double providerDoneMono = hostMono();
        if (!done || collector.failed || !collector.ended || !provider.completed ||
            collector.totalFrames == 0 || provider.receivedAudioBytes != collector.totalFrames * 2) {
            fprintf(stderr, "FAIL momo-asr real PCM unavailable case=%s\n", name.UTF8String);
            return 4;
        }
        NSArray<AVAudioPCMBuffer *> *buffers = [collector buffers];
        NSArray<AVAudioPCMBuffer *> *slices = hostSliceForRealtimeFeed(buffers);
        if (slices.count == 0) {
            fprintf(stderr, "FAIL momo-asr feed slicing unavailable case=%s\n", name.UTF8String);
            return 4;
        }
        double pcmSeconds = double(collector.totalFrames) / 24000.0;
        double pcmMs = pcmSeconds * 1000.0;
        VoiceInputController *voice = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
        voice.maximumListeningDuration = std::min(120.0, std::max(30.0, pcmSeconds + 15.0));
        voice.transcriptionTimeout = 15;
        __block double captureMono = -1, firstAppendMono = -1, partialMono = -1;
        __block double finalMono = -1, releaseMono = -1, inputStartMono = -1;
        __block int partialCount = 0;
        __block NSUInteger firstPartialChars = 0;
        __block BOOL finalReceived = NO, stateError = NO;
        __block NSInteger lastError = 0;
        __block NSString *finalText = nil;
        voice.onCaptureStarted = ^{ if (captureMono < 0) captureMono = hostMono(); };
        voice.onFirstCaptureBuffer = ^{ if (firstAppendMono < 0) firstAppendMono = hostMono(); };
        voice.onStateChange = ^(VoiceInputController *controller) {
            if (controller.state == VoiceInputStateError) {
                stateError = YES;
                lastError = controller.lastError;
            }
        };
        voice.onTranscript = ^(NSString *text, BOOL isFinal) {
            if (isFinal) {
                finalReceived = YES;
                finalMono = hostMono();
                finalText = [text copy];
            } else {
                partialCount++;
                if (partialMono < 0) {
                    partialMono = hostMono();
                    firstPartialChars = text.length;
                }
            }
        };
        inputStartMono = hostMono();
        NSError *startError = nil;
        if (![voice startTestInputWithError:&startError]) {
            fprintf(stderr, "FAIL momo-asr test input start case=%s\n", name.UTF8String);
            return 4;
        }
        NSUInteger index = 0, framesSent = 0;
        BOOL released = NO;
        BOOL earlyFinal = NO;
        double deadline = inputStartMono + pcmSeconds + 17.0;
        while (!stateError && hostMono() < deadline) {
            double elapsed = hostMono() - inputStartMono;
            if (!released) {
                while (index < slices.count) {
                    double due = double(framesSent) / 24000.0;
                    if (due > elapsed + .0005) break;
                    if (![voice appendTestInputBuffer:slices[index]]) {
                        stateError = YES;
                        lastError = (NSInteger)VoiceInputErrorCaptureFailed;
                        break;
                    }
                    framesSent += slices[index].frameLength;
                    index++;
                }
                if (!stateError && index >= slices.count &&
                    framesSent == collector.totalFrames && elapsed >= pcmSeconds) {
                    releaseMono = hostMono();
                    [voice releasePushToTalk];
                    released = YES;
                }
            }
            if (finalReceived && (!released || framesSent < collector.totalFrames ||
                                  index < slices.count)) {
                earlyFinal = YES;
                break;
            }
            if (finalReceived || stateError) break;
            hostPump(.002);
        }
        if (earlyFinal) {
            fprintf(stderr, "FAIL momo-asr final before complete input case=%s\n", name.UTF8String);
            [voice cancel];
            return 4;
        }
        if (!released || framesSent != collector.totalFrames || index < slices.count) {
            fprintf(stderr, "FAIL momo-asr incomplete input feed case=%s sent=%lu/%lu\n",
                    name.UTF8String, (unsigned long)framesSent,
                    (unsigned long)collector.totalFrames);
            [voice cancel];
            return 4;
        }
        if (!finalReceived || stateError || !finalText.length) {
            fprintf(stderr, "FAIL momo-asr on-device final unavailable case=%s error=%ld\n",
                    name.UTF8String, (long)lastError);
            [voice cancel];
            return 4;
        }
        NSString *trimmed = [finalText stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (!trimmed.length) {
            fprintf(stderr, "FAIL momo-asr empty final case=%s\n", name.UTF8String);
            [voice cancel];
            return 4;
        }
        NSArray<NSString *> *refUnits = hostNormUnits(reference);
        NSArray<NSString *> *hypUnits = hostNormUnits(finalText);
        NSUInteger edits = hostEditDistance(refUnits, hypUnits);
        double cer = refUnits.count ? double(edits) / double(refUnits.count) : 0;
        double baseMono = firstAppendMono >= 0 ? firstAppendMono : inputStartMono;
        double partialMs = partialMono >= 0 ? (partialMono - baseMono) * 1000.0 : -1;
        double finalMs = (finalMono - baseMono) * 1000.0;
        double releaseToFinalMs = releaseMono >= 0 ? (finalMono - releaseMono) * 1000.0 : -1;
        double e2eMs = (finalMono - inputStartMono) * 1000.0;
        double ttsRequestMs = (providerDoneMono - providerStartMono) * 1000.0;
        double ttsRequestToFinalMs = (finalMono - providerStartMono) * 1000.0;
        printf("momo-asr case=%s pcm_ms=%.1f partial_events=%d partial_first_ms=%.1f "
               "partial_first_chars=%lu final_ms=%.1f release_to_final_ms=%.1f e2e_ms=%.1f "
               "tts_request_ms=%.1f tts_request_to_final_ms=%.1f feed_slice_ms=20.0 "
               "input_frames_sent=%lu/%lu early_final=0 "
               "final_chars=%lu final_units=%lu cer_edits=%lu cer_ref_units=%lu cer=%.4f "
               "cer_norm=NFKC_LOWER_LETTERS_DIGITS\n",
               name.UTF8String, pcmMs, partialCount, partialMs, (unsigned long)firstPartialChars,
               finalMs, releaseToFinalMs, e2eMs, ttsRequestMs, ttsRequestToFinalMs,
               (unsigned long)framesSent, (unsigned long)collector.totalFrames,
               (unsigned long)trimmed.length,
               (unsigned long)hypUnits.count, (unsigned long)edits,
               (unsigned long)refUnits.count, cer);
        fflush(stdout);
        [voice cancel];
    }
    puts("PASS momo-asr fixed corpus 3/3 (on-device, no fallback)");
    return 0;
}

// MARK: - Duplex and physical output modes

@interface HostProviderBox : NSObject <AudioSpeechProvider>
@property (nonatomic, strong, readonly) BailianRealtimeSpeechProvider *inner;
@property (atomic) BOOL failed;
- (instancetype)initWithInner:(BailianRealtimeSpeechProvider *)inner;
@end
@implementation HostProviderBox
- (instancetype)initWithInner:(BailianRealtimeSpeechProvider *)inner {
    if ((self = [super init])) _inner = inner;
    return self;
}
- (NSString *)keychainAccount { return self.inner.keychainAccount; }
- (uint64_t)receivedAudioBytes { return self.inner.receivedAudioBytes; }
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit {
    [self startText:text rate:rate key:key emit:emit failure:^{}];
}
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit
           failure:(void (^)(void))failure {
    __weak HostProviderBox *weak = self;
    [self.inner startText:text rate:rate key:key
        emit:^(AVAudioPCMBuffer *pcm) { if (emit) emit(pcm); }
        failure:^{
            HostProviderBox *strong = weak;
            if (strong) strong.failed = YES;
            if (failure) failure();
        }];
}
- (void)cancel { [self.inner cancel]; }
@end

@interface HostPoseState : NSObject
@property (nonatomic) double lastSeconds;
@property (nonatomic) float lastOpen;
@property (nonatomic) unsigned lastViseme;
@property (nonatomic) BOOL expectingZero;
@property (nonatomic) BOOL zeroSeen;
@property (nonatomic) double zeroMono;
@property (nonatomic) BOOL watchNew;
@property (nonatomic) BOOL newPoseSeen;
@property (nonatomic) double newFirstMono;
@property (nonatomic) double newLastSeconds;
@property (nonatomic) float newLastOpen;
@property (nonatomic) unsigned newLastViseme;
@end
@implementation HostPoseState
@end

static void hostAttachPose(AudioEngine *audio, HostPoseState *state) {
    __weak AudioEngine *weak = audio;
    audio.onPose = ^(double seconds, float value) {
        AudioEngine *engine = weak;
        if (!engine) return;
        double now = hostMono();
        unsigned viseme = engine.viseme;
        state.lastSeconds = seconds;
        state.lastOpen = value;
        state.lastViseme = viseme;
        if (value == 0 && seconds == 0 && viseme == 0) {
            if (state.expectingZero) {
                state.expectingZero = NO;
                state.zeroSeen = YES;
                state.zeroMono = now;
            }
        }
        if (state.watchNew && (seconds > 0 || value > 0)) {
            if (!state.newPoseSeen) {
                state.newPoseSeen = YES;
                state.newFirstMono = now;
            }
            state.newLastSeconds = seconds;
            state.newLastOpen = value;
            state.newLastViseme = viseme;
        }
    };
}

static BOOL hostWaitMomoPlaying(AudioEngine *audio, HostProviderBox *box, HostPoseState *state,
                                double minSeconds, double timeout, double *triggerMono) {
    double deadline = hostMono() + timeout;
    while (hostMono() < deadline) {
        if (box.failed) return NO;
        if (audio.reading && !box.failed && box.inner.receivedAudioBytes > 0 &&
            state.lastSeconds >= minSeconds && state.lastOpen > 0) {
            *triggerMono = hostMono();
            return YES;
        }
        hostPump(.003);
    }
    return NO;
}

static double hostOutputStopBudgetMs(AudioEngine *audio, BOOL speakerMode) {
    AudioOutputHardwareInfo hw = {};
    BOOL ok = speakerMode ? AudioQueryOutputHardware([audio speakerOutputDeviceID], &hw)
                          : AudioQueryDefaultOutputHardware(&hw);
    if (!ok || !hw.available) return 0;
    return hw.coreAudioPathMs + hw.bufferMs + AudioPlaybackFadeSeconds * 1000.0;
}

static int runDuplexSpeaker(BOOL replaceMode, BOOL speakerMode, BOOL silentRender,
                            BOOL keyFromStdin) {
    AudioEngine *audio = [AudioEngine new];
    float hostGain = .35f;
    uint32_t speakerDevice = 0;
    BOOL deviceMuted = NO;
    double deviceVolume = 0;
    NSString *configError = hostConfigureOutput(audio, speakerMode, silentRender,
                                                &hostGain, &speakerDevice, &deviceMuted,
                                                &deviceVolume);
    if (configError) {
        fprintf(stderr, "FAIL %s\n", configError.UTF8String);
        return 4;
    }
    audio.readReplies = YES;
    audio.volume = hostGain;
    NSString *key = hostEnvironmentKey(keyFromStdin);
    if (!key.length) {
        hostPrintMissingKey(keyFromStdin);
        return 2;
    }
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    NSString *longText = @"今天天气很好，我们一起看看窗外的蓝天和白云吧。你想先去公园散步，还是留在家里读一会儿书呢？我觉得两种安排都不错，先喝一杯温水，再慢慢决定就好。";
    NSString *shortText = @"妈妈，米，乌，鹅，波。";
    HostPoseState *state = [HostPoseState new];
    hostAttachPose(audio, state);
    BailianRealtimeSpeechProvider *inner = hostProviderForText(longText);
    if (!inner) { fprintf(stderr, "FAIL duplex provider setup\n"); return 4; }
    HostProviderBox *box = [[HostProviderBox alloc] initWithInner:inner];
    double playbackStart = hostMono();
    [audio readApprovedReply:longText provider:box keychainAccount:box.keychainAccount key:keyData];
    double triggerMono = 0;
    if (!hostWaitMomoPlaying(audio, box, state, .35, 25, &triggerMono)) {
        [audio stopWithResidualBudget];
        double ignored = 0;
        hostWaitAudioDrain(audio, .5, &ignored);
        fprintf(stderr, "FAIL duplex playback trigger not reached\n");
        return 4;
    }
    double triggerProgressMs = state.lastSeconds * 1000.0;
    double triggerElapsedMs = (triggerMono - playbackStart) * 1000.0;
    float triggerOpen = state.lastOpen;
    unsigned triggerViseme = state.lastViseme;
    uint64_t triggerBytes = box.receivedAudioBytes;
    if (!replaceMode) {
        state.expectingZero = YES;
        state.zeroSeen = NO;
        [audio resetSpeakerRenderMetrics];
        double stopStart = hostMono();
        NSTimeInterval residual = [audio stopWithResidualBudget];
        double callMs = (hostMono() - stopStart) * 1000.0;
        double zeroMs = state.zeroSeen ? (state.zeroMono - stopStart) * 1000.0 : -1;
        double drainMs = 0;
        BOOL drainComplete = hostWaitAudioDrain(audio, std::max(residual + .25, .25), &drainMs);
        HostFadeMetrics fade = hostReadFadeMetrics(audio);
        BOOL fadeRendered = hostFadeRendered(fade);
        BOOL silentStill = YES;
        if (silentRender) {
            BOOL mutedNow = NO;
            double volumeNow = 0;
            silentStill = AudioSpeakerOutputSilentUsable(speakerDevice, &mutedNow, &volumeNow) &&
                          [audio speakerOutputDeviceID] == speakerDevice && volumeNow >= 0;
            deviceMuted = mutedNow;
            deviceVolume = volumeNow;
        }
        BOOL stopped = !audio.reading && audio.viseme == 0 && state.lastOpen == 0 &&
                       state.lastViseme == 0 && state.zeroSeen && drainComplete && fadeRendered &&
                       silentStill;
        printf("duplex mode=stop speaker=%d device_id=%u host_gain=%.3f silent_render=%d "
               "device_muted=%d device_volume=%.3f mixer_output_volume=0.000 "
               "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
               "trigger_viseme=%u trigger_bytes=%llu stop_call_ms=%.3f zero_callback_ms=%.3f "
               "residual_budget_ms=%.1f drain_wait_ms=%.1f drain_complete=%d fade_rendered=%d "
               "playback_stopped=%d stop_budget_ms=%.1f acoustic_result=unverified\n",
               speakerMode ? 1 : 0, speakerDevice, hostGain, silentRender ? 1 : 0,
               deviceMuted ? 1 : 0, deviceVolume, triggerProgressMs, triggerElapsedMs,
               triggerOpen, triggerViseme, (unsigned long long)triggerBytes, callMs, zeroMs,
               residual * 1000.0, drainMs, drainComplete ? 1 : 0, fadeRendered ? 1 : 0,
               stopped ? 1 : 0, hostOutputStopBudgetMs(audio, speakerMode));
        fflush(stdout);
        hostPrintFadeSnapshot("stop", fade, hostGain, silentRender, deviceMuted, deviceVolume);
        [audio stop];
        if (!stopped) { fprintf(stderr, "FAIL duplex stop not clean or fade not rendered\n"); return 4; }
        return 0;
    }
    BailianRealtimeSpeechProvider *inner2 = hostProviderForText(shortText);
    if (!inner2) { fprintf(stderr, "FAIL duplex replace provider setup\n"); return 4; }
    HostProviderBox *box2 = [[HostProviderBox alloc] initWithInner:inner2];
    state.expectingZero = YES;
    state.zeroSeen = NO;
    state.watchNew = NO;
    [audio resetSpeakerRenderMetrics];
    NSUInteger revisionBefore = audio.speechRevision;
    double replaceStart = hostMono();
    [audio readApprovedReply:shortText provider:box2 keychainAccount:box2.keychainAccount key:keyData];
    double replaceCallMs = (hostMono() - replaceStart) * 1000.0;
    NSUInteger revisionAfter = audio.speechRevision;
    double oldZeroMs = state.zeroSeen ? (state.zeroMono - replaceStart) * 1000.0 : -1;
    state.watchNew = YES;
    BOOL newOK = hostWaitUntil(20, ^{
        return box2.failed ? YES : (audio.reading && box2.inner.receivedAudioBytes > 0 &&
            state.newPoseSeen && state.newLastSeconds >= .20 && state.newLastOpen > 0);
    });
    if (!newOK || box2.failed || !state.newPoseSeen || revisionAfter != revisionBefore + 2) {
        [audio stopWithResidualBudget];
        double ignored = 0;
        hostWaitAudioDrain(audio, .5, &ignored);
        fprintf(stderr, "FAIL duplex replace new stream trigger not reached\n");
        return 4;
    }
    double newFirstMs = (state.newFirstMono - replaceStart) * 1000.0;
    double newProgressMs = state.newLastSeconds * 1000.0;
    float newOpen = state.newLastOpen;
    unsigned newViseme = state.newLastViseme;
    hostWaitUntil(.5, ^{ return hostFadeRendered(hostReadFadeMetrics(audio)); });
    hostPump(.02);
    HostFadeMetrics oldFade = hostReadFadeMetrics(audio);
    BOOL oldFadeRendered = hostFadeRendered(oldFade);
    state.expectingZero = YES;
    state.zeroSeen = NO;
    double stop2Start = hostMono();
    NSTimeInterval residual2 = [audio stopWithResidualBudget];
    double stop2CallMs = (hostMono() - stop2Start) * 1000.0;
    double zero2Ms = state.zeroSeen ? (state.zeroMono - stop2Start) * 1000.0 : -1;
    double drain2Ms = 0;
    BOOL drain2Complete = hostWaitAudioDrain(audio, std::max(residual2 + .25, .25), &drain2Ms);
    BOOL silentStill = YES;
    if (silentRender) {
        BOOL mutedNow = NO;
        double volumeNow = 0;
        silentStill = AudioSpeakerOutputSilentUsable(speakerDevice, &mutedNow, &volumeNow) &&
                      [audio speakerOutputDeviceID] == speakerDevice && volumeNow >= 0;
        deviceMuted = mutedNow;
        deviceVolume = volumeNow;
    }
    BOOL stopped = !audio.reading && audio.viseme == 0 && state.zeroSeen &&
                   drain2Complete && oldFadeRendered && silentStill;
    printf("duplex mode=replace speaker=%d device_id=%u host_gain=%.3f silent_render=%d "
           "device_muted=%d device_volume=%.3f mixer_output_volume=0.000 "
           "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
           "trigger_viseme=%u trigger_bytes=%llu revision_before=%lu revision_after=%lu "
           "old_zero_callback_ms=%.3f replace_call_ms=%.3f new_first_pose_ms=%.1f "
           "new_progress_ms=%.1f new_open=%.4f new_viseme=%u new_bytes=%llu "
           "stop_call_ms=%.3f zero_callback_ms=%.3f residual_budget_ms=%.1f "
           "drain_wait_ms=%.1f drain_complete=%d old_fade_rendered=%d playback_stopped=%d "
           "stop_budget_ms=%.1f acoustic_result=unverified\n",
           speakerMode ? 1 : 0, speakerDevice, hostGain, silentRender ? 1 : 0,
           deviceMuted ? 1 : 0, deviceVolume, triggerProgressMs, triggerElapsedMs,
           triggerOpen, triggerViseme, (unsigned long long)triggerBytes,
           (unsigned long)revisionBefore, (unsigned long)revisionAfter, oldZeroMs, replaceCallMs,
           newFirstMs, newProgressMs, newOpen, newViseme,
           (unsigned long long)box2.inner.receivedAudioBytes, stop2CallMs, zero2Ms,
           residual2 * 1000.0, drain2Ms, drain2Complete ? 1 : 0, oldFadeRendered ? 1 : 0,
           stopped ? 1 : 0, hostOutputStopBudgetMs(audio, speakerMode));
    fflush(stdout);
    hostPrintFadeSnapshot("replace", oldFade, hostGain, silentRender, deviceMuted, deviceVolume);
    [audio stop];
    if (!stopped) { fprintf(stderr, "FAIL duplex replace stop not clean or fade not rendered\n"); return 4; }
    return 0;
}

static int runDuplex(const char *scenario, double seconds, BOOL speakerMode, BOOL silentRender,
                     BOOL keyFromStdin) {
    if (!strcmp(scenario, "stop"))
        return runDuplexSpeaker(NO, speakerMode, silentRender, keyFromStdin);
    if (!strcmp(scenario, "replace"))
        return runDuplexSpeaker(YES, speakerMode, silentRender, keyFromStdin);
    if (silentRender) {
        fprintf(stderr, "FAIL --silent-render is only allowed with --duplex stop|replace --speaker\n");
        return 2;
    }
    if (strcmp(scenario, "cancel") && strcmp(scenario, "short") && strcmp(scenario, "silence") &&
        strcmp(scenario, "ptt")) {
        fprintf(stderr, "FAIL unknown duplex scenario\n");
        return 2;
    }
    AudioEngine *audio = [AudioEngine new];
    float hostGain = .35f;
    uint32_t speakerDevice = 0;
    NSString *configError = hostConfigureOutput(audio, speakerMode, NO,
                                                &hostGain, &speakerDevice, nullptr, nullptr);
    if (configError) {
        fprintf(stderr, "FAIL %s\n", configError.UTF8String);
        return 4;
    }
    audio.readReplies = YES;
    audio.volume = hostGain;
    if (!hostUsageOK()) {
        fprintf(stderr, "FAIL missing usage descriptions\n");
        return 3;
    }
    VoiceInputController *check = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
    if (check.microphoneAuthorization != AVAuthorizationStatusAuthorized ||
        check.speechAuthorization != SFSpeechRecognizerAuthorizationStatusAuthorized) {
        fprintf(stderr, "FAIL duplex requires already-authorized microphone and speech\n");
        return 4;
    }
    if (!check.onDeviceRecognitionSupported) {
        fprintf(stderr, "FAIL on-device speech recognition unavailable\n");
        return 4;
    }
    NSString *key = hostEnvironmentKey(keyFromStdin);
    if (!key.length) {
        hostPrintMissingKey(keyFromStdin);
        return 2;
    }
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    BOOL isPTT = !strcmp(scenario, "ptt");
    BOOL isCancel = !strcmp(scenario, "cancel");
    BOOL isSilence = !strcmp(scenario, "silence");
    if (seconds <= 0) seconds = isPTT ? 2.0 : isSilence ? 1.5 : .4;
    seconds = std::clamp(seconds, .08, 15.0);
    NSString *longText = @"今天天气很好，我们一起看看窗外的蓝天和白云吧。你想先去公园散步，还是留在家里读一会儿书呢？我觉得两种安排都不错，先喝一杯温水，再慢慢决定就好。";
    HostPoseState *pose = [HostPoseState new];
    hostAttachPose(audio, pose);
    BailianRealtimeSpeechProvider *inner = hostProviderForText(longText);
    if (!inner) { fprintf(stderr, "FAIL duplex provider setup\n"); return 4; }
    HostProviderBox *box = [[HostProviderBox alloc] initWithInner:inner];
    double playbackStart = hostMono();
    [audio readApprovedReply:longText provider:box keychainAccount:box.keychainAccount key:keyData];
    double triggerMono = 0;
    if (!hostWaitMomoPlaying(audio, box, pose, .35, 25, &triggerMono)) {
        [audio stopWithResidualBudget];
        double ignored = 0;
        hostWaitAudioDrain(audio, .5, &ignored);
        fprintf(stderr, "FAIL duplex playback trigger not reached\n");
        return 4;
    }
    double triggerProgressMs = pose.lastSeconds * 1000.0;
    double triggerElapsedMs = (triggerMono - playbackStart) * 1000.0;
    float triggerOpen = pose.lastOpen;
    unsigned triggerViseme = pose.lastViseme;
    uint64_t triggerBytes = box.receivedAudioBytes;

    VoiceInputController *voice = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
    voice.audioEngine = audio;
    voice.maximumListeningDuration = std::min(120.0, std::max(30.0, seconds + 15.0));
    voice.transcriptionTimeout = 12;
    __block double captureMono = -1, firstBufferMono = -1, listeningMono = -1;
    __block double releaseMono = -1, finalMono = -1, stateErrorMono = -1;
    __block int partials = 0, captures = 0, finalCallbacks = 0;
    __block int stateTerminal = 0; // 1 idle, 2 error
    __block NSInteger terminalError = 0;
    __block NSUInteger finalChars = 0;
    __block BOOL finalReceived = NO;
    __block double firstPartialMono = -1;
    voice.onCaptureStarted = ^{
        captures++;
        if (captureMono < 0) captureMono = hostMono();
    };
    voice.onFirstCaptureBuffer = ^{ if (firstBufferMono < 0) firstBufferMono = hostMono(); };
    voice.onStateChange = ^(VoiceInputController *controller) {
        if (controller.state == VoiceInputStateListening && listeningMono < 0)
            listeningMono = hostMono();
        if (controller.state == VoiceInputStateIdle && releaseMono >= 0) {
            stateTerminal = 1;
        } else if (controller.state == VoiceInputStateError) {
            stateTerminal = 2;
            terminalError = controller.lastError;
            if (stateErrorMono < 0) stateErrorMono = hostMono();
        }
    };
    voice.onTranscript = ^(NSString *text, BOOL isFinal) {
        if (isFinal) {
            finalCallbacks++;
            finalReceived = YES;
            finalMono = hostMono();
            finalChars = text.length;
        } else {
            partials++;
            if (firstPartialMono < 0) firstPartialMono = hostMono();
        }
    };
    pose.expectingZero = YES;
    pose.zeroSeen = NO;
    [audio resetSpeakerRenderMetrics];
    double pressMono = hostMono();
    [voice press];
    BOOL open = hostWaitUntil(3.0, ^{
        return voice.state == VoiceInputStateListening || voice.state == VoiceInputStateError;
    });
    if (!open || voice.state == VoiceInputStateError) {
        [audio stopWithResidualBudget];
        double ignored = 0;
        hostWaitAudioDrain(audio, .5, &ignored);
        [voice cancel];
        fprintf(stderr, "FAIL duplex capture open error=%ld\n", (long)voice.lastError);
        return 4;
    }
    double zeroCallbackMs = pose.zeroSeen ? (pose.zeroMono - pressMono) * 1000.0 : -1;
    BOOL playbackStopped = !audio.reading && audio.viseme == 0 && pose.zeroSeen &&
                           pose.lastOpen == 0 && pose.lastViseme == 0;
    if (!playbackStopped) {
        [voice cancel];
        [audio stopWithResidualBudget];
        double ignored = 0;
        hostWaitAudioDrain(audio, .5, &ignored);
        fprintf(stderr, "FAIL duplex playback not stopped by press\n");
        return 4;
    }
    auto drainAndMetrics = ^(double *drainMsOut, BOOL *drainCompleteOut, HostFadeMetrics *fadeOut) {
        double drainMs = 0;
        BOOL drainComplete = hostWaitAudioDrain(audio, .6, &drainMs);
        if (drainMsOut) *drainMsOut = drainMs;
        if (drainCompleteOut) *drainCompleteOut = drainComplete;
        if (fadeOut) *fadeOut = hostReadFadeMetrics(audio);
    };
    if (isPTT) {
        hostWaitUntil(seconds, ^{ return NO; });
        if (firstBufferMono < 0) hostWaitUntil(.5, ^{ return firstBufferMono >= 0; });
        releaseMono = hostMono();
        [voice releasePushToTalk];
        hostWaitUntil(14.0, ^{ return finalReceived || (stateTerminal != 0); });
        BOOL timing = captureMono >= 0 && firstBufferMono >= 0 && listeningMono >= 0;
        BOOL finalOK = finalReceived && finalChars > 0 && stateTerminal != 2;
        double drainMs = 0;
        BOOL drainComplete = NO;
        HostFadeMetrics fade = {};
        drainAndMetrics(&drainMs, &drainComplete, &fade);
        BOOL fadeRendered = hostFadeRendered(fade);
        double releaseToFinal = finalMono - releaseMono;
        printf("duplex mode=ptt speaker=%d device_id=%u host_gain=%.3f "
               "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
               "trigger_viseme=%u trigger_bytes=%llu mic_open_ms=%.1f state_listening_ms=%.1f "
               "first_frame_ms=%.1f zero_callback_ms=%.3f playback_stopped=%d hold_ms=%.1f "
               "partials=%d partial_first_ms=%.1f final_count=%d release_to_final_ms=%.1f "
               "final_chars=%lu timing_ok=%d drain_complete=%d drain_wait_ms=%.1f "
               "fade_rendered=%d\n",
               speakerMode ? 1 : 0, speakerDevice, hostGain, triggerProgressMs, triggerElapsedMs,
               triggerOpen, triggerViseme, (unsigned long long)triggerBytes,
               captureMono >= 0 ? (captureMono - pressMono) * 1000.0 : -1,
               listeningMono >= 0 ? (listeningMono - pressMono) * 1000.0 : -1,
               firstBufferMono >= 0 ? (firstBufferMono - pressMono) * 1000.0 : -1,
               zeroCallbackMs, playbackStopped ? 1 : 0, (releaseMono - pressMono) * 1000.0,
               partials, firstPartialMono >= 0 ? (firstPartialMono - pressMono) * 1000.0 : -1,
               finalCallbacks, releaseToFinal * 1000.0, (unsigned long)finalChars,
               timing ? 1 : 0, drainComplete ? 1 : 0, drainMs, fadeRendered ? 1 : 0);
        fflush(stdout);
        hostPrintFadeSnapshot("ptt", fade, hostGain, NO, NO, 0);
        [voice cancel];
        if (!timing || !finalOK || !drainComplete || !fadeRendered) {
            fprintf(stderr, "FAIL duplex ptt incomplete\n");
            return 4;
        }
        return 0;
    }
    if (isCancel || isSilence) {
        hostWaitUntil(std::max(seconds, .25), ^{ return NO; });
        if (firstBufferMono < 0) hostWaitUntil(.5, ^{ return firstBufferMono >= 0; });
        if (isCancel) {
            releaseMono = hostMono();
            [voice cancel];
            BOOL clean = voice.state == VoiceInputStateIdle && !voice.isCapturing &&
                         finalCallbacks == 0;
            BOOL timing = captureMono >= 0 && firstBufferMono >= 0 && listeningMono >= 0;
            double drainMs = 0;
            BOOL drainComplete = NO;
            HostFadeMetrics fade = {};
            drainAndMetrics(&drainMs, &drainComplete, &fade);
            BOOL fadeRendered = hostFadeRendered(fade);
            printf("duplex mode=cancel speaker=%d device_id=%u host_gain=%.3f "
                   "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
                   "trigger_viseme=%u trigger_bytes=%llu mic_open_ms=%.1f state_listening_ms=%.1f "
                   "first_frame_ms=%.1f zero_callback_ms=%.3f playback_stopped=%d cancel_ms=%.1f "
                   "final_count=%d final_received=%d partials=%d terminal_state=%s error=%ld "
                   "timing_ok=%d clean=%d drain_complete=%d drain_wait_ms=%.1f fade_rendered=%d\n",
                   speakerMode ? 1 : 0, speakerDevice, hostGain, triggerProgressMs,
                   triggerElapsedMs, triggerOpen, triggerViseme,
                   (unsigned long long)triggerBytes,
                   captureMono >= 0 ? (captureMono - pressMono) * 1000.0 : -1,
                   listeningMono >= 0 ? (listeningMono - pressMono) * 1000.0 : -1,
                   firstBufferMono >= 0 ? (firstBufferMono - pressMono) * 1000.0 : -1,
                   zeroCallbackMs, playbackStopped ? 1 : 0, (releaseMono - pressMono) * 1000.0,
                   finalCallbacks, finalReceived ? 1 : 0, partials, hostStateName(voice.state),
                   (long)voice.lastError, timing ? 1 : 0, clean ? 1 : 0,
                   drainComplete ? 1 : 0, drainMs, fadeRendered ? 1 : 0);
            fflush(stdout);
            hostPrintFadeSnapshot("cancel", fade, hostGain, NO, NO, 0);
            [audio stop];
            if (!clean || !timing || !drainComplete || !fadeRendered) {
                fprintf(stderr, "FAIL duplex cancel incomplete\n");
                return 4;
            }
            return 0;
        }
        releaseMono = hostMono();
        [voice releasePushToTalk];
        hostWaitUntil(14.0, ^{ return stateTerminal != 0; });
        BOOL terminal = stateTerminal != 0;
        const char *outcome = "asr_fault";
        if (finalReceived && finalChars > 0) outcome = "residual_transcript";
        else if (partials > 0) outcome = "residual_transcript";
        else if (stateTerminal == 2 && terminalError == VoiceInputErrorEmptyTranscript)
            outcome = "no_speech";
        else if (stateTerminal == 1 && finalReceived && finalChars == 0)
            outcome = "no_speech";
        else outcome = "asr_fault";
        BOOL residualMisrecognized = (finalReceived && finalChars > 0) || partials > 0;
        BOOL timing = captureMono >= 0 && firstBufferMono >= 0 && listeningMono >= 0;
        double drainMs = 0;
        BOOL drainComplete = NO;
        HostFadeMetrics fade = {};
        drainAndMetrics(&drainMs, &drainComplete, &fade);
        BOOL fadeRendered = hostFadeRendered(fade);
        double releaseToFinal = finalMono >= 0 ? (finalMono - releaseMono) * 1000.0 : -1;
        BOOL pass = terminal && timing && drainComplete && fadeRendered &&
                    !strcmp(outcome, "no_speech") && !residualMisrecognized;
        printf("duplex mode=silence speaker=%d device_id=%u host_gain=%.3f "
               "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
               "trigger_viseme=%u trigger_bytes=%llu mic_open_ms=%.1f state_listening_ms=%.1f "
               "first_frame_ms=%.1f zero_callback_ms=%.3f playback_stopped=%d hold_ms=%.1f "
               "partials=%d partial_first_ms=%.1f release_to_final_ms=%.1f final_received=%d final_chars=%lu "
               "final_callbacks=%d silence_outcome=%s residual_misrecognized=%d terminal=%d "
               "asr_error=%ld timing_ok=%d drain_complete=%d drain_wait_ms=%.1f "
               "fade_rendered=%d pass=%d\n",
               speakerMode ? 1 : 0, speakerDevice, hostGain, triggerProgressMs,
               triggerElapsedMs, triggerOpen, triggerViseme, (unsigned long long)triggerBytes,
               captureMono >= 0 ? (captureMono - pressMono) * 1000.0 : -1,
               listeningMono >= 0 ? (listeningMono - pressMono) * 1000.0 : -1,
               firstBufferMono >= 0 ? (firstBufferMono - pressMono) * 1000.0 : -1,
               zeroCallbackMs, playbackStopped ? 1 : 0, (releaseMono - pressMono) * 1000.0,
               partials, firstPartialMono >= 0 ? (firstPartialMono - pressMono) * 1000.0 : -1,
               releaseToFinal, finalReceived ? 1 : 0, (unsigned long)finalChars, finalCallbacks, outcome,
               residualMisrecognized ? 1 : 0, terminal ? 1 : 0, (long)terminalError,
               timing ? 1 : 0, drainComplete ? 1 : 0, drainMs, fadeRendered ? 1 : 0,
               pass ? 1 : 0);
        fflush(stdout);
        hostPrintFadeSnapshot("silence", fade, hostGain, NO, NO, 0);
        [voice cancel];
        [audio stop];
        if (!pass) {
            fprintf(stderr, "FAIL duplex silence outcome=%s error=%ld\n", outcome,
                    (long)terminalError);
            return 4;
        }
        return 0;
    }
    // short: continuous short presses with immediate re-press while transcribing.
    int cycles = 3;
    BOOL cycleOK = YES;
    for (int cycle = 0; cycle < cycles; ++cycle) {
        if (cycle > 0) {
            [voice press];
            BOOL started = hostWaitUntil(3.0, ^{
                return voice.state == VoiceInputStateListening || voice.state == VoiceInputStateError;
            });
            if (!started || voice.state == VoiceInputStateError) cycleOK = NO;
        }
        BOOL started = hostWaitUntil(3.0, ^{
            return voice.state == VoiceInputStateListening || voice.state == VoiceInputStateError;
        });
        if (!started || voice.state == VoiceInputStateError) {
            cycleOK = NO;
            break;
        }
        hostWaitUntil(.10, ^{ return NO; });
        releaseMono = hostMono();
        [voice releasePushToTalk];
        hostPump(.03);
    }
    hostWaitUntil(14.0, ^{ return stateTerminal != 0 || finalReceived; });
    BOOL terminal = (stateTerminal != 0 || finalReceived);
    BOOL timing = captureMono >= 0 && firstBufferMono >= 0 && listeningMono >= 0;
    double drainMs = 0;
    BOOL drainComplete = NO;
    HostFadeMetrics fade = {};
    drainAndMetrics(&drainMs, &drainComplete, &fade);
    BOOL fadeRendered = hostFadeRendered(fade);
    printf("duplex mode=short speaker=%d device_id=%u host_gain=%.3f "
           "trigger_progress_ms=%.1f trigger_elapsed_ms=%.1f trigger_open=%.4f "
           "trigger_viseme=%u trigger_bytes=%llu mic_open_ms=%.1f state_listening_ms=%.1f "
           "first_frame_ms=%.1f zero_callback_ms=%.3f playback_stopped=%d cycles=%d "
           "capture_starts=%d partials=%d final_callbacks=%d final_received=%d final_chars=%lu "
           "terminal=%d asr_error=%ld timing_ok=%d cycles_ok=%d drain_complete=%d "
           "drain_wait_ms=%.1f fade_rendered=%d\n",
           speakerMode ? 1 : 0, speakerDevice, hostGain, triggerProgressMs, triggerElapsedMs,
           triggerOpen, triggerViseme, (unsigned long long)triggerBytes,
           captureMono >= 0 ? (captureMono - pressMono) * 1000.0 : -1,
           listeningMono >= 0 ? (listeningMono - pressMono) * 1000.0 : -1,
           firstBufferMono >= 0 ? (firstBufferMono - pressMono) * 1000.0 : -1,
           zeroCallbackMs, playbackStopped ? 1 : 0, cycles, captures, partials, finalCallbacks,
           finalReceived ? 1 : 0, (unsigned long)finalChars, terminal ? 1 : 0,
           (long)terminalError, timing ? 1 : 0, cycleOK ? 1 : 0, drainComplete ? 1 : 0,
           drainMs, fadeRendered ? 1 : 0);
    fflush(stdout);
    hostPrintFadeSnapshot("short", fade, hostGain, NO, NO, 0);
    [voice cancel];
    [audio stop];
    if (!cycleOK || captures < cycles || !terminal || !timing || !drainComplete || !fadeRendered) {
        fprintf(stderr, "FAIL duplex short cycles incomplete\n");
        return 4;
    }
    return 0;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        int mode = 0; // 0 selftest, 1 status, 2 listen, 3 authorizeSpeech, 4 momoASR, 5 hardware, 6 duplex, 7 mic-cycle
        double seconds = 4;
        const char *duplex = "ptt";
        BOOL speakerMode = NO;
        BOOL silentRender = NO;
        BOOL keyFromStdin = NO;
        for (int i = 1; i < argc; ++i) {
            NSString *argument = @(argv[i]);
            if ([argument isEqual:@"--listen"] || [argument isEqual:@"--mic"]) {
                mode = 2;
                if (i + 1 < argc && argv[i + 1][0] != '-') seconds = atof(argv[++i]);
            } else if ([argument isEqual:@"--status"]) {
                mode = 1;
            } else if ([argument isEqual:@"--selftest"]) {
                mode = 0;
            } else if ([argument isEqual:@"--authorize-speech"]) {
                mode = 3;
            } else if ([argument isEqual:@"--momo-asr"]) {
                mode = 4;
            } else if ([argument isEqual:@"--hardware"]) {
                mode = 5;
            } else if ([argument isEqual:@"--speaker"]) {
                speakerMode = YES;
            } else if ([argument isEqual:@"--silent-render"]) {
                silentRender = YES;
            } else if ([argument isEqual:@"--key-stdin"]) {
                keyFromStdin = YES;
            } else if ([argument isEqual:@"--mic-cycle"]) {
                mode = 7;
                seconds = 0;
                if (i + 1 < argc && argv[i + 1][0] != '-' &&
                    (strtod(argv[i + 1], nullptr) > 0 || !strcmp(argv[i + 1], "0")))
                    seconds = atof(argv[++i]);
            } else if ([argument isEqual:@"--duplex"]) {
                mode = 6; seconds = 0;
                if (i + 1 < argc && argv[i + 1][0] != '-') duplex = argv[++i];
                if (i + 1 < argc && argv[i + 1][0] != '-' &&
                    (strtod(argv[i + 1], nullptr) > 0 || !strcmp(argv[i + 1], "0")))
                    seconds = atof(argv[++i]);
            } else {
                fprintf(stderr, "usage: VoiceHost [--selftest|--status|--listen [s]|--authorize-speech|"
                        "--momo-asr [--key-stdin]|--hardware [--speaker]|"
                        "--mic-cycle [s]|"
                        "--duplex <ptt|cancel|short|silence|stop|replace> [s] "
                        "[--speaker [--silent-render (stop|replace only)]] [--key-stdin]]\n");
                return 2;
            }
        }
        if (speakerMode && mode != 5 && mode != 6) {
            fprintf(stderr, "FAIL --speaker is only valid with --hardware or --duplex\n");
            return 2;
        }
        if (silentRender && !(mode == 6 && speakerMode &&
            (!strcmp(duplex, "stop") || !strcmp(duplex, "replace")))) {
            fprintf(stderr, "FAIL --silent-render is only valid with --duplex stop|replace --speaker\n");
            return 2;
        }
        if (keyFromStdin && !(mode == 4 || mode == 6)) {
            fprintf(stderr, "FAIL --key-stdin is only valid with --momo-asr or --duplex\n");
            return 2;
        }
        if (mode == 7) return runMicCycle(seconds);
        if (mode == 5) return runHardware(speakerMode);
        if (mode == 3) return runAuthorizeSpeech();
        if (mode == 4) return runMomoASR(keyFromStdin);
        if (mode == 6) return runDuplex(duplex, seconds, speakerMode, silentRender, keyFromStdin);
        NSDictionary *info = NSBundle.mainBundle.infoDictionary;
        NSString *microphone = info[@"NSMicrophoneUsageDescription"];
        NSString *speech = info[@"NSSpeechRecognitionUsageDescription"];
        BOOL usage = [microphone isKindOfClass:NSString.class] && microphone.length > 0 &&
                     [speech isKindOfClass:NSString.class] && speech.length > 0;
        if (mode == 0) {
            printf("bundle=%s usage=%d\n",
                   (NSBundle.mainBundle.bundleIdentifier ?: @"none").UTF8String, usage);
            if (!usage) {
                fprintf(stderr, "FAIL missing microphone/speech usage descriptions in Info.plist\n");
                return 3;
            }
            VoiceInputController *controller = [VoiceInputController new];
            printf("selftest state=%ld locale=%s\n",
                   (long)controller.state, controller.localeIdentifier.UTF8String);
            puts("PASS voice host selftest (no microphone requested)");
            return 0;
        }
        if (!usage) {
            fprintf(stderr, "FAIL missing microphone/speech usage descriptions in Info.plist\n");
            return 3;
        }
        VoiceInputController *controller = [[VoiceInputController alloc] initWithLocaleIdentifier:@"zh-CN"];
        AudioEngine *audio = [AudioEngine new];
        controller.audioEngine = audio;
        if (mode == 1) {
            printState(controller);
            return 0;
        }
        if (seconds < 1) seconds = 1;
        if (seconds > 25) seconds = 25;
        __block BOOL done = NO;
        __block int code = 0;
        __block NSUInteger lastChars = 0;
        controller.onStateChange = ^(VoiceInputController *item) {
            printState(item);
            if (item.state == VoiceInputStateIdle || item.state == VoiceInputStateError) {
                if (item.state == VoiceInputStateError) code = 4;
                done = YES;
            }
        };
        controller.onTranscript = ^(NSString *text, BOOL isFinal) {
            lastChars = text.length;
            printf("transcript final=%d chars=%lu\n", isFinal, (unsigned long)lastChars);
            fflush(stdout);
        };
        printf("manual push-to-talk for %.1f s; starting permission/capture\n", seconds);
        [controller press];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(seconds * NSEC_PER_SEC)),
                       dispatch_get_main_queue(), ^{
            if (!done) [controller releasePushToTalk];
        });
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:seconds + 15];
        while (!done && deadline.timeIntervalSinceNow > 0)
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.02]];
        if (!done) {
            fprintf(stderr, "FAIL voice host timed out\n");
            [controller cancel];
            return 5;
        }
        return code;
    }
}
