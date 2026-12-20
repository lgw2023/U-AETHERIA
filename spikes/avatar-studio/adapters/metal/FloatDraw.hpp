#pragma once
struct FloatDraw {
    id<MTLComputePipelineState> pipeline;
    void setup(id<MTLDevice> dev,id<MTLLibrary> lib) {
        pipeline=[dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"floatPaint"] error:nil];
        check(pipeline,"float pipeline");
    }
    void draw(Command cmd, StagePool &pool, Texture full, Buffer status, const Pose &p, bool fault) {
        auto rig=pool.floating;
        NSArray *faces=rig[@"faces"];
        pool.begin();
        auto base=pool.get(full.device,p.frameKey ?: faces[p.face]);
        auto face=FaceBinding::bind(pool.index,p);
        bool local=face.eyes!=FaceBinding::fixed;
        bool detailed=face.mouth==FaceBinding::shapes || face.eyes==FaceBinding::aperture;
        auto donor=[&](NSString *key) {
            return pool.get(full.device,faces[[rig[key] unsignedIntegerValue]]);
        };
        auto e=[cmd computeCommandEncoder];
        check(e,"float encoder");
        [e setComputePipelineState:pipeline];
        [e setTexture:base atIndex:0];
        [e setTexture:local && !detailed && p.blink ? donor(@"lid") : base atIndex:1];
        [e setTexture:local && !detailed && p.open>=.14 ? donor(@"vowel") : base atIndex:2];
        [e setTexture:full atIndex:3];
        [e setTexture:p.faceBlend ? pool.get(full.device,faces[p.previousFace]) : base atIndex:4];
        [e setTexture:detailed ? pool.get(full.device,rig[@"portrait"]) : base atIndex:5];
        Vec v[10]={p.floating, {local ? float(p.blink) : 0,local ? float(p.open) : 0,
                              float(p.mirror),float(fault)}};
        for (int i=0;i<2;i++) {
            v[2][i]=[rig[@"pivot"][i] floatValue];
            v[2][i+2]=[rig[@"tip"][i] floatValue];
        }
        for (int i=0;i<3;i++) for (int j=0;j<4;j++)
            v[i+3][j]=[rig[@"patches"][i][j] floatValue];
        if (local && !p.blink) v[6]={float(p.g),float(p.dy),0,0};
        if (detailed) {
            v[6]={float(p.g),float(p.dy),0,1};
            v[7]={float(local),float(face.mouth==FaceBinding::shapes),0,0};
            for (int i=0;i<7;++i) v[8+i/4][i%4]=p.lips[i];
        }
        v[6].z=float(p.faceBlend);
        [e setBuffer:status offset:0 atIndex:0];
        [e setBytes:v length:sizeof v atIndex:1];
        [e dispatchThreads:MTLSizeMake(full.width,full.height,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [e endEncoding];
    }
};
