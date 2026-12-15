// A short-lived, fileless writer. Never call speakUtterance or open an output device.
#import <AVFoundation/AVFoundation.h>
#import <unistd.h>

int main(void) {
    @autoreleasepool {
        alarm(10);
        NSString *text = [[NSString alloc] initWithData:NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
                                              encoding:NSUTF8StringEncoding];
        if (!text.length || text.length > 256) return 2;
        AVSpeechSynthesisVoice *voice = nil;
        for (AVSpeechSynthesisVoice *v in AVSpeechSynthesisVoice.speechVoices)
            if ([v.name isEqual:@"Tingting"] && [v.language isEqual:@"zh-CN"]) { voice = v; break; }
        if (!voice) return 3;
        AVSpeechUtterance *u = [AVSpeechUtterance speechUtteranceWithString:text];
        u.voice = voice;
        AVSpeechSynthesizer *s = [AVSpeechSynthesizer new];
        __block uint32_t rate = 0;
        __block NSUInteger total = 0;
        [s writeUtterance:u toBufferCallback:^(AVAudioBuffer *buffer) {
            AVAudioPCMBuffer *b = (AVAudioPCMBuffer *)buffer;
            if (!b.frameLength) exit(total ? 0 : 4);
            if (!rate) {
                rate = b.format.sampleRate;
                fwrite(&rate,4,1,stdout);
            }
            total += b.frameLength;
            if (total > rate * 30 || b.format.sampleRate != rate || b.format.channelCount != 1) exit(5);
            if (b.int16ChannelData) fwrite(b.int16ChannelData[0],2,b.frameLength,stdout);
            else if (b.floatChannelData) {
                for (NSUInteger i=0; i<b.frameLength; i++) {
                    float sample = b.floatChannelData[0][i];
                    int16_t v = lrintf(32767 * fminf(1,fmaxf(-1,sample)));
                    fwrite(&v,2,1,stdout);
                }
            } else exit(6);
        } toMarkerCallback:^(NSArray<AVSpeechSynthesisMarker *> *markers) {
            for (AVSpeechSynthesisMarker *m in markers)
                fprintf(stderr,"%ld %lu %lu %lu\n",(long)m.mark,m.textRange.location,m.textRange.length,m.byteSampleOffset);
        }];
        while (s) [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.2]];
    }
    return 7;
}
