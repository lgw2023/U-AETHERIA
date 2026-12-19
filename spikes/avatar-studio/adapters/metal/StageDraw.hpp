#pragma once
using Vec = simd_float4;
#include "StageOptics.hpp"
struct StageDraw {
    StageOptics optics;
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
        auto controls = [&](int offset, NSArray *a, int count) {
            check([a isKindOfClass:NSArray.class] && a.count == count, "stage controls");
            for (int i=0;i<count;i++) {
                check([a[i] isKindOfClass:NSNumber.class],"stage number");
                float x = [a[i] floatValue];
                check(isfinite(x) && abs(x)<8192,"stage coordinate");
                rows[offset+i/4][i%4] = x;
            }
        };
        NSDictionary *chart = pool.index;
        NSArray *step = p.walk < 0 ? nil : chart[@"walk"][p.walk];
        int kind = p.book >= 0 ? 7 : p.wave >= 0 ? 6 : [step[0] intValue];
        if (step) controls(2,step,step.count==4?4:20);
        rows[2].x = kind;
        auto group = [&](int slot, NSArray *keys) {
            for (NSString *key in keys) bind(slot++,key);
        };
        switch(kind) {
            case 0: bind(0,faceName(p.face)); break;
            case 1: case 2:
                bind(0,[(kind==1 ? @"out" : @"in") stringByAppendingString:[step[1] stringValue]]);
                break;
            case 3:
                group(0,@[@"original",@"hem",@"liner",@"hip",@"donor",@"farLeg",@"fragment",@"seam",
                          @"nearRoot",@"nearLeg",@"nearBoot",@"upper",@"torso",@"sleeve",@"rearTrim",@"rootTrim"]);
                controls(7,chart[@"left"],20);
                break;
            case 4: group(0,@[@"right0",@"right1",@"right2",@"right3",@"right4"]); break;
            case 5:
                bind(0,@"torsoFront");
                group(3,@[@"StrideL",@"StrideR",@"ShortsFront"]);
                controls(7,chart[@"legs"],8);
                rows[0].y += rows[6].x;
                break;
            case 6:
                bind(0,@"torsoWave");
                group(3,@[@"UpperL",@"ForeL",@"RestL",@"PalmL",@"BandL",@"cape"]);
                controls(3,chart[@"wave"][p.wave],36);
                controls(12,chart[@"arms"],12);
                break;
            case 7:
                bind(0,chart[p.work ? @"work" : @"base"][p.book][0]);
                break;
            default: check(false,"stage view");
        }
        if (!p.face && (kind==0 || kind==5 || kind==6)) {
            bind(1,@"eyes");
            controls(15,chart[@"optics"],48);
            rows[27] = p.brows;
            rows[28].x = p.dy;
            if (p.open) bind(2,@"mouth");
        }
        optics.prepare(full.device,chart,p.blink);
        [e setBuffer:optics.data offset:0 atIndex:2];
        for(int i=0;i<16;i++) [e setTexture:slots[i] ?: slots[0] atIndex:i];
        [e setTexture:full atIndex:16];
        [e setBuffer:status offset:0 atIndex:0];
        [e setBytes:rows length:sizeof rows atIndex:1];
        [e dispatchThreads:MTLSizeMake(full.width,full.height,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [e endEncoding];
        if (p.walk<0 && p.wave<0 && p.book<0) pool.trim(0);
    }
};
