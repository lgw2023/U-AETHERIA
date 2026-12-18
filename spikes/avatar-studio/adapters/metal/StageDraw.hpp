#pragma once
using Vec = simd_float4;
struct StageDraw {
    id<MTLComputePipelineState> pipeline;
    Pose pose;
    void setup(id<MTLDevice> dev,id<MTLLibrary> lib) {
        pipeline = [dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"stagePaint"] error:nil];
        check(pipeline,"stage pipeline");
    }
    void draw(Command cmd, StagePool &pool, Texture full, Buffer status, bool fault) {
        auto e = [cmd computeCommandEncoder];
        check(e,"stage encoder");
        [e setComputePipelineState:pipeline];
        auto &p = pose;
        Vec rows[32] = {{float(p.h),float(p.g),float(p.b),float(p.blink)},
                        {float(p.open),float(p.smile),float(p.face),float(fault)}};
        pool.begin();
        Texture slots[16] = {};
        auto bind = [&](int slot, NSString *key) { slots[slot] = pool.get(full.device,key); };
        bind(0,faceName(p.face));
        if (!p.face) {
            bind(1,@"eyes");
            if (p.open) bind(2,@"mouth");
        }
        for(int i=0;i<16;i++) [e setTexture:slots[i] ?: slots[0] atIndex:i];
        [e setTexture:full atIndex:16];
        [e setBuffer:status offset:0 atIndex:0];
        [e setBytes:rows length:sizeof rows atIndex:1];
        [e dispatchThreads:MTLSizeMake(full.width,full.height,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [e endEncoding];
        pool.trim(0);
    }
};
