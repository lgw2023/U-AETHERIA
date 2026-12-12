// Standalone layer probe. No renderer, application data or capture.
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>

int main() {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [app finishLaunching];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(50, 150, 186, 248)
                                                       styleMask:NSWindowStyleMaskBorderless
                                                         backing:NSBackingStoreBuffered
                                                           defer:NO];
        window.ignoresMouseEvents = YES;
        window.hasShadow = NO;
        NSView *view = window.contentView;
        view.wantsLayer = YES;
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        id<MTLCommandQueue> queue = [device newCommandQueue];
        for (int pass = 0; pass < 2; pass++) {
            BOOL opaque = pass == 1;
            window.opaque = opaque;
            window.backgroundColor = opaque ? NSColor.blackColor : NSColor.clearColor;
            CAMetalLayer *layer = [CAMetalLayer layer];
            layer.device = device;
            layer.opaque = opaque;
            layer.frame = view.bounds;
            layer.drawableSize = CGSizeMake(186, 248);
            layer.framebufferOnly = NO;
            layer.maximumDrawableCount = 3;
            [view.layer addSublayer:layer];
            [window orderFrontRegardless];
            [CATransaction flush];
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.3]];
            printf("pass %d scale %.1f visible %d unoccluded %d sync %d transaction %d slots %lu\n", pass,
                   window.backingScaleFactor, window.visible,
                   (window.occlusionState & NSWindowOcclusionStateVisible) != 0, layer.displaySyncEnabled,
                   layer.presentsWithTransaction, (unsigned long)layer.maximumDrawableCount);
            for (int i = 0; i < 120; i++) {
                @autoreleasepool {
                    id<CAMetalDrawable> drawable = layer.nextDrawable;
                    if (!drawable)
                        return 2;
                    id<MTLCommandBuffer> command = queue.commandBuffer;
                    MTLRenderPassDescriptor *render = [MTLRenderPassDescriptor renderPassDescriptor];
                    auto attachment = render.colorAttachments[0];
                    attachment.texture = drawable.texture;
                    attachment.loadAction = MTLLoadActionClear;
                    attachment.storeAction = MTLStoreActionStore;
                    attachment.clearColor = MTLClearColorMake(i / 300., .23, .32, opaque ? 1 : .6);
                    [[command renderCommandEncoderWithDescriptor:render] endEncoding];
                    [drawable addPresentedHandler:^(id<MTLDrawable> d) {
                      printf("present %d %d %.9f %.9f\n", pass, i, d.presentedTime, CACurrentMediaTime());
                    }];
                    [command addCompletedHandler:^(id<MTLCommandBuffer> c) {
                      printf("gpu %d %d %d\n", pass, i, c.status == MTLCommandBufferStatusCompleted);
                    }];
                    [command presentDrawable:drawable];
                    [command commit];
                    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:1. / 30]];
                }
            }
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.3]];
            [layer removeFromSuperlayer];
        }
        [window orderOut:nil];
    }
}
