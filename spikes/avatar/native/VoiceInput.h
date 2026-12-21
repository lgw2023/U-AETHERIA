#pragma once
#import <Foundation/Foundation.h>
#import <AVFoundation/AVFoundation.h>
#import <Speech/Speech.h>
#import "Audio.h"

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, VoiceInputState) {
    VoiceInputStateIdle = 0,
    VoiceInputStateRequestingPermission,
    VoiceInputStateListening,
    VoiceInputStateTranscribing,
    VoiceInputStateError
};

typedef NS_ENUM(NSInteger, VoiceInputError) {
    VoiceInputErrorNone = 0,
    VoiceInputErrorUnsupported,
    VoiceInputErrorNoMicrophone,
    VoiceInputErrorMissingUsageDescription,
    VoiceInputErrorMicrophoneDenied,
    VoiceInputErrorSpeechDenied,
    VoiceInputErrorOnDeviceUnsupported,
    VoiceInputErrorCaptureFailed,
    VoiceInputErrorRecognitionFailed,
    VoiceInputErrorRecognitionTimeout,
    VoiceInputErrorEmptyTranscript
};

// Pure push-to-talk boundary; a future DockVoiceInputService can bridge this
// without depending on AVAudioEngine or SFSpeechRecognizer details.
@protocol VoiceInputService <NSObject>
@property (nonatomic, readonly) VoiceInputState state;
@property (nonatomic, readonly) VoiceInputError lastError;
@property (nonatomic, readonly) AVAuthorizationStatus microphoneAuthorization;
@property (nonatomic, readonly) SFSpeechRecognizerAuthorizationStatus speechAuthorization;
@property (nonatomic, readonly) BOOL microphoneAvailable;
@property (nonatomic, readonly) BOOL onDeviceRecognitionSupported;
- (void)press;
- (void)releasePushToTalk;
- (void)cancel;
@end

// Main-thread push-to-talk controller. Default prohibits off-device
// recognition: requiresOnDeviceRecognition is used whenever supported and an
// unsupported on-device recognizer fails closed. Starting capture stops the
// supplied AudioEngine immediately so playback and viseme cannot leak into it.
@interface VoiceInputController : NSObject <VoiceInputService>
@property (nonatomic, weak, nullable) AudioEngine *audioEngine;
@property (nonatomic, copy, nullable) void (^onStateChange)(VoiceInputController *controller);
@property (nonatomic, copy, nullable) void (^onTranscript)(NSString *text, BOOL isFinal);
@property (nonatomic, copy) NSString *localeIdentifier; // default zh-CN
@property (nonatomic) NSTimeInterval maximumListeningDuration; // default 30 s
@property (nonatomic) NSTimeInterval transcriptionTimeout;     // default 8 s
@property (nonatomic, readonly) VoiceInputState state;
@property (nonatomic, readonly) VoiceInputError lastError;
@property (nonatomic, readonly) AVAuthorizationStatus microphoneAuthorization;
@property (nonatomic, readonly) SFSpeechRecognizerAuthorizationStatus speechAuthorization;
@property (nonatomic, readonly) BOOL microphoneAvailable;
@property (nonatomic, readonly) BOOL onDeviceRecognitionSupported;
@property (nonatomic, readonly, getter=isCapturing) BOOL capturing;
- (instancetype)initWithLocaleIdentifier:(NSString *)localeIdentifier NS_DESIGNATED_INITIALIZER;
- (instancetype)init;
- (void)refreshPermissions;
#ifdef AETHERIA_VOICE_TESTING
// Explicit test host hooks: in-memory PCM input through the same on-device
// SFSpeechRecognizer request path, without microphone capture or permission prompts.
@property (nonatomic, copy, nullable) void (^onCaptureStarted)(void);
@property (nonatomic, copy, nullable) void (^onFirstCaptureBuffer)(void);
@property (nonatomic, readonly) NSTimeInterval inputProtectionRemaining;
@property (nonatomic, readonly) NSInteger lastASRErrorCode;
@property (nonatomic, copy, readonly) NSString *lastASRErrorDomain;
- (BOOL)startTestInputWithError:(NSError * _Nullable * _Nullable)error;
- (BOOL)appendTestInputBuffer:(AVAudioPCMBuffer *)buffer;
#endif
@end

NS_ASSUME_NONNULL_END
