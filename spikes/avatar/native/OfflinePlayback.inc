// Test target only. AVSpeech and the audio graph are real, the sink never opens a device.
@interface OfflinePlayback : AudioPlayback
@property(atomic) AudioDeviceID route;
@property(atomic, strong) AVAudioEngine *offline;
@property(atomic) float peak;
#ifdef AETHERIA_VOICE_PROBE
@property(nonatomic, copy) void (^probeRender)(
    const float *samples, unsigned frames, double sampleRate);
#endif
@end
@implementation OfflinePlayback
- (AudioDeviceID)device { return self.route; }
- (BOOL)usesPhysicalOutput { return NO; }
- (NSTimeInterval)outputStopBudgetSeconds { return 0; }
- (AVAudioEngine *)graphForFormat:(AVAudioFormat *)format {
    self.offline = [AVAudioEngine new];
    assert([self.offline enableManualRenderingMode:AVAudioEngineManualRenderingModeOffline
        format:format maximumFrameCount:1024 error:nil]);
    return self.offline;
}
- (void)tick {
    [super tick];
    if (!self.offline.running) return;
    auto format = self.offline.manualRenderingFormat;
    auto pcm = [[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:1024];
    auto result = [self.offline renderOffline:ceil(format.sampleRate*.01) toBuffer:pcm error:nil];
    assert(result == AVAudioEngineManualRenderingStatusSuccess);
    float peak = self.peak;
    for (unsigned i = 0; i < pcm.frameLength; i++) peak = std::max(peak, fabsf(pcm.floatChannelData[0][i]));
    self.peak = peak;
#ifdef AETHERIA_VOICE_PROBE
    if (self.probeRender && pcm.frameLength && pcm.floatChannelData)
        self.probeRender(pcm.floatChannelData[0], pcm.frameLength, format.sampleRate);
#endif
}
@end
