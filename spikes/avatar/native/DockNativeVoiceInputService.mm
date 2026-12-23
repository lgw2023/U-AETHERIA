#import "DockNativeVoiceInputService.h"
#import "VoiceInput.h"

static NSString *voiceNotice(VoiceInputError error) {
    switch (error) {
        case VoiceInputErrorMissingUsageDescription: return @"应用缺少语音权限说明";
        case VoiceInputErrorNoMicrophone: return @"未检测到麦克风";
        case VoiceInputErrorMicrophoneDenied: return @"麦克风未获授权";
        case VoiceInputErrorSpeechDenied: return @"语音识别未获授权";
        case VoiceInputErrorUnsupported: return @"中文语音识别不可用";
        case VoiceInputErrorOnDeviceUnsupported: return @"不支持本机中文识别";
        case VoiceInputErrorCaptureFailed: return @"无法启动麦克风";
        case VoiceInputErrorRecognitionTimeout: return @"语音识别超时，请重试";
        case VoiceInputErrorEmptyTranscript: return @"未听清，请重试";
        default: return @"本机识别失败，请重试";
    }
}

@implementation DockNativeVoiceInputService {
    VoiceInputController *_input;
}
@synthesize completion = _completion;

- (instancetype)initWithAudio:(AudioEngine *)audio controller:(VoiceInputController *)controller {
    if ((self = [super init])) {
        _input = controller;
        _input.audioEngine = audio;
    }
    return self;
}

- (void)start:(void (^)(NSString *))update {
    [_input cancel];
    __weak DockNativeVoiceInputService *weak = self;
    _input.onStateChange = ^(VoiceInputController *input) {
        if (input.state == VoiceInputStateError) [weak complete:voiceNotice(input.lastError)];
    };
    _input.onTranscript = ^(NSString *text, BOOL final) {
        update(text);
        if (final) [weak complete:nil];
    };
    [_input pressIfAuthorized];
}

- (void)complete:(NSString *)notice {
    void (^done)(NSString *) = _completion;
    [self stop];
    if (done) done(notice);
}

- (void)finish {
    // Releasing during the residual-output guard cancels the pending capture.
    if (_input.state == VoiceInputStateIdle) [self complete:@"录音尚未开始，请重试"];
    else [_input releasePushToTalk];
}

- (void)stop {
    _completion = nil;
    _input.onTranscript = nil;
    _input.onStateChange = nil;
    [_input cancel];
}

- (void)dealloc { [_input cancel]; }
@end
