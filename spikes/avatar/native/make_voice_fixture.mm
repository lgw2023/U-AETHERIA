// Build-time test helper. Generates a real local AVSpeech Mandarin PCM fixture
// in TMPDIR for the mock streaming server; no audio fixture is committed.
#import <AVFoundation/AVFoundation.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <memory>
#include <mutex>
#include <vector>
#include "SpeechShape.hpp"

static const char *kFixtureText = "妈妈，米，乌，鹅，波。";

struct FixtureCollector {
    std::mutex lock;
    std::vector<float> source;
    double sourceRate = 0;
    std::atomic<bool> finished{false};
};

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "usage: make_voice_fixture OUTPUT.pcm\n");
            return 2;
        }
        AVSpeechSynthesisVoice *voice = nil;
        for (AVSpeechSynthesisVoice *candidate in AVSpeechSynthesisVoice.speechVoices) {
            if (![candidate.identifier hasPrefix:@"com.apple.voice."] ||
                ![candidate.language hasPrefix:@"zh-"]) continue;
            if ([candidate.language isEqual:@"zh-CN"]) { voice = candidate; break; }
            if (!voice) voice = candidate;
        }
        if (!voice) {
            fprintf(stderr, "SKIP no installed Chinese AVSpeech voice\n");
            return 3;
        }
        auto collector = std::make_shared<FixtureCollector>();
        AVSpeechSynthesizer *synth = [AVSpeechSynthesizer new];
        AVSpeechUtterance *utterance = [AVSpeechUtterance speechUtteranceWithString:@(kFixtureText)];
        utterance.voice = voice;
        utterance.rate = AVSpeechUtteranceDefaultSpeechRate;
        [synth writeUtterance:utterance toBufferCallback:^(AVAudioBuffer *buffer) {
            @autoreleasepool {
                if (![buffer isKindOfClass:AVAudioPCMBuffer.class]) {
                    collector->finished = true;
                    return;
                }
                AVAudioPCMBuffer *pcm = (AVAudioPCMBuffer *)buffer;
                unsigned frames = pcm.frameLength;
                if (!frames) {
                    collector->finished = true;
                    return;
                }
                if (pcm.format.channelCount != 1) return;
                std::lock_guard<std::mutex> guard(collector->lock);
                if (!collector->sourceRate) collector->sourceRate = pcm.format.sampleRate;
                if (collector->sourceRate != pcm.format.sampleRate) return;
                if (pcm.floatChannelData) {
                    const float *x = pcm.floatChannelData[0];
                    collector->source.insert(collector->source.end(), x, x + frames);
                } else if (pcm.int16ChannelData) {
                    const int16_t *x = pcm.int16ChannelData[0];
                    for (unsigned i = 0; i < frames; ++i)
                        collector->source.push_back(float(x[i]) / 32768.0f);
                }
            }
        }];
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:15];
        while (!collector->finished && deadline.timeIntervalSinceNow > 0)
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.01]];
        if (!collector->finished) {
            fprintf(stderr, "FAIL local speech fixture timed out\n");
            return 4;
        }
        std::lock_guard<std::mutex> guard(collector->lock);
        const std::vector<float> &source = collector->source;
        double sourceRate = collector->sourceRate;
        if (!(sourceRate > 0) || source.size() < 2400) {
            fprintf(stderr, "FAIL local speech fixture empty\n");
            return 4;
        }
        constexpr double targetRate = 24000;
        double ratio = targetRate / sourceRate;
        size_t frames = (size_t)floor((source.size() - 1) * ratio) + 1;
        std::vector<float> converted(frames);
        for (size_t i = 0; i < frames; ++i) {
            double pos = i / ratio;
            size_t index = (size_t)floor(pos);
            double fraction = pos - index;
            if (index + 1 >= source.size()) {
                converted[i] = source.back();
            } else {
                converted[i] = float(source[index] * (1.0 - fraction) + source[index + 1] * fraction);
            }
        }
        SpeechShape shape;
        shape.configure(targetRate);
        unsigned mask = 0;
        for (uint64_t end = shape.hop; end <= converted.size(); end += shape.hop) {
            unsigned char tag = shape.classify(converted.data(), (unsigned)converted.size(), end);
            shape.tags[end % SpeechShape::blocks] = tag;
            mask |= 1u << tag;
        }
        if ((mask & 0x7c) != 0x7c) {
            fprintf(stderr, "FAIL fixture shape mask=0x%x (need A I U E O 2..6)\n", mask);
            return 5;
        }
        NSMutableData *pcm = [NSMutableData dataWithLength:converted.size() * 2];
        int16_t *output = (int16_t *)pcm.mutableBytes;
        for (size_t i = 0; i < converted.size(); ++i) {
            float value = std::clamp(converted[i], -1.f, 1.f);
            output[i] = (int16_t)lrintf(value * 32767.f);
#if __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
            output[i] = (int16_t)(((output[i] & 0xff) << 8) | ((output[i] >> 8) & 0xff));
#endif
        }
        NSError *writeError = nil;
        if (![pcm writeToFile:@(argv[1]) options:0 error:&writeError]) {
            fprintf(stderr, "FAIL fixture write: %s\n", writeError.localizedDescription.UTF8String);
            return 6;
        }
        printf("fixture voice=%s sourceHz=%.0f frames=%zu bytes=%zu shapes=0x%x\n",
               voice.identifier.UTF8String, sourceRate, frames, pcm.length, mask);
        return 0;
    }
}
