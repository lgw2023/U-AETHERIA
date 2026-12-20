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
        NSString *atlas=detailed ? (FaceBinding::atlas(rig,p.face) ?: rig[@"portrait"]) : nil;
        NSString *prior=p.faceBlend && rig[@"eyeAtlases"] ? FaceBinding::atlas(rig,p.previousFace) : nil;
        [e setTexture:atlas ? pool.get(full.device,atlas) : base atIndex:5];
        [e setTexture:prior ? pool.get(full.device,prior) : base atIndex:6];
        [e setTexture:p.salute>=0 ? pool.inset(full.device,p.salute/8) : base atIndex:7];
        [e setTexture:p.fin>=0 ? pool.inset(full.device,6+p.fin/8) : base atIndex:8];
        Vec v[11]={p.floating, {local ? float(p.blink) : 0,local ? float(p.open) : 0,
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
            if (FaceBinding::closed(rig,p.face)) v[1].x=1;
            // A retiring neutral plate follows the same live p.lips weights.
            float priorMode=!prior ? 0.f : p.previousFace ? 1.f : 2.f;
            v[7]={float(local),float(face.mouth==FaceBinding::shapes),priorMode,
                  FaceBinding::closed(rig,p.previousFace) ? 1.f : float(p.blink)};
            for (int i=0;i<7;++i) v[8+i/4][i%4]=p.lips[i];
        }
        v[6].z=float(p.faceBlend);
        // Keep the legacy shader expression branch-free for byte-exact UV
        // rounding. The keyed fin already carries its own displacement.
        if (p.fin>=0) v[0].w=0;
        v[10]={float(p.salute+1),float(p.fin+1),0,0};
        [e setBuffer:status offset:0 atIndex:0];
        [e setBytes:v length:sizeof v atIndex:1];
        [e dispatchThreads:MTLSizeMake(full.width,full.height,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
        [e endEncoding];
    }
};
