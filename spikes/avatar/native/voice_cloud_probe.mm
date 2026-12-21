// Explicit opt-in real-cloud probe. Never built into the product and never
// run by automated tests. The key is read only from the process environment
// variable dashscope_api_key, is never written to disk/log/argv, and only the
// fixed official Bailian endpoint and fixed public phrase are used.
#import "Audio.mm"
#include "OfflinePlayback.inc"
#import "VoiceProvider.h"
#include <algorithm>
#include <cmath>
#include <cstdio>

@interface ProbeEngine : AudioEngine
@property (nonatomic) AudioDeviceID route;
@property (nonatomic, strong) OfflinePlayback *last;
@end
@implementation ProbeEngine
- (AudioPlayback *)makePlayback {
    self.last = [OfflinePlayback new];
    self.last.route = self.route;
    return self.last;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        (void)argc;
        (void)argv;
        NSString *key = NSProcessInfo.processInfo.environment[@"dashscope_api_key"];
        if (!key.length) {
            fprintf(stderr, "missing dashscope_api_key in the process environment\n");
            return 2;
        }
        NSString *text = @"妈妈，米，乌，鹅，波。";
        NSURL *endpoint = [BailianRealtimeSpeechProvider officialEndpoint];
        AudioSpeechConsent *consent = [AudioSpeechConsent consentForText:text
            profile:@"voice-cloud-probe" endpoint:endpoint];
        if (!consent) {
            fprintf(stderr, "FAIL probe consent\n");
            return 3;
        }
        BailianRealtimeSpeechProvider *provider = [[BailianRealtimeSpeechProvider alloc] initWithConsent:consent];
        if (!provider) {
            fprintf(stderr, "FAIL probe provider\n");
            return 3;
        }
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
            return 4;
        }
        if (!provider.completed || provider.receivedAudioBytes == 0) {
            fprintf(stderr, "FAIL cloud provider did not complete real audio (completed=%d bytes=%llu)\n",
                    provider.completed, (unsigned long long)provider.receivedAudioBytes);
            return 5;
        }
        if (poses == 0 || voiced == 0 || peakOpen <= .02f ||
            audio.viseme != 0 || lastOpen != 0 || lastViseme != 0) {
            fprintf(stderr, "FAIL cloud PCM did not drive mouth/viseme "
                    "(poses=%d voiced=%d peak=%.3f viseme=%u lastOpen=%.3f)\n",
                    poses, voiced, peakOpen, audio.viseme, lastOpen);
            return 6;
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
                return 7;
            }
            printf("timeline csv=%s rows=%lu\n", csvPath.UTF8String,
                   (unsigned long)([timeline componentsSeparatedByString:@"\n"].count - 2));
        }
        return 0;
    }
}
