#pragma once
#include "Model.hpp"
using Command = id<MTLCommandBuffer>;
struct Renderer : Model {
    id<MTLCommandQueue> queue;
    id<MTLRenderPipelineState> paint;
    id<MTLComputePipelineState> cover, eyes;
    Texture full, neutral, isolated, center, moving, backing, patch;
    Buffer status;
    void setup(NSString *shader) {
        NSError *error = nil;
        queue = [dev newCommandQueue];
        auto lib = [dev newLibraryWithSource:[NSString stringWithContentsOfFile:shader
                                                                       encoding:NSUTF8StringEncoding
                                                                          error:nil]
                                     options:nil
                                       error:&error];
        if (!lib)
            NSLog(@"%@", error);
        check(lib && queue, "shader");
        MTLRenderPipelineDescriptor *desc = [MTLRenderPipelineDescriptor new];
        desc.vertexFunction = [lib newFunctionWithName:@"mesh"];
        desc.fragmentFunction = [lib newFunctionWithName:@"paint"];
        auto a = desc.colorAttachments[0];
        a.pixelFormat = MTLPixelFormatBGRA8Unorm;
        a.blendingEnabled = YES;
        a.sourceRGBBlendFactor = a.sourceAlphaBlendFactor = MTLBlendFactorOne;
        a.destinationRGBBlendFactor = a.destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        paint = [dev newRenderPipelineStateWithDescriptor:desc error:&error];
        cover = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"cover"] error:&error];
        eyes = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"eyes"] error:&error];
        check(paint && cover && eyes, "pipelines");
        full = texture(w, h, true);
        neutral = texture(cw, cw, true);
        isolated = texture(cw, cw, true);
        center = texture(ew, eh, true);
        moving = texture(ew, eh, true);
        backing = texture(ew, eh, true);
        patch = texture(ew, eh, true);
        // Window serializes audits with _busy. Multiple in-flight audits need per-frame status slots.
        status = [dev newBufferWithLength:8 options:MTLResourceStorageModeShared];
    }
    enum Pass { Composite, Protected, Centered, Moving, Backing };
    void draw(Command cmd, Texture target, Pass pass, bool fault = false) {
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
                 : pass == Protected ? cx
                                     : x,
            oy = pass == Composite   ? 0
                 : pass == Protected ? cy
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
            if (pass == Protected && (!l.cover || fault))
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
        if (first)
            draw(cmd, neutral, Protected);
        draw(cmd, isolated, Protected, fault);
        draw(cmd, center, Centered);
        draw(cmd, moving, Moving);
        draw(cmd, backing, Backing);
        draw(cmd, full, Composite);
        auto e = [cmd computeCommandEncoder];
        check(e != nil, "audit");
        [e setComputePipelineState:cover];
        [e setBuffer:status offset:0 atIndex:0];
        [e setTexture:neutral atIndex:0];
        [e setTexture:isolated atIndex:1];
        [e dispatchThreads:MTLSizeMake(cw - 2, cw - 2, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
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
