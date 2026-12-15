// Diagnostic only. In-band identity in the same BGRA upload as the frame.
// 8-bit magic, 24-bit sequence and inverted copy. No snapshots retained.
#import <CoreMedia/CoreMedia.h>
#import <zlib.h>
#import <CoreVideo/CoreVideo.h>
#import <mach/mach_time.h>
static void markFrame(void *base, size_t stride, NSUInteger seq, size_t width) {
    if (!seq || seq > 0xffffff)
        abort();
    int cell=width<256 ? 5 : 8;
    uint32_t word = 0xa7000000u | (uint32_t)seq;
    for (int y = 0; y < 16; ++y) {
        auto row = (uint32_t *)((uint8_t *)base + y * stride);
        for (int x = 0; x < 32*cell; ++x)
            row[x] = (((word >> (x / cell)) & 1) ^ (y >= 8)) ? 0xffffffffu : 0xff000000u;
    }
}
static NSInteger readMark(CVPixelBufferRef b) {
    if (!b || CVPixelBufferGetPixelFormatType(b) != kCVPixelFormatType_32BGRA ||
        CVPixelBufferGetWidth(b) < 160 || CVPixelBufferGetHeight(b) < 16 ||
        CVPixelBufferLockBaseAddress(b, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess)
        return -1;
    auto base = (uint8_t *)CVPixelBufferGetBaseAddress(b);
    size_t stride = CVPixelBufferGetBytesPerRow(b);
    uint32_t word = 0;
    int cell=CVPixelBufferGetWidth(b)<256 ? 5 : 8;
    bool valid = base != nullptr;
    for (int i = 0; valid && i < 32; ++i) {
        auto p = base + 4 * stride + (cell * i + cell/2) * 4;
        auto q = p + 8 * stride;
        valid = p[3] > 230 && q[3] > 230 && ((p[0] < 32 && q[0] > 223) || (q[0] < 32 && p[0] > 223));
        if (p[0] > 223)
            word |= 1u << i;
    }
    CVPixelBufferUnlockBaseAddress(b, kCVPixelBufferLock_ReadOnly);
    if (!valid || (word >> 24) != 0xa7)
        return -1;
    return word & 0xffffff;
}
@interface WindowStream : NSObject <SCStreamOutput, SCStreamDelegate>
@property(copy) NSString *folder;
- (void)start:(NSWindow *)window ready:(void (^)(BOOL))ready;
- (void)stop:(dispatch_block_t)done;
@end
@implementation WindowStream {
    SCStream *_stream;
    NSFileHandle *_archive;
    dispatch_queue_t _disk;
    dispatch_semaphore_t _space;
    dispatch_queue_t _samples;
    NSData *_lastRaw;
    uint32_t _lastSeq;
    unsigned _distance;
}
- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    record(@"streamError", @{@"code" : @(error.code)});
}
- (void)stream:(SCStream *)stream
    didOutputSampleBuffer:(CMSampleBufferRef)sample
                   ofType:(SCStreamOutputType)type {
    if (type != SCStreamOutputTypeScreen)
        return;
    CFArrayRef attachments = CMSampleBufferGetSampleAttachmentsArray(sample, false);
    NSDictionary *a = attachments && CFArrayGetCount(attachments)
                          ? (__bridge NSDictionary *)CFArrayGetValueAtIndex(attachments, 0)
                          : nil;
    NSNumber *status = a[SCStreamFrameInfoStatus] ?: @(-1);
    NSNumber *ticks = a[SCStreamFrameInfoDisplayTime] ?: @0;
    NSInteger seq = -1;
    if (status.integerValue == SCFrameStatusComplete && CMSampleBufferIsValid(sample))
        seq = readMark(CMSampleBufferGetImageBuffer(sample));
    // Bounded diagnostic readback of the candidate window only. No desktop fallback.
    if (seq > 0) {
        CVPixelBufferRef b = CMSampleBufferGetImageBuffer(sample);
        if (CVPixelBufferLockBaseAddress(b,kCVPixelBufferLock_ReadOnly)==kCVReturnSuccess) {
            size_t w=CVPixelBufferGetWidth(b),h=CVPixelBufferGetHeight(b),stride=CVPixelBufferGetBytesPerRow(b);
            if(((w==564 && h==728) || (w==372 && h==496) || (w==186 && h==248)) && stride>=4*w){
                NSMutableData *raw=[NSMutableData dataWithLength:w*h*4];
                for(size_t y=0;y<h;y++)
                    memcpy((char*)raw.mutableBytes+4*w*y,(const char*)CVPixelBufferGetBaseAddress(b)+stride*y,4*w);
                // Identical display samples retain their original timestamps below.
                if (_lastSeq == seq && [_lastRaw isEqualToData:raw]) {
                    record(@"repeatedSample", @{@"seq":@(seq), @"ticks":ticks});
                } else if (dispatch_semaphore_wait(_space, DISPATCH_TIME_NOW)) {
                    record(@"saveFailed", @{@"seq":@(seq)});
                } else {
                    NSData *prior = (_lastRaw.length == raw.length && _distance < 63) ? _lastRaw : nil;
                    _lastRaw = raw;
                    _lastSeq = (uint32_t)seq;
                    _distance = prior ? _distance+1 : 0;
                    dispatch_async(_disk, ^{
                        NSMutableData *diff = prior ? [NSMutableData dataWithLength:raw.length] : raw;
                        if (prior) {
                            const uint8_t *a=(const uint8_t *)raw.bytes, *b=(const uint8_t *)prior.bytes;
                            uint8_t *d=(uint8_t *)diff.mutableBytes;
                            for (size_t i=0; i<raw.length; ++i) d[i]=a[i]-b[i];
                        }
                        // Dedicated QA sink, never a source for the pixel bridge.
                        // Stream to SSD on the serial archive queue. Keep the
                        // original bounded queue even on extended QA runs.
                        uLongf size = compressBound(raw.length);
                        NSMutableData *z = [NSMutableData dataWithLength:size];
                        if (compress2((Bytef *)z.mutableBytes,&size,(const Bytef *)diff.bytes,raw.length,1)!=Z_OK) {
                            record(@"saveFailed", @{@"seq":@(seq)});
                        } else {
                            uint32_t header[] = {(uint32_t)seq | (prior ? 0x80000000u : 0u), (uint32_t)size};
                            z.length=size;
                            if (![self->_archive writeData:[NSData dataWithBytes:header length:sizeof(header)] error:nil] ||
                                ![self->_archive writeData:z error:nil]) record(@"saveFailed", @{@"seq":@(seq)});
                        }
                        dispatch_semaphore_signal(self->_space);
                    });
                }
            }
            CVPixelBufferUnlockBaseAddress(b,kCVPixelBufferLock_ReadOnly);
        }
    }
    record(@"sampleID", @{@"status" : status, @"ticks" : ticks, @"seq" : @(seq)});
}
- (void)start:(NSWindow *)window ready:(void (^)(BOOL))ready {
    CGWindowID number = (CGWindowID)window.windowNumber;
    NSSize size = window.frame.size;
    mach_timebase_info_data_t info;
    mach_timebase_info(&info);
    record(@"streamConfig", @{
        @"numer" : @(info.numer),
        @"denom" : @(info.denom),
        @"scale" : @(window.backingScaleFactor),
        @"w" : @(size.width),
        @"h" : @(size.height)
    });
    NSString *path=[self.folder stringByAppendingPathComponent:@"window.delta"];
    if (![NSFileManager.defaultManager createFileAtPath:path contents:nil attributes:nil] ||
        !(_archive=[NSFileHandle fileHandleForWritingAtPath:path])) { ready(NO); return; }
    _disk = dispatch_queue_create("r31.archive", DISPATCH_QUEUE_SERIAL);
    _space = dispatch_semaphore_create(24);
    _samples = dispatch_queue_create("r24.samples", DISPATCH_QUEUE_SERIAL);
    [SCShareableContent
        getCurrentProcessShareableContentWithCompletionHandler:^(SCShareableContent *content, NSError *error) {
          SCWindow *match = nil;
          for (SCWindow *item in content.windows)
              if (item.windowID == number && item.owningApplication.processID == getpid())
                  match = item;
          if (!match) {
              record(@"streamUnavailable", @{@"code" : @(error.code)});
              dispatch_async(dispatch_get_main_queue(), ^{
                ready(NO);
              });
              return;
          }
          SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:match];
          SCStreamConfiguration *cfg = [SCStreamConfiguration new];
          cfg.backgroundColor = NSColor.clearColor.CGColor;
          cfg.showsCursor = NO;
          cfg.capturesAudio = NO;
          cfg.includeChildWindows = NO;
          cfg.ignoreShadowsSingleWindow = YES;
          cfg.width = round(size.width);
          cfg.height = round(size.height);
          cfg.pixelFormat = kCVPixelFormatType_32BGRA;
          cfg.minimumFrameInterval = CMTimeMake(1, 60);
          cfg.queueDepth = 3;
          self->_stream = [[SCStream alloc] initWithFilter:filter configuration:cfg delegate:self];
          NSError *err = nil;
          if (![self->_stream addStreamOutput:self
                                         type:SCStreamOutputTypeScreen
                           sampleHandlerQueue:self->_samples
                                        error:&err]) {
              record(@"streamUnavailable", @{@"code" : @(err.code)});
              dispatch_async(dispatch_get_main_queue(), ^{
                ready(NO);
              });
              return;
          }
          [self->_stream startCaptureWithCompletionHandler:^(NSError *err) {
            record(@"streamStart", @{@"code" : @(err.code)});
            dispatch_async(dispatch_get_main_queue(), ^{
              ready(!err);
            });
          }];
        }];
}
- (void)stop:(dispatch_block_t)done {
    if (!_stream) {
        done();
        return;
    }
    [_stream stopCaptureWithCompletionHandler:^(NSError *err) {
      dispatch_async(self->_samples, ^{
        dispatch_sync(self->_disk, ^{
          if(![self->_archive closeAndReturnError:nil])
              record(@"saveFailed",@{});
          self->_archive = nil;
        });
        record(@"streamStop", @{@"code" : @(err.code)});
        dispatch_async(dispatch_get_main_queue(), ^{
          self->_stream = nil;
          done();
        });
      });
    }];
}
@end
