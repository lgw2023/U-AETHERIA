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
// emit ordered mono Float32 PCM (e.g. decoded 24 kHz /audio/speech), then nil.
// Never persist/log the key, input, request or response. No transport is bundled.
@protocol AudioSpeechProvider <NSObject>
- (void)startText:(NSString *)text rate:(float)rate key:(NSData *)key emit:(AudioStream)emit;
- (void)cancel;
@end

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
// password account must bind both profile and approved HTTPS endpoint.
- (void)readApprovedReply:(NSString *)text provider:(id<AudioSpeechProvider>)provider
           keychainAccount:(NSString *)account;
@end
NS_ASSUME_NONNULL_END
