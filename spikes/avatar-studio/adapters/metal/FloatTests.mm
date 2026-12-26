// Local only. Use the production Metal pipeline and the published BGRA format.
#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#include "Renderer.hpp"

int main(int argc, char **argv) {
    @autoreleasepool {
        check(argc==4,"FloatTests package shader existing-directory");
        Renderer r;
        r.dev=MTLCreateSystemDefaultDevice();
        r.load(@(argv[1]));
        auto rig=r.pool.floating;
        check(rig && !r.pool.resident,"lazy float archive");
        r.setup(@(argv[2]));
        int count=0, faults=0;
        auto draw=[&](Pose p, NSString *label=nil, bool fault=false, bool readback=false) -> Buffer {
            @autoreleasepool {
                check(r.pose(p,false),"pose");
                auto cmd=r.encode(false,fault);
                Buffer buf=nil;
                if (label || readback) {
                    buf=[r.dev newBufferWithLength:r.w*r.h*4 options:MTLResourceStorageModeShared];
                    auto b=[cmd blitCommandEncoder];
                    [b copyFromTexture:r.full sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                        sourceSize:MTLSizeMake(r.w,r.h,1) toBuffer:buf destinationOffset:0
                        destinationBytesPerRow:r.w*4 destinationBytesPerImage:r.w*r.h*4];
                    [b endEncoding];
                }
                [cmd commit];
                [cmd waitUntilCompleted];
                unsigned *bits=(unsigned *)r.status.contents;
                check(cmd.status==MTLCommandBufferStatusCompleted && bits[1]==7 &&
                      bits[0]==unsigned(fault),"GPU audit");
                if (label) {
                    NSString *file=[NSString stringWithFormat:@"%s/%@.bgra",argv[3],label];
                    check([[NSData dataWithBytes:buf.contents length:buf.length] writeToFile:file atomically:YES],"BGRA");
                    printf("%s face=%d y=%.2f roll=%.2f scale=%.3f flex=%.2f blink=%.0f mouth=%.2f\n",
                        label.UTF8String,p.face,p.floating.x,p.floating.y,p.floating.z,p.floating.w,p.blink,p.open);
                }
                if (fault) ++faults; else ++count;
                return buf;
            }
        };
        bool portrait=rig[@"portrait"]!=nil;
        if (portrait) {
            for (int i=0;i<7;++i) {
                Pose voice;
                voice.lips={};
                voice.lips[i]=1;
                voice.viseme=i;
                draw(voice,[NSString stringWithFormat:@"lip%d",i]);
            }
            for (int i=0;i<=12;++i) {
                draw({.blink=i/12.},[NSString stringWithFormat:@"lid%d",i]);
                for (double x:{-1.,1.}) for (double y:{-1.,1.})
                    draw({.g=x,.blink=i/12.,.dy=y});
            }
            auto sample=[&](Pose p) { return draw(p,nil,false,true); };
            auto same=[](Buffer a, Buffer b) {
                return a.length==b.length && !memcmp(a.contents,b.contents,a.length);
            };
            check(!same(sample({.g=-1}),sample({.g=1})),"registered gaze inactive");
            auto fixedEyes=[&](Pose p) {
                Buffer original=sample(p);
                p.g=-1;
                p.dy=1;
                check(same(original,sample(p)),"gaze leaked into fixed eyes");
                p.g=1;
                p.dy=-1;
                p.blink=1;
                check(same(original,sample(p)),"blink leaked into fixed eyes");
            };
            // Test both eyes independently. Unit pose maps [348,732) x
            // [384,576) to the two eye halves below, including filter support.
            auto eyeChange=[&](Buffer a,Buffer b,NSData *atlas,int key) {
                int changed[2]={};
                auto x0=static_cast<const uint8_t *>(a.contents);
                auto x1=static_cast<const uint8_t *>(b.contents);
                for (int y=0;y<r.h;y++) for (int x=0;x<r.w;x++) {
                    auto i=4*(y*r.w+x);
                    if (!memcmp(x0+i,x1+i,4)) continue;
                    check(x>=202 && x<372 && y>=234 && y<320 && x0[i+3]==x1[i+3],"eye bounds");
                    if (atlas) {
                        // Independent mask oracle for gaze at a key pose. Include
                        // both +/- .55 sub-samples and their bilinear neighbors.
                        auto data=static_cast<const uint8_t *>(atlas.bytes);
                        double u=(x+.5-288)*2/.88+543-348;
                        double v=(y+.5-384)*2/.88+724-384;
                        bool covered=false;
                        for (int j=floor(v-1.05);j<=floor(v+.05)+1;++j)
                            for (int i=floor(u-1.05);i<=floor(u+.05)+1;++i)
                                if (i>=0 && i<384 && j>=0 && j<192)
                                    covered|=data[4*(((key+1)*192+j)*1152+768+i)+3]!=0;
                        check(covered,"gaze outside aperture");
                    }
                    changed[x>=287]++;
                }
                check(changed[0]>20 && changed[1]>20,"inactive eye");
            };
            NSArray *plates=rig[@"faces"];
            for (int face=0;face<plates.count;++face) @autoreleasepool {
                NSString *key=face ? rig[@"eyeAtlases"][plates[face]] : rig[@"portrait"];
                if (key) check(!r.pose({.frameKey=key},false),"atlas used as plate");
                NSData *mask=key ? StagePool::decode(r.pool.file,r.pool.start,r.pool.images[key]) : nil;
                for (bool speaking:{false,true}) {
                    Pose p{.face=face};
                    if (speaking) {
                        p.articulating=true;
                        p.viseme=2;
                        p.lips={0,0,1};
                    }
                    auto binding=FaceBinding::bind(r.pool.index,p);
                    check(binding.eyes==(key ? FaceBinding::aperture : FaceBinding::fixed),"eye binding");
                    if (!key || FaceBinding::closed(rig,face)) {
                        fixedEyes(p);
                        continue;
                    }
                    Buffer open=sample(p);
                    for (int j=0;j<=3;j++) @autoreleasepool {
                        p.blink=j/3.;
                        p.g=p.dy=0;
                        Buffer center=sample(p);
                        if (j) eyeChange(open,center,nil,j);
                        for (double x:{-1.,0.,1.}) for (double y:{-1.,0.,1.}) {
                            if (!x && !y) continue;
                            p.g=x;
                            p.dy=y;
                            Buffer moved=sample(p);
                            if (j==3) check(same(center,moved),"closed gaze residue");
                            else eyeChange(center,moved,mask,j);
                        }
                    }
                }
                if (!rig[@"eyeAtlases"]) continue;
                draw({.face=face},nil,true);
                // A retiring reply must still follow the live blink and gaze.
                for (double blink:{0.,.5,1.}) {
                    Pose p{.g=.9,.face=face,.blink=blink,.dy=-.8};
                    Buffer before=sample(p);
                    p.previousFace=face;
                    p.face=(face+1)%plates.count;
                    p.faceBlend=1;
                    check(same(before,sample(p)),"blink discontinuity at release");
                }
                for (int j=0;j<4;j++) for (int x=-1;x<=1;x++)
                    draw({.g=double(x),.face=face,.blink=j/3.,.dy=double(-x)},
                         [NSString stringWithFormat:@"eye%d_%d_%d",face,j,x+1]);
            }
            for (NSArray *track in [rig[@"tracks"] allValues])
                for (NSArray *step in track)
                    fixedEyes({.frameKey=step[0],.mirror=[step[2] boolValue]});
            // Exercise the production clock including short vowels, a
            // silence in the middle of a word and cancellation.
            Motion timed;
            timed.floating.rig=rig;
            for (unsigned j=0;j<56;++j) {
                unsigned slot=(j/8+1)%7;
                Pose sample;
                timed.next(.016*j,{},sample,slot?.8:0.,true,slot);
                check(sample.viseme==slot && sample.lips[slot]>(j%8==7?.95:0.),"playback alignment");
                draw(sample);
                timed.publish(sample,.016*j);
            }
            Pose stop;
            timed.next(1,{},stop);
            check(!stop.articulating && stop.lips[0]==1 && !stop.open,"no delayed vowel");
            draw({.g=-1},@"left");
            draw({.g=1},@"right");
            draw({.g=-1,.blink=1},@"blindLeft");
            draw({.g=1,.blink=1},@"blindRight");
            check(!r.pose({.frameKey=rig[@"portrait"]},false) &&
                  !r.pose({.viseme=7},false) && !r.pose({.lips={.4f}},false),"portrait range");
        }
        draw({},@"neutral");
        draw({},nil,true);
        check(!r.pose({.face=8},false) && !r.pose({.floating={0,6,1,0}},false),"reject range");
        for (int i=0;i<8;i++) {
            draw({.face=i},[NSString stringWithFormat:@"face%d",i]);
            for (float y : {-25.f,21.f}) for (float d : {-5.f,5.f})
                for (float z : {.97f,1.045f}) for (float a : {-1.f,1.f})
                    draw({.face=i,.floating={y,d,z,a}});
        }
        for (float open : {.14f,.4f,.8f,1.f}) draw({.blink=1,.open=open});
        for (float x : {-1.f,1.f}) for (float y : {-1.f,1.f})
            draw({.g=x,.dy=y});
        Motion idle;
        idle.floating.rig=rig;
        for (int i=0;i<=480;i++) {
            Pose p;
            double t=i/60.;
            idle.next(t,{},p);
            draw(p,i==300 ? @"blink" : i==65 ? @"rise" : i==195 ? @"sink" : nil);
            if (i==300) check(p.blink==1,"blink");
            idle.publish(p,t);
        }
        for (NSString *name in @[@"engaged",@"settled",@"fading",@"listening",@"thinking",@"speaking",@"tap",@"memory",@"invite"]) {
            Motion m;
            m.floating.rig=rig;
            bool mood=[@[@"engaged",@"settled",@"fading"] containsObject:name];
            id style=mood ? @{@"state":name,@"intensity":[name isEqual:@"fading"] ? @"low" : @"moderate"} : (id)NSNull.null;
            bool invite=[name isEqual:@"invite"], memory=[name isEqual:@"memory"], tap=[name isEqual:@"tap"];
            id event=invite ? @{@"event_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"} : (id)NSNull.null;
            double now=wall();
            check(m.accept(@{@"core_epoch":@"00000000000000000000000000000000",@"presentation_generation":@1,@"sequence":@1,
                @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                @"expires_at":@(floor(now)+1950),@"style":style,@"phase":mood||invite||memory||tap ? @"idle" : name,
                @"invite":event,@"memoryCommittedPulse":@(memory)},now),"signal");
            Pose p;
            m.next(0,tap ? Event{Input::release,0,Event::tapHead} : Event{},p);
            m.publish(p,0);
            m.next(tap?.13:[name isEqual:@"speaking"]?.16:.30,{},p);
            if (invite) check(m.contribution>.99 && p.face==5,"invitation");
            if ([name isEqual:@"thinking"])
                check(p.face==[rig[@"states"][name][0] intValue] &&
                      abs(p.h-m.baseline.h)>.01 && abs(p.g-m.baseline.g)>.01,
                      "float thinking uses the manifest face and moves off idle");
            if (tap) check(p.face==3 && p.floating.z>1.02,"tap");
            if (memory) check(m.nextFloat.nod==0 && p.floating.x>3,"nod once");
            if ([name isEqual:@"speaking"]) check(portrait ? !p.open : p.open>.5,"speech");
            draw(p,name);
            if (memory) {
                m.publish(p,.3);
                m.next(.9,{},p);
                check(m.nextFloat.nod<0,"no repeat on the same commit");
            }
            if (invite) {
                m.cancelPulse();
                m.next(.4,{},p);
                check(!m.contribution && !p.face,"cancel invitation");
            }
        }
        // Resolve the same live signal against the rig, including aliases
        // and a non-neutral underlying state. Never change the mood itself.
        NSArray *labels=@[@"neutral",@"happy",@"surprised",@"shy",@"pout",@"warm_laugh",
                          @"serious",@"sad",@"annoyed",@"comfort",@"unknown",NSNull.null];
        int slots[]={0,1,2,3,4,5,6,7,4,7};
        for (NSUInteger i=0;i<labels.count;i++) {
            Motion m{};
            int slot=i<10 ? slots[i] : -1;
            m.floating.rig=rig;
            NSMutableDictionary *row=[@{@"core_epoch":@"00000000000000000000000000000000",
                @"presentation_generation":@1,@"sequence":@1,
                @"command_id":@"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                @"expires_at":@(floor(wall())+1900),@"phase":@"idle",@"invite":NSNull.null,
                @"style":@{@"state":@"engaged",@"intensity":@"moderate"},
                @"memoryCommittedPulse":@YES,@"turnExpression":labels[i]} mutableCopy];
            check(m.accept([row copy],wall()),"float reply packet");
            Pose p;
            check(m.next(1,{},p,.35,true) && p.face==(slot<0 ? 0 : slot) &&
                  p.open==.35 && m.nextFloat.nod==1,"float voice, expression and memory");
            check(m.floating.replyFace<0,"unpublished candidate");
            draw(p);
            m.publish(p,1);
            m.next(1.3,{},p);
            check(p.face==(slot<0 ? 1 : slot) && !p.open && m.nextFloat.nod==1,"float silent reply or fallback");
            m.publish(p,1.3);
            if (i==2) {
                // Use an already elapsed wall-clock lease without sleeping.
                row[@"expires_at"]=@(floor(wall())-1);
                row[@"sequence"]=@2;
                check(m.accept([row copy],wall()-100) && m.next(1.4,{},p) &&
                      !p.face && !p.faceBlend,"expired reply cannot leak through a blend");
            }
            if (i==3) {
                m.next(1.4,{Input::release,0,Event::tapFace},p);
                check(p.face==2 && !p.faceBlend,"explicit tap dismisses reply");
                m.publish(p,1.4);
                row[@"sequence"]=@2;
                check(m.accept([row copy],wall()),"renew dismissed reply");
                m.next(2.6,{},p);
                check(p.face==1,"renewal cannot revive dismissed reply");
            }
            if (i!=7) continue;
            [row removeObjectForKey:@"turnExpression"];
            [row removeObjectForKey:@"memoryCommittedPulse"];
            row[@"sequence"]=@2;
            check(m.accept([row copy],wall()) && m.next(1.5,{},p) && p.face==1 &&
                  p.previousFace==7 && p.faceBlend==1,"float return to current mood");
            draw(p);
            m.publish(p,1.5);
            check(m.next(1.59,{},p) && abs(p.faceBlend-.5)<.001,"float half blend");
            draw(p);
            m.publish(p,1.59);
            check(m.next(1.7,{},p) && !p.faceBlend && p.face==1,"float release blend");
            m.publish(p,1.7);
            row[@"sequence"]=@3;
            row[@"turnExpression"]=@"sad";
            row[@"phase"]=@"speaking";
            check(m.accept([row copy],wall()) && m.next(2,{},p,.7) && p.face==7 && p.open==.7,"float speaking");
            m.publish(p,2);
            row[@"sequence"]=@4;
            row[@"phase"]=@"idle";
            row[@"invite"]=@{@"event_id":@"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"};
            check(m.accept([row copy],wall()) && m.next(2.1,{},p) && !p.faceBlend && p.face==1,
                  "invitation strips turn face");
        }
        check(!r.pose({.previousFace=8,.faceBlend=.1},false),"bad blend slot");
        puts("PASS float turn expressions, aliases, nod, audio, tap, invitation and return");
        if (rig[@"tracks"][@"tap"]) {
            Motion feedback;
            feedback.floating.rig=rig;
            double time=0;
            for (NSArray *row in rig[@"tracks"][@"tap"]) {
                Pose pose;
                feedback.next(time,time==0 ? Event{Input::release,0,Event::tapHead} : Event{},pose);
                check([pose.frameKey isEqual:row[0]],"tap plate");
                draw(pose);
                feedback.publish(pose,time);
                time=feedback.floating.end+.001;
            }
            Pose released;
            feedback.next(time,{},released);
            check(!released.frameKey,"tap release");
            for (NSString *key in @[@"left",@"right"]) draw({.frameKey=key});
        }
        Motion manual;
        manual.floating.rig=rig;
        for (int i=1;i<=8;i++) {
            Pose p;
            if (rig[@"eyeAtlases"]) manual.floating.blink=i;
            manual.next(i,{Input::release,0,Event::tapBody},p);
            check(p.face==i%8,"manual face");
            if (rig[@"eyeAtlases"]) {
                check(p.blink==1 && p.face==i%8,"expression blink clock");
            }
            manual.publish(p,i);
        }
        Motion narrator;
        narrator.floating.rig=rig;
        Pose voice;
        narrator.next(1,{},voice,.7,true);
        check(voice.open==.7,"local audio");
        narrator.publish(voice,1);
        narrator.next(1.05,{},voice,0.,true);
        check(!voice.open,"silence");
        for (auto action : {Event::read,Event::closeBook,Event::stroll}) {
            Motion m;
            m.floating.rig=rig;
            Pose p;
            m.next(0,{Input::press,0,action},p);
            auto clip=m.nextFloat.clip;
            double travel=0,t=0;
            for (NSArray *row in rig[@"tracks"][clip]) {
                check([p.frameKey isEqual:row[0]] && p.mirror==[row[2] boolValue],"step");
                draw(p,t==0 ? clip : nil);
                travel+=p.travel;
                m.publish(p,t);
                t=m.floating.end;
                m.next(t,{},p);
            }
            check(!p.frameKey && !travel,"clip return");
        }
        check(r.pool.peak<=StagePool::budget && r.pool.misses>=r.pool.images.count,"bounded pool");
        printf("PASS frames=%d peak=%zu misses=%zu fault=%d\n",count,r.pool.peak,r.pool.misses,faults);
    }
}
