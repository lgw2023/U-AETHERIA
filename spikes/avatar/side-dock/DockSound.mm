#import "DockSound.h"
#import "DockDSP.h"
#import <AVFoundation/AVFoundation.h>
#include <atomic>
#include <memory>

namespace {
struct Source {
    dock::DSP dsp;
    std::atomic<int> request{0};
    std::atomic<bool> ring{false};
    void fill(AudioBufferList *buffers, UInt32 frames) {
        int state = request.load();
        if (state < 0) dsp.stop();
        else {
            dsp.select(state%4,state/4);
            if (ring.exchange(false)) dsp.ring();
        }
        for (UInt32 i=0;i<frames;++i) {
            float value = dsp.next();
            for (UInt32 c=0;c<buffers->mNumberBuffers;++c)
                static_cast<float *>(buffers->mBuffers[c].mData)[i] = value;
        }
    }
};
}

@implementation DockSound {
    AVAudioEngine *_engine;
    AVAudioSourceNode *_node;
    std::shared_ptr<Source> _source;
    NSTimer *_release;
    BOOL _offline;
}
- (instancetype)initOffline {
    if ((self = [super init])) _offline = YES;
    return self;
}
- (BOOL)running { return _engine.running; }

- (BOOL)prepare {
    if (_engine.running) return YES;
    [self shutdown];
    AVAudioFormat *format = [[AVAudioFormat alloc] initStandardFormatWithSampleRate:dock::rate channels:2];
    auto source = std::make_shared<Source>();
    _source = source;
    _node = [[AVAudioSourceNode alloc] initWithFormat:format renderBlock:^OSStatus(
        BOOL *, const AudioTimeStamp *, AVAudioFrameCount frames, AudioBufferList *buffers) {
        source->fill(buffers,frames);
        return noErr;
    }];
    _engine = [AVAudioEngine new];
    NSError *error = nil;
    if (_offline && ![_engine enableManualRenderingMode:AVAudioEngineManualRenderingModeOffline
        format:format maximumFrameCount:1024 error:&error]) return NO;
    [_engine attachNode:_node];
    [_engine connect:_node to:_engine.mainMixerNode format:format];
    if ([_engine startAndReturnError:&error]) return YES;
    NSLog(@"伴随音不可用 %@",error.localizedDescription);
    return NO;
}
- (BOOL)renderOffline {
    if (!_offline || !self.running) return NO;
    AVAudioPCMBuffer *buffer = [[AVAudioPCMBuffer alloc] initWithPCMFormat:_engine.manualRenderingFormat frameCapacity:1024];
    return [_engine renderOffline:1024 toBuffer:buffer error:nil] == AVAudioEngineManualRenderingStatusSuccess;
}
- (void)releaseAfter:(double)seconds {
    [_release invalidate];
    __weak DockSound *weak = self;
    _release = [NSTimer timerWithTimeInterval:seconds repeats:NO block:^(NSTimer *) { [weak shutdown]; }];
    [NSRunLoop.mainRunLoop addTimer:_release forMode:NSRunLoopCommonModes];
}
- (BOOL)play:(NSInteger)scene volume:(NSInteger)volume chime:(BOOL)chime {
    if (!scene && !chime) { [self fadeOut]; return YES; }
    if (![self prepare]) { [self shutdown]; return NO; }
    [_release invalidate];
    _release = nil;
    _source->request.store(int(scene+volume*4));
    if (chime) _source->ring.store(true);
    if (!scene) [self releaseAfter:1.28];
    return YES;
}
- (void)fadeOut {
    if (!_source) return;
    _source->request.store(-1);
    [self releaseAfter:.78];
}
- (void)shutdown {
    [_release invalidate];
    _release = nil;
    [_engine stop];
    if (_node.engine) [_engine detachNode:_node];
    _node = nil;
    _engine = nil;
    _source.reset();
}
- (void)dealloc { [self shutdown]; }
@end
