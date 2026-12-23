#pragma once
#import "../side-dock/DockVoiceInputService.h"
@class AudioEngine, VoiceInputController;

@interface DockNativeVoiceInputService : NSObject <DockVoiceInputService>
- (instancetype)initWithAudio:(AudioEngine *)audio controller:(VoiceInputController *)controller;
@end
