// Standalone manual host for real push-to-talk ASR. Only --listen starts the
// microphone; --selftest and --status never prompt or record. Built as an app
// bundle by voice_host.sh with microphone and speech usage descriptions.
#import <Foundation/Foundation.h>
#import "VoiceInput.h"
#import "Audio.h"
#include <cstdio>

static void printState(VoiceInputController *controller) {
    const char *state = "idle";
    switch (controller.state) {
        case VoiceInputStateRequestingPermission: state = "requestingPermission"; break;
        case VoiceInputStateListening: state = "listening"; break;
        case VoiceInputStateTranscribing: state = "transcribing"; break;
        case VoiceInputStateError: state = "error"; break;
        default: break;
    }
    printf("state=%s error=%ld micAuth=%ld speechAuth=%ld mic=%d onDevice=%d\n",
           state, (long)controller.lastError,
           (long)controller.microphoneAuthorization, (long)controller.speechAuthorization,
           controller.microphoneAvailable, controller.onDeviceRecognitionSupported);
    fflush(stdout);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        BOOL listen = NO;
        BOOL status = NO;
        double seconds = 4;
        for (int i = 1; i < argc; ++i) {
            NSString *argument = @(argv[i]);
            if ([argument isEqual:@"--listen"]) {
                listen = YES;
                if (i + 1 < argc && argv[i + 1][0] != '-') {
                    i++;
                    seconds = atof(argv[i]);
                }
            } else if ([argument isEqual:@"--status"]) {
                status = YES;
            } else if ([argument isEqual:@"--selftest"]) {
                listen = NO;
                status = NO;
            } else {
                fprintf(stderr, "usage: VoiceHost [--selftest | --status | --listen [seconds]]\n");
                return 2;
            }
        }
        NSDictionary *info = NSBundle.mainBundle.infoDictionary;
        NSString *microphone = info[@"NSMicrophoneUsageDescription"];
        NSString *speech = info[@"NSSpeechRecognitionUsageDescription"];
        BOOL usage = [microphone isKindOfClass:NSString.class] && microphone.length > 0 &&
                     [speech isKindOfClass:NSString.class] && speech.length > 0;
        if (!listen && !status) {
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
        if (status) {
            printState(controller);
            return 0;
        }
        if (seconds < 1) seconds = 1;
        if (seconds > 25) seconds = 25;
        __block BOOL done = NO;
        __block int code = 0;
        controller.onStateChange = ^(VoiceInputController *item) {
            printState(item);
            if (item.state == VoiceInputStateIdle || item.state == VoiceInputStateError) {
                if (item.state == VoiceInputStateError) code = 4;
                done = YES;
            }
        };
        controller.onTranscript = ^(NSString *text, BOOL isFinal) {
            printf("transcript final=%d text=%s\n", isFinal, text.UTF8String);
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
