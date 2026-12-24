// Offline ASR controller tests with injected permissions, capture and result
// callbacks; no microphone, TCC prompt or speech service is touched.
#import "Audio.mm"
#import "VoiceInput.mm"
#import "DockNativeVoiceInputService.mm"
#include "OfflinePlayback.inc"
#include <cstdio>

#define REQUIRE(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition); \
        exit(1); \
    } \
} while (0)

static void waitUntil(BOOL (^condition)(void), double timeout = 3) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (!condition() && deadline.timeIntervalSinceNow > 0)
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.003]];
}

@interface FakeVoice : VoiceInputController
@property (nonatomic) BOOL usageOK;
@property (nonatomic) BOOL micPresent;
@property (nonatomic) AVAuthorizationStatus micStatus;
@property (nonatomic) SFSpeechRecognizerAuthorizationStatus speechStatus;
@property (nonatomic) BOOL available;
@property (nonatomic) BOOL onDevice;
@property (nonatomic) BOOL micGrant;
@property (nonatomic) BOOL speechGrant;
@property (nonatomic) BOOL startTaskOK;
@property (nonatomic) BOOL startCaptureOK;
@property (nonatomic) BOOL deferMic;
@property (nonatomic) BOOL updateStatusOnGrant;
@property (nonatomic) int micRequests, speechRequests, taskStarts, taskCancels, endAudioCalls;
@property (nonatomic) int captureStarts, captureStops;
@property (nonatomic, strong) SFSpeechAudioBufferRecognitionRequest *captureRequest;
@property (nonatomic, strong) SFSpeechAudioBufferRecognitionRequest *taskRequest;
@property (nonatomic, copy) void (^taskHandler)(SFSpeechRecognitionResult *, NSError *);
@property (nonatomic, copy) void (^pendingMic)(BOOL);
@end

@implementation FakeVoice
- (instancetype)initWithLocaleIdentifier:(NSString *)localeIdentifier {
    if ((self = [super initWithLocaleIdentifier:localeIdentifier])) {
        _usageOK = YES;
        _micPresent = YES;
        _micStatus = AVAuthorizationStatusAuthorized;
        _speechStatus = SFSpeechRecognizerAuthorizationStatusAuthorized;
        _available = YES;
        _onDevice = YES;
        _micGrant = YES;
        _speechGrant = YES;
        _startTaskOK = YES;
        _startCaptureOK = YES;
        _updateStatusOnGrant = YES;
    }
    return self;
}
- (BOOL)hasRequiredUsageDescriptions { return self.usageOK; }
- (AVAuthorizationStatus)currentMicrophoneAuthorization { return self.micStatus; }
- (SFSpeechRecognizerAuthorizationStatus)currentSpeechAuthorization { return self.speechStatus; }
- (BOOL)hasMicrophone { return self.micPresent; }
- (BOOL)recognitionAvailable { return self.available; }
- (BOOL)recognizerSupportsOnDevice { return self.onDevice; }
- (void)requestMicrophoneAccess:(void (^)(BOOL))completion {
    self.micRequests++;
    __weak FakeVoice *weak = self;
    void (^done)(BOOL) = ^(BOOL granted) {
        FakeVoice *strong = weak;
        if (strong && strong.updateStatusOnGrant)
            strong.micStatus = granted ? AVAuthorizationStatusAuthorized : AVAuthorizationStatusDenied;
        completion(granted);
    };
    if (self.deferMic) self.pendingMic = done;
    else done(self.micGrant);
}
- (void)requestSpeechAccess:(void (^)(BOOL))completion {
    self.speechRequests++;
    if (self.updateStatusOnGrant)
        self.speechStatus = self.speechGrant
            ? SFSpeechRecognizerAuthorizationStatusAuthorized
            : SFSpeechRecognizerAuthorizationStatusDenied;
    completion(self.speechGrant);
}
- (id)startRecognitionTaskForRequest:(SFSpeechAudioBufferRecognitionRequest *)request
                       resultHandler:(void (^)(SFSpeechRecognitionResult * _Nullable,
                                              NSError * _Nullable))handler {
    self.taskStarts++;
    self.taskHandler = handler;
    self.taskRequest = request;
    return self.startTaskOK ? [NSObject new] : nil;
}
- (void)cancelRecognitionTask:(id)task {
    if (task) self.taskCancels++;
}
- (BOOL)startCaptureForRequest:(SFSpeechAudioBufferRecognitionRequest *)request error:(NSError **)error {
    self.captureStarts++;
    self.captureRequest = request;
    if (!self.startCaptureOK) {
        if (error) *error = [NSError errorWithDomain:@"fake" code:1 userInfo:nil];
        return NO;
    }
    return YES;
}
- (void)stopCapture { self.captureStops++; }
- (void)endAudioForRequest:(SFSpeechAudioBufferRecognitionRequest *)request {
    self.endAudioCalls++;
    [request endAudio];
}
- (NSString *)transcriptForResult:(SFSpeechRecognitionResult *)result {
    return ((NSDictionary *)result)[@"text"];
}
- (BOOL)resultIsFinal:(SFSpeechRecognitionResult *)result {
    return [((NSDictionary *)result)[@"final"] boolValue];
}
@end

static SFSpeechRecognitionResult *fakeResult(NSString *text, BOOL final) {
    return (SFSpeechRecognitionResult *)@{@"text": text ?: @"", @"final": @(final)};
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

@interface BudgetEngine : AudioEngine
@property (nonatomic) NSTimeInterval budget;
@property (nonatomic) BOOL active;
@end
@implementation BudgetEngine
- (NSTimeInterval)stopWithResidualBudget {
    BOOL wasActive = self.active;
    self.active = NO;
    return wasActive ? self.budget : 0;
}
@end

@interface BudgetOfflinePlayback : OfflinePlayback
@property (nonatomic) NSTimeInterval budget;
@end
@implementation BudgetOfflinePlayback
- (NSTimeInterval)outputStopBudgetSeconds { return self.budget; }
@end

@interface DeadlineEngine : AudioEngine
@property (nonatomic, strong) BudgetOfflinePlayback *last;
@end
@implementation DeadlineEngine
- (AudioPlayback *)makePlayback {
    self.last = [BudgetOfflinePlayback new];
    self.last.route = 1;
    self.last.budget = .07;
    return self.last;
}
@end

static void pump(double seconds) {
    [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
}

static AVAudioPCMBuffer *testPCM(float level) {
    auto format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:24000 channels:1];
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:240];
    pcm.frameLength = 240;
    std::fill_n(pcm.floatChannelData[0], 240, level);
    return pcm;
}

static void testTestInputAndResidualDelay(void) {
    { // Test input fails closed without Speech authorization and never prompts.
        FakeVoice *voice = [FakeVoice new];
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        NSError *error = nil;
        REQUIRE(![voice startTestInputWithError:&error]);
        REQUIRE(error != nil && voice.state == VoiceInputStateError &&
                voice.lastError == VoiceInputErrorSpeechDenied);
        REQUIRE(voice.speechRequests == 0 && voice.micRequests == 0);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0 && !voice.isCapturing);
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusAuthorized;
        voice.onDevice = NO;
        error = nil;
        REQUIRE(![voice startTestInputWithError:&error]);
        REQUIRE(voice.state == VoiceInputStateError &&
                voice.lastError == VoiceInputErrorOnDeviceUnsupported);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
        voice.onDevice = YES;
        voice.startTaskOK = NO;
        REQUIRE(![voice startTestInputWithError:&error]);
        REQUIRE(voice.state == VoiceInputStateError &&
                voice.lastError == VoiceInputErrorRecognitionFailed);
        REQUIRE(voice.taskStarts == 1 && voice.captureStarts == 0);
    }
    { // Test input uses the same on-device request path and accepts memory PCM.
        FakeVoice *voice = [FakeVoice new];
        __block int started = 0, firstBuffers = 0;
        voice.onCaptureStarted = ^{ started++; };
        voice.onFirstCaptureBuffer = ^{ firstBuffers++; };
        NSError *error = nil;
        REQUIRE([voice startTestInputWithError:&error]);
        REQUIRE(voice.state == VoiceInputStateListening && voice.isCapturing);
        REQUIRE(voice.taskStarts == 1 && voice.captureStarts == 0 && voice.micRequests == 0);
        REQUIRE(voice.taskRequest.requiresOnDeviceRecognition == YES);
        REQUIRE(voice.taskRequest.shouldReportPartialResults);
        REQUIRE(voice.taskRequest.taskHint == SFSpeechRecognitionTaskHintDictation);
        REQUIRE(started == 1 && firstBuffers == 0);
        REQUIRE([voice appendTestInputBuffer:testPCM(.2f)]);
        REQUIRE(firstBuffers == 1);
        REQUIRE([voice appendTestInputBuffer:testPCM(.2f)]);
        REQUIRE(firstBuffers == 1);
        NSError *secondError = nil;
        REQUIRE(![voice startTestInputWithError:&secondError]);
        [voice releasePushToTalk];
        REQUIRE(voice.state == VoiceInputStateTranscribing);
        REQUIRE(![voice appendTestInputBuffer:testPCM(.2f)]);
        REQUIRE(voice.endAudioCalls == 1 && voice.captureStops == 0);
        voice.taskHandler(fakeResult(@"测试", YES), nil);
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.endAudioCalls == 1 && voice.taskCancels == 1);
    }
    { // Absolute monotonic deadline: repeated press cannot bypass when engine returns 0.
        BudgetEngine *engine = [BudgetEngine new];
        engine.budget = .08;
        engine.active = YES;
        FakeVoice *voice = [FakeVoice new];
        voice.audioEngine = engine;
        double t0 = voiceMonoSeconds();
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle && !voice.isCapturing);
        REQUIRE(voice.captureStarts == 0 && voice.taskStarts == 0);
        REQUIRE(voice.inputProtectionRemaining > .05);
        [voice press]; // engine already stopped: stopWithResidualBudget returns 0
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        REQUIRE(voice.inputProtectionRemaining > .03);
        [voice press];
        REQUIRE(voice.captureStarts == 0 && voice.taskStarts == 0);
        waitUntil(^{ return voice.state == VoiceInputStateListening; }, 1);
        REQUIRE(voice.state == VoiceInputStateListening);
        double elapsed = voiceMonoSeconds() - t0;
        REQUIRE(elapsed >= .065 && voice.captureStarts == 1 && voice.taskStarts == 1);
        [voice cancel];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStops == 1);
    }
    { // Release or cancel during protection then re-press still waits for same deadline.
        BudgetEngine *engine = [BudgetEngine new];
        FakeVoice *voice = [FakeVoice new];
        voice.audioEngine = engine;
        engine.budget = .10;
        engine.active = YES;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        [voice releasePushToTalk];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        REQUIRE(voice.inputProtectionRemaining > .07);
        [voice press]; // engine inactive, absolute deadline still blocks early capture
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        pump(.03);
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        waitUntil(^{ return voice.state == VoiceInputStateListening; }, 1);
        REQUIRE(voice.captureStarts == 1 && voice.taskStarts == 1);
        [voice cancel];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStops == 1);

        engine.budget = .10;
        engine.active = YES;
        [voice press];
        [voice cancel]; // cancel during protection
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 1);
        REQUIRE(voice.inputProtectionRemaining > .07);
        [voice press]; // new press while still protected
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 1);
        pump(.03);
        REQUIRE(voice.captureStarts == 1);
        waitUntil(^{ return voice.state == VoiceInputStateListening; }, 1);
        REQUIRE(voice.captureStarts == 2 && voice.taskStarts == 2);
        [voice cancel];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStops == 2);
    }
    { // Replacement-like active playback extends to max absolute deadline, not sum.
        BudgetEngine *engine = [BudgetEngine new];
        engine.budget = .10;
        engine.active = YES;
        FakeVoice *voice = [FakeVoice new];
        voice.audioEngine = engine;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle);
        pump(.01);
        engine.active = YES; // replacement/new output starts while old protection runs
        engine.budget = .10;
        double t1 = voiceMonoSeconds();
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        REQUIRE(voice.inputProtectionRemaining <= .13); // max deadline, not .10 + .10
        pump(.04);
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        waitUntil(^{ return voice.state == VoiceInputStateListening; }, 1);
        double fromSecond = voiceMonoSeconds() - t1;
        REQUIRE(voice.captureStarts == 1 && fromSecond < .17);
        [voice cancel];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStops == 1);
    }
    { // External stop immediately followed by press still observes engine deadline.
        DeadlineEngine *audio = [DeadlineEngine new];
        audio.readReplies = YES;
        __block BOOL voiced = NO;
        audio.onPose = ^(double seconds, float open) {
            if (open > 0) voiced = YES;
        };
        [audio readReply:@"早上好。"];
        waitUntil(^{ return audio.reading && voiced; }, 6);
        REQUIRE(audio.reading && voiced);
        NSTimeInterval residual = [audio stopWithResidualBudget];
        REQUIRE(residual > .02 && !audio.reading);
        NSTimeInterval repeated = [audio stopWithResidualBudget];
        REQUIRE(repeated > .005 && repeated <= residual + .001);
        FakeVoice *voice = [FakeVoice new];
        voice.audioEngine = audio;
        double t0 = voiceMonoSeconds();
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle && voice.captureStarts == 0);
        REQUIRE(voice.inputProtectionRemaining > .01);
        waitUntil(^{ return voice.state == VoiceInputStateListening; }, 1);
        REQUIRE(voice.captureStarts == 1);
        REQUIRE(voiceMonoSeconds() - t0 >= residual * .5);
        [voice cancel];
        puts("PASS absolute protection deadline blocks repeated/replaced/external-stop early capture");
    }
    puts("PASS test input authorization, request path, PCM feed and cleanup");
}

static void testDefaultsAndFailClosed(void) {
    FakeVoice *base = [FakeVoice new];
    REQUIRE(base.state == VoiceInputStateIdle);
    REQUIRE(base.lastError == VoiceInputErrorNone);
    REQUIRE([base.localeIdentifier isEqual:@"zh-CN"]);
    REQUIRE(base.maximumListeningDuration == 30);
    REQUIRE(base.transcriptionTimeout == 8);
    REQUIRE(!base.isCapturing);
    REQUIRE(base.microphoneAuthorization == AVAuthorizationStatusAuthorized);
    REQUIRE(base.speechAuthorization == SFSpeechRecognizerAuthorizationStatusAuthorized);
    REQUIRE(base.microphoneAvailable);
    REQUIRE(base.onDeviceRecognitionSupported);
    REQUIRE(voiceBoundedTimeout(-1, 30, 120) == 30);
    REQUIRE(voiceBoundedTimeout(0, 30, 120) == 30);
    REQUIRE(voiceBoundedTimeout(NAN, 30, 120) == 30);
    REQUIRE(voiceBoundedTimeout(INFINITY, 30, 120) == 30);
    REQUIRE(voiceBoundedTimeout(.05, 30, 120) == .05);
    REQUIRE(voiceBoundedTimeout(500, 30, 120) == 120);

    { // Missing Info.plist usage descriptions fail closed before any TCC request.
        FakeVoice *voice = [FakeVoice new];
        voice.usageOK = NO;
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        NSMutableArray *states = [NSMutableArray array];
        voice.onStateChange = ^(VoiceInputController *controller) {
            REQUIRE(NSThread.isMainThread);
            [states addObject:@(controller.state)];
        };
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError);
        REQUIRE(voice.lastError == VoiceInputErrorMissingUsageDescription);
        REQUIRE(voice.micRequests == 0 && voice.speechRequests == 0);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
        REQUIRE(states.count == 1 && [states.lastObject integerValue] == VoiceInputStateError);
    }
    { // No microphone.
        FakeVoice *voice = [FakeVoice new];
        voice.micPresent = NO;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorNoMicrophone);
        REQUIRE(voice.micRequests == 0 && voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Microphone denied.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusDenied;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorMicrophoneDenied);
        REQUIRE(voice.speechRequests == 0 && voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Speech recognition denied.
        FakeVoice *voice = [FakeVoice new];
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusDenied;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorSpeechDenied);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Recognizer unavailable.
        FakeVoice *voice = [FakeVoice new];
        voice.available = NO;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorUnsupported);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // On-device unsupported always fails closed; there is no off-device fallback.
        FakeVoice *voice = [FakeVoice new];
        voice.onDevice = NO;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorOnDeviceUnsupported);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
        REQUIRE(voice.captureRequest == nil);
    }
    { // Permission request: microphone then speech, with state notifications.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        NSMutableArray *states = [NSMutableArray array];
        voice.onStateChange = ^(VoiceInputController *controller) {
            [states addObject:@(controller.state)];
        };
        [voice press];
        REQUIRE(voice.micRequests == 1 && voice.speechRequests == 1);
        REQUIRE(voice.state == VoiceInputStateListening);
        REQUIRE(voice.captureStarts == 1 && voice.taskStarts == 1);
        REQUIRE([states containsObject:@(VoiceInputStateRequestingPermission)]);
        REQUIRE([(NSNumber *)states.lastObject integerValue] == VoiceInputStateListening);
        REQUIRE(voice.captureRequest.requiresOnDeviceRecognition == YES);
        REQUIRE(voice.captureRequest.shouldReportPartialResults);
        REQUIRE(voice.captureRequest.taskHint == SFSpeechRecognitionTaskHintDictation);
        [voice cancel];
        REQUIRE(voice.endAudioCalls == 1);
    }
    { // Microphone denied during request: never asks speech or starts capture.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        voice.micGrant = NO;
        [voice press];
        REQUIRE(voice.micRequests == 1 && voice.speechRequests == 0);
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorMicrophoneDenied);
        REQUIRE(voice.captureStarts == 0 && voice.taskStarts == 0);
    }
    { // Speech denied during request.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusAuthorized;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        voice.speechGrant = NO;
        [voice press];
        REQUIRE(voice.micRequests == 0 && voice.speechRequests == 1);
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorSpeechDenied);
        REQUIRE(voice.captureStarts == 0 && voice.taskStarts == 0);
    }
    { // Release while permission UI is pending cancels and ignores late grant.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.deferMic = YES;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateRequestingPermission);
        [voice releasePushToTalk];
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.pendingMic != nil);
        voice.pendingMic(YES);
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.speechRequests == 0 && voice.captureStarts == 0 && voice.taskStarts == 0);
    }
    { // A grant callback does not bypass the post-wait permission/mic recheck.
        FakeVoice *voice = [FakeVoice new];
        voice.updateStatusOnGrant = NO;
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusAuthorized;
        voice.micGrant = YES;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError &&
                voice.lastError == VoiceInputErrorMicrophoneDenied);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Speech grant callback still requires Authorized on recheck.
        FakeVoice *voice = [FakeVoice new];
        voice.updateStatusOnGrant = NO;
        voice.micStatus = AVAuthorizationStatusAuthorized;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
        voice.speechGrant = YES;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError &&
                voice.lastError == VoiceInputErrorSpeechDenied);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Synchronous cancel inside RequestingPermission notification skips requests.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusNotDetermined;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusAuthorized;
        voice.onStateChange = ^(VoiceInputController *controller) {
            if (controller.state == VoiceInputStateRequestingPermission) [controller cancel];
        };
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.micRequests == 0 && voice.speechRequests == 0);
        REQUIRE(voice.taskStarts == 0 && voice.captureStarts == 0);
    }
    { // Synchronous cancel when Listening is announced cleans capture/task.
        FakeVoice *voice = [FakeVoice new];
        voice.onStateChange = ^(VoiceInputController *controller) {
            if (controller.state == VoiceInputStateListening) [controller cancel];
        };
        [voice press];
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.captureStarts == 1 && voice.captureStops == 1 && voice.taskCancels == 1);
        REQUIRE(!voice.isCapturing && voice.endAudioCalls == 1);
    }
    { // Unsupported speech task and capture failure clean up.
        FakeVoice *voice = [FakeVoice new];
        voice.startTaskOK = NO;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorRecognitionFailed);
        REQUIRE(voice.taskStarts == 1 && voice.captureStarts == 0 && voice.taskCancels == 0);

        FakeVoice *capture = [FakeVoice new];
        capture.startCaptureOK = NO;
        [capture press];
        REQUIRE(capture.state == VoiceInputStateError && capture.lastError == VoiceInputErrorCaptureFailed);
        REQUIRE(capture.taskStarts == 1 && capture.captureStarts == 1);
        REQUIRE(capture.taskCancels == 1);
        REQUIRE(!capture.isCapturing);
    }
    puts("PASS ASR defaults, permissions and fail-closed paths");
}

static void testPushToTalkAndInterrupt(void) {
    FixtureEngine *audio = [FixtureEngine new];
    audio.route = 1;
    audio.readReplies = YES;
    __block float lastOpen = -1;
    __block int voiced = 0;
    __block int zeroPoses = 0;
    audio.onPose = ^(double seconds, float value) {
        REQUIRE(NSThread.isMainThread);
        lastOpen = value;
        if (value > 0) voiced++;
        else zeroPoses++;
    };
    NSString *voiceBefore = AudioEngine.chineseVoice.identifier;
    [audio readReply:@"早上好。"];
    waitUntil(^{ return audio.reading && voiced > 0 && lastOpen > 0; }, 6);
    REQUIRE(audio.reading && voiced > 0);
    NSUInteger revision = audio.speechRevision;
    int zeroBefore = zeroPoses;

    FakeVoice *voice = [FakeVoice new];
    voice.audioEngine = audio;
    NSMutableArray *states = [NSMutableArray array];
    NSMutableArray<NSDictionary *> *transcripts = [NSMutableArray array];
    voice.onStateChange = ^(VoiceInputController *controller) {
        REQUIRE(NSThread.isMainThread);
        [states addObject:@(controller.state)];
    };
    voice.onTranscript = ^(NSString *text, BOOL isFinal) {
        REQUIRE(NSThread.isMainThread);
        [transcripts addObject:@{@"text": text, @"final": @(isFinal)}];
    };
    [voice press];
    REQUIRE(voice.state == VoiceInputStateListening);
    REQUIRE(voice.taskStarts == 1 && voice.captureStarts == 1);
    REQUIRE(voice.isCapturing);
    REQUIRE(voice.captureRequest.requiresOnDeviceRecognition == YES);
    REQUIRE(audio.speechRevision == revision + 1);
    REQUIRE(!audio.reading && audio.viseme == 0);
    REQUIRE(lastOpen == 0 && zeroPoses == zeroBefore + 1);
    REQUIRE([(NSNumber *)states.lastObject integerValue] == VoiceInputStateListening);
    REQUIRE(voiced > 0); // previous local speech had produced nonempty PCM

    voice.taskHandler(fakeResult(@"你", NO), nil);
    REQUIRE(transcripts.count == 1);
    REQUIRE([transcripts.lastObject[@"text"] isEqual:@"你"]);
    REQUIRE(![transcripts.lastObject[@"final"] boolValue]);
    REQUIRE(voice.state == VoiceInputStateListening);

    [voice releasePushToTalk];
    REQUIRE(voice.state == VoiceInputStateTranscribing);
    REQUIRE(voice.captureStops == 1 && voice.taskCancels == 0);
    REQUIRE([(NSNumber *)states.lastObject integerValue] == VoiceInputStateTranscribing);

    voice.taskHandler(fakeResult(@"你好 ", YES), nil);
    REQUIRE(voice.state == VoiceInputStateIdle);
    REQUIRE(voice.lastError == VoiceInputErrorNone);
    REQUIRE(transcripts.count == 2);
    REQUIRE([transcripts.lastObject[@"text"] isEqual:@"你好"]);
    REQUIRE([transcripts.lastObject[@"final"] boolValue]);
    REQUIRE(voice.taskCancels == 1);
    REQUIRE(!voice.isCapturing);
    REQUIRE(voice.endAudioCalls == 1);
    REQUIRE([(NSNumber *)states.lastObject integerValue] == VoiceInputStateIdle);

    __weak FakeVoice *weak = voice;
    void (^late)(SFSpeechRecognitionResult *, NSError *) = voice.taskHandler;
    late(fakeResult(@"迟到", YES), nil);
    REQUIRE(transcripts.count == 2 && weak.state == VoiceInputStateIdle);
    printf("PASS push-to-talk states, on-device request and AudioEngine interrupt (%s, rev %lu)\n",
           voiceBefore.UTF8String, (unsigned long)audio.speechRevision);
}

static void testCleanupTimeoutsAndLateCallbacks(void) {
    { // Cancel during listening clears capture/task and ignores late results.
        FakeVoice *voice = [FakeVoice new];
        NSMutableArray<NSDictionary *> *transcripts = [NSMutableArray array];
        voice.onTranscript = ^(NSString *text, BOOL isFinal) {
            [transcripts addObject:@{@"text": text, @"final": @(isFinal)}];
        };
        [voice press];
        REQUIRE(voice.state == VoiceInputStateListening);
        void (^old)(SFSpeechRecognitionResult *, NSError *) = voice.taskHandler;
        [voice cancel];
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(voice.lastError == VoiceInputErrorNone);
        REQUIRE(voice.captureStops == 1 && voice.taskCancels == 1);
        REQUIRE(!voice.isCapturing);
        REQUIRE(voice.endAudioCalls == 1);
        old(fakeResult(@"旧结果", YES), nil);
        old(nil, [NSError errorWithDomain:@"fake" code:1 userInfo:nil]);
        REQUIRE(voice.state == VoiceInputStateIdle && transcripts.count == 0);
    }
    { // Empty final transcript fails closed.
        FakeVoice *voice = [FakeVoice new];
        __block int calls = 0;
        voice.onTranscript = ^(NSString *text, BOOL isFinal) { calls++; };
        [voice press];
        voice.taskHandler(fakeResult(@"   ", YES), nil);
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorEmptyTranscript);
        REQUIRE(voice.captureStops == 1 && voice.taskCancels == 1 && calls == 0);
        REQUIRE(voice.endAudioCalls == 1);
    }
    { // Recognition error fails closed and cleans up.
        FakeVoice *voice = [FakeVoice new];
        [voice press];
        voice.taskHandler(nil, [NSError errorWithDomain:@"fake" code:2 userInfo:nil]);
        REQUIRE(voice.state == VoiceInputStateError && voice.lastError == VoiceInputErrorRecognitionFailed);
        REQUIRE(voice.captureStops == 1 && voice.taskCancels == 1);
        REQUIRE(voice.endAudioCalls == 1);
    }
    { // kAFAssistantErrorDomain 1110 is no-speech; other codes/domains stay generic failures.
        FakeVoice *noSpeech = [FakeVoice new];
        __block int transcriptCalls = 0;
        noSpeech.onTranscript = ^(NSString *text, BOOL isFinal) { transcriptCalls++; };
        [noSpeech press];
        noSpeech.taskHandler(nil, [NSError errorWithDomain:@"kAFAssistantErrorDomain" code:1110
            userInfo:@{NSLocalizedDescriptionKey: @"raw detail must not leak"}]);
        REQUIRE(noSpeech.state == VoiceInputStateError &&
                noSpeech.lastError == VoiceInputErrorEmptyTranscript);
        REQUIRE(noSpeech.captureStops == 1 && noSpeech.taskCancels == 1);
        REQUIRE(noSpeech.endAudioCalls == 1 && transcriptCalls == 0 && !noSpeech.isCapturing);
        REQUIRE(noSpeech.lastASRErrorCode == 1110 &&
                [noSpeech.lastASRErrorDomain isEqual:@"kAFAssistantErrorDomain"]);

        for (NSNumber *code in @[@1100, @1101, @1107, @203]) {
            FakeVoice *generic = [FakeVoice new];
            [generic press];
            generic.taskHandler(nil, [NSError errorWithDomain:@"kAFAssistantErrorDomain"
                code:code.integerValue userInfo:nil]);
            REQUIRE(generic.state == VoiceInputStateError &&
                    generic.lastError == VoiceInputErrorRecognitionFailed);
            REQUIRE(generic.captureStops == 1 && generic.taskCancels == 1);
        }
        for (NSString *domain in @[@"com.apple.speech.localspeechrecognition", @"fake.domain"]) {
            FakeVoice *otherDomain = [FakeVoice new];
            [otherDomain press];
            otherDomain.taskHandler(nil, [NSError errorWithDomain:domain code:1110 userInfo:nil]);
            REQUIRE(otherDomain.state == VoiceInputStateError &&
                    otherDomain.lastError == VoiceInputErrorRecognitionFailed);
            REQUIRE(otherDomain.lastASRErrorCode == 1110);
            if (![domain isEqual:@"com.apple.speech.localspeechrecognition"])
                REQUIRE([otherDomain.lastASRErrorDomain isEqual:@"unknown"]);
        }
        FakeVoice *stale = [FakeVoice new];
        __block int staleTranscripts = 0;
        stale.onTranscript = ^(NSString *text, BOOL isFinal) { staleTranscripts++; };
        [stale press];
        void (^oldHandler)(SFSpeechRecognitionResult *, NSError *) = stale.taskHandler;
        [stale cancel];
        REQUIRE(stale.state == VoiceInputStateIdle);
        oldHandler(nil, [NSError errorWithDomain:@"kAFAssistantErrorDomain" code:1110 userInfo:nil]);
        REQUIRE(stale.state == VoiceInputStateIdle && stale.lastError == VoiceInputErrorNone);
        REQUIRE(stale.lastASRErrorCode == 0 && [stale.lastASRErrorDomain isEqual:@"none"]);
        REQUIRE(staleTranscripts == 0);
    }
    { // Listening timeout.
        FakeVoice *voice = [FakeVoice new];
        voice.maximumListeningDuration = .05;
        [voice press];
        REQUIRE(voice.state == VoiceInputStateListening);
        waitUntil(^{ return voice.state == VoiceInputStateError; }, 2);
        REQUIRE(voice.lastError == VoiceInputErrorRecognitionTimeout);
        REQUIRE(voice.captureStops == 1 && voice.taskCancels == 1);
        REQUIRE(!voice.isCapturing);
        REQUIRE(voice.endAudioCalls == 1);
    }
    { // Transcribing timeout and late result drop.
        FakeVoice *voice = [FakeVoice new];
        voice.transcriptionTimeout = .05;
        __block int calls = 0;
        voice.onTranscript = ^(NSString *text, BOOL isFinal) { calls++; };
        [voice press];
        void (^handler)(SFSpeechRecognitionResult *, NSError *) = voice.taskHandler;
        [voice releasePushToTalk];
        REQUIRE(voice.state == VoiceInputStateTranscribing);
        waitUntil(^{ return voice.state == VoiceInputStateError; }, 2);
        REQUIRE(voice.lastError == VoiceInputErrorRecognitionTimeout);
        REQUIRE(voice.captureStops == 1 && voice.taskCancels == 1);
        REQUIRE(voice.endAudioCalls == 1);
        handler(fakeResult(@"迟到", YES), nil);
        REQUIRE(voice.state == VoiceInputStateError && calls == 0);
    }
    { // A new press while transcribing supersedes old generation.
        FakeVoice *voice = [FakeVoice new];
        NSMutableArray<NSDictionary *> *transcripts = [NSMutableArray array];
        voice.onTranscript = ^(NSString *text, BOOL isFinal) {
            [transcripts addObject:@{@"text": text, @"final": @(isFinal)}];
        };
        [voice press];
        void (^first)(SFSpeechRecognitionResult *, NSError *) = voice.taskHandler;
        [voice releasePushToTalk];
        REQUIRE(voice.state == VoiceInputStateTranscribing);
        [voice press];
        REQUIRE(voice.state == VoiceInputStateListening);
        REQUIRE(voice.taskCancels == 1);
        REQUIRE(voice.taskStarts == 2 && voice.captureStarts == 2);
        void (^second)(SFSpeechRecognitionResult *, NSError *) = voice.taskHandler;
        first(fakeResult(@"旧回合", YES), nil);
        REQUIRE(voice.state == VoiceInputStateListening && transcripts.count == 0);
        [voice releasePushToTalk];
        second(fakeResult(@"新回合", YES), nil);
        REQUIRE(voice.state == VoiceInputStateIdle);
        REQUIRE(transcripts.count == 1 && [transcripts.lastObject[@"text"] isEqual:@"新回合"]);
    }
    { // Permission refresh exposes current values without starting a request.
        FakeVoice *voice = [FakeVoice new];
        voice.micStatus = AVAuthorizationStatusDenied;
        voice.speechStatus = SFSpeechRecognizerAuthorizationStatusRestricted;
        voice.onDevice = NO;
        REQUIRE(voice.microphoneAuthorization == AVAuthorizationStatusDenied);
        REQUIRE(voice.speechAuthorization == SFSpeechRecognizerAuthorizationStatusRestricted);
        REQUIRE(!voice.onDeviceRecognitionSupported);
        [voice refreshPermissions];
        REQUIRE(voice.state == VoiceInputStateIdle);
    }
    puts("PASS ASR cleanup, cancel, timeouts and stale callback isolation");
}

static void testDockBridge() {
    BudgetEngine *audio = [BudgetEngine new];
    FakeVoice *input = [FakeVoice new];
    id<DockVoiceInputService> dock = [[DockNativeVoiceInputService alloc] initWithAudio:audio controller:input];
    __block NSString *draft = nil;
    __block int finals = 0;
    void (^update)(NSString *) = ^(NSString *text) { draft = text; };
    auto refuse = ^(NSString *reason) {
        audio.active = YES;
        __block NSString *notice = nil;
        dock.completion = ^(NSString *error) { notice = error; };
        [dock start:update];
        REQUIRE([notice containsString:reason] && !audio.active && !draft);
        REQUIRE(!input.micRequests && !input.speechRequests && !input.taskStarts && !input.captureStarts);
    };
    input.usageOK = NO;
    refuse(@"权限说明");
    input.usageOK = YES;
    input.micPresent = NO;
    refuse(@"麦克风");
    input.micPresent = YES;
    input.micStatus = AVAuthorizationStatusNotDetermined;
    refuse(@"麦克风未获授权");
    input.micStatus = AVAuthorizationStatusAuthorized;
    input.speechStatus = SFSpeechRecognizerAuthorizationStatusNotDetermined;
    refuse(@"语音识别未获授权");
    input.speechStatus = SFSpeechRecognizerAuthorizationStatusAuthorized;
    input.onDevice = NO;
    refuse(@"本机中文识别");
    input.onDevice = YES;
    audio.budget = .08;
    audio.active = YES;
    dock.completion = ^(NSString *notice) { REQUIRE(!notice); ++finals; };
    [dock start:update];
    REQUIRE(!audio.active && !input.captureStarts);
    waitUntil(^BOOL{ return input.isCapturing; });
    REQUIRE(input.captureStarts == 1 && input.taskRequest.requiresOnDeviceRecognition);
    auto first = input.taskHandler;
    first(fakeResult(@"临时",NO),nil);
    [dock finish];
    REQUIRE([draft isEqual:@"临时"] && !finals && input.state == VoiceInputStateTranscribing);
    first(fakeResult(@"最终",YES),nil);
    REQUIRE(finals == 1 && [draft isEqual:@"最终"] && !input.isCapturing);
    [dock start:update];
    auto stale = input.taskHandler;
    [dock stop];
    stale(fakeResult(@"迟到",YES),nil);
    REQUIRE(finals == 1 && [draft isEqual:@"最终"] && !input.isCapturing);
    puts("PASS dock: no prompts, residual gate, on-device only, final and cancellation");
}

static void testHardwareEvents() {
    FakeVoice *voice = [FakeVoice new];
    for (BOOL pending : {NO, YES}) {
        for (BOOL sleep : {NO, YES}) {
            BudgetEngine *budget = [BudgetEngine new];
            budget.budget = pending ? .1 : 0;
            budget.active = YES;
            voice.audioEngine = budget;
            [voice press];
            AVAudioEngine *engine = [voice valueForKey:@"engine"];
            REQUIRE(engine && voice.isCapturing == !pending);
            int stops = voice.captureStops;
            double start = voiceMonoSeconds();
            if (sleep)
                [NSWorkspace.sharedWorkspace.notificationCenter postNotificationName:NSWorkspaceWillSleepNotification
                                                                              object:nil];
            else
                [NSNotificationCenter.defaultCenter postNotificationName:AVAudioEngineConfigurationChangeNotification
                                                                  object:engine];
            double ms = (voiceMonoSeconds()-start)*1000;
            printf("input pending=%d sleep=%d recovery %.3f ms\n",pending,sleep,ms);
            REQUIRE(ms < 50 && !voice.isCapturing && ![voice valueForKey:@"engine"]);
            REQUIRE(voice.captureStops == stops + !pending);
            REQUIRE(voice.state == (sleep ? VoiceInputStateIdle : VoiceInputStateError));
            REQUIRE(voice.lastError == (sleep ? VoiceInputErrorNone : VoiceInputErrorCaptureFailed));
            [voice press];
            waitUntil(^{ return voice.isCapturing; });
            [NSNotificationCenter.defaultCenter postNotificationName:AVAudioEngineConfigurationChangeNotification
                                                              object:engine];
            REQUIRE(voice.isCapturing);
            [voice cancel];
        }
    }
}

int main() {
    @autoreleasepool {
        testHardwareEvents();
        REQUIRE(NSThread.isMainThread);
        testDockBridge();
        testTestInputAndResidualDelay();
        testDefaultsAndFailClosed();
        testPushToTalkAndInterrupt();
        testCleanupTimeoutsAndLateCallbacks();
        puts("PASS offline voice input");
    }
    return 0;
}
