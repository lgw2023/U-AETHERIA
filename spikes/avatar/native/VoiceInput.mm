#import "VoiceInput.h"
#include "AudioEvents.hpp"
#include <atomic>
#include <cmath>
#include <memory>
#include <mach/mach_time.h>

NS_ASSUME_NONNULL_BEGIN

static void voiceOnMain(dispatch_block_t block) {
    if (NSThread.isMainThread) block();
    else dispatch_async(dispatch_get_main_queue(), block);
}

static NSTimeInterval voiceBoundedTimeout(NSTimeInterval value, NSTimeInterval fallback,
                                          NSTimeInterval maximum) {
    if (!std::isfinite(value) || value <= 0) return fallback;
    return std::min(value, maximum);
}

static double voiceMonoSeconds(void) {
    static const double scale = [] {
        mach_timebase_info_data_t info = {};
        mach_timebase_info(&info);
        return double(info.numer) / double(info.denom) / 1e9;
    }();
    return double(mach_absolute_time()) * scale;
}

#ifdef AETHERIA_VOICE_TESTING
static NSString *voiceSanitizedASRDomain(NSString *domain) {
    if (![domain isKindOfClass:NSString.class] || !domain.length) return @"unknown";
    for (NSString *allowed in @[@"kAFAssistantErrorDomain",
                                @"com.apple.speech.localspeechrecognition",
                                @"com.apple.SpeechRecognitionCore",
                                @"NSOSStatusErrorDomain",
                                @"NSCocoaErrorDomain",
                                @"NSURLErrorDomain"])
        if ([domain isEqualToString:allowed]) return allowed;
    return @"unknown";
}
#endif

@interface VoiceInputController ()
@property (nonatomic, readwrite) VoiceInputState state;
@property (nonatomic, readwrite) VoiceInputError lastError;
- (BOOL)hasRequiredUsageDescriptions;
- (AVAuthorizationStatus)currentMicrophoneAuthorization;
- (SFSpeechRecognizerAuthorizationStatus)currentSpeechAuthorization;
- (BOOL)hasMicrophone;
- (BOOL)recognitionAvailable;
- (BOOL)recognizerSupportsOnDevice;
- (void)requestMicrophoneAccess:(void (^)(BOOL granted))completion;
- (void)requestSpeechAccess:(void (^)(BOOL granted))completion;
- (SFSpeechRecognizer *)makeSpeechRecognizer;
- (id)startRecognitionTaskForRequest:(SFSpeechAudioBufferRecognitionRequest *)request
                       resultHandler:(void (^)(SFSpeechRecognitionResult * _Nullable,
                                              NSError * _Nullable))handler;
- (void)cancelRecognitionTask:(id)task;
- (BOOL)startCaptureForRequest:(SFSpeechAudioBufferRecognitionRequest *)request error:(NSError **)error;
- (void)stopCapture;
- (void)endAudioForRequest:(SFSpeechAudioBufferRecognitionRequest *)request;
- (SFSpeechAudioBufferRecognitionRequest *)makeRecognitionRequest;
- (void)startListeningForGeneration:(uint64_t)generation;
- (void)schedulePendingStartForGeneration:(uint64_t)generation;
- (void)armListeningTimeoutForGeneration:(uint64_t)generation;
- (NSString *)transcriptForResult:(SFSpeechRecognitionResult *)result;
- (BOOL)resultIsFinal:(SFSpeechRecognitionResult *)result;
- (void)failGeneration:(uint64_t)generation error:(VoiceInputError)error;
@end

@implementation VoiceInputController {
    SFSpeechAudioBufferRecognitionRequest *_request;
    SFSpeechRecognizer *_recognizer;
    id _task;
    AVAudioEngine *_engine;
    AudioEvents _events;
    std::shared_ptr<std::atomic<bool>> _captureGate;
    uint64_t _generation;
    BOOL _captureActive;
    BOOL _requestEnded;
    BOOL _pendingStart;
    BOOL _testInputActive;
    BOOL _testFirstBufferReported;
    double _inputProtectionDeadline;
#ifdef AETHERIA_VOICE_TESTING
    NSInteger _lastASRErrorCode;
    NSString *_lastASRErrorDomain;
#endif
}

- (instancetype)init { return [self initWithLocaleIdentifier:@"zh-CN"]; }
- (instancetype)initWithLocaleIdentifier:(NSString *)localeIdentifier {
    if ((self = [super init])) {
        _localeIdentifier = [localeIdentifier.length ? localeIdentifier : @"zh-CN" copy];
        _maximumListeningDuration = 30;
        _transcriptionTimeout = 8;
        _state = VoiceInputStateIdle;
        _lastError = VoiceInputErrorNone;
        _generation = 0;
        _captureActive = NO;
        _requestEnded = NO;
        _pendingStart = NO;
        _testInputActive = NO;
        _testFirstBufferReported = NO;
        _inputProtectionDeadline = 0;
#ifdef AETHERIA_VOICE_TESTING
        _lastASRErrorCode = 0;
        _lastASRErrorDomain = @"none";
#endif
    }
    return self;
}

- (BOOL)isCapturing { return _captureActive || _testInputActive; }
#ifdef AETHERIA_VOICE_TESTING
- (NSInteger)lastASRErrorCode { return _lastASRErrorCode; }
- (NSString *)lastASRErrorDomain { return _lastASRErrorDomain; }
#endif

- (BOOL)hasRequiredUsageDescriptions {
    NSDictionary *info = NSBundle.mainBundle.infoDictionary;
    id microphone = info[@"NSMicrophoneUsageDescription"];
    id speech = info[@"NSSpeechRecognitionUsageDescription"];
    return [microphone isKindOfClass:NSString.class] && ((NSString *)microphone).length > 0 &&
           [speech isKindOfClass:NSString.class] && ((NSString *)speech).length > 0;
}
- (AVAuthorizationStatus)currentMicrophoneAuthorization {
    return [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio];
}
- (SFSpeechRecognizerAuthorizationStatus)currentSpeechAuthorization {
    return [SFSpeechRecognizer authorizationStatus];
}
- (BOOL)hasMicrophone {
    return [AVCaptureDevice defaultDeviceWithMediaType:AVMediaTypeAudio] != nil;
}
- (BOOL)recognitionAvailable {
    SFSpeechRecognizer *recognizer = [self makeSpeechRecognizer];
    return recognizer != nil && recognizer.isAvailable;
}
- (BOOL)recognizerSupportsOnDevice {
    SFSpeechRecognizer *recognizer = [self makeSpeechRecognizer];
    return recognizer != nil && recognizer.supportsOnDeviceRecognition;
}
- (void)requestMicrophoneAccess:(void (^)(BOOL))completion {
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL granted) {
        completion(granted);
    }];
}
- (void)requestSpeechAccess:(void (^)(BOOL))completion {
    [SFSpeechRecognizer requestAuthorization:^(SFSpeechRecognizerAuthorizationStatus status) {
        completion(status == SFSpeechRecognizerAuthorizationStatusAuthorized);
    }];
}
- (SFSpeechRecognizer *)makeSpeechRecognizer {
    return [[SFSpeechRecognizer alloc] initWithLocale:
        [NSLocale localeWithLocaleIdentifier:self.localeIdentifier]];
}
- (id)startRecognitionTaskForRequest:(SFSpeechAudioBufferRecognitionRequest *)request
                       resultHandler:(void (^)(SFSpeechRecognitionResult * _Nullable,
                                              NSError * _Nullable))handler {
    SFSpeechRecognizer *recognizer = [self makeSpeechRecognizer];
    if (!recognizer || !recognizer.isAvailable || !recognizer.supportsOnDeviceRecognition) return nil;
    _recognizer = recognizer;
    return [recognizer recognitionTaskWithRequest:request resultHandler:handler];
}
- (void)cancelRecognitionTask:(id)task {
    if ([task isKindOfClass:SFSpeechRecognitionTask.class])
        [(SFSpeechRecognitionTask *)task cancel];
}
- (BOOL)startCaptureForRequest:(SFSpeechAudioBufferRecognitionRequest *)request error:(NSError **)error {
    @try {
        AVAudioEngine *engine = _engine;
        AVAudioInputNode *input = engine.inputNode;
        AVAudioFormat *format = [input outputFormatForBus:0];
        if (!format || format.channelCount == 0 || !(format.sampleRate > 0)) {
            if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:1 userInfo:nil];
            return NO;
        }
        auto gate = std::make_shared<std::atomic<bool>>(true);
        _captureGate = gate;
#ifdef AETHERIA_VOICE_TESTING
        void (^firstBlock)(void) = self.onFirstCaptureBuffer;
        auto firstGate = std::make_shared<std::atomic<bool>>(false);
#endif
        [input installTapOnBus:0 bufferSize:1024 format:format
                        block:^(AVAudioPCMBuffer *buffer, AVAudioTime *when) {
            if (gate->load() && request) {
                [request appendAudioPCMBuffer:buffer];
#ifdef AETHERIA_VOICE_TESTING
                if (firstGate && buffer.frameLength && !firstGate->exchange(true) && firstBlock)
                    dispatch_async(dispatch_get_main_queue(), firstBlock);
#endif
            }
        }];
        [engine prepare];
        NSError *startError = nil;
        if (![engine startAndReturnError:&startError]) {
            gate->store(false);
            _captureGate.reset();
            @try { [input removeTapOnBus:0]; } @catch (NSException *) {}
            if (error) *error = startError;
            return NO;
        }
#ifdef AETHERIA_VOICE_TESTING
        if (self.onCaptureStarted) self.onCaptureStarted();
#endif
        return YES;
    } @catch (NSException *exception) {
        if (_captureGate) { _captureGate->store(false); _captureGate.reset(); }
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:2 userInfo:nil];
        return NO;
    }
}
- (void)stopCapture {
    if (_captureGate) { _captureGate->store(false); _captureGate.reset(); }
    AVAudioEngine *engine = _engine;
    _engine = nil;
    if (engine) {
        @try { [engine.inputNode removeTapOnBus:0]; } @catch (NSException *) {}
        [engine stop];
    }
}
- (void)endAudioForRequest:(SFSpeechAudioBufferRecognitionRequest *)request {
    [request endAudio];
}
- (void)endRequestAudioOnce {
    if (_request && !_requestEnded) {
        _requestEnded = YES;
        [self endAudioForRequest:_request];
    }
}
- (SFSpeechAudioBufferRecognitionRequest *)makeRecognitionRequest {
    SFSpeechAudioBufferRecognitionRequest *request = [SFSpeechAudioBufferRecognitionRequest new];
    request.requiresOnDeviceRecognition = YES;
    request.shouldReportPartialResults = YES;
    request.taskHint = SFSpeechRecognitionTaskHintDictation;
    return request;
}
#ifdef AETHERIA_VOICE_TESTING
- (BOOL)startTestInputWithError:(NSError **)error {
    if (!NSThread.isMainThread) {
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:10 userInfo:nil];
        return NO;
    }
    if (_state == VoiceInputStateRequestingPermission ||
        _state == VoiceInputStateListening || _state == VoiceInputStateTranscribing) {
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:11 userInfo:nil];
        return NO;
    }
#ifdef AETHERIA_VOICE_TESTING
    _lastASRErrorCode = 0;
    _lastASRErrorDomain = @"none";
#endif
    uint64_t generation = ++_generation;
    [self endCaptureEvents];
    _pendingStart = NO;
    _lastError = VoiceInputErrorNone;
    if (![self hasRequiredUsageDescriptions]) {
        [self failGeneration:generation error:VoiceInputErrorMissingUsageDescription];
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:20 userInfo:nil];
        return NO;
    }
    if ([self currentSpeechAuthorization] != SFSpeechRecognizerAuthorizationStatusAuthorized) {
        [self failGeneration:generation error:VoiceInputErrorSpeechDenied];
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:21 userInfo:nil];
        return NO;
    }
    if (![self recognitionAvailable]) {
        [self failGeneration:generation error:VoiceInputErrorUnsupported];
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:22 userInfo:nil];
        return NO;
    }
    if (![self recognizerSupportsOnDevice]) {
        [self failGeneration:generation error:VoiceInputErrorOnDeviceUnsupported];
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:23 userInfo:nil];
        return NO;
    }
    SFSpeechAudioBufferRecognitionRequest *request = [self makeRecognitionRequest];
    _request = request;
    _requestEnded = NO;
    _testFirstBufferReported = NO;
    __weak VoiceInputController *weak = self;
    id task = [self startRecognitionTaskForRequest:request
        resultHandler:^(SFSpeechRecognitionResult *result, NSError *err) {
            VoiceInputController *strong = weak;
            if (!strong) return;
            voiceOnMain(^{ [strong handleResult:result error:err generation:generation]; });
        }];
    if (!task) {
        _request = nil;
        [self failGeneration:generation error:VoiceInputErrorRecognitionFailed];
        if (error) *error = [NSError errorWithDomain:@"org.uaetheria.voice.input" code:24 userInfo:nil];
        return NO;
    }
    _task = task;
    _testInputActive = YES;
    [self watchCapture:generation];
    _state = VoiceInputStateListening;
    if (self.onCaptureStarted) self.onCaptureStarted();
    [self notifyState];
    if (generation != _generation || _state != VoiceInputStateListening) return NO;
    [self armListeningTimeoutForGeneration:generation];
    return YES;
}
- (BOOL)appendTestInputBuffer:(AVAudioPCMBuffer *)buffer {
    if (!NSThread.isMainThread) return NO;
    if (!_testInputActive || _requestEnded || _state != VoiceInputStateListening ||
        !_request || !buffer || !buffer.frameLength) return NO;
    [_request appendAudioPCMBuffer:buffer];
    if (!_testFirstBufferReported) {
        _testFirstBufferReported = YES;
        if (self.onFirstCaptureBuffer) self.onFirstCaptureBuffer();
    }
    return YES;
}
#endif
- (NSString *)transcriptForResult:(SFSpeechRecognitionResult *)result {
    return result.bestTranscription.formattedString ?: @"";
}
- (BOOL)resultIsFinal:(SFSpeechRecognitionResult *)result { return result.isFinal; }

- (AVAuthorizationStatus)microphoneAuthorization { return [self currentMicrophoneAuthorization]; }
- (SFSpeechRecognizerAuthorizationStatus)speechAuthorization { return [self currentSpeechAuthorization]; }
- (BOOL)microphoneAvailable { return [self hasMicrophone]; }
- (BOOL)onDeviceRecognitionSupported { return [self recognizerSupportsOnDevice]; }

- (void)watchCapture:(uint64_t)generation {
    __weak VoiceInputController *weak = self;
    void (^interrupt)(BOOL) = ^(BOOL sleep) {
        voiceOnMain(^{
            VoiceInputController *voice = weak;
            if (!voice || generation != voice->_generation ||
                !(voice->_pendingStart || voice.isCapturing)) return;
            if (sleep) [voice cancel];
            else [voice failGeneration:generation error:VoiceInputErrorCaptureFailed];
        });
    };
    _events.watchSleep(^{ interrupt(YES); });
    if (_engine) _events.watchDevice(_engine, ^{ interrupt(NO); });
}

- (void)endCaptureEvents {
    _events.clear();
    if (!_captureActive) _engine = nil;
}

- (void)releaseResources {
    [self endCaptureEvents];
    if (_captureGate) { _captureGate->store(false); _captureGate.reset(); }
    _pendingStart = NO;
    _testInputActive = NO;
    _testFirstBufferReported = NO;
    if (_captureActive) {
        [self stopCapture];
        _engine = nil;
        _captureActive = NO;
    }
    id task = _task;
    _task = nil;
    if (task) [self cancelRecognitionTask:task];
    SFSpeechAudioBufferRecognitionRequest *request = _request;
    _request = nil;
    if (request) {
        if (!_requestEnded) {
            _requestEnded = YES;
            [self endAudioForRequest:request];
        }
        _requestEnded = NO;
    }
    _recognizer = nil;
}

- (void)notifyState {
    if (self.onStateChange) self.onStateChange(self);
}

- (void)failGeneration:(uint64_t)generation error:(VoiceInputError)error {
    if (generation != _generation) return;
    ++_generation;
    [self releaseResources];
    _lastError = error;
    _state = VoiceInputStateError;
    [self notifyState];
}

- (void)refreshPermissions {
    if (!NSThread.isMainThread) {
        __weak VoiceInputController *weak = self;
        dispatch_async(dispatch_get_main_queue(), ^{ [weak refreshPermissions]; });
        return;
    }
    if (_state == VoiceInputStateIdle || _state == VoiceInputStateError) [self notifyState];
}

- (void)press { [self pressRequestingAccess:YES]; }
- (void)pressIfAuthorized { [self pressRequestingAccess:NO]; }

- (void)pressRequestingAccess:(BOOL)requestAccess {
    if (!NSThread.isMainThread) {
        __weak VoiceInputController *weak = self;
        dispatch_async(dispatch_get_main_queue(), ^{ [weak pressRequestingAccess:requestAccess]; });
        return;
    }
#ifdef AETHERIA_VOICE_TESTING
    _lastASRErrorCode = 0;
    _lastASRErrorDomain = @"none";
#endif
    // Failures must interrupt too. Preserve the absolute deadline through preflight.
    if (!requestAccess) [self gatePlayback];
    if (_pendingStart) {
        [self endCaptureEvents];
        ++_generation;
        _pendingStart = NO;
        _state = VoiceInputStateIdle;
        _lastError = VoiceInputErrorNone;
    }
    if (_state == VoiceInputStateRequestingPermission || _state == VoiceInputStateListening) return;
    if (_state == VoiceInputStateTranscribing) {
        ++_generation;
        [self releaseResources];
    }
    uint64_t generation = ++_generation;
    _lastError = VoiceInputErrorNone;
    if (![self hasRequiredUsageDescriptions])
        return [self failGeneration:generation error:VoiceInputErrorMissingUsageDescription];
    if (![self hasMicrophone])
        return [self failGeneration:generation error:VoiceInputErrorNoMicrophone];
    AVAuthorizationStatus microphone = [self currentMicrophoneAuthorization];
    if ((!requestAccess && microphone != AVAuthorizationStatusAuthorized) ||
        microphone == AVAuthorizationStatusDenied || microphone == AVAuthorizationStatusRestricted)
        return [self failGeneration:generation error:VoiceInputErrorMicrophoneDenied];
    SFSpeechRecognizerAuthorizationStatus speech = [self currentSpeechAuthorization];
    if ((!requestAccess && speech != SFSpeechRecognizerAuthorizationStatusAuthorized) ||
        speech == SFSpeechRecognizerAuthorizationStatusDenied ||
        speech == SFSpeechRecognizerAuthorizationStatusRestricted)
        return [self failGeneration:generation error:VoiceInputErrorSpeechDenied];
    if (![self recognitionAvailable])
        return [self failGeneration:generation error:VoiceInputErrorUnsupported];
    if (![self recognizerSupportsOnDevice])
        return [self failGeneration:generation error:VoiceInputErrorOnDeviceUnsupported];
    if (microphone == AVAuthorizationStatusNotDetermined ||
        speech == SFSpeechRecognizerAuthorizationStatusNotDetermined) {
        _state = VoiceInputStateRequestingPermission;
        _lastError = VoiceInputErrorNone;
        [self notifyState];
        if (generation != _generation || _state != VoiceInputStateRequestingPermission) return;
        [self requestPermissionsForGeneration:generation
                                      needMic:(microphone == AVAuthorizationStatusNotDetermined)
                                   needSpeech:(speech == SFSpeechRecognizerAuthorizationStatusNotDetermined)];
        return;
    }
    [self beginListeningForGeneration:generation];
}

- (void)requestPermissionsForGeneration:(uint64_t)generation needMic:(BOOL)needMic needSpeech:(BOOL)needSpeech {
    if (generation != _generation || _state != VoiceInputStateRequestingPermission) return;
    if (needMic) {
        __weak VoiceInputController *weak = self;
        [self requestMicrophoneAccess:^(BOOL granted) {
            VoiceInputController *strong = weak;
            if (!strong) return;
            voiceOnMain(^{
                if (generation != strong->_generation || strong->_state != VoiceInputStateRequestingPermission) return;
                if (!granted) {
                    [strong failGeneration:generation error:VoiceInputErrorMicrophoneDenied];
                    return;
                }
                [strong requestSpeechIfNeededForGeneration:generation needSpeech:needSpeech];
            });
        }];
        return;
    }
    [self requestSpeechIfNeededForGeneration:generation needSpeech:needSpeech];
}

- (void)requestSpeechIfNeededForGeneration:(uint64_t)generation needSpeech:(BOOL)needSpeech {
    if (generation != _generation || _state != VoiceInputStateRequestingPermission) return;
    if (!needSpeech) {
        [self beginListeningAfterPermissionsForGeneration:generation];
        return;
    }
    __weak VoiceInputController *weak = self;
    [self requestSpeechAccess:^(BOOL granted) {
        VoiceInputController *strong = weak;
        if (!strong) return;
        voiceOnMain(^{
            if (generation != strong->_generation || strong->_state != VoiceInputStateRequestingPermission) return;
            if (!granted) {
                [strong failGeneration:generation error:VoiceInputErrorSpeechDenied];
                return;
            }
            [strong beginListeningAfterPermissionsForGeneration:generation];
        });
    }];
}

- (void)beginListeningAfterPermissionsForGeneration:(uint64_t)generation {
    if (generation != _generation || _state != VoiceInputStateRequestingPermission) return;
    if (![self hasRequiredUsageDescriptions])
        return [self failGeneration:generation error:VoiceInputErrorMissingUsageDescription];
    if (![self hasMicrophone])
        return [self failGeneration:generation error:VoiceInputErrorNoMicrophone];
    if ([self currentMicrophoneAuthorization] != AVAuthorizationStatusAuthorized)
        return [self failGeneration:generation error:VoiceInputErrorMicrophoneDenied];
    if ([self currentSpeechAuthorization] != SFSpeechRecognizerAuthorizationStatusAuthorized)
        return [self failGeneration:generation error:VoiceInputErrorSpeechDenied];
    if (![self recognitionAvailable])
        return [self failGeneration:generation error:VoiceInputErrorUnsupported];
    if (![self recognizerSupportsOnDevice])
        return [self failGeneration:generation error:VoiceInputErrorOnDeviceUnsupported];
    [self beginListeningForGeneration:generation];
}

- (void)gatePlayback {
    NSTimeInterval residual = [self.audioEngine stopWithResidualBudget];
    if (std::isfinite(residual) && residual > 0) {
        double candidate = voiceMonoSeconds() + residual;
        if (candidate > _inputProtectionDeadline) _inputProtectionDeadline = candidate;
    }
}

- (void)beginListeningForGeneration:(uint64_t)generation {
    if (generation != _generation) return;
    [self gatePlayback];
    if (generation != _generation) return;
    _engine = [AVAudioEngine new];
    [self watchCapture:generation];
    if (_inputProtectionDeadline - voiceMonoSeconds() > .0005) {
        _pendingStart = YES;
        _state = VoiceInputStateIdle;
        _lastError = VoiceInputErrorNone;
        [self schedulePendingStartForGeneration:generation];
        return;
    }
    [self startListeningForGeneration:generation];
}

- (void)schedulePendingStartForGeneration:(uint64_t)generation {
    double remaining = _inputProtectionDeadline - voiceMonoSeconds();
    if (remaining <= .0005) {
        if (_pendingStart && generation == _generation && _state == VoiceInputStateIdle) {
            _pendingStart = NO;
            [self startListeningForGeneration:generation];
        }
        return;
    }
    __weak VoiceInputController *weak = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)std::ceil(remaining * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), ^{
        VoiceInputController *strong = weak;
        if (!strong) return;
        if (!strong->_pendingStart || generation != strong->_generation ||
            strong->_state != VoiceInputStateIdle) return;
        if (strong->_inputProtectionDeadline - voiceMonoSeconds() > .0005) {
            [strong schedulePendingStartForGeneration:generation];
            return;
        }
        strong->_pendingStart = NO;
        [strong startListeningForGeneration:generation];
    });
}

#ifdef AETHERIA_VOICE_TESTING
- (NSTimeInterval)inputProtectionRemaining {
    double remaining = _inputProtectionDeadline - voiceMonoSeconds();
    return remaining > 0 ? remaining : 0;
}
#endif

- (void)startListeningForGeneration:(uint64_t)generation {
    if (generation != _generation) return;
    SFSpeechAudioBufferRecognitionRequest *request = [self makeRecognitionRequest];
    _request = request;
    _requestEnded = NO;
    __weak VoiceInputController *weak = self;
    id task = [self startRecognitionTaskForRequest:request
        resultHandler:^(SFSpeechRecognitionResult *result, NSError *error) {
            VoiceInputController *strong = weak;
            if (!strong) return;
            voiceOnMain(^{ [strong handleResult:result error:error generation:generation]; });
        }];
    if (!task) {
        _request = nil;
        return [self failGeneration:generation error:VoiceInputErrorRecognitionFailed];
    }
    _task = task;
    NSError *captureError = nil;
    if (![self startCaptureForRequest:request error:&captureError]) {
        return [self failGeneration:generation error:VoiceInputErrorCaptureFailed];
    }
    _captureActive = YES;
    _state = VoiceInputStateListening;
    _lastError = VoiceInputErrorNone;
    [self notifyState];
    if (generation != _generation || _state != VoiceInputStateListening) return;
    [self armListeningTimeoutForGeneration:generation];
}

- (void)armListeningTimeoutForGeneration:(uint64_t)generation {
    NSTimeInterval limit = voiceBoundedTimeout(self.maximumListeningDuration, 30, 120);
    __weak VoiceInputController *watch = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(limit * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), ^{
        VoiceInputController *strong = watch;
        if (!strong || generation != strong->_generation ||
            strong->_state != VoiceInputStateListening) return;
        [strong failGeneration:generation error:VoiceInputErrorRecognitionTimeout];
    });
}

- (void)releasePushToTalk {
    if (!NSThread.isMainThread) {
        __weak VoiceInputController *weak = self;
        dispatch_async(dispatch_get_main_queue(), ^{ [weak releasePushToTalk]; });
        return;
    }
    if (_pendingStart) {
        [self endCaptureEvents];
        ++_generation;
        _pendingStart = NO;
        _lastError = VoiceInputErrorNone;
        _state = VoiceInputStateIdle;
        [self notifyState];
        return;
    }
    if (_state == VoiceInputStateRequestingPermission) {
        ++_generation;
        [self releaseResources];
        _lastError = VoiceInputErrorNone;
        _state = VoiceInputStateIdle;
        [self notifyState];
        return;
    }
    if (_state != VoiceInputStateListening) return;
    uint64_t generation = _generation;
    [self endCaptureEvents];
    if (_captureGate) _captureGate->store(false);
    if (_captureActive) {
        [self stopCapture];
        _engine = nil;
        _captureActive = NO;
    }
    _testInputActive = NO;
    [self endRequestAudioOnce];
    _state = VoiceInputStateTranscribing;
    [self notifyState];
    if (generation != _generation || _state != VoiceInputStateTranscribing) return;
    NSTimeInterval timeout = voiceBoundedTimeout(self.transcriptionTimeout, 8, 60);
    __weak VoiceInputController *weak = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(timeout * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), ^{
        VoiceInputController *strong = weak;
        if (!strong || generation != strong->_generation ||
            strong->_state != VoiceInputStateTranscribing) return;
        [strong failGeneration:generation error:VoiceInputErrorRecognitionTimeout];
    });
}

- (void)cancel {
    if (!NSThread.isMainThread) {
        __weak VoiceInputController *weak = self;
        dispatch_async(dispatch_get_main_queue(), ^{ [weak cancel]; });
        return;
    }
    if (_pendingStart) {
        [self endCaptureEvents];
        ++_generation;
        _pendingStart = NO;
        _lastError = VoiceInputErrorNone;
        _state = VoiceInputStateIdle;
        [self notifyState];
        return;
    }
    if (_state == VoiceInputStateIdle) return;
    ++_generation;
    [self releaseResources];
    _lastError = VoiceInputErrorNone;
    _state = VoiceInputStateIdle;
    [self notifyState];
}

- (void)handleResult:(SFSpeechRecognitionResult *)result error:(NSError *)error
          generation:(uint64_t)generation {
    if (generation != _generation) return;
    if (_state != VoiceInputStateListening && _state != VoiceInputStateTranscribing) return;
    if (error) {
#ifdef AETHERIA_VOICE_TESTING
        _lastASRErrorCode = error.code;
        _lastASRErrorDomain = voiceSanitizedASRDomain(error.domain);
#endif
        VoiceInputError mapped = VoiceInputErrorRecognitionFailed;
        if ([error.domain isEqualToString:@"kAFAssistantErrorDomain"] && error.code == 1110)
            mapped = VoiceInputErrorEmptyTranscript;
        [self failGeneration:generation error:mapped];
        return;
    }
    if (!result) return;
    NSString *text = [self transcriptForResult:result] ?: @"";
    if ([self resultIsFinal:result]) {
        NSString *trimmed = [text stringByTrimmingCharactersInSet:
            NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (!trimmed.length) {
            [self failGeneration:generation error:VoiceInputErrorEmptyTranscript];
            return;
        }
        ++_generation;
        [self releaseResources];
        _lastError = VoiceInputErrorNone;
        _state = VoiceInputStateIdle;
        [self notifyState];
        if (self.onTranscript) self.onTranscript(trimmed, YES);
        return;
    }
    if (text.length && self.onTranscript) self.onTranscript(text, NO);
}

- (void)dealloc {
    _events.clear();
    if (_captureGate) _captureGate->store(false);
    if (_engine) {
        @try { [_engine.inputNode removeTapOnBus:0]; } @catch (NSException *) {}
        [_engine stop];
    }
    if (_task) [self cancelRecognitionTask:_task];
    if (_request && !_requestEnded) [self endAudioForRequest:_request];
    _recognizer = nil;
}
@end

NS_ASSUME_NONNULL_END
