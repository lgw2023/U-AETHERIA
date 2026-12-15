// Single fileless AVFoundation writer. Each block carries its request nonce.
// No audio device, no speakUtterance, no queued utterances.
#import <AVFoundation/AVFoundation.h>
#import <unistd.h>
#import <poll.h>
#import <stdatomic.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        alarm(10);
        AVSpeechSynthesisVoice *voice = nil;
        for (AVSpeechSynthesisVoice *v in AVSpeechSynthesisVoice.speechVoices)
            if ([v.name isEqual:@"Tingting"] && [v.language isEqual:@"zh-CN"]) { voice = v; break; }
        if (!voice) return 3;
        // Resolve the same local voice without creating a speculative utterance.
        AVSpeechSynthesisVoice *selected = [AVSpeechSynthesisVoice voiceWithIdentifier:voice.identifier];
        if ([selected.identifier isEqual:voice.identifier]) {
            voice = selected;
            (void)voice.audioFileSettings;
        }
        AVSpeechSynthesizer *s = [AVSpeechSynthesizer new];
        if (argc == 2 && !strcmp(argv[1], "--ready")) {
            // Load the selected voice and environment only. No utterance exists yet.
            if (!s || fwrite("RD36",1,4,stdout)!=4 || fflush(stdout)) return 8;
        }
        for (;;) @autoreleasepool {
            alarm(32);
            uint8_t key[16], bytes[512];
            uint32_t size;
            // Keep the run loop available during the initial silent interval.
            if (argc == 2) {
                struct pollfd input = {STDIN_FILENO, POLLIN, 0};
                while (poll(&input, 1, 0)==0)
                    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.004]];
                argc = 1;
            }
            if (fread(key,1,16,stdin)!=16) return 0;
            alarm(10);
            if (fread(&size,4,1,stdin)!=1 || !size || size>512 || fread(bytes,1,size,stdin)!=size) return 2;
            NSData *nonce = [NSData dataWithBytes:key length:16];
            NSString *text = [[NSString alloc] initWithBytes:bytes length:size encoding:NSUTF8StringEncoding];
            memset_s(bytes,sizeof bytes,0,sizeof bytes);
            if (!text.length || text.length>256) return 2;
            AVSpeechUtterance *u = [AVSpeechUtterance speechUtteranceWithString:text];
            u.voice = voice;
            __block uint32_t rate=0, total=0;
            __block atomic_bool done=false;
            [s writeUtterance:u toBufferCallback:^(AVAudioBuffer *buffer) {
                @synchronized(nonce) {
                    if (atomic_load(&done)) return;
                    AVAudioPCMBuffer *b=(AVAudioPCMBuffer *)buffer;
                    uint32_t n=b.frameLength;
                    if (n) {
                        if (!rate) rate=b.format.sampleRate;
                        if (n>48000 || (total+=n)>30*rate || b.format.sampleRate!=rate || b.format.channelCount!=1) exit(5);
                    } else if (!total) exit(4);
                    fwrite(nonce.bytes,16,1,stdout);
                    fwrite(&rate,4,1,stdout);
                    fwrite(&n,4,1,stdout);
                    if (n && b.int16ChannelData) fwrite(b.int16ChannelData[0],2,n,stdout);
                    else if (n && b.floatChannelData) {
                        for (NSUInteger i=0; i<n; i++) {
                            float sample=b.floatChannelData[0][i];
                            int16_t v=lrintf(32767*fminf(1,fmaxf(-1,sample)));
                            fwrite(&v,2,1,stdout);
                        }
                    } else if (n) exit(6);
                    if (fflush(stdout)) exit(7);
                    if (!n) atomic_store(&done,true);
                }
            }];
            while (!atomic_load(&done))
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.002]];
        }
    }
}
