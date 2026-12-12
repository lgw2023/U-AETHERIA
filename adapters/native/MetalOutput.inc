// This is a premultiplying presenter only. Mesh evaluation, the nine-layer
// projection, rasterization, D36 and composition remain on the frozen path.
@interface MetalOutput : NSObject
@property(strong) id<MTLDevice> device;
@property(strong) id<MTLCommandQueue> queue;
@property(strong) CAMetalLayer *surface;
@property(weak) NSView *stage;
@property NSInteger generation;
@property NSInteger sequence;
@property NSInteger epoch;
@property BOOL audit;
@property NSInteger floorEpoch;
@end

@implementation MetalOutput {
    id<MTLBuffer> _buffers[3];
    BOOL _busy[3];
}
- (instancetype)initWithStage:(NSView *)stage epoch:(NSInteger)epoch {
    if ((self = [super init])) {
        _device = MTLCreateSystemDefaultDevice();
        _queue = [_device newCommandQueue];
        _stage = stage;
        _epoch = epoch;
        _sequence = _generation = -1;
        record(@"device", @{@"name" : _device.name ?: @"unavailable", @"epoch" : @(epoch)});
    }
    return self;
}
- (void)invalidate:(NSInteger)floor {
    _floorEpoch = MAX(_floorEpoch, floor);
    [_surface removeFromSuperlayer];
    _surface = nil;
}
- (BOOL)show:(NSDictionary *)data {
    NSInteger generation = [data[@"generation"] integerValue], seq = [data[@"sequence"] integerValue];
    NSInteger token = [data[@"epoch"] integerValue];
    if (token < _floorEpoch || generation < _generation || seq <= _sequence || !_queue)
        return NO;
    NSUInteger w = [data[@"width"] unsignedIntegerValue], h = [data[@"height"] unsignedIntegerValue];
    if (!((w == 186 && h == 248) || (w == 372 && h == 496) || (w == 564 && h == 728)))
        return NO;
    NSUInteger index = 0;
    while (index < 3 && _busy[index])
        index++;
    if (index == 3)
        return NO;
    double start = CACurrentMediaTime();
    NSData *rgba = [[NSData alloc] initWithBase64EncodedString:data[@"pixels"] options:0];
    if (rgba.length != w * h * 4)
        return NO;
    const NSUInteger stride = (4 * w + 255) & ~NSUInteger(255);
    if (_buffers[index].length < stride * h)
        _buffers[index] = [_device newBufferWithLength:stride * h options:MTLResourceStorageModeShared];
    id<MTLBuffer> buffer = _buffers[index];
    if (!buffer)
        return NO;
    const uint8_t *src = (const uint8_t *)rgba.bytes;
    for (NSUInteger y = 0; y < h; y++) {
        uint8_t *dst = (uint8_t *)buffer.contents + y * stride;
        for (NSUInteger x = 0; x < w; x++, src += 4, dst += 4) {
            unsigned a = src[3];
            dst[0] = (src[2] * a + 127) / 255;
            dst[1] = (src[1] * a + 127) / 255;
            dst[2] = (src[0] * a + 127) / 255;
            dst[3] = a;
        }
    }
    if (_audit) {
        CC_SHA256_CTX ctx;
        CC_SHA256_Init(&ctx);
        for (NSUInteger y = 0; y < h; y++)
            CC_SHA256_Update(&ctx, (const uint8_t *)buffer.contents + y * stride, (CC_LONG)(4 * w));
        unsigned char key[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256_Final(key, &ctx);
        NSMutableString *digest = [NSMutableString string];
        for (unsigned char c : key)
            [digest appendFormat:@"%02x", c];
        record(@"bgra", @{@"seq" : @(seq), @"sha" : digest});
    }
    if (!_surface) {
        _surface = [CAMetalLayer layer];
        _surface.opaque = NO;
        _surface.device = _device;
        _surface.pixelFormat = MTLPixelFormatBGRA8Unorm;
        _surface.framebufferOnly = NO;
        _surface.maximumDrawableCount = 3;
        _surface.frame = _stage.bounds;
        _surface.autoresizingMask = kCALayerWidthSizable | kCALayerHeightSizable;
        CGColorSpaceRef color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        _surface.colorspace = color;
        CGColorSpaceRelease(color);
        _surface.drawableSize = CGSizeMake(w, h);
        [_stage.layer addSublayer:_surface];
        [CATransaction flush];
        record(@"layer", @{@"w" : @(w), @"h" : @(h), @"size" : rect(_stage.bounds), @"stride" : @(stride)});
    }
    id<CAMetalDrawable> drawable = [_surface nextDrawable];
    if (!drawable || drawable.texture.width != w || drawable.texture.height != h)
        return NO;
    id<MTLCommandBuffer> command = [_queue commandBuffer];
    id<MTLBlitCommandEncoder> blit = [command blitCommandEncoder];
    [blit copyFromBuffer:buffer
               sourceOffset:0
          sourceBytesPerRow:stride
        sourceBytesPerImage:stride * h
                 sourceSize:MTLSizeMake(w, h, 1)
                  toTexture:drawable.texture
           destinationSlice:0
           destinationLevel:0
          destinationOrigin:MTLOriginMake(0, 0, 0)];
    [blit endEncoding];
    _sequence = seq;
    _generation = generation;
    _floorEpoch = token;
    _busy[index] = YES;
    NSInteger epoch = _epoch;
    [drawable addPresentedHandler:^(id<MTLDrawable> d) {
      double stamp = d.presentedTime;
      NSUInteger uid = d.drawableID;
      dispatch_async(dispatch_get_main_queue(), ^{
        record(
            @"present", @{
                @"epoch" : @(epoch),
                @"generation" : @(generation),
                @"seq" : @(seq),
                @"drawable" : @(uid),
                @"presented" : @(stamp)
            });
      });
    }];
    [command addCompletedHandler:^(id<MTLCommandBuffer> c) {
      double gpuStart = c.GPUStartTime, gpuEnd = c.GPUEndTime;
      BOOL ok = c.status == MTLCommandBufferStatusCompleted;
      dispatch_async(dispatch_get_main_queue(), ^{
        self->_busy[index] = NO;
        record(
            @"metal", @{
                @"epoch" : @(epoch),
                @"seq" : @(seq),
                @"ok" : @(ok),
                @"gpuStart" : @(gpuStart),
                @"gpuEnd" : @(gpuEnd)
            });
      });
    }];
    [command presentDrawable:drawable];
    [command commit];
    record(@"commit", @{
        @"epoch" : @(epoch),
        @"seq" : @(seq),
        @"generation" : @(generation),
        @"start" : @(start),
        @"slot" : @(index),
        @"depth" : @(_busy[0] + _busy[1] + _busy[2])
    });
    return YES;
}
@end
