// Explicit opt-in real-cloud probe. Never built into the product and never
// run by automated tests. The key is read only from the process environment
// variable dashscope_api_key, is never written to disk/log/argv, and only the
// fixed official Bailian endpoint and fixed public phrases are used.
#import "Audio.mm"
#include "OfflinePlayback.inc"
#import "VoiceProvider.h"
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <unistd.h>
#include <vector>
#include "../../avatar-studio/adapters/metal/Renderer.hpp"

#ifndef AETHERIA_AUDIT_SHADER
#define AETHERIA_AUDIT_SHADER "../../avatar-studio/adapters/metal/Audit.metal"
#endif

static double probeMono(void) {
    static double scale = 0;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        mach_timebase_info_data_t info = {};
        mach_timebase_info(&info);
        scale = double(info.numer) / double(info.denom) / 1e9;
    });
    return double(mach_absolute_time()) * scale;
}

static NSString *const kShortText = @"妈妈，米，乌，鹅，波。";
static NSString *const kDialogueText =
    @"今天天气很好，我们一起看看窗外的蓝天和白云吧。你想先去公园散步，还是留在家里读一会儿书呢？我觉得两种安排都不错，先喝一杯温水，再慢慢决定就好。";
static NSString *const kPunctText = @"你好，今天天气很好。我们……先停一下，再继续。第一句；然后，最后一句。";
static NSString *const kLongText =
    @"今天天气很好，我们一起看看窗外的蓝天和白云吧。你想先去公园散步，还是留在家里读一会儿书呢？我觉得两种安排都不错，先喝一杯温水，再慢慢决定就好。不管选择哪一种，我们都可以开开心心地过好今天。";
static NSString *const kIVowelText = @"衣衣，一一，米粒，细雨，依依。";

enum CaseKind { KindNormal, KindStop, KindReplace, KindFallbackCut, KindFallbackTimeout };
static const char *kCaseNames[] = {
    "short", "i-vowels", "dialogue", "punct", "stop", "replace", "fallback-cut",
    "fallback-timeout", nullptr
};
static CaseKind caseKindFor(const char *name) {
    if (!strcmp(name, "stop")) return KindStop;
    if (!strcmp(name, "replace")) return KindReplace;
    if (!strcmp(name, "fallback-cut")) return KindFallbackCut;
    if (!strcmp(name, "fallback-timeout")) return KindFallbackTimeout;
    return KindNormal;
}
static NSString *caseTextFor(const char *name) {
    if (!strcmp(name, "short")) return kShortText;
    if (!strcmp(name, "i-vowels")) return kIVowelText;
    if (!strcmp(name, "punct")) return kPunctText;
    if (!strcmp(name, "dialogue")) return kDialogueText;
    return kLongText;
}
static bool caseNameExists(const std::string &name) {
    for (size_t i = 0; kCaseNames[i]; ++i)
        if (name == kCaseNames[i]) return true;
    return false;
}

struct ProbeEventRec {
    double t = 0;
    std::string name, status;
    uint64_t bytes = 0, frames = 0;
};
struct TimelineRec {
    double t = 0, csvTime = 0;
    float open = 0;
    unsigned viseme = 0;
    bool narrating = false;
    uint64_t revision = 0;
};
struct RenderRec { double t = 0, hz = 0; uint64_t played = 0; std::vector<float> samples; };

struct StreamProbe {
    std::mutex lock;
    std::shared_ptr<Clock> clock;
    double requestMono = -1, wsOpenMono = -1, firstDeltaMono = -1, firstPcmMono = -1;
    double lastDeltaMono = -1, audioDoneMono = -1, responseDoneMono = -1;
    double sessionFinishedMono = -1, completedMono = -1, failedMono = -1, cancelledMono = -1;
    double mainEndMono = -1, closedMono = -1, fallbackMono = -1;
    bool responseDoneSeen = false, sessionFinishedSeen = false;
    bool completedSeen = false, failedSeen = false, cancelledSeen = false;
    bool fallbackSeen = false, closedSeen = false;
    std::string responseDoneStatus;
    uint64_t fallbackPlayed = 0, fallbackDiscarded = 0, fallbackSkip = 0;
    double fallbackHz = 0;
    std::vector<ProbeEventRec> events;
    std::vector<uint64_t> deltaBytes;
    std::vector<double> deltaTimes;
    uint64_t pcmFrames = 0, pcmClipped = 0, pcmTrailing = 0;
    double pcmPeak = 0, pcmSumSq = 0;
    std::vector<TimelineRec> timeline;
    uint64_t poses = 0, voiced = 0, silent = 0;
    double peakOpen = 0, lastTimelineSeconds = 0;
    float lastOpen = 0;
    unsigned lastViseme = 0, shapeMask = 0;
    std::map<unsigned, uint64_t> visemeCounts;
    std::vector<RenderRec> rendered;

    void attachClock(const std::shared_ptr<Clock> &value) {
        std::lock_guard<std::mutex> guard(lock);
        clock = value;
    }
    void observe(const char *event, const char *status, uint64_t bytes, uint64_t frames) {
        if (!event) event = "unknown_event";
        double t = probeMono();
        std::lock_guard<std::mutex> guard(lock);
        ProbeEventRec rec;
        rec.t = t;
        rec.name = event;
        rec.status = status ? status : "";
        rec.bytes = bytes;
        rec.frames = frames;
        events.push_back(rec);
        if (!strcmp(event, "request")) requestMono = t;
        else if (!strcmp(event, "ws_open")) wsOpenMono = t;
        else if (!strcmp(event, "response.audio.delta")) {
            if (firstDeltaMono < 0) firstDeltaMono = t;
            if (bytes > 0 && firstPcmMono < 0) firstPcmMono = t;
            lastDeltaMono = t;
            deltaBytes.push_back(bytes);
            deltaTimes.push_back(t);
        } else if (!strcmp(event, "response.audio.done")) audioDoneMono = t;
        else if (!strcmp(event, "response.done")) {
            responseDoneSeen = true;
            responseDoneMono = t;
            responseDoneStatus = rec.status;
        } else if (!strcmp(event, "session.finished")) {
            sessionFinishedSeen = true;
            sessionFinishedMono = t;
        } else if (!strcmp(event, "completed")) {
            completedSeen = true;
            completedMono = t;
        } else if (!strcmp(event, "failed")) {
            failedSeen = true;
            failedMono = t;
        } else if (!strcmp(event, "cancelled")) {
            cancelledSeen = true;
            cancelledMono = t;
        }
    }
    void recordPCM(uint64_t frames, double peak, double rms, uint64_t clipped, uint64_t trailing) {
        std::lock_guard<std::mutex> guard(lock);
        pcmFrames += frames;
        pcmPeak = std::max(pcmPeak, peak);
        pcmSumSq += rms * rms * double(frames);
        pcmClipped += clipped;
        if (peak == 0) pcmTrailing += frames;
        else pcmTrailing = trailing;
    }
    void recordPose(double mono, double seconds, float open, unsigned viseme,
                    bool narrating, uint64_t revision) {
        std::lock_guard<std::mutex> guard(lock);
        TimelineRec rec;
        rec.t = mono;
        rec.csvTime = seconds;
        if (open == 0 && seconds == 0 && lastTimelineSeconds > 0) rec.csvTime = lastTimelineSeconds;
        rec.open = open;
        rec.viseme = viseme;
        rec.narrating = narrating;
        rec.revision = revision;
        timeline.push_back(rec);
        poses++;
        if (open > 0) voiced++;
        else silent++;
        peakOpen = std::max(peakOpen, double(open));
        lastOpen = open;
        lastViseme = viseme;
        shapeMask |= 1u << (viseme & 31u);
        visemeCounts[viseme]++;
        if (seconds > 0) lastTimelineSeconds = seconds;
    }
    void recordRendered(const float *samples, unsigned frames, double hz) {
        if (!samples || !frames) return;
        RenderRec rec;
        rec.t = probeMono();
        rec.hz = hz;
        rec.samples.assign(samples, samples + frames);
        std::lock_guard<std::mutex> guard(lock);
        rec.played = clock ? clock->playedFrames() : 0;
        rendered.push_back(std::move(rec));
    }
    void recordFallback(uint64_t played, uint64_t discarded, uint64_t skip, double hz) {
        double t = probeMono();
        std::lock_guard<std::mutex> guard(lock);
        fallbackSeen = true;
        fallbackMono = t;
        fallbackPlayed = played;
        fallbackDiscarded = discarded;
        fallbackSkip = skip;
        fallbackHz = hz;
    }
    void recordClosed(void) {
        double t = probeMono();
        std::lock_guard<std::mutex> guard(lock);
        closedSeen = true;
        closedMono = t;
    }
    void markMainEnd(void) {
        double t = probeMono();
        std::lock_guard<std::mutex> guard(lock);
        if (mainEndMono < 0) mainEndMono = t;
    }
    bool hasFailed(void) { std::lock_guard<std::mutex> g(lock); return failedSeen; }
    bool hasFallback(void) { std::lock_guard<std::mutex> g(lock); return fallbackSeen; }
    bool hasClosed(void) { std::lock_guard<std::mutex> g(lock); return closedSeen; }
    bool hasResponseDone(void) { std::lock_guard<std::mutex> g(lock); return responseDoneSeen; }
    size_t timelineCount(void) { std::lock_guard<std::mutex> g(lock); return timeline.size(); }
    uint64_t voicedCount(void) { std::lock_guard<std::mutex> g(lock); return voiced; }
    double currentOpen(void) {
        std::lock_guard<std::mutex> g(lock);
        return timeline.empty() ? 0.0 : double(timeline.back().open);
    }
    double currentViseme(void) {
        std::lock_guard<std::mutex> g(lock);
        return timeline.empty() ? 0.0 : double(timeline.back().viseme);
    }
    uint64_t deltaCount(void) { std::lock_guard<std::mutex> g(lock); return deltaBytes.size(); }
    double lastPoseTime(void) {
        std::lock_guard<std::mutex> g(lock);
        return timeline.empty() ? -1.0 : timeline.back().t;
    }
    bool lastPoseZero(void) {
        std::lock_guard<std::mutex> g(lock);
        return !timeline.empty() && timeline.back().open == 0 && timeline.back().viseme == 0;
    }
    bool hasVoicedSince(double t) {
        std::lock_guard<std::mutex> g(lock);
        for (const auto &rec : timeline)
            if (rec.t >= t && rec.open > 0) return true;
        return false;
    }
    double firstEventAfter(const char *name, double after) {
        std::lock_guard<std::mutex> g(lock);
        for (const auto &rec : events)
            if (rec.name == name && rec.t >= after - 1e-6) return rec.t;
        return -1;
    }
    double closedTime(void) { std::lock_guard<std::mutex> g(lock); return closedSeen ? closedMono : -1; }
    double failedTime(void) { std::lock_guard<std::mutex> g(lock); return failedSeen ? failedMono : -1; }
    double fallbackTime(void) { std::lock_guard<std::mutex> g(lock); return fallbackSeen ? fallbackMono : -1; }
    uint64_t fallbackPlayedFrames(void) {
        std::lock_guard<std::mutex> g(lock);
        return fallbackSeen ? fallbackPlayed : 0;
    }
    bool localFallbackReady(double fallbackMono, uint64_t fallbackFrames, double minSeconds) {
        std::lock_guard<std::mutex> g(lock);
        double hz = fallbackHz > 0 ? fallbackHz : 24000;
        uint64_t minFrames = uint64_t(ceil(hz * minSeconds));
        uint64_t guardFrames = uint64_t(ceil(hz * .01));
        uint64_t played = clock ? clock->playedFrames() : 0;
        if (played <= fallbackFrames + minFrames) return false;
        bool renderedAudio = false;
        for (const auto &rec : rendered) {
            if (rec.t < fallbackMono || !(rec.hz > 0) || rec.samples.empty()) continue;
            if (rec.played <= fallbackFrames + guardFrames) continue;
            float peak = 0;
            unsigned nonzero = 0;
            for (float x : rec.samples) {
                float level = fabsf(x);
                if (level > peak) peak = level;
                if (level > 1e-4f) nonzero++;
            }
            unsigned need = std::max(4u, unsigned(rec.samples.size() / 8));
            if (peak > .002f && nonzero >= need) {
                renderedAudio = true;
                break;
            }
        }
        if (!renderedAudio) return false;
        double fallbackSeconds = double(fallbackFrames) / hz;
        for (const auto &rec : timeline) {
            if (rec.narrating && rec.t >= fallbackMono && rec.open > .001f &&
                rec.csvTime > fallbackSeconds + .005) return true;
        }
        return false;
    }
    double lastDeltaTime(void) { std::lock_guard<std::mutex> g(lock); return lastDeltaMono; }
    double requestTime(void) { std::lock_guard<std::mutex> g(lock); return requestMono; }
    bool hasCancelledEvent(void) { std::lock_guard<std::mutex> g(lock); return cancelledSeen; }
    std::vector<TimelineRec> timelineSnapshot(void) {
        std::lock_guard<std::mutex> g(lock);
        return timeline;
    }
};

@interface ProbeEngine : AudioEngine
@property (nonatomic) AudioDeviceID route;
@property (nonatomic, strong) OfflinePlayback *last;
#ifdef AETHERIA_VOICE_PROBE
@property (nonatomic, copy, nullable) void (^probeRenderBlock)(const float *samples, unsigned frames, double hz);
@property (nonatomic, copy, nullable) void (^probeFallbackBlock)(
    uint64_t playedFrames, uint64_t discardedFrames, uint64_t skipFrames, double hz);
@property (nonatomic, copy, nullable) void (^probeClosedBlock)(void);
#endif
@end
@implementation ProbeEngine
- (AudioPlayback *)makePlayback {
    self.last = [OfflinePlayback new];
    self.last.route = self.route;
#ifdef AETHERIA_VOICE_PROBE
    if (self.probeRenderBlock) self.last.probeRender = self.probeRenderBlock;
    if (self.probeFallbackBlock) self.last.probeFallback = self.probeFallbackBlock;
    if (self.probeClosedBlock) self.last.probeClosed = self.probeClosedBlock;
#endif
    return self.last;
}
@end

static BailianRealtimeSpeechProvider *makeProvider(NSString *text) {
    NSURL *endpoint = [BailianRealtimeSpeechProvider officialEndpoint];
    AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text
        profile:@"voice-cloud-probe" endpoint:endpoint];
    if (!consent) return nil;
    return [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent];
}

static void bindProvider(const std::shared_ptr<StreamProbe> &probe,
                         BailianRealtimeSpeechProvider *provider) {
    auto keep = probe;
    provider.probeObserver = ^(NSString *event, NSString *status, uint64_t bytes, uint64_t frames) {
        keep->observe(event.UTF8String, status ? status.UTF8String : nullptr, bytes, frames);
    };
    provider.probePCM = ^(uint64_t frames, double peak, double rms, uint64_t clipped, uint64_t trailingZeros) {
        keep->recordPCM(frames, peak, rms, clipped, trailingZeros);
    };
}

static void configureEngineBlocks(ProbeEngine *audio, const std::shared_ptr<StreamProbe> &probe) {
    auto keep = probe;
    audio.probeRenderBlock = ^(const float *samples, unsigned frames, double hz) {
        keep->recordRendered(samples, frames, hz);
    };
    audio.probeFallbackBlock = ^(uint64_t played, uint64_t discarded, uint64_t skip, double hz) {
        keep->recordFallback(played, discarded, skip, hz);
    };
    audio.probeClosedBlock = ^{ keep->recordClosed(); };
}

static void setEnginePose(ProbeEngine *audio, const std::shared_ptr<StreamProbe> &probe) {
    __weak ProbeEngine *weak = audio;
    auto keep = probe;
    audio.onPose = ^(double seconds, float open) {
        ProbeEngine *engine = weak;
        if (!engine) return;
        unsigned viseme = engine.viseme;
        BOOL narrating = engine.reading;
        NSUInteger revision = engine.speechRevision;
        keep->recordPose(probeMono(), seconds, open, viseme, narrating, revision);
    };
}

static void pumpRunLoop(ProbeEngine *audio, double seconds) {
    (void)audio;
    [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
}

static bool pumpUntil(ProbeEngine *audio, double timeout, BOOL (^condition)(void)) {
    double deadline = probeMono() + timeout;
    while (probeMono() < deadline) {
        if (condition()) return true;
        pumpRunLoop(audio, .002);
    }
    return condition();
}

static bool activeMidstream(ProbeEngine *audio, StreamProbe &probe,
                            BailianRealtimeSpeechProvider *provider, double minPlayed,
                            bool requireOpen, uint64_t minChunks) {
    if (!audio.reading || !provider || ![provider probeActive] || provider.completed) return false;
    if (probe.hasResponseDone() || probe.hasFailed() || probe.hasFallback()) return false;
    if (probe.voicedCount() == 0) return false;
    if (probe.deltaCount() < minChunks) return false;
    if (requireOpen && probe.currentOpen() <= .001) return false;
    AudioPlayback *playback = audio.last;
    if (!playback) return false;
    uint64_t played = playback->clock->playedFrames();
    if (!played) return false;
    double hz = playback->clock->hz;
    if (!(hz > 0)) return false;
    return double(played) / hz >= minPlayed;
}

static id jsonNumber(double value) {
    return std::isfinite(value) ? @(value) : (id)[NSNull null];
}
static id relativeMS(double t, double base) {
    if (t < 0 || base < 0) return [NSNull null];
    return jsonNumber((t - base) * 1000.0);
}
static double percentile(std::vector<double> values, double q) {
    if (values.empty()) return NAN;
    std::sort(values.begin(), values.end());
    double at = q * double(values.size() - 1);
    size_t i = size_t(floor(at));
    double f = at - double(i);
    if (i + 1 < values.size()) return values[i] * (1 - f) + values[i + 1] * f;
    return values.back();
}
static NSDictionary *basicStats(const std::vector<double> &values) {
    if (values.empty())
        return @{@"count": @0, @"min": [NSNull null], @"max": [NSNull null],
                 @"mean": [NSNull null], @"p50": [NSNull null], @"p95": [NSNull null]};
    double sum = 0;
    for (double v : values) sum += v;
    return @{@"count": @(values.size()),
             @"min": jsonNumber(*std::min_element(values.begin(), values.end())),
             @"max": jsonNumber(*std::max_element(values.begin(), values.end())),
             @"mean": jsonNumber(sum / double(values.size())),
             @"p50": jsonNumber(percentile(values, .5)),
             @"p95": jsonNumber(percentile(values, .95))};
}
static bool isReceivedEvent(const std::string &name) {
    static const char *known[] = {
        "session.created", "session.updated", "session.finished", "session.failed",
        "response.created", "response.output_item.added", "response.content_part.added",
        "response.audio.delta", "response.audio.done", "response.content_part.done",
        "response.output_item.done", "response.done", "input_text_buffer.committed",
        "input_text_buffer.appended", "error", "unknown_event", nullptr
    };
    for (size_t i = 0; known[i]; ++i)
        if (name == known[i]) return true;
    return false;
}

static NSDictionary *streamMetrics(StreamProbe &probe, BailianRealtimeSpeechProvider *provider,
                                   AudioPlayback *playback, const char *caseName) {
    BOOL completed = provider ? provider.completed : NO;
    uint64_t received = provider ? provider.receivedAudioBytes : 0;
    std::lock_guard<std::mutex> guard(probe.lock);
    double req = probe.requestMono;
    NSMutableArray *eventRuns = [NSMutableArray array];
    uint64_t unknownCount = 0;
    std::string runName;
    uint64_t runCount = 0;
    for (const auto &ev : probe.events) {
        if (!isReceivedEvent(ev.name)) continue;
        if (ev.name == "unknown_event") unknownCount++;
        if (ev.name == runName) {
            runCount++;
        } else {
            if (!runName.empty()) {
                [eventRuns addObject:@{@"event": [NSString stringWithUTF8String:runName.c_str()],
                                       @"count": @(runCount)}];
            }
            runName = ev.name;
            runCount = 1;
        }
    }
    if (!runName.empty()) {
        [eventRuns addObject:@{@"event": [NSString stringWithUTF8String:runName.c_str()],
                               @"count": @(runCount)}];
    }
    std::vector<double> deltaSizes, intervals;
    std::map<uint64_t, uint64_t> byteHistogram;
    for (uint64_t bytes : probe.deltaBytes) {
        deltaSizes.push_back(double(bytes));
        byteHistogram[bytes]++;
    }
    NSMutableDictionary *histogram = [NSMutableDictionary dictionary];
    for (const auto &entry : byteHistogram)
        histogram[[NSString stringWithFormat:@"%llu", (unsigned long long)entry.first]] =
            @(entry.second);
    for (size_t i = 1; i < probe.deltaTimes.size(); ++i)
        intervals.push_back((probe.deltaTimes[i] - probe.deltaTimes[i - 1]) * 1000.0);
    double pcmRms = probe.pcmFrames ? sqrt(probe.pcmSumSq / double(probe.pcmFrames)) : 0;
    NSMutableDictionary *visemes = [NSMutableDictionary dictionary];
    for (unsigned v = 0; v <= 6; ++v) {
        auto it = probe.visemeCounts.find(v);
        visemes[[NSString stringWithFormat:@"%u", v]] = @(it == probe.visemeCounts.end() ? 0 : it->second);
    }
    double clockHz = 0;
    uint64_t clockPlayed = 0, clockReadable = 0;
    bool clockCancelled = false, clockEnded = false;
    if (playback && playback->clock) {
        clockHz = playback->clock->hz;
        clockPlayed = playback->clock->playedFrames();
        clockReadable = playback->clock->readableFrames();
        clockCancelled = playback->clock->cancelled.load();
        clockEnded = playback->clock->ended.load();
    }
    double endMono = probe.mainEndMono >= 0 ? probe.mainEndMono : probe.closedMono;
    NSMutableDictionary *providerDict = [NSMutableDictionary dictionary];
    providerDict[@"completed"] = @(completed);
    providerDict[@"received_audio_bytes"] = @(received);
    providerDict[@"received_frames"] = @(received / 2);
    providerDict[@"ws_open_ms"] = relativeMS(probe.wsOpenMono, req);
    providerDict[@"first_delta_ms"] = relativeMS(probe.firstDeltaMono, req);
    providerDict[@"first_pcm_ttfb_ms"] = relativeMS(probe.firstPcmMono, req);
    providerDict[@"last_delta_ms"] = relativeMS(probe.lastDeltaMono, req);
    providerDict[@"audio_done_ms"] = relativeMS(probe.audioDoneMono, req);
    providerDict[@"response_done_ms"] = relativeMS(probe.responseDoneMono, req);
    providerDict[@"session_finished_ms"] = relativeMS(probe.sessionFinishedMono, req);
    providerDict[@"completed_ms"] = relativeMS(probe.completedMono, req);
    providerDict[@"playback_end_ms"] = relativeMS(endMono, req);
    providerDict[@"graph_close_ms"] = relativeMS(probe.closedMono, req);
    providerDict[@"response_done_seen"] = @(probe.responseDoneSeen);
    providerDict[@"response_done_status"] = probe.responseDoneStatus.empty()
        ? @"absent" : [NSString stringWithUTF8String:probe.responseDoneStatus.c_str()];
    providerDict[@"session_finished"] = @(probe.sessionFinishedSeen);
    providerDict[@"completed_event"] = @(probe.completedSeen);
    providerDict[@"failed_event"] = @(probe.failedSeen);
    providerDict[@"cancelled_event"] = @(probe.cancelledSeen);
    providerDict[@"event_order"] = eventRuns;
    providerDict[@"unknown_event_count"] = @(unknownCount);
    providerDict[@"chunks"] = @{
        @"count": @(probe.deltaBytes.size()),
        @"bytes": basicStats(deltaSizes),
        @"bytes_histogram": histogram,
        @"arrival_interval_ms": basicStats(intervals)
    };
    NSDictionary *pcm = @{
        @"sample_rate": @24000,
        @"frames": @(probe.pcmFrames),
        @"duration_ms": jsonNumber(double(probe.pcmFrames) / 24.0),
        @"peak": jsonNumber(probe.pcmPeak),
        @"rms": jsonNumber(pcmRms),
        @"clipped_samples": @(probe.pcmClipped),
        @"silence_tail_ms": jsonNumber(double(probe.pcmTrailing) / 24.0)
    };
    NSDictionary *playbackDict = @{
        @"hz": jsonNumber(clockHz),
        @"played_frames": @(clockPlayed),
        @"played_ms": jsonNumber(clockHz > 0 ? double(clockPlayed) / clockHz * 1000.0 : 0),
        @"readable_frames": @(clockReadable),
        @"cancelled": @(clockCancelled),
        @"ended": @(clockEnded),
        @"poses": @(probe.poses),
        @"voiced_poses": @(probe.voiced),
        @"silent_poses": @(probe.silent),
        @"peak_open": jsonNumber(probe.peakOpen),
        @"last_open": jsonNumber(probe.lastOpen),
        @"last_viseme": @(probe.lastViseme),
        @"shape_mask": [NSString stringWithFormat:@"0x%x", probe.shapeMask],
        @"viseme_counts": visemes,
        @"timeline_rows": @(probe.timeline.size()),
        @"played_matches_pcm": @(clockPlayed == probe.pcmFrames),
        @"received_matches_pcm": @(received == probe.pcmFrames * 2)
    };
    return @{
        @"case": [NSString stringWithUTF8String:caseName],
        @"fell_back": @(probe.fallbackSeen || (probe.failedSeen && !probe.completedSeen)),
        @"provider": providerDict,
        @"pcm": pcm,
        @"playback": playbackDict
    };
}

static NSDictionary *joinMetrics(StreamProbe &probe) {
    std::vector<RenderRec> chunks;
    double fallback = -1;
    {
        std::lock_guard<std::mutex> guard(probe.lock);
        chunks = probe.rendered;
        fallback = probe.fallbackSeen ? probe.fallbackMono : -1;
    }
    if (fallback < 0 || chunks.empty()) return @{@"observed": @NO};
    double from = fallback - .25, to = fallback + .5;
    std::vector<float> samples;
    std::vector<double> chunkRms;
    double hz = 0;
    double localNonzeroSamples = 0;
    uint64_t localVoicedChunks = 0;
    bool haveCloudLast = false, haveLocalFirst = false;
    double cloudLastSample = 0, localFirstSample = 0, localFirstNonzero = 0;
    double localFirstPeak = 0;
    for (const auto &c : chunks) {
        if (c.t < from || c.t > to) continue;
        if (!(c.hz > 0)) continue;
        hz = c.hz;
        samples.insert(samples.end(), c.samples.begin(), c.samples.end());
        double sum = 0;
        for (float x : c.samples) sum += double(x) * x;
        chunkRms.push_back(c.samples.empty() ? 0 : sqrt(sum / double(c.samples.size())));
    }
    for (const auto &c : chunks) {
        if (!(c.hz > 0) || c.samples.empty()) continue;
        float peak = 0;
        for (float x : c.samples) peak = std::max(peak, fabsf(x));
        if (c.t <= fallback && peak > .001f) {
            haveCloudLast = true;
            cloudLastSample = c.samples.back();
        }
        if (c.t > fallback) {
            for (float x : c.samples)
                if (fabs(double(x)) > 1e-5) localNonzeroSamples++;
            if (peak > .001f) {
                localVoicedChunks++;
                if (!haveLocalFirst) {
                    haveLocalFirst = true;
                    localFirstSample = c.samples.front();
                    localFirstPeak = peak;
                    localFirstNonzero = c.samples.front();
                    for (float x : c.samples) {
                        if (fabs(double(x)) > 1e-5) {
                            localFirstNonzero = x;
                            break;
                        }
                    }
                }
            }
        }
    }
    if (samples.empty() || !(hz > 0)) return @{@"observed": @NO};
    double peak = 0, sumSq = 0, maxStep = 0, zeroRun = 0, maxZeroRun = 0;
    bool havePrevious = false;
    float previous = 0;
    for (float x : samples) {
        double a = fabs(double(x));
        peak = std::max(peak, a);
        sumSq += double(x) * x;
        if (havePrevious) maxStep = std::max(maxStep, fabs(double(x) - double(previous)));
        previous = x;
        havePrevious = true;
        if (a < 1e-5) {
            zeroRun++;
            maxZeroRun = std::max(maxZeroRun, zeroRun);
        } else zeroRun = 0;
    }
    double maxRmsJump = 0;
    for (size_t i = 1; i < chunkRms.size(); ++i)
        maxRmsJump = std::max(maxRmsJump, fabs(chunkRms[i] - chunkRms[i - 1]));
    double lastPre = -1, firstPost = -1;
    for (const auto &c : chunks) {
        if (!(c.hz > 0) || c.samples.empty()) continue;
        float p = 0;
        for (float x : c.samples) p = std::max(p, fabsf(x));
        if (p <= .001f) continue;
        double end = c.t + double(c.samples.size()) / c.hz;
        if (c.t <= fallback && c.t + double(c.samples.size()) / c.hz <= fallback + .02) lastPre = end;
        if (c.t > fallback && firstPost < 0) firstPost = c.t;
    }
    double gap = -1;
    if (lastPre >= 0 && firstPost >= 0) gap = std::max(0.0, (firstPost - lastPre) * 1000.0);
    double boundary = haveCloudLast && haveLocalFirst
        ? fabs(localFirstSample - cloudLastSample) : -1;
    return @{
        @"observed": @YES,
        @"window_from_ms": @(-250),
        @"window_to_ms": @500,
        @"samples": @(samples.size()),
        @"peak": jsonNumber(peak),
        @"rms": jsonNumber(sqrt(sumSq / double(samples.size()))),
        @"max_adjacent_step": jsonNumber(maxStep),
        @"max_buffer_rms_jump": jsonNumber(maxRmsJump),
        @"longest_zero_run_ms": jsonNumber(maxZeroRun / hz * 1000.0),
        @"voiced_gap_ms": gap >= 0 ? jsonNumber(gap) : (id)[NSNull null],
        @"cloud_last_sample": haveCloudLast ? jsonNumber(cloudLastSample) : (id)[NSNull null],
        @"local_first_sample": haveLocalFirst ? jsonNumber(localFirstSample) : (id)[NSNull null],
        @"local_first_nonzero": haveLocalFirst ? jsonNumber(localFirstNonzero) : (id)[NSNull null],
        @"local_first_peak": haveLocalFirst ? jsonNumber(localFirstPeak) : (id)[NSNull null],
        @"boundary_abs_delta": boundary >= 0 ? jsonNumber(boundary) : (id)[NSNull null],
        @"local_voiced_chunks": @(localVoicedChunks),
        @"local_nonzero_samples": @(localNonzeroSamples)
    };
}

static BOOL writeResult(NSString *outDir, const char *name, NSDictionary *metrics,
                        const std::vector<TimelineRec> &timeline) {
    NSError *error = nil;
    NSData *json = [NSJSONSerialization dataWithJSONObject:metrics
                                                   options:NSJSONWritingPrettyPrinted
                                                     error:&error];
    if (!json) return NO;
    NSString *base = [NSString stringWithFormat:@"%s", name];
    NSString *jsonPath = [outDir stringByAppendingPathComponent:[base stringByAppendingString:@".json"]];
    NSString *csvPath = [outDir stringByAppendingPathComponent:[base stringByAppendingString:@".csv"]];
    if (![json writeToFile:jsonPath atomically:YES]) return NO;
    NSMutableString *csv = [NSMutableString stringWithString:@"time,mouthOpen,viseme\n"];
    for (const auto &rec : timeline) {
        [csv appendFormat:@"%.5f,%.5f,%u\n", rec.csvTime, rec.open, rec.viseme];
    }
    if (![csv writeToFile:csvPath atomically:YES encoding:NSUTF8StringEncoding error:&error]) return NO;
    NSData *line = [NSJSONSerialization dataWithJSONObject:metrics options:0 error:nil];
    if (line) {
        NSString *text = [[NSString alloc] initWithData:line encoding:NSUTF8StringEncoding];
        if (text) printf("%s\n", text.UTF8String);
    }
    return YES;
}

// Wait for graph close + real NSURLSession callbacks after a main-thread
// stop/replacement, then verify the old stream stays silent and unchanged.
static NSDictionary *collectCancellation(ProbeEngine *audio, StreamProbe &probe,
                                         BailianRealtimeSpeechProvider *provider,
                                         AudioPlayback *stream, double stopStart, double callMs,
                                         uint64_t watermark, size_t timelineAfterStop,
                                         NSUInteger expectedRevision, NSUInteger observedRevision,
                                         bool requireCallbacks) {
    double deadline = probeMono() + 2.5;
    while (probeMono() < deadline) {
        double task = probe.firstEventAfter("task_callback", stopStart);
        double invalid = probe.firstEventAfter("session_invalidated", stopStart);
        if (probe.hasClosed() && (!requireCallbacks || task >= 0 || invalid >= 0)) break;
        pumpRunLoop(audio, .002);
    }
    if (!probe.hasClosed()) pumpUntil(audio, 1.5, ^{ return probe.hasClosed(); });
    double quietEnd = probeMono() + .05;
    while (probeMono() < quietEnd) pumpRunLoop(audio, .002);
    double task = probe.firstEventAfter("task_callback", stopStart);
    double invalid = probe.firstEventAfter("session_invalidated", stopStart);
    double wsClose = probe.firstEventAfter("ws_close", stopStart);
    double closed = probe.closedTime();
    bool renderZero = false;
    if (probe.hasClosed() && stream && stream->clock) {
        float out[240];
        stream->clock->render(out, 240, 0);
        renderZero = true;
        for (float sample : out)
            if (sample != 0) renderZero = false;
    }
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    result[@"main_call_ms"] = jsonNumber(callMs);
    result[@"expected_revision"] = @(expectedRevision);
    result[@"revision_after"] = @(observedRevision);
    result[@"revision_ok"] = @(observedRevision == expectedRevision);
    result[@"clock_cancelled"] = @(stream && stream->clock && stream->clock->cancelled.load());
    result[@"readable_frames"] = @(stream && stream->clock ? stream->clock->readableFrames() : 0);
    result[@"watermark_frames"] = @(watermark);
    result[@"watermark_stable"] = @(stream && stream->clock &&
                                    stream->clock->written.load() == watermark);
    result[@"render_zero"] = @(renderZero);
    result[@"zero_pose"] = @(probe.lastPoseZero());
    result[@"last_pose_zero"] = @(probe.lastPoseZero());
    result[@"timeline_frames"] = @(probe.timelineCount());
    result[@"timeline_stable"] = @(probe.timelineCount() == timelineAfterStop);
    result[@"last_open"] = jsonNumber(probe.lastOpen);
    result[@"last_viseme"] = @(probe.lastViseme);
    double lastPoseAt = probe.lastPoseTime();
    double zeroCallbackMs = lastPoseAt >= stopStart - .001
        ? (lastPoseAt - stopStart) * 1000.0 : -1;
    result[@"zero_callback_ms"] = zeroCallbackMs >= 0
        ? jsonNumber(zeroCallbackMs) : (id)[NSNull null];
    result[@"zero_callback_present"] = @(zeroCallbackMs >= 0);
    result[@"call_return_after_zero_ms"] = jsonNumber(
        zeroCallbackMs >= 0 ? callMs - zeroCallbackMs : callMs);
    result[@"ws_task_callback_ms"] = relativeMS(task, stopStart);
    result[@"ws_session_invalidated_ms"] = relativeMS(invalid, stopStart);
    result[@"ws_close_ms"] = relativeMS(wsClose, stopStart);
    result[@"graph_stop_ms"] = relativeMS(closed, stopStart);
    result[@"graph_closed"] = @(probe.hasClosed());
    result[@"provider_completed"] = @(provider ? provider.completed : NO);
    result[@"provider_cancelled_event"] = @(probe.hasCancelledEvent());
    result[@"callbacks_observed"] = @((task >= 0 || invalid >= 0) ? YES : NO);
    return result;
}

static NSDictionary *replayMetal(Renderer &renderer, const std::vector<TimelineRec> &timeline,
                                 const char *caseName) {
    (void)caseName;
    if (timeline.empty()) return @{@"ran": @NO};
    Motion motion{};
    motion.caps = renderer.caps;
    motion.stage = {};
    motion.stage.index = renderer.pool.floating ? nil : renderer.pool.index;
    motion.floating = {};
    motion.floating.rig = renderer.pool.floating;
    motion.floating.hasInsets = renderer.pool.floating && renderer.pool.insets;
    motion.nextFloat = motion.floating;
    motion.last = -1;
    motion.attention = {};
    motion.shown = {};
    unsigned frames = 0, mouthFrames = 0;
    double maxOpen = 0;
    bool auditOK = true, poseOK = true;
    std::map<unsigned, uint64_t> visemeCounts;
    Pose lastPose{};
    double firstT = timeline.front().t;
    double replayStart = probeMono();
    bool first = true;
    bool endCallbackClosed = !timeline.back().narrating && timeline.back().open == 0 &&
                             timeline.back().viseme == 0;
    auto draw = [&](Pose p, double t) -> bool {
        @autoreleasepool {
            if (!renderer.pose(p, motion.attention.interrupt)) {
                poseOK = false;
                return false;
            }
            auto cmd = renderer.encode(first, false);
            [cmd commit];
            [cmd waitUntilCompleted];
            unsigned *status = (unsigned *)renderer.status.contents;
            if (cmd.status != MTLCommandBufferStatusCompleted || status[0] ||
                status[1] != renderer.expectedMask) {
                auditOK = false;
                return false;
            }
            renderer.prior = renderer.world;
            motion.publish(p, t);
            first = false;
            frames++;
            if (p.articulating && p.open > .02f) mouthFrames++;
            if (double(p.open) > maxOpen) maxOpen = double(p.open);
            visemeCounts[p.viseme]++;
            lastPose = p;
            return true;
        }
    };
    for (const auto &rec : timeline) {
        double relative = rec.t - firstT;
        double target = replayStart + relative;
        double now = probeMono();
        if (target > now) {
            double wait = target - now;
            if (wait > .004) pumpRunLoop(nil, wait);
            else usleep((useconds_t)(wait * 1e6));
        }
        double t = 1.0 + relative;
        Pose p{};
        optional<double> mouth;
        if (rec.narrating) mouth = double(rec.open);
        unsigned viseme = rec.narrating ? rec.viseme : 0;
        if (!motion.next(t, {}, p, mouth, rec.narrating, viseme, rec.revision)) continue;
        if (!draw(p, t)) break;
    }
    bool closed = false;
    if (renderer.pool.floating && renderer.pool.floating[@"portrait"]) {
        closed = !lastPose.articulating && lastPose.viseme == 0 && lastPose.open < 1e-4f &&
                 lastPose.lips[0] >= .999f;
    } else {
        closed = lastPose.viseme == 0 && lastPose.open < 1e-4f;
    }
    size_t peak = renderer.pool.peak;
    const size_t budget = 24u << 20;
    bool ok = auditOK && poseOK && frames > 0 && mouthFrames > 0 && maxOpen > .02 &&
              closed && endCallbackClosed && peak <= budget;
    BOOL within = peak <= budget;
    NSMutableDictionary *vcounts = [NSMutableDictionary dictionary];
    for (unsigned v = 0; v <= 6; ++v) {
        auto it = visemeCounts.find(v);
        vcounts[[NSString stringWithFormat:@"%u", v]] = @(it == visemeCounts.end() ? 0 : it->second);
    }
    return @{
        @"ran": @YES,
        @"ok": @(ok),
        @"gpu_completed": @(auditOK),
        @"pose_ok": @(poseOK),
        @"frames": @(frames),
        @"mouth_frames": @(mouthFrames),
        @"timeline_rows": @(timeline.size()),
        @"peak_open": jsonNumber(maxOpen),
        @"viseme_counts": vcounts,
        @"end_callback_closed": @(endCallbackClosed),
        @"last_narrating": @(timeline.back().narrating),
        @"last_revision": @(timeline.back().revision),
        @"last_closed": @(closed),
        @"last_open": jsonNumber(lastPose.open),
        @"last_viseme": @(lastPose.viseme),
        @"pool_peak_bytes": @(peak),
        @"pool_peak_mib": @(double(peak) / 1048576.0),
        @"pool_budget_mib": @24,
        @"within_budget": within ? @YES : @NO
    };
}

static BOOL finalizeCase(NSString *outDir, const char *name, NSDictionary *metrics,
                         StreamProbe &probe, Renderer *metal, BOOL ok) {
    NSMutableDictionary *result = [metrics mutableCopy];
    result[@"ok"] = @(ok);
    std::vector<TimelineRec> timeline = probe.timelineSnapshot();
    if (metal) {
        NSDictionary *m = replayMetal(*metal, timeline, name);
        result[@"metal"] = m;
        if (![m[@"ran"] boolValue] || ![m[@"ok"] boolValue]) result[@"ok"] = @NO;
    }
    BOOL finalOK = [result[@"ok"] boolValue];
    if (!writeResult(outDir, name, result, timeline)) {
        fprintf(stderr, "FAIL cloud suite write output\n");
        return NO;
    }
    return finalOK;
}

static BOOL runLegacy(NSString *key, int *exitCode) {
    NSString *text = kShortText;
    NSURL *endpoint = [BailianRealtimeSpeechProvider officialEndpoint];
    AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text
        profile:@"voice-cloud-probe" endpoint:endpoint];
    if (!consent) { *exitCode = 3; return NO; }
    BailianRealtimeSpeechProvider *provider = [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent];
    if (!provider) { *exitCode = 3; return NO; }
    ProbeEngine *audio = [ProbeEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    NSString *csvPath = NSProcessInfo.processInfo.environment[@"AETHERIA_MOUTH_CSV"];
    NSMutableString *timeline = csvPath.length
        ? [NSMutableString stringWithString:@"time,mouthOpen,viseme\n"] : nil;
    __block float peakOpen = 0, lastOpen = -1;
    __block unsigned shapeMask = 0, lastViseme = 0;
    __block int voiced = 0, silent = 0, poses = 0;
    __block double lastTimelineSeconds = 0;
    __weak ProbeEngine *weakAudio = audio;
    audio.onPose = ^(double seconds, float value) {
        ProbeEngine *engine = weakAudio;
        if (!engine) return;
        unsigned viseme = engine.viseme;
        poses++;
        if (value > 0) voiced++;
        else silent++;
        peakOpen = std::max(peakOpen, value);
        lastOpen = value;
        lastViseme = viseme;
        shapeMask |= 1u << viseme;
        if (timeline) {
            double timelineTime = seconds;
            if (value == 0 && seconds == 0 && lastTimelineSeconds > 0) timelineTime = lastTimelineSeconds;
            [timeline appendFormat:@"%.5f,%.5f,%u\n", timelineTime, value, viseme];
        }
        if (seconds > 0) lastTimelineSeconds = seconds;
    };
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    [audio readApprovedReply:text provider:provider
             keychainAccount:provider.keychainAccount key:keyData];
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:90];
    while (deadline.timeIntervalSinceNow > 0 &&
           !(!audio.reading && audio.last && audio.last->clock->cancelled.load()))
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.005]];
    if (!audio.last || !audio.last->clock->cancelled.load()) {
        [audio stop];
        fprintf(stderr, "FAIL cloud probe timed out\n");
        *exitCode = 4;
        return NO;
    }
    if (!provider.completed || provider.receivedAudioBytes == 0) {
        fprintf(stderr, "FAIL cloud provider did not complete real audio (completed=%d bytes=%llu)\n",
                provider.completed, (unsigned long long)provider.receivedAudioBytes);
        *exitCode = 5;
        return NO;
    }
    if (poses == 0 || voiced == 0 || peakOpen <= .02f ||
        audio.viseme != 0 || lastOpen != 0 || lastViseme != 0) {
        fprintf(stderr, "FAIL cloud PCM did not drive mouth/viseme "
                "(poses=%d voiced=%d peak=%.3f viseme=%u lastOpen=%.3f)\n",
                poses, voiced, peakOpen, audio.viseme, lastOpen);
        *exitCode = 6;
        return NO;
    }
    printf("PASS cloud probe endpoint=%s voice=%s bytes=%llu voiced=%d silent=%d "
           "shapes=0x%x peakOpen=%.3f\n",
           provider.endpoint.absoluteString.UTF8String, provider.voice.UTF8String,
           (unsigned long long)provider.receivedAudioBytes, voiced, silent,
           shapeMask, peakOpen);
    if (timeline) {
        NSError *writeError = nil;
        if (![timeline writeToFile:csvPath atomically:NO encoding:NSUTF8StringEncoding
                             error:&writeError]) {
            fprintf(stderr, "FAIL cloud probe CSV write\n");
            *exitCode = 7;
            return NO;
        }
        printf("timeline csv=%s rows=%lu\n", csvPath.UTF8String,
               (unsigned long)([timeline componentsSeparatedByString:@"\n"].count - 2));
    }
    *exitCode = 0;
    return YES;
}

static BOOL runNormal(const char *name, NSString *key, NSString *outDir, Renderer *metal) {
    NSString *text = caseTextFor(name);
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    auto probe = std::make_shared<StreamProbe>();
    ProbeEngine *audio = [ProbeEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    configureEngineBlocks(audio, probe);
    setEnginePose(audio, probe);
    BailianRealtimeSpeechProvider *provider = makeProvider(text);
    if (!provider) return NO;
    bindProvider(probe, provider);
    [audio readApprovedReply:text provider:provider keychainAccount:provider.keychainAccount key:keyData];
    if (audio.last) probe->attachClock(audio.last->clock);
    bool finished = pumpUntil(audio, 120, ^{
        return !audio.reading && (provider.completed || probe->hasFailed() || probe->hasFallback());
    });
    if (!audio.reading) pumpUntil(audio, 1.0, ^{
        return provider.completed || probe->hasFailed() || probe->hasFallback();
    });
    probe->markMainEnd();
    pumpUntil(audio, .5, ^{ return probe->hasClosed(); });
    BOOL fellBack = (probe->hasFallback() || probe->hasFailed()) ? YES : NO;
    NSDictionary *metrics = streamMetrics(*probe, provider, audio.last, name);
    BOOL doneOK = [metrics[@"provider"][@"response_done_seen"] boolValue] &&
        [metrics[@"provider"][@"response_done_status"] isEqual:@"completed"];
    BOOL pcmMatch = [metrics[@"playback"][@"played_matches_pcm"] boolValue] &&
        [metrics[@"playback"][@"received_matches_pcm"] boolValue];
    BOOL ok = finished && !audio.reading && provider.completed && !fellBack &&
        doneOK && pcmMatch &&
        probe->hasClosed() && [metrics[@"pcm"][@"frames"] unsignedLongLongValue] > 0 &&
        [metrics[@"playback"][@"poses"] unsignedLongLongValue] > 0 &&
        [metrics[@"playback"][@"voiced_poses"] unsignedLongLongValue] > 0 &&
        [metrics[@"playback"][@"peak_open"] doubleValue] > .02 &&
        probe->lastPoseZero() && audio.viseme == 0 && audio.last &&
        audio.last->clock->cancelled.load();
    return finalizeCase(outDir, name, metrics, *probe, metal, ok);
}

static BOOL runStop(const char *name, NSString *key, NSString *outDir, Renderer *metal) {
    NSString *text = kLongText;
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    auto probe = std::make_shared<StreamProbe>();
    ProbeEngine *audio = [ProbeEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    configureEngineBlocks(audio, probe);
    setEnginePose(audio, probe);
    BailianRealtimeSpeechProvider *provider = makeProvider(text);
    if (!provider) return NO;
    bindProvider(probe, provider);
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:text provider:provider keychainAccount:provider.keychainAccount key:keyData];
    if (audio.last) probe->attachClock(audio.last->clock);
    bool triggered = false;
    double triggerMono = -1, triggerPlayedMs = 0, triggerBytes = 0;
    bool triggerActive = false, triggerCompleted = false, triggerDone = false;
    double triggerOpen = 0, triggerViseme = 0, triggerChunks = 0;
    double deadline = probeMono() + 60;
    while (probeMono() < deadline && audio.reading) {
        if (activeMidstream(audio, *probe, provider, .85, true, 2)) {
            double t = probeMono();
            AudioPlayback *pb = audio.last;
            double hz = pb && pb->clock ? pb->clock->hz : 0;
            uint64_t played = pb && pb->clock ? pb->clock->playedFrames() : 0;
            BOOL done = probe->hasResponseDone();
            BOOL active = [provider probeActive];
            BOOL comp = provider.completed;
            double open = probe->currentOpen();
            double viseme = probe->currentViseme();
            uint64_t chunks = probe->deltaCount();
            if (!done && active && !comp && hz > 0) {
                triggered = true;
                triggerMono = t;
                triggerPlayedMs = double(played) / hz * 1000.0;
                triggerBytes = double(provider.receivedAudioBytes);
                triggerActive = active;
                triggerCompleted = comp;
                triggerDone = done;
                triggerOpen = open;
                triggerViseme = viseme;
                triggerChunks = double(chunks);
                break;
            }
        }
        pumpRunLoop(audio, .002);
    }
    NSMutableDictionary *metrics = nil;
    NSMutableDictionary *stopInfo = [NSMutableDictionary dictionary];
    BOOL ok = NO;
    if (!triggered) {
        stopInfo[@"triggered"] = @NO;
        stopInfo[@"trigger_status"] = provider.completed ? @"completed_before_active" : @"timeout";
        if (audio.reading) [audio stop];
        pumpUntil(audio, 1.0, ^{ return !audio.reading; });
        probe->markMainEnd();
        metrics = [streamMetrics(*probe, provider, audio.last, name) mutableCopy];
        metrics[@"trigger"] = stopInfo;
        ok = NO;
    } else {
        stopInfo[@"triggered"] = @YES;
        stopInfo[@"trigger_ms"] = relativeMS(triggerMono, probe->requestTime());
        stopInfo[@"played_ms"] = jsonNumber(triggerPlayedMs);
        stopInfo[@"received_bytes"] = @(uint64_t(triggerBytes));
        stopInfo[@"provider_active"] = @(triggerActive);
        stopInfo[@"provider_completed"] = @(triggerCompleted);
        stopInfo[@"response_done_seen"] = @(triggerDone);
        stopInfo[@"open"] = jsonNumber(triggerOpen);
        stopInfo[@"viseme"] = jsonNumber(triggerViseme);
        stopInfo[@"chunks"] = @(uint64_t(triggerChunks));
        AudioPlayback *old = audio.last;
        double stopStart = probeMono();
        [audio stop];
        double callMs = (probeMono() - stopStart) * 1000.0;
        NSUInteger observedRevision = audio.speechRevision;
        size_t timelineAfter = probe->timelineCount();
        uint64_t watermark = old && old->clock ? old->clock->written.load() : 0;
        NSDictionary *cancelled = collectCancellation(audio, *probe, provider, old, stopStart, callMs,
                                                      watermark, timelineAfter, revision + 2,
                                                      observedRevision, true);
        metrics = [streamMetrics(*probe, provider, old, name) mutableCopy];
        metrics[@"trigger"] = stopInfo;
        metrics[@"stop"] = cancelled;
        BOOL cb = [cancelled[@"callbacks_observed"] boolValue];
        BOOL zero = [cancelled[@"zero_pose"] boolValue] && [cancelled[@"render_zero"] boolValue];
        BOOL stable = [cancelled[@"watermark_stable"] boolValue] &&
                      [cancelled[@"timeline_stable"] boolValue] &&
                      [cancelled[@"readable_frames"] unsignedLongLongValue] == 0;
        BOOL rev = [cancelled[@"revision_ok"] boolValue];
        BOOL closed = [cancelled[@"graph_closed"] boolValue];
        ok = triggerActive && !triggerCompleted && !triggerDone &&
             !provider.completed && !probe->hasFallback() && !probe->hasFailed() &&
             triggerOpen > .001 && triggerChunks >= 2 &&
             triggerPlayedMs >= 850 && triggerPlayedMs <= 1250 &&
             cb && zero && stable && rev && closed && !audio.reading &&
             [cancelled[@"zero_callback_present"] boolValue] &&
             [cancelled[@"clock_cancelled"] boolValue] && audio.viseme == 0;
    }
    return finalizeCase(outDir, name, metrics, *probe, metal, ok);
}

static BOOL runReplace(const char *name, NSString *key, NSString *outDir, Renderer *metal) {
    NSString *oldText = kLongText;
    NSString *newText = kShortText;
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    auto oldProbe = std::make_shared<StreamProbe>();
    auto newProbe = std::make_shared<StreamProbe>();
    ProbeEngine *audio = [ProbeEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    configureEngineBlocks(audio, oldProbe);
    setEnginePose(audio, oldProbe);
    BailianRealtimeSpeechProvider *oldProvider = makeProvider(oldText);
    if (!oldProvider) return NO;
    bindProvider(oldProbe, oldProvider);
    NSUInteger revision = audio.speechRevision;
    [audio readApprovedReply:oldText provider:oldProvider
             keychainAccount:oldProvider.keychainAccount key:keyData];
    revision = audio.speechRevision;
    if (audio.last) oldProbe->attachClock(audio.last->clock);
    bool triggered = false;
    double triggerOpen = 0, triggerChunks = 0;
    bool triggerActive = false, triggerCompleted = false, triggerDone = false;
    double triggerPlayedMs = 0;
    NSMutableDictionary *injection = [NSMutableDictionary dictionary];
    double deadline = probeMono() + 60;
    while (probeMono() < deadline && audio.reading) {
        if (activeMidstream(audio, *oldProbe, oldProvider, .85, true, 2)) {
            double t = probeMono();
            AudioPlayback *pb = audio.last;
            double hz = pb && pb->clock ? pb->clock->hz : 0;
            uint64_t played = pb && pb->clock ? pb->clock->playedFrames() : 0;
            double open = oldProbe->currentOpen();
            double viseme = oldProbe->currentViseme();
            uint64_t chunks = oldProbe->deltaCount();
            BOOL done = oldProbe->hasResponseDone();
            BOOL active = [oldProvider probeActive];
            BOOL comp = oldProvider.completed;
            if (!done && active && !comp && hz > 0) {
                triggered = true;
                triggerPlayedMs = double(played) / hz * 1000.0;
                triggerOpen = open;
                triggerChunks = double(chunks);
                triggerActive = active;
                triggerCompleted = comp;
                triggerDone = done;
                injection[@"triggered"] = @YES;
                injection[@"trigger_ms"] = relativeMS(t, oldProbe->requestTime());
                injection[@"played_ms"] = jsonNumber(triggerPlayedMs);
                injection[@"received_bytes"] = @(oldProvider.receivedAudioBytes);
                injection[@"provider_active"] = @(active);
                injection[@"provider_completed"] = @(comp);
                injection[@"response_done_seen"] = @(done);
                injection[@"open"] = jsonNumber(open);
                injection[@"viseme"] = jsonNumber(viseme);
                injection[@"chunks"] = @(chunks);
                break;
            }
        }
        pumpRunLoop(audio, .002);
    }
    if (!triggered) {
        injection[@"triggered"] = @NO;
        injection[@"trigger_status"] = oldProvider.completed ? @"completed_before_active" : @"timeout";
        if (audio.reading) [audio stop];
        pumpUntil(audio, 1.0, ^{ return !audio.reading; });
        oldProbe->markMainEnd();
        NSMutableDictionary *metrics = [streamMetrics(*oldProbe, oldProvider, audio.last, name) mutableCopy];
        metrics[@"injection"] = injection;
        return finalizeCase(outDir, name, metrics, *oldProbe, metal, NO);
    }
    BailianRealtimeSpeechProvider *newProvider = makeProvider(newText);
    if (!newProvider) return NO;
    bindProvider(newProbe, newProvider);
    // New playback items get the new probe hooks; old onPose stays until the
    // synchronous replacement stop has delivered its zero pose to oldProbe.
    configureEngineBlocks(audio, newProbe);
    AudioPlayback *oldStream = audio.last;
    double replaceStart = probeMono();
    [audio readApprovedReply:newText provider:newProvider
             keychainAccount:newProvider.keychainAccount key:keyData];
    double callMs = (probeMono() - replaceStart) * 1000.0;
    NSUInteger revisionAfterReplace = audio.speechRevision;
    if (audio.last) newProbe->attachClock(audio.last->clock);
    setEnginePose(audio, newProbe);
    AudioPlayback *newStream = audio.last;
    size_t oldTimelineAfter = oldProbe->timelineCount();
    uint64_t oldWatermark = oldStream && oldStream->clock ? oldStream->clock->written.load() : 0;
    bool oldReplacementOk = revisionAfterReplace == revision + 2 && oldStream != newStream &&
                            oldStream->clock->cancelled.load() && audio.reading;
    bool newFinished = pumpUntil(audio, 90, ^{
        return !audio.reading && (newProvider.completed || newProbe->hasFailed() || newProbe->hasFallback());
    });
    if (!audio.reading) pumpUntil(audio, 1.0, ^{
        return newProvider.completed || newProbe->hasFailed() || newProbe->hasFallback();
    });
    newProbe->markMainEnd();
    pumpUntil(audio, .5, ^{ return newProbe->hasClosed() && oldProbe->hasClosed(); });
    oldProbe->markMainEnd();
    // Old graph close/callbacks may complete while new playback runs.
    NSDictionary *oldStop = collectCancellation(audio, *oldProbe, oldProvider, oldStream, replaceStart,
                                                callMs, oldWatermark, oldTimelineAfter,
                                                revision + 2, revisionAfterReplace, true);
    NSDictionary *oldMetrics = streamMetrics(*oldProbe, oldProvider, oldStream, name);
    NSDictionary *newMetrics = streamMetrics(*newProbe, newProvider, newStream, name);
    BOOL newFellBack = (newProbe->hasFallback() || newProbe->hasFailed()) ? YES : NO;
    BOOL newDoneOK = [newMetrics[@"provider"][@"response_done_seen"] boolValue] &&
        [newMetrics[@"provider"][@"response_done_status"] isEqual:@"completed"];
    BOOL newPcmMatch = [newMetrics[@"playback"][@"played_matches_pcm"] boolValue] &&
        [newMetrics[@"playback"][@"received_matches_pcm"] boolValue];
    BOOL newOK = newFinished && !audio.reading && newProvider.completed && !newFellBack &&
        newDoneOK && newPcmMatch &&
        newProbe->hasClosed() && [newMetrics[@"pcm"][@"frames"] unsignedLongLongValue] > 0 &&
        [newMetrics[@"playback"][@"poses"] unsignedLongLongValue] > 0 &&
        [newMetrics[@"playback"][@"voiced_poses"] unsignedLongLongValue] > 0 &&
        [newMetrics[@"playback"][@"peak_open"] doubleValue] > .02 &&
        newProbe->lastPoseZero() && audio.viseme == 0 && newStream &&
        newStream->clock->cancelled.load();
    BOOL triggerOK = triggered && triggerActive && !triggerCompleted && !triggerDone &&
        triggerOpen > .001 && triggerChunks >= 2 &&
        triggerPlayedMs >= 850 && triggerPlayedMs <= 1250;
    BOOL oldOK = triggerOK && oldReplacementOk && !oldProvider.completed &&
        [oldStop[@"callbacks_observed"] boolValue] &&
        [oldStop[@"zero_callback_present"] boolValue] &&
        [oldStop[@"zero_pose"] boolValue] && [oldStop[@"render_zero"] boolValue] &&
        [oldStop[@"watermark_stable"] boolValue] && [oldStop[@"timeline_stable"] boolValue] &&
        [oldStop[@"readable_frames"] unsignedLongLongValue] == 0 &&
        [oldStop[@"revision_ok"] boolValue] && [oldStop[@"graph_closed"] boolValue] &&
        [oldStop[@"clock_cancelled"] boolValue];
    NSMutableDictionary *metrics = [newMetrics mutableCopy];
    metrics[@"injection"] = injection;
    metrics[@"replace"] = @{
        @"main_call_ms": jsonNumber(callMs),
        @"old": oldMetrics,
        @"old_stop": oldStop,
        @"new_revision": @(audio.speechRevision),
        @"new_ok": @(newOK),
        @"old_ok": @(oldOK)
    };
    return finalizeCase(outDir, name, metrics, *newProbe, metal, oldOK && newOK);
}

static BOOL runFallback(const char *name, NSString *key, NSString *outDir, Renderer *metal) {
    bool isTimeout = !strcmp(name, "fallback-timeout");
    NSString *text = kLongText;
    NSData *keyData = [key dataUsingEncoding:NSUTF8StringEncoding];
    auto probe = std::make_shared<StreamProbe>();
    ProbeEngine *audio = [ProbeEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    configureEngineBlocks(audio, probe);
    setEnginePose(audio, probe);
    BailianRealtimeSpeechProvider *provider = makeProvider(text);
    if (!provider) return NO;
    bindProvider(probe, provider);
    [audio readApprovedReply:text provider:provider keychainAccount:provider.keychainAccount key:keyData];
    if (audio.last) probe->attachClock(audio.last->clock);
    NSMutableDictionary *injection = [NSMutableDictionary dictionary];
    injection[@"kind"] = isTimeout ? @"read_pause_idle_timeout" : @"task_cut";
    bool triggered = false;
    double triggerMono = -1, triggerPlayedMs = 0, triggerBytes = 0;
    double triggerOpen = 0, triggerViseme = 0, triggerChunks = 0;
    bool triggerActive = false, triggerCompleted = false, triggerDone = false;
    double deadline = probeMono() + 60;
    while (probeMono() < deadline && audio.reading) {
        if (activeMidstream(audio, *probe, provider, .15, !isTimeout, 1)) {
            double t = probeMono();
            AudioPlayback *pb = audio.last;
            double hz = pb && pb->clock ? pb->clock->hz : 0;
            uint64_t played = pb && pb->clock ? pb->clock->playedFrames() : 0;
            BOOL done = probe->hasResponseDone();
            BOOL active = [provider probeActive];
            BOOL comp = provider.completed;
            double open = probe->currentOpen();
            double viseme = probe->currentViseme();
            uint64_t chunks = probe->deltaCount();
            if (!done && active && !comp && hz > 0) {
                triggered = true;
                triggerMono = t;
                triggerPlayedMs = double(played) / hz * 1000.0;
                triggerBytes = double(provider.receivedAudioBytes);
                triggerActive = active;
                triggerCompleted = comp;
                triggerDone = done;
                triggerOpen = open;
                triggerViseme = viseme;
                triggerChunks = double(chunks);
                break;
            }
        }
        pumpRunLoop(audio, .002);
    }
    injection[@"triggered"] = @(triggered);
    if (!triggered) {
        injection[@"trigger_status"] = provider.completed ? @"completed_before_active" : @"timeout";
        if (audio.reading) [audio stop];
        pumpUntil(audio, 1.0, ^{ return !audio.reading; });
        probe->markMainEnd();
        NSMutableDictionary *metrics = [streamMetrics(*probe, provider, audio.last, name) mutableCopy];
        metrics[@"injection"] = injection;
        return finalizeCase(outDir, name, metrics, *probe, metal, NO);
    }
    injection[@"trigger_ms"] = relativeMS(triggerMono, probe->requestTime());
    injection[@"played_ms"] = jsonNumber(triggerPlayedMs);
    injection[@"received_bytes"] = @(uint64_t(triggerBytes));
    injection[@"provider_active"] = @(triggerActive);
    injection[@"provider_completed"] = @(triggerCompleted);
    injection[@"response_done_seen"] = @(triggerDone);
    injection[@"open"] = jsonNumber(triggerOpen);
    injection[@"viseme"] = jsonNumber(triggerViseme);
    injection[@"chunks"] = @(uint64_t(triggerChunks));
    double injectStart = probeMono();
    if (isTimeout) [provider probePauseRead:YES];
    else [provider probeCutTask];
    injection[@"inject_call_ms"] = jsonNumber((probeMono() - injectStart) * 1000.0);
    double failureDeadline = probeMono() + 20;
    while (probeMono() < failureDeadline && !(probe->hasFallback() && probe->hasFailed()))
        pumpRunLoop(audio, .002);
    double failedAt = probe->failedTime();
    double fallbackAt = probe->fallbackTime();
    BOOL fallbackObserved = probe->hasFallback() && probe->hasFailed();
    if (isTimeout && failedAt >= 0)
        injection[@"pause_to_failure_ms"] = jsonNumber((failedAt - injectStart) * 1000.0);
    double gapBudget = 0;
    if (isTimeout) {
        double configured = provider.idleTimeout;
        double gap = provider.audioGapTimeout;
        if (isfinite(configured) && configured < gap) gap = configured;
        gapBudget = gap * 1000.0;
        injection[@"audio_gap_budget_ms"] = jsonNumber(gapBudget);
    }
    double lastDelta = probe->lastDeltaTime();
    double lastDeltaToFailure = (failedAt >= 0 && lastDelta >= 0)
        ? (failedAt - lastDelta) * 1000.0 : -1;
    injection[@"last_delta_to_failure_ms"] = lastDeltaToFailure >= 0
        ? jsonNumber(lastDeltaToFailure) : (id)[NSNull null];
    if (failedAt >= 0)
        injection[@"trigger_to_failure_ms"] = jsonNumber((failedAt - triggerMono) * 1000.0);
    if (failedAt >= 0 && fallbackAt >= 0)
        injection[@"failure_to_fallback_ms"] = jsonNumber((fallbackAt - failedAt) * 1000.0);
    bool localVoiced = false, localCompleted = false, interrupted = false;
    NSDictionary *stopInfo = nil;
    const uint64_t fallbackFrames = probe->fallbackPlayedFrames();
    const double minLocalPlayback = .04; // require tens of ms of rendered local fallback
    if (fallbackObserved && !isTimeout) {
        bool ended = pumpUntil(audio, 90, ^{ return !audio.reading; });
        localCompleted = ended && !audio.reading && probe->hasFallback();
        if (!audio.reading) pumpUntil(audio, .5, ^{ return probe->hasClosed(); });
        probe->markMainEnd();
        localVoiced = probe->localFallbackReady(fallbackAt, fallbackFrames, minLocalPlayback);
    } else if (fallbackObserved) {
        bool ready = pumpUntil(audio, 18, ^{
            return audio.reading && probe->localFallbackReady(fallbackAt, fallbackFrames,
                                                              minLocalPlayback);
        });
        localVoiced = ready && probe->localFallbackReady(fallbackAt, fallbackFrames,
                                                         minLocalPlayback);
        if (localVoiced && audio.reading) {
            NSUInteger expectedRevision = audio.speechRevision + 1;
            AudioPlayback *stream = audio.last;
            double stopStart = probeMono();
            [audio stop];
            double callMs = (probeMono() - stopStart) * 1000.0;
            NSUInteger observedRevision = audio.speechRevision;
            size_t timelineAfter = probe->timelineCount();
            uint64_t watermark = stream && stream->clock ? stream->clock->written.load() : 0;
            stopInfo = collectCancellation(audio, *probe, provider, stream, stopStart, callMs,
                                           watermark, timelineAfter, expectedRevision,
                                           observedRevision, false);
            interrupted = true;
            probe->markMainEnd();
        } else if (audio.reading) {
            [audio stop];
            pumpUntil(audio, 1.0, ^{ return !audio.reading; });
        }
    }
    if (!audio.reading) pumpUntil(audio, .5, ^{ return probe->hasClosed(); });
    NSMutableDictionary *metrics = [streamMetrics(*probe, provider, audio.last, name) mutableCopy];
    uint64_t fallbackPlayed = 0, fallbackDiscarded = 0, fallbackSkip = 0;
    {
        std::lock_guard<std::mutex> guard(probe->lock);
        fallbackPlayed = probe->fallbackPlayed;
        fallbackDiscarded = probe->fallbackDiscarded;
        fallbackSkip = probe->fallbackSkip;
    }
    double hzValue = probe->fallbackHz;
    uint64_t totalPlayed = [metrics[@"playback"][@"played_frames"] unsignedLongLongValue];
    uint64_t postPlayed = totalPlayed > fallbackPlayed ? totalPlayed - fallbackPlayed : 0;
    NSDictionary *fallback = @{
        @"observed": @(fallbackObserved),
        @"failure_ms": relativeMS(failedAt, probe->requestTime()),
        @"fallback_ms": relativeMS(fallbackAt, probe->requestTime()),
        @"played_prefix_frames": @(fallbackPlayed),
        @"played_prefix_ms": jsonNumber(hzValue > 0 ? double(fallbackPlayed) / hzValue * 1000.0 : 0),
        @"discarded_frames": @(fallbackDiscarded),
        @"discarded_ms": jsonNumber(hzValue > 0 ? double(fallbackDiscarded) / hzValue * 1000.0 : 0),
        @"skip_prefix_frames": @(fallbackSkip),
        @"skip_prefix_ms": jsonNumber(hzValue > 0 ? double(fallbackSkip) / hzValue * 1000.0 : 0),
        @"hz": jsonNumber(hzValue),
        @"local_voiced": @(localVoiced),
        @"local_completed": @(localCompleted),
        @"interrupted": @(interrupted),
        @"post_fallback_played_frames": @(postPlayed),
        @"post_fallback_played_ms": jsonNumber(
            hzValue > 0 ? double(postPlayed) / hzValue * 1000.0 : 0)
    };
    metrics[@"injection"] = injection;
    metrics[@"fallback"] = fallback;
    metrics[@"join"] = joinMetrics(*probe);
    if (stopInfo) metrics[@"stop"] = stopInfo;
    BOOL joinObserved = [metrics[@"join"][@"observed"] boolValue];
    BOOL localSamples = [metrics[@"join"][@"local_nonzero_samples"] unsignedLongLongValue] > 0;
    BOOL common = fallbackObserved && !provider.completed && fallbackPlayed > 0 &&
        fallbackSkip == fallbackPlayed && hzValue > 0 && localVoiced &&
        joinObserved && localSamples &&
        postPlayed >= uint64_t(ceil(hzValue * minLocalPlayback)) &&
        !probe->hasResponseDone();
    BOOL ok = NO;
    if (common && !isTimeout) {
        ok = localCompleted && [metrics[@"fell_back"] boolValue] &&
             triggerActive && !triggerCompleted && !triggerDone &&
             triggerOpen > .001 && triggerChunks >= 1;
    } else if (common && isTimeout) {
        BOOL stopOK = stopInfo && [stopInfo[@"zero_pose"] boolValue] &&
            [stopInfo[@"zero_callback_present"] boolValue] &&
            [stopInfo[@"render_zero"] boolValue] &&
            [stopInfo[@"watermark_stable"] boolValue] &&
            [stopInfo[@"timeline_stable"] boolValue] &&
            [stopInfo[@"revision_ok"] boolValue] &&
            [stopInfo[@"graph_closed"] boolValue] &&
            [stopInfo[@"clock_cancelled"] boolValue] &&
            [stopInfo[@"readable_frames"] unsignedLongLongValue] == 0 &&
            audio.viseme == 0;
        double toleranceLow = gapBudget - 200.0;
        double toleranceHigh = gapBudget + 600.0;
        ok = interrupted && stopOK && gapBudget > 0 &&
             lastDeltaToFailure >= toleranceLow && lastDeltaToFailure <= toleranceHigh;
    }
    return finalizeCase(outDir, name, metrics, *probe, metal, ok);
}

static BOOL runCase(const char *name, NSString *key, NSString *outDir, Renderer *metal) {
    @autoreleasepool {
        CaseKind kind = caseKindFor(name);
        switch (kind) {
            case KindNormal: return runNormal(name, key, outDir, metal);
            case KindStop: return runStop(name, key, outDir, metal);
            case KindReplace: return runReplace(name, key, outDir, metal);
            case KindFallbackCut:
            case KindFallbackTimeout: return runFallback(name, key, outDir, metal);
        }
        return NO;
    }
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 1) {
            NSString *key = NSProcessInfo.processInfo.environment[@"dashscope_api_key"];
            if (!key.length) {
                fprintf(stderr, "missing dashscope_api_key in the process environment\n");
                return 2;
            }
            int code = 0;
            runLegacy(key, &code);
            return code;
        }
        bool suite = false;
        NSString *outDir = nil, *casesArg = nil, *portrait = nil;
        for (int i = 1; i < argc; ++i) {
            if (!strcmp(argv[i], "--suite") && i + 1 < argc) {
                suite = true;
                outDir = [NSString stringWithUTF8String:argv[++i]];
            } else if (!strcmp(argv[i], "--cases") && i + 1 < argc) {
                casesArg = [NSString stringWithUTF8String:argv[++i]];
            } else if (!strcmp(argv[i], "--portrait") && i + 1 < argc) {
                portrait = [NSString stringWithUTF8String:argv[++i]];
            } else {
                fprintf(stderr, "usage: voice_cloud_probe.sh --suite OUT [--cases a,b] [--portrait FILE]\n");
                return 2;
            }
        }
        if (!suite || !outDir.length) {
            fprintf(stderr, "usage: voice_cloud_probe.sh --suite OUT [--cases a,b] [--portrait FILE]\n");
            return 2;
        }
        NSString *key = NSProcessInfo.processInfo.environment[@"dashscope_api_key"];
        if (!key.length) {
            fprintf(stderr, "missing dashscope_api_key in the process environment\n");
            return 2;
        }
        std::vector<std::string> selected;
        if (casesArg.length) {
            for (NSString *part in [casesArg componentsSeparatedByString:@","]) {
                std::string value = part.UTF8String ?: "";
                if (!caseNameExists(value)) {
                    fprintf(stderr, "unknown suite case\n");
                    return 2;
                }
                selected.push_back(value);
            }
        } else {
            for (size_t i = 0; kCaseNames[i]; ++i) selected.push_back(kCaseNames[i]);
        }
        if (selected.empty()) {
            fprintf(stderr, "unknown suite case\n");
            return 2;
        }
        NSError *error = nil;
        if (![NSFileManager.defaultManager createDirectoryAtPath:outDir
                                     withIntermediateDirectories:YES
                                                      attributes:nil
                                                           error:&error]) {
            fprintf(stderr, "FAIL cloud suite output directory\n");
            return 2;
        }
        std::shared_ptr<Renderer> metal;
        if (portrait.length) {
            if (![NSFileManager.defaultManager fileExistsAtPath:portrait] ||
                ![NSFileManager.defaultManager fileExistsAtPath:@AETHERIA_AUDIT_SHADER]) {
                fprintf(stderr, "FAIL cloud suite portrait or shader missing\n");
                return 2;
            }
            metal = std::make_shared<Renderer>();
            metal->dev = MTLCreateSystemDefaultDevice();
            if (!metal->dev) {
                fprintf(stderr, "FAIL cloud suite Metal device\n");
                return 2;
            }
            metal->load(portrait);
            if (!metal->pool.floating || !metal->pool.floating[@"portrait"]) {
                fprintf(stderr, "FAIL cloud suite portrait package\n");
                return 2;
            }
            metal->setup(@AETHERIA_AUDIT_SHADER);
        }
        int failures = 0;
        for (const auto &name : selected) {
            if (!runCase(name.c_str(), key, outDir, metal.get())) failures++;
        }
        printf("%s cloud suite cases=%lu failures=%d\n",
               failures ? "FAIL" : "PASS", (unsigned long)selected.size(), failures);
        return failures ? 1 : 0;
    }
}
