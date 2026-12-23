#import <Foundation/Foundation.h>

// Main queue. Every update replaces the preceding partial transcript.
// stop is synchronous and ends the session without submitting a message.
@protocol DockVoiceInputService <NSObject>
- (void)start:(void (^)(NSString *transcript))update;
- (void)stop;
@optional
// Native dictation waits for a final transcript after release. A nil notice
// commits the last update to the draft. Cancellation never calls completion.
@property(nonatomic,copy) void (^completion)(NSString *notice);
- (void)finish;
@end

@interface DockMockVoiceInputService : NSObject <DockVoiceInputService>
@end
