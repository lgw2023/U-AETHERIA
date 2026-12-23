#pragma once
#import <Foundation/Foundation.h>
#import "Audio.h"

NS_ASSUME_NONNULL_BEGIN

// Explicit approval for one exact reply text and one trusted WSS endpoint.
// The account is derived from the profile root and canonical endpoint; the
// key itself remains only in Keychain (or the explicit test/probe injection).
@interface AudioSpeechConsent : NSObject
@property (nonatomic, readonly, copy) NSString *text;
@property (nonatomic, readonly, copy) NSString *profile;
@property (nonatomic, readonly, copy) NSURL *endpoint;
@property (nonatomic, readonly, copy) NSString *keychainAccount;
+ (nullable instancetype)consentForText:(NSString *)text
                                profile:(NSString *)profile
                               endpoint:(NSURL *)endpoint;
@end

// Alibaba Cloud Bailian Qwen3-TTS Flash Realtime provider:
// wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime
// Session protocol: session.created -> session.update (voice Momo, mode
// commit, response_format pcm, sample_rate 24000) -> session.updated ->
// input_text_buffer.append + input_text_buffer.commit ->
// response.audio.delta (base64 s16le mono 24 kHz) -> response.audio.done /
// response.done -> session.finish / session.finished. Every sent event carries
// a unique event_id. Default off; callers must obtain explicit consent for
// the exact text and endpoint and bind the Keychain key to both.
@interface BailianRealtimeSpeechProvider : NSObject <AudioSpeechProvider>
@property (nonatomic, readonly, copy) NSURL *endpoint;
@property (nonatomic, readonly, copy) NSString *voice;
@property (nonatomic, readonly, copy) NSString *keychainAccount;
@property (nonatomic) NSTimeInterval handshakeTimeout; // default 8 s
@property (nonatomic) NSTimeInterval idleTimeout;      // default 8 s before first audio
@property (nonatomic, readonly) NSTimeInterval audioGapTimeout; // default 1.25 s after valid audio
@property (nonatomic) NSTimeInterval totalTimeout;     // default 90 s
// Non-secret delivery observation for tests and the explicit cloud probe.
@property (nonatomic, readonly) uint64_t receivedAudioBytes;
@property (nonatomic, readonly) BOOL completed;
+ (NSURL *)officialEndpoint;
+ (NSString *)defaultVoice;
- (nullable instancetype)initWithConsent:(AudioSpeechConsent *)consent;
- (nullable instancetype)initWithConsent:(AudioSpeechConsent *)consent voice:(NSString *)voice;
+ (nullable instancetype)providerForText:(NSString *)text
                                 profile:(NSString *)profile
                                endpoint:(nullable NSURL *)endpoint;
#ifdef AETHERIA_VOICE_TESTING
// Test-only loopback certificate pin. The product build omits this member.
@property (nonatomic, copy, nullable) NSString *trustedTestCertificateSHA256;
#endif
#ifdef AETHERIA_VOICE_PROBE
// Explicit probe build only (never in the product). Event names and statuses
// are fixed whitelists; no text, key, request or raw error is exposed.
@property (atomic, copy, nullable) void (^probeObserver)(
    NSString *event, NSString * _Nullable status, uint64_t bytes, uint64_t frames);
@property (atomic, copy, nullable) void (^probePCM)(
    uint64_t frames, double peak, double rms, uint64_t clipped, uint64_t trailingZeros);
- (BOOL)probeActive;
- (void)probeCutTask;
- (void)probePauseRead:(BOOL)paused;
#endif
@end

NS_ASSUME_NONNULL_END
