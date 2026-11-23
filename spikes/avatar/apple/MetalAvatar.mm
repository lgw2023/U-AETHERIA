#import "Spike.h"
#ifdef SPIKE_NATIVE
#import "NativeModel.hpp"
#include <memory>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif
#include <algorithm>
#include <vector>

static NSString *shader = @R"metal(
#include <metal_stdlib>
using namespace metal;
struct Vertex { float4 pos [[position]]; float2 uv; };
vertex Vertex vert(uint i [[vertex_id]],const device float2 *xy [[buffer(0)]],
                   const device float2 *uv [[buffer(1)]],constant float4 &fit [[buffer(2)]]) {
    return {float4((xy[i]-fit.zw)*fit.xy,0,1),float2(uv[i].x,1-uv[i].y)};
}
fragment float4 frag(Vertex v [[stage_in]],texture2d<float> tex [[texture(0)]],
                     constant float &opacity [[buffer(0)]]) {
    constexpr sampler s(filter::linear,address::clamp_to_edge);
    float4 c=tex.sample(s,v.uv); return float4(c.rgb*c.a,c.a)*opacity;
}
fragment void mask(Vertex v [[stage_in]],texture2d<float> tex [[texture(0)]]) {
    constexpr sampler s(filter::linear,address::clamp_to_edge);
    if(tex.sample(s,v.uv).a < .12) discard_fragment();
}
)metal";

@implementation MetalAvatar {
    MTKView *_view;
    id<MTLDevice> _device;
    id<MTLCommandQueue> _queue;
    NSMutableArray *_pipelines, *_stencils, *_textures, *_rows;
    id<MTLBuffer> _uv, _indices;
    std::unique_ptr<NativeModel> _mesh;
    NSArray *_parts, *_ids;
    NSString *_outfit;
    NSUInteger _current, _frames, _generation;
    double _start, _last, _first, _loadMs, _nextLiveCheck;
    BOOL _resumeProbe;
    BOOL _ready, _hidden, _done, _reduce;
    std::vector<double> _intervals, _gpu;
}
- (instancetype)initWithView:(MTKView *)view {
    if (!(self = [super init]))
        return nil;
    _view = view;
    _device = view.device;
    _queue = [_device newCommandQueue];
    view.colorPixelFormat = MTLPixelFormatBGRA8Unorm;
    view.depthStencilPixelFormat = MTLPixelFormatStencil8;
    view.clearColor = MTLClearColorMake(0, 0, 0, 0);
    view.framebufferOnly = NO;
    view.autoResizeDrawable = NO;
    view.drawableSize = CGSizeMake(384, 512);
    view.preferredFramesPerSecond = 60;
    _pipelines = [NSMutableArray array];
    _stencils = [NSMutableArray array];
    _rows = [NSMutableArray array];
    NSError *error = nil;
    id<MTLLibrary> lib = [_device newLibraryWithSource:shader options:nil error:&error];
    for (int i = 0; i < 4; i++) {
        MTLRenderPipelineDescriptor *d = [MTLRenderPipelineDescriptor new];
        d.vertexFunction = [lib newFunctionWithName:@"vert"];
        d.fragmentFunction = [lib newFunctionWithName:i == 3 ? @"mask" : @"frag"];
        d.stencilAttachmentPixelFormat = view.depthStencilPixelFormat;
        auto a = d.colorAttachments[0];
        a.pixelFormat = view.colorPixelFormat;
        if (i == 3)
            a.writeMask = MTLColorWriteMaskNone;
        else {
            a.blendingEnabled = YES;
            a.sourceRGBBlendFactor = i == 2 ? MTLBlendFactorDestinationColor : MTLBlendFactorOne;
            a.destinationRGBBlendFactor = i == 1 ? MTLBlendFactorOne : MTLBlendFactorOneMinusSourceAlpha;
            a.sourceAlphaBlendFactor = MTLBlendFactorOne;
            a.destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        }
        id pipeline = [_device newRenderPipelineStateWithDescriptor:d error:&error];
        if (!pipeline) {
            evidence(@{@"kind" : @"error", @"code" : @"metal_pipeline"});
            return nil;
        }
        [_pipelines addObject:pipeline];
        MTLDepthStencilDescriptor *ds = [MTLDepthStencilDescriptor new];
        MTLStencilDescriptor *st = [MTLStencilDescriptor new];
        st.stencilCompareFunction = i == 2   ? MTLCompareFunctionEqual
                                    : i == 3 ? MTLCompareFunctionNotEqual
                                             : MTLCompareFunctionAlways;
        st.depthStencilPassOperation = i == 1 ? MTLStencilOperationReplace : MTLStencilOperationKeep;
        ds.frontFaceStencil = ds.backFaceStencil = st;
        [_stencils addObject:[_device newDepthStencilStateWithDescriptor:ds]];
    }
    _ids = config[@"model_order"];
#if TARGET_OS_OSX
    _reduce = NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion;
#else
    _reduce = UIAccessibilityIsReduceMotionEnabled();
#endif
    _generation = [config[@"generation"] unsignedIntegerValue];
    if (![config[@"bench"] boolValue] && [config[@"active"] isKindOfClass:NSString.class])
        _ids = @[ config[@"active"] ];
    if (_reduce && [config[@"bench"] boolValue]) {
        evidence(@{@"kind" : @"error", @"code" : @"benchmark_requires_animation"});
        return self;
    }
    if (_ids.count)
        [self load:_ids[0]];
    view.delegate = self;
    return self;
}
- (void)load:(NSString *)name {
    _start = nowMs();
    _ready = NO;
    ++_generation;
    NSDictionary *package = config[@"packages"][name];
    NSString *prefix = [NSString stringWithFormat:@"asset/0/%@/", name];
    NSString *entry = [prefix stringByAppendingString:package[@"entry"]];
    @try {
        if (![post(
                @"begin",
                @{@"character" : config[@"character_id"], @"outfit" : name, @"generation" : @(_generation)})
                boolValue])
            @throw @"binding";
        NSDictionary *model = [NSJSONSerialization JSONObjectWithData:loadAsset(entry) options:0 error:nil];
        NSString *dir = [entry stringByDeletingLastPathComponent];
        NSDictionary *refs = model[@"FileReferences"];
        auto mesh = std::make_unique<NativeModel>();
        if (!mesh->load(loadAsset([dir stringByAppendingPathComponent:refs[@"Moc"]])))
            @throw @"model_mesh";
        NSString *group = refs[@"Motions"][@"happy"] ? @"happy" : @"Idle";
        NSString *motion = [refs[@"Motions"][group] firstObject][@"File"];
        NSString *expression = [refs[@"Expressions"] firstObject][@"File"];
        if (motion)
            mesh->motion =
                [NSJSONSerialization JSONObjectWithData:loadAsset([dir stringByAppendingPathComponent:motion])
                                                options:0
                                                  error:nil];
        if (expression)
            mesh->expression = [NSJSONSerialization
                JSONObjectWithData:loadAsset([dir stringByAppendingPathComponent:expression])
                           options:0
                             error:nil];
        NSMutableArray *textures = [NSMutableArray array];
        MTKTextureLoader *loader = [[MTKTextureLoader alloc] initWithDevice:_device];
        for (NSString *file in refs[@"Textures"]) {
            id tex = [loader newTextureWithData:loadAsset([dir stringByAppendingPathComponent:file])
                                        options:@{MTKTextureLoaderOptionSRGB : @NO}
                                          error:nil];
            if (!tex)
                @throw @"texture";
            [textures addObject:tex];
        }
        _uv = [_device newBufferWithBytes:mesh->uv.data()
                                   length:mesh->uv.size() * sizeof(csmVector2)
                                  options:MTLResourceStorageModeShared];
        _indices = [_device newBufferWithBytes:mesh->indices.data()
                                        length:mesh->indices.size() * sizeof(uint32_t)
                                       options:MTLResourceStorageModeShared];
        _textures = textures;
        _parts = mesh->parts;
        _mesh = std::move(mesh);
        _outfit = name;
        _loadMs = nowMs() - _start;
        if (!_resumeProbe)
            evidence(@{@"kind" : @"model_start", @"package_id" : name});
        _frames = 0;
        _intervals.clear();
        _gpu.clear();
        _ready = YES;
    } @catch (id exception) {
        evidence(@{@"kind" : @"error", @"code" : @"metal_load"});
    }
}
- (void)mtkView:(MTKView *)view drawableSizeWillChange:(CGSize)size {
}
- (void)drawInMTKView:(MTKView *)view {
    if (!_ready || _hidden || _done)
        return;
    auto pass = view.currentRenderPassDescriptor;
    auto drawable = view.currentDrawable;
    if (!pass || !drawable)
        return;
    double t = nowMs();
    if (![config[@"bench"] boolValue] && t >= _nextLiveCheck) {
        _nextLiveCheck = t + 1000;
        if (![post(@"asset_live", @{@"outfit" : _outfit}) boolValue]) {
            [self visible:NO];
            return;
        }
    }
    _mesh->update((t - _start) / 1000, !_reduce);
    auto xy = [_device newBufferWithBytes:_mesh->positions.data()
                                   length:_mesh->positions.size() * sizeof(csmVector2)
                                  options:MTLResourceStorageModeShared];
    auto cb = [_queue commandBuffer];
    auto enc = [cb renderCommandEncoderWithDescriptor:pass];
    [enc setVertexBuffer:xy offset:0 atIndex:0];
    [enc setVertexBuffer:_uv offset:0 atIndex:1];
    [enc setVertexBytes:_mesh->fit length:sizeof(_mesh->fit) atIndex:2];
    auto draw = [&](NSDictionary *part) {
        [enc setFragmentTexture:_textures [[part [@"texture"] unsignedIntValue]] atIndex:0];
        [enc drawIndexedPrimitives:MTLPrimitiveTypeTriangle
                        indexCount:[part[@"count"] unsignedIntValue]
                         indexType:MTLIndexTypeUInt32
                       indexBuffer:_indices
                 indexBufferOffset:[part[@"start"] unsignedIntValue] * 4];
    };
    unsigned stencil = 0;
    for (NSUInteger n = 0; n < _parts.count; n++) {
        int i = _mesh->order[n];
        float a = csmGetDrawableOpacities(_mesh->model)[i];
        if (a <= 0 || !(csmGetDrawableDynamicFlags(_mesh->model)[i] & csmIsVisible))
            continue;
        NSDictionary *part = _parts[i];
        unsigned flags = [part[@"flags"] unsignedIntValue];
        NSArray *masks = part[@"masks"];
        if (masks.count) {
            // Stencil 0 is the clear value; do not reuse a reference within a frame.
            if (++stencil >= 256) {
                [enc endEncoding];
                evidence(@{@"kind" : @"error", @"code" : @"mask_capacity"});
                _done = YES;
                return;
            }
            [enc setStencilReferenceValue:stencil];
            [enc setDepthStencilState:_stencils[1]];
            [enc setRenderPipelineState:_pipelines[3]];
            for (NSNumber *m in masks)
                draw(_parts[m.unsignedIntValue]);
        }
        [enc setDepthStencilState:_stencils[masks.count ? (flags & 8 ? 3 : 2) : 0]];
        [enc setRenderPipelineState:_pipelines[flags & 1 ? 1 : flags & 2 ? 2 : 0]];
        [enc setFragmentBytes:&a length:sizeof(a) atIndex:0];
        draw(part);
    }
    [enc endEncoding];
    id<MTLBuffer> readback = nil;
    auto tex = drawable.texture;
    NSUInteger pitch = (tex.width * 4 + 255) & ~255;
    if (!_frames) {
        readback = [_device newBufferWithLength:pitch * tex.height options:MTLResourceStorageModeShared];
        auto blit = [cb blitCommandEncoder];
        [blit copyFromTexture:tex
                         sourceSlice:0
                         sourceLevel:0
                        sourceOrigin:MTLOriginMake(0, 0, 0)
                          sourceSize:MTLSizeMake(tex.width, tex.height, 1)
                            toBuffer:readback
                   destinationOffset:0
              destinationBytesPerRow:pitch
            destinationBytesPerImage:pitch * tex.height];
        [blit endEncoding];
    }
    [cb commit];
    [cb waitUntilCompleted];
    if (cb.status != MTLCommandBufferStatusCompleted) {
        _done = YES;
        evidence(@{@"kind" : @"error", @"code" : @"gpu_failed"});
        return;
    }
    if (!_frames) {
        unsigned ink = 0;
        for (NSUInteger y = 0; y < tex.height; y++)
            for (NSUInteger x = 0; x < tex.width; x += 4)
                if (((const uint8_t *)readback.contents)[y * pitch + x * 4 + 3] > 32)
                    ++ink;
        _first = nowMs() - _start;
        if (ink < 50 || ![post(@"eligible", @{@"generation" : @(_generation)}) boolValue]) {
            _done = YES;
            evidence(@{@"kind" : @"error", @"code" : @"metal_first_frame"});
            return;
        }
        [drawable present];
        if (![post(@"frame", @{@"generation" : @(_generation)}) boolValue]) {
            _ready = NO;
            evidence(@{@"kind" : @"error", @"code" : @"stale_generation"});
            return;
        }
        if ([config[@"pet"] boolValue]) evidence(@{@"kind":@"metal_frame",@"generation":@(_generation),@"outfit":_outfit,@"first_frame_ms":@(_first)});
        if (_resumeProbe) {
            _done = YES;
            view.paused = YES;
            evidence(@{
                @"kind" : @"complete",
                @"backend" : @"metal",
                @"rows" : _rows,
                @"released_and_rebuilt" : @YES,
                @"cubism_core" : @(csmGetVersion()),
                @"gpu" : _device.name
            });
            return;
        }
        [_rows addObject:[@{
                   @"load_ms" : @(_loadMs),
                   @"package_id" : _outfit,
                   @"verified_alpha_samples" : @(ink),
                   @"first_frame_ms" : @(_first)
               } mutableCopy]];
    } else {
        [drawable present];
        if ([config[@"bench"] boolValue] || ([config[@"pet"] boolValue] && _intervals.size()<180))
            _intervals.push_back(t - _last);
    }
    if ([config[@"bench"] boolValue] && cb.GPUEndTime > cb.GPUStartTime)
        _gpu.push_back(1000 * (cb.GPUEndTime - cb.GPUStartTime));
    _last = t;
    ++_frames;
    if (_reduce && ![config[@"bench"] boolValue])
        view.paused = YES;
    if ([config[@"bench"] boolValue] && _frames > [config[@"frames"] unsignedIntValue]) {
        std::sort(_intervals.begin(), _intervals.end());
        std::sort(_gpu.begin(), _gpu.end());
        auto quant = [&](double q) { return 1000 / _intervals[(size_t)((_intervals.size() - 1) * q)]; };
        [_rows.lastObject addEntriesFromDictionary:@{
            @"frames" : @(_intervals.size()),
            @"fps_p05" : @(quant(.95)),
            @"fps_p50" : @(quant(.5)),
            @"fps_p95" : @(quant(.05)),
            @"gpu_ms_p50" : _gpu.empty() ? (id)NSNull.null : @(_gpu[_gpu.size() / 2])
        }];
        evidence(@{@"kind" : @"model_end", @"package_id" : _outfit});
        if (++_current < _ids.count)
            [self load:_ids[_current]];
        else {
            _resumeProbe = YES;
            _ready = NO;
            evidence(@{@"kind" : @"lifecycle_probe"});
        }
    }
}
- (void)setStill:(BOOL)flag {
    _reduce=flag;
    if(_frames && !_hidden) _view.paused=flag;
}
- (void)sample {
    NSMutableArray *frames=[NSMutableArray new];
    for(double ms:_intervals) [frames addObject:@(ms)];
    _intervals.clear();
    evidence(@{@"kind":@"sampling",@"generation":@(_generation),@"visible":@(!_hidden),@"ticks":@(_frames),
        @"resource_count":@(_textures.count),@"frames":frames});
}
- (void)visible:(BOOL)visible {
    if (_hidden == !visible || _done)
        return;
    _hidden = !visible;
    _view.paused = !visible;
    if (!visible) {
        if (!_resumeProbe && _frames && !_rows.lastObject[@"frames"])
            [_rows removeLastObject];
        _ready = NO;
        _mesh.reset();
        _textures = nil;
        _uv = nil;
        _indices = nil;
        _parts = nil;
        [_view releaseDrawables];
        evidence(@{@"kind" : @"suspended", @"resources_released" : @YES});
    } else if (_outfit)
        [self load:_outfit];
}
@end
#else
@implementation MetalAvatar
- (instancetype)initWithView:(MTKView *)view {
    evidence(@{@"kind" : @"error", @"code" : @"native_sdk_required"});
    return nil;
}
- (void)sample {}
- (void)setStill:(BOOL)flag {}
- (void)visible:(BOOL)visible {
}
- (void)drawInMTKView:(MTKView *)view {
}
- (void)mtkView:(MTKView *)view drawableSizeWillChange:(CGSize)size {
}
@end
#endif
