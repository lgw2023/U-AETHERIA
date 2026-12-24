#pragma once
#include "Model.hpp"
using Command = id<MTLCommandBuffer>;
#include "StageDraw.hpp"
#include "FloatDraw.hpp"
struct Renderer : Model {
    StageDraw stage;
    FloatDraw floating;
    id<MTLCommandQueue> queue;
    id<MTLRenderPipelineState> paint;
    id<MTLComputePipelineState> cover, eyes;
    Texture full, center, moving, backing, patch;
    Buffer status;
    void setup(NSString *shader) {
        NSError *error = nil;
#ifdef AETHERIA_AUDIT_SHA256
        queue = [dev newCommandQueueWithMaxCommandBufferCount:4];
        NSString *path = [shader stringByAppendingString:@"lib"];
        NSData *bytes = [NSData dataWithContentsOfFile:path];
        check(bytes.length && bytes.length <= UINT32_MAX, "missing Audit.metallib");
        unsigned char hash[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256(bytes.bytes, (CC_LONG)bytes.length, hash);
        NSMutableString *hex = [NSMutableString string];
        for (auto byte : hash) [hex appendFormat:@"%02x", byte];
        check([hex isEqual:@AETHERIA_AUDIT_SHA256], "changed Audit.metallib");
        // Hand the exact verified bytes to Metal, without reopening the file.
        dispatch_data_t data = dispatch_data_create(bytes.bytes, bytes.length, nullptr, DISPATCH_DATA_DESTRUCTOR_DEFAULT);
        auto lib = [dev newLibraryWithData:data error:&error];
#else
        queue = [dev newCommandQueue];
        auto lib = [dev newLibraryWithSource:[NSString stringWithContentsOfFile:shader
                                                                       encoding:NSUTF8StringEncoding
                                                                          error:nil]
                                     options:nil
                                       error:&error];
#endif
        if (!lib)
            NSLog(@"%@", error);
        check(lib && queue, "shader");
        if (pool.floating) floating.setup(dev,lib);
        else if (pool.file) stage.setup(dev,lib);
        MTLRenderPipelineDescriptor *desc = [MTLRenderPipelineDescriptor new];
        desc.vertexFunction = [lib newFunctionWithName:@"mesh"];
        desc.fragmentFunction = [lib newFunctionWithName:@"paint"];
        auto a = desc.colorAttachments[0];
        a.pixelFormat = MTLPixelFormatBGRA8Unorm;
        a.blendingEnabled = YES;
        a.sourceRGBBlendFactor = a.sourceAlphaBlendFactor = MTLBlendFactorOne;
        a.destinationRGBBlendFactor = a.destinationAlphaBlendFactor =
            shared ? MTLBlendFactorOne : MTLBlendFactorOneMinusSourceAlpha;
        paint = [dev newRenderPipelineStateWithDescriptor:desc error:&error];
        cover = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"cover"] error:&error];
        eyes = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"eyes"] error:&error];
        check(paint && cover && eyes, "pipelines");
        full = texture(w, h, true);
        check(full && w >= 3 && h >= 3, "composite");
        for (auto &r : regions) {
            r.neutral = texture(r.side, r.side, true);
            r.isolated = texture(r.side, r.side, true);
        }
        if (hasEyes) {
            center = texture(ew, eh, true);
            moving = texture(ew, eh, true);
            backing = texture(ew, eh, true);
            patch = texture(ew, eh, true);
        }
        // Window serializes audits with _busy. Multiple in-flight audits need per-frame status slots.
        status = [dev newBufferWithLength:8 options:MTLResourceStorageModeShared];
    }
    enum Pass { Composite, Protected, Centered, Moving, Backing };
    void draw(Command cmd, Texture target, Pass pass, const Region *region = nullptr, bool fault = false) {
        auto desc = MTLRenderPassDescriptor.renderPassDescriptor;
        auto a = desc.colorAttachments[0];
        a.texture = target;
        a.clearColor = MTLClearColorMake(0, 0, 0, 0);
        a.loadAction = MTLLoadActionClear;
        a.storeAction = MTLStoreActionStore;
        auto encoder = [cmd renderCommandEncoderWithDescriptor:desc];
        check(encoder != nil, "render");
        [encoder setRenderPipelineState:paint];
        [encoder setVertexBuffer:vertices offset:0 atIndex:0];
        // Keep original viewport/sample locations, trim only the destination.
        int ox = pass == Composite   ? 0
                 : pass == Protected ? region->x
                                     : x,
            oy = pass == Composite   ? 0
                 : pass == Protected ? region->y
                                     : y;
        [encoder setViewport:(MTLViewport){-double(ox), -double(oy), double(w), double(h), 0, 1}];
        simd_float4 box = {0, 0, float(w), float(h)};
        uint32_t middle = pass == Centered;
        [encoder setVertexBytes:&box length:sizeof box atIndex:1];
        [encoder setVertexBytes:&middle length:4 atIndex:2];
        for (auto &l : parts) {
            if (pass == Backing ? !l.under : !l.visible)
                continue;
            if ((pass == Moving || pass == Centered) && !l.moving)
                continue;
            if (pass == Protected && (!(l.cover & region->bit) || fault))
                continue;
            [encoder setFragmentTexture:l.texture atIndex:0];
            [encoder drawIndexedPrimitives:MTLPrimitiveTypeTriangle
                                indexCount:l.tri.size()
                                 indexType:MTLIndexTypeUInt32
                               indexBuffer:l.indices
                         indexBufferOffset:0];
        }
        [encoder endEncoding];
    }
    Command encode(bool first, bool fault) {
        Command cmd = [queue commandBuffer];
        check(cmd != nil, "queue");
        memset(status.contents, 0, 8);
        if (pool.floating) {
            floating.draw(cmd,pool,full,status,stagePose,fault);
            return cmd;
        }
        if (pool.file) {
            stage.pose = stagePose;
            stage.draw(cmd,pool,full,status,fault);
            return cmd;
        }
        for (auto &r : regions) {
            if (first)
                draw(cmd, r.neutral, Protected, &r);
            draw(cmd, r.isolated, Protected, &r, fault);
        }
        if (hasEyes) {
            draw(cmd, center, Centered);
            draw(cmd, moving, Moving);
            draw(cmd, backing, Backing);
        }
        draw(cmd, full, Composite);
        auto e = [cmd computeCommandEncoder];
        check(e != nil, "audit");
        [e setComputePipelineState:cover];
        [e setBuffer:status offset:0 atIndex:0];
        auto inspect = [&](Texture base, Texture current, uint32_t bit) {
            [e setTexture:base atIndex:0];
            [e setTexture:current atIndex:1];
            [e setBytes:&bit length:sizeof bit atIndex:1];
            [e dispatchThreads:MTLSizeMake(base.width - 2, base.height - 2, 1)
                threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
        };
        for (auto &r : regions)
            inspect(r.neutral, r.isolated, r.bit);
        if (regions.empty() && !fault)
            inspect(full, full, 1);
        if (!hasEyes) {
            [e endEncoding];
            return cmd;
        }
        [e setComputePipelineState:eyes];
        int i = 0;
        for (Texture t : {full, atlas, still, center, moving, backing, patch})
            [e setTexture:t atIndex:i++];
        simd_uint2 offset = {unsigned(x), unsigned(y)};
        [e setBytes:&offset length:sizeof offset atIndex:1];
        [e setBytes:&basis length:sizeof basis atIndex:2];
        [e dispatchThreads:MTLSizeMake(ew, eh, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
        [e endEncoding];
        auto b = [cmd blitCommandEncoder];
        check(b != nil, "patch");
        [b copyFromTexture:patch
                  sourceSlice:0
                  sourceLevel:0
                 sourceOrigin:MTLOriginMake(0, 0, 0)
                   sourceSize:MTLSizeMake(ew, eh, 1)
                    toTexture:full
             destinationSlice:0
             destinationLevel:0
            destinationOrigin:MTLOriginMake(x, y, 0)];
        [b endEncoding];
        return cmd;
    }
};
