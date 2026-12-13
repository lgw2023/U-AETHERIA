#include <algorithm>
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
static void record(NSString *kind, NSDictionary *data) {
    NSData *json = [NSJSONSerialization dataWithJSONObject:@{
        @"native" : kind,
        @"time" : @(CACurrentMediaTime()),
        @"data" : data
    }
                                                   options:0
                                                     error:nullptr];
    printf("%.*s\n", (int)json.length, (const char *)json.bytes);
}
#include "WindowStream.inc"
@interface Probe : NSObject <CAMetalDisplayLinkDelegate>
@property(strong) NSWindow *window;
@property(strong) WindowStream *stream;
@property(strong) id<MTLCommandQueue> queue;
@property NSInteger seq;
@end
@implementation Probe
- (void)metalDisplayLink:(CAMetalDisplayLink *)link needsUpdate:(CAMetalDisplayLinkUpdate *)update {
    double callback = CACurrentMediaTime();
    NSInteger seq = ++_seq;
    id<CAMetalDrawable> d = update.drawable;
    id<MTLBuffer> src = [_queue.device newBufferWithLength:256 * 4 * 128 options:MTLResourceStorageModeShared];
    id<MTLCommandBuffer> cmd = [_queue commandBuffer];
    id<MTLBlitCommandEncoder> blit = [cmd blitCommandEncoder];
    if (!blit || !src || !d)
        exit(3);
    std::fill_n((uint32_t *)src.contents, 256 * 128, 0xff12345au + (seq % 128));
    markFrame(src.contents, 1024, seq);
    [blit copyFromBuffer:src
               sourceOffset:0
          sourceBytesPerRow:1024
        sourceBytesPerImage:1024 * 128
                 sourceSize:MTLSizeMake(256, 128, 1)
                  toTexture:d.texture
           destinationSlice:0
           destinationLevel:0
          destinationOrigin:MTLOriginMake(0, 0, 0)];
    [blit endEncoding];
    [d addPresentedHandler:^(id<MTLDrawable> drawable) {
      record(@"present", @{@"seq" : @(seq), @"presented" : @(drawable.presentedTime)});
    }];
    [cmd addCompletedHandler:^(id<MTLCommandBuffer> c) {
      record(
          @"metal", @{
              @"seq" : @(seq),
              @"gpuEnd" : @(c.GPUEndTime),
              @"ok" : @(c.status == MTLCommandBufferStatusCompleted)
          });
    }];
    [cmd commit];
    double committed = CACurrentMediaTime();
    [cmd waitUntilScheduled];
    [d present];
    record(@"commit", @{
        @"seq" : @(seq),
        @"callback" : @(callback),
        @"targetTimestamp" : @(update.targetTimestamp),
        @"targetPresentationTimestamp" : @(update.targetPresentationTimestamp),
        @"committed" : @(committed),
        @"presentCall" : @(CACurrentMediaTime()),
        @"visible" : @((_window.occlusionState & NSWindowOcclusionStateVisible) != 0)
    });
    if (seq == 240) {
        [link invalidate];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 500 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
          [self.stream stop:^{
            exit(0);
          }];
        });
    }
}
@end
int main() {
    @autoreleasepool {
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Probe *probe = [Probe new];
        NSWindow *w = [[NSPanel alloc]
            initWithContentRect:NSMakeRect(80, 100, 256, 128)
                      styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
                        backing:NSBackingStoreBuffered
                          defer:NO];
        probe.window = w;
        w.ignoresMouseEvents = YES;
        w.hasShadow = NO;
        w.hidesOnDeactivate = NO;
        w.level = NSFloatingWindowLevel;
        w.opaque = NO;
        w.backgroundColor = NSColor.clearColor;
        CAMetalLayer *layer = [CAMetalLayer layer];
        layer.device = MTLCreateSystemDefaultDevice();
        layer.framebufferOnly = NO;
        layer.opaque = NO;
        w.contentView.layer = layer;
        w.contentView.wantsLayer = YES;
        layer.drawableSize = CGSizeMake(256, 128);
        probe.queue = [layer.device newCommandQueue];
        [w orderFrontRegardless];
        CAMetalDisplayLink *link = [[CAMetalDisplayLink alloc] initWithMetalLayer:layer];
        link.delegate = probe;
        probe.stream = [WindowStream new];
        [probe.stream start:w
                      ready:^(BOOL ok) {
                        [link addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
                      }];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
          exit(4);
        });
        [NSApp run];
    }
}
