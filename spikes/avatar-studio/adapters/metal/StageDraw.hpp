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
        rows[28].x = p.dy;
        pool.begin();
        rows[29]=p.sway;
        Texture slots[18] = {};
        NSString *surface=nil;
        auto bind = [&](int slot, NSString *key) {
            if (!slot) surface=key;
            slots[slot] = pool.get(full.device,key);
        };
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
        if (kind == 0 && p.faceBlend > 0) {
            NSString *prior = faceName(p.previousFace);
            bind(3,prior);
            if (p.color) bind(4, [@"ice" stringByAppendingString:prior]);
            rows[28].z = p.faceBlend;
        }
        if (p.salute>=0) {
            slots[15]=pool.inset(full.device,p.salute/8);
            rows[31].y=p.salute+1;
        }
        auto face=FaceBinding::bind(chart,p);
        rows[31].x=face.eyes==FaceBinding::pupils;
        if (face.eyes==FaceBinding::layered) {
            bind(1,@"eyes");
            controls(15,chart[@"optics"],48);
            rows[27] = p.brows;
        }
        if (p.open && face.mouth==FaceBinding::envelope) bind(2,@"mouth");
        if (kind==0 || kind==5 || kind==6) bind(17,@"hair");
        if (p.color && kind!=4 && (kind!=1 || [step[1] intValue]<=30) &&
            (kind!=2 || [step[1] intValue]>=7)) {
            bind(16, [@"ice" stringByAppendingString:surface]);
            rows[28].y=p.color;
            rows[30]=kind==3 ? Vec{230,115,175,180} :
                     (kind==1 || kind==2) ? Vec{290,125,200,195} : Vec{325,125,150,165};
        }
        optics.prepare(full.device,chart,p.blink);
        [e setBuffer:optics.data offset:0 atIndex:2];
        for(int i=0;i<18;i++) [e setTexture:slots[i] ?: slots[0] atIndex:i];
        [e setTexture:full atIndex:18];
        [e setBuffer:status offset:0 atIndex:0];
        [e setBytes:rows length:sizeof rows atIndex:1];
        [e dispatchThreads:MTLSizeMake(full.width,full.height,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [e endEncoding];
        if (p.walk<0 && p.wave<0 && p.book<0) pool.trim(0);
    }
};
