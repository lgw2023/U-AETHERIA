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
@property BOOL marked, audit, serial, pressure, preparing;
@property NSInteger budget;
@property(copy) dispatch_block_t failed;
@property(copy) NSString *session;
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
- (void)dealloc {
    for (int i=0; i<3; ++i) _buffers[i]=nil;
    record(@"metalReleased",@{@"busy":@(_busy[0] || _busy[1] || _busy[2])});
}
- (void)invalidate:(NSInteger)floor {
    _floorEpoch = MAX(_floorEpoch, floor);
    [_surface removeFromSuperlayer];
    _surface = nil;
}
- (BOOL)valid:(NSDictionary *)f {
    NSWindow *window = _stage.window;
    return (!f[@"deadline"] || CACurrentMediaTime()*1000 < [f[@"deadline"] doubleValue]) &&
           window.visible && !window.miniaturized && !NSApp.hidden && [f[@"session"] isEqual:_session] &&
           [f[@"windowId"] integerValue] == _epoch && [f[@"epoch"] integerValue] == _floorEpoch &&
           [f[@"generation"] integerValue] == _generation && [f[@"sequence"] integerValue] > _sequence;
}
- (void)show:(NSDictionary *)data entry:(double)entry reply:(Reply)reply {
    NSDictionary *frame =
        [data dictionaryWithValuesForKeys:@[ @"session", @"windowId", @"epoch", @"generation", @"sequence" ]];
    if (data[@"deadline"]) {
        NSMutableDictionary *timed = [frame mutableCopy];
        timed[@"deadline"]=data[@"deadline"];
        frame=timed;
    }
    NSInteger seq = [frame[@"sequence"] integerValue];
    NSMutableDictionary *stamp = [frame mutableCopy];
    stamp[@"entry"] = @(entry);
    stamp[@"posted"] = data[@"posted"];
    stamp[@"seq"] = @(seq);
    stamp[@"attempt"] = data[@"attempt"];
    void (^finish)(NSString *) = ^(NSString *status) {
      NSMutableDictionary *result = [frame mutableCopy];
      result[@"status"] = status;
      stamp[@"status"] = status;
      void (^respond)(void) = ^{
        stamp[@"reply"] = @(CACurrentMediaTime() * 1000);
        reply(result, nil);
        record(@"transfer", stamp);
      };
      if (self.pressure && data[@"replyDelay"])
          after(MIN(700, [data[@"replyDelay"] doubleValue]) / 1000, respond);
      else
          respond();
    };
    NSUInteger w = [data[@"width"] unsignedIntegerValue], h = [data[@"height"] unsignedIntegerValue];
    if (![self valid:frame] || !_queue ||
        !((w == 186 && h == 248) || (w == 372 && h == 496) || (w == 564 && h == 728)) ||
        (data[@"ticket"] ? [data[@"ticket"] length] != 32
                         : [data[@"pixels"] length] != 4 * ((w * h * 4 + 2) / 3))) {
        finish(frame[@"deadline"] && CACurrentMediaTime()*1000 >= [frame[@"deadline"] doubleValue]
               ? @"expired" : @"rejected");
        return;
    }
    const NSUInteger stride = (4 * w + 255) & ~NSUInteger(255);
    NSUInteger slot = 0;
    while (slot < 3 && _busy[slot])
        slot++;
    if (_preparing || slot == 3 || (_pressure && [data[@"busy"] boolValue])) {
        finish(@"busy");
        return;
    }
    if (_buffers[slot].length < stride * h)
        _buffers[slot] = [_device newBufferWithLength:stride * h options:MTLResourceStorageModeShared];
    id<MTLBuffer> buffer = _buffers[slot];
    if (!buffer) {
        finish(@"allocation");
        return;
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
        record(@"layer", @{
            @"w" : @(w),
            @"h" : @(h),
            @"size" : rect(_stage.bounds),
            @"stride" : @(stride),
            @"opaque" : @(_surface.opaque),
            @"sync" : @(_surface.displaySyncEnabled),
            @"transaction" : @(_surface.presentsWithTransaction),
            @"timeout" : @(_surface.allowsNextDrawableTimeout),
            @"count" : @(_surface.maximumDrawableCount)
        });
    }

    CAMetalLayer *surface = _surface;
    BOOL audit = _audit, marked = _marked;
    BOOL serial = _serial;
    _busy[slot] = _preparing = YES;
    stamp[@"accepted"] = @(CACurrentMediaTime() * 1000);
    void (^reject)(NSString *) = ^(NSString *reason) {
      self->_busy[slot] = self.preparing = NO;
      finish(reason);
    };
    void (^onMain)(dispatch_block_t) = ^(dispatch_block_t block) {
      if (NSThread.isMainThread)
          block();
      else
          dispatch_async(dispatch_get_main_queue(), block);
    };
    double inject = _pressure ? MIN(700, [data[@"inject"] doubleValue]) : 0;
    dispatch_block_t prepare = ^{
      @autoreleasepool {
          stamp[@"decode"] = @(CACurrentMediaTime() * 1000);
          __block NSData *rgba;
          if (data[@"ticket"]) {
              NSDictionary *get = @{@"ticket" : data[@"ticket"], @"frame" : frame};
              dispatch_sync(io, ^{
                rgba =
                    exchange([NSJSONSerialization dataWithJSONObject:get options:0 error:nullptr], w * h * 4);
              });
          } else
              rgba = [[NSData alloc] initWithBase64EncodedString:data[@"pixels"] options:0];
          stamp[@"decoded"] = @(CACurrentMediaTime() * 1000);
          if (rgba.length != w * h * 4) {
              onMain(^{
                reject(@"length");
              });
              return;
          }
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
          if (marked)
              markFrame(buffer.contents, stride, seq, w);
          stamp[@"converted"] = @(CACurrentMediaTime() * 1000);
          if (audit) {
              CC_SHA256_CTX ctx;
              CC_SHA256_Init(&ctx);
              for (NSUInteger y = 0; y < h; y++)
                  CC_SHA256_Update(&ctx, (const uint8_t *)buffer.contents + y * stride, (CC_LONG)(4 * w));
              unsigned char key[CC_SHA256_DIGEST_LENGTH];
              CC_SHA256_Final(key, &ctx);
              NSMutableString *digest = [NSMutableString string];
              for (unsigned char c : key)
                  [digest appendFormat:@"%02x", c];
              record(@"bgra", @{@"seq" : frame[@"sequence"], @"sha" : digest, @"frame" : frame});
          }

          stamp[@"acquire"] = @(CACurrentMediaTime() * 1000);
          id<CAMetalDrawable> drawable = [surface nextDrawable];
          stamp[@"acquired"] = @(CACurrentMediaTime() * 1000);
          if (!drawable || drawable.texture.width != w || drawable.texture.height != h) {
              onMain(^{
                reject(@"busy");
              });
              return;
          }
          id<MTLCommandBuffer> command = [self.queue commandBuffer];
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

          if (!command || !blit) {
              onMain(^{
                reject(@"encoder");
              });
              return;
          }
          stamp[@"encoded"] = @(CACurrentMediaTime() * 1000);
          dispatch_block_t commit = ^{
            if (self.surface != surface || ![self valid:frame]) {
                reject(frame[@"deadline"] && CACurrentMediaTime()*1000 >= [frame[@"deadline"] doubleValue]
                       ? @"expired" : @"retired");
                return;
            }
            NSUInteger drawableID = drawable.drawableID;
            double registered = CACurrentMediaTime();
            BOOL visible = !!(self.stage.window.occlusionState & NSWindowOcclusionStateVisible);
            [drawable addPresentedHandler:^(id<MTLDrawable> d) {
              record(
                  @"present", @{
                      @"frame" : frame,
                      @"seq" : @(seq),
                      @"drawable" : @(d.drawableID),
                      @"registeredID" : @(drawableID),
                      @"registeredAt" : @(registered),
                      @"unoccluded" : @(visible),
                      @"callbackAt" : @(CACurrentMediaTime()),
                      @"presented" : @(d.presentedTime)
                  });
            }];
            [command addCompletedHandler:^(id<MTLCommandBuffer> c) {
              BOOL ok = c.status == MTLCommandBufferStatusCompleted;
              record(
                  @"metal", @{
                      @"frame" : frame,
                      @"seq" : @(seq),
                      @"ok" : @(ok),
                      @"gpuStart" : @(c.GPUStartTime),
                      @"gpuEnd" : @(c.GPUEndTime)
                  });
              dispatch_async(dispatch_get_main_queue(), ^{
                self->_busy[slot] = NO;
                if (!ok) {
                    [self invalidate:NSIntegerMax];
                    self.failed();
                }
              });
            }];
            self.sequence = seq;
            [command presentDrawable:drawable];
            stamp[@"commitStart"] = @(CACurrentMediaTime() * 1000);
            [command commit];
            stamp[@"committed"] = @(CACurrentMediaTime() * 1000);
            self.preparing = NO;
            record(@"commit", @{
                @"frame" : frame,
                @"seq" : @(seq),
                @"generation" : frame[@"generation"],
                @"slot" : @(slot),
                @"drawable" : @(drawableID),
                @"start" : @(entry / 1000),
                @"depth" : @(self->_busy[0] + self->_busy[1] + self->_busy[2])
            });
            finish(@"committed");
          };
          double wait = self.budget ? std::clamp([data[@"target"] doubleValue] - CACurrentMediaTime() * 1000,
                                                 0., (double)self.budget)
                                    : 0;
          if (inject + wait > 0)
              after((inject + wait) / 1000, commit);
          else
              onMain(commit);
      }
    };
    if (serial)
        prepare();
    else
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), prepare);
}
@end
