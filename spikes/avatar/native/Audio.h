#pragma once
#import <AVFoundation/AVFoundation.h>

NS_ASSUME_NONNULL_BEGIN
typedef NS_ENUM(NSUInteger, AudioCue) {
    AudioCueTouch, AudioCueInvitation, AudioCueRemembered, AudioCueCharacter
};

// Seconds of speech PCM consumed, excluding starvation. Viseme samples
// use this same timebase. A zero opening is authoritative, even mid-word.
typedef void (^AudioPose)(double seconds, float mouthOpen);
typedef void (^AudioStream)(AVAudioPCMBuffer *_Nullable pcm); // nil = end

// One instance per explicit, recipient-specific approval. Return promptly,
// emit ordered mono Float32 PCM (e.g. decoded 24 kHz streaming provider PCM),
// then nil. Never persist/log the key, input, request or response.
@protocol AudioSpeechProvider <NSObject>
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit;
- (void)cancel;
@optional
// Preferred entry so transport failures can fall back to local synthesis.
// Called at most once, and never after cancel.
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit
           failure:(void (^)(void))failure;
// When present, must equal the Keychain account bound to profile and endpoint.
@property (nonatomic, readonly, copy, nullable) NSString *keychainAccount;
@end

// Canonical wss/https endpoint (lowercase scheme/host, default port omitted,
// path and query preserved) or nil for malformed/non-TLS/userinfo/fragment URLs.
NSString * _Nullable AudioSpeechCanonicalEndpoint(NSURL * _Nullable endpoint);
// Keychain generic-password account bound to the exact profile and endpoint.
// Service: org.uaetheria.native.speech. No logging, prompting or substitution.
NSString * _Nullable AudioSpeechKeychainAccount(NSString *profileRoot, NSURL *endpoint);
NSData * _Nullable AudioSpeechKeychainLoad(NSString *account);
BOOL AudioSpeechKeychainSave(NSData *keyData, NSString *account, NSError * _Nullable * _Nullable error);
BOOL AudioSpeechKeychainDelete(NSString *account, NSError * _Nullable * _Nullable error);

// Main thread, including onPose. Changes apply immediately. No settings are
// persisted here. The host owns profile selection, consent and persistence.
@interface AudioEngine : NSObject
@property(nonatomic, copy, nullable) AudioPose onPose;
@property(nonatomic, readonly) BOOL reading;
// Main-thread, sampled with onPose. 0 closed, 1 parted, 2..6 A I U E O.
@property(nonatomic, readonly) unsigned viseme;
// Changes on speech start/stop, not on every PCM hop or feedback cue.
@property(nonatomic, readonly) NSUInteger speechRevision;
@property(nonatomic) BOOL muted;
@property(nonatomic) BOOL quiet;
@property(nonatomic) BOOL readReplies;       // default NO
@property(nonatomic) BOOL feedback;          // default NO
@property(nonatomic) float volume;           // 0...1, default .35
@property(nonatomic) float rate;             // AVSpeechUtterance rate
+ (nullable AVSpeechSynthesisVoice *)chineseVoice;
+ (void)requestFocusAccess:(void (^)(BOOL granted))completion;
- (void)readReply:(NSString *)text;          // local only, replaces old playback
- (void)playCue:(AudioCue)cue;              // dropped if busy
- (void)stop;                              // typing, hide/close, profile change

// Only after approval for this exact text and endpoint. Keychain generic
// password account must bind both profile and approved WSS/HTTPS endpoint.
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account;
#ifdef AETHERIA_VOICE_KEY_INJECTION
// Test probe only, compiled out of the product: explicit in-memory key bypasses
// Keychain loading while keeping consent, endpoint and account checks intact.
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account key:(NSData *)key;
#endif
@end
NS_ASSUME_NONNULL_END
