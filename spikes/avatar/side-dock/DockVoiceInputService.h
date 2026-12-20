#import <Foundation/Foundation.h>

// Main queue. Every update replaces the preceding partial transcript.
// stop is synchronous and ends the session without submitting a message.
@protocol DockVoiceInputService <NSObject>
- (void)start:(void (^)(NSString *transcript))update;
- (void)stop;
@end

@interface DockMockVoiceInputService : NSObject <DockVoiceInputService>
@end
