#pragma once
#include <atomic>
#include "FloatRig.hpp"
#include "Inset.hpp"
#include "FaceBinding.hpp"
#include <memory>
#include <fcntl.h>
#include <unistd.h>
// A private, indexed PNG archive. Neither file paths nor executable code in the index.
struct StagePool {
    static constexpr size_t budget = 24 << 20;
    struct Entry {
        Texture texture;
        uint64_t used;
    };
    NSFileHandle *file = nil;
    NSDictionary *floating = nil;
    NSDictionary *index, *images;
    NSArray *insets = nil;
    uint64_t start, clock = 0, frame = 0;
    size_t resident = 0, peak = 0, misses = 0;
    double worstMS = 0;
#ifdef METAL_PROFILE
    // Per candidate. Decode includes archive reads and validation. Upload
    // includes eviction, allocation and the shared texture copy.
    struct Costs {
        double decode=0, upload=0;
        unsigned evictions=0, misses=0, atlases=0;
    } costs;
#endif
    using CacheKey = pair<bool,string>; // inset page or original named plate
    map<CacheKey, Entry> cache;

    static void verify(NSData *data, NSString *sha) {
        unsigned char digest[32];
        CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
        NSMutableString *actual = [NSMutableString string];
        for (auto b : digest) [actual appendFormat:@"%02x", b];
        check([actual isEqual:sha], "stage digest");
    }
    bool open(NSString *path) {
        auto input = [NSFileHandle fileHandleForReadingAtPath:path];
        NSData *header = [input readDataOfLength:80];
        bool plates = header.length==80 && !memcmp(header.bytes,"FLOATMT1",8);
        if (!plates && (header.length != 80 || memcmp(header.bytes, "C03METAL", 8))) {
            // /dev/fd snapshots share an offset with the pose-v1 fallback.
            [input seekToFileOffset:0];
            return false;
        }
        file = input;
        uint64_t length;
        memcpy(&length, (char *)header.bytes + 8, 8);
        check(length && length <= 2<<20, "stage index");
        NSData *raw = [file readDataOfLength:length];
        check(raw.length == length, "short index");
        verify(raw, [[NSString alloc] initWithData:[header subdataWithRange:NSMakeRange(16,64)]
                                         encoding:NSASCIIStringEncoding]);
        index = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
        check([index isKindOfClass:NSDictionary.class] && [index[@"adapter"] isEqual:(plates ? @"float-v1" : @"c03-stage-v1")]
              && positive(index[@"version"]) &&
              [index[@"version"] isEqual:(index[@"insets"] ? @2 : @1)], "stage version");
        insets=index[@"insets"];
        images = index[@"images"];
        start = length + 80;
        auto size = [file seekToEndOfFile];
        check(size <= 96<<20 && [images isKindOfClass:NSDictionary.class] && images.count <= 512, "stage size");
        for (NSString *key in images) {
            NSArray *a = images[key];
            check([a isKindOfClass:NSArray.class] && a.count == 5 && positive(a[0]) && positive(a[1])
                  && [a[0] doubleValue] + [a[1] doubleValue] + start <= size && [a[1] doubleValue] <= 8<<20
                  && hexID(a[2],64) && positive(a[3]) && positive(a[4])
                  && [a[3] doubleValue]*[a[4] doubleValue] <= 2097152, "stage range");
        }
        if (insets) {
            check([insets isKindOfClass:NSArray.class] && insets.count==(plates ? 10 : 6), "motion pages");
            // Pin the registration to the actual surface IDs in slot order,
            // including the rear plate. Reject a re-digested swap or ghost arm.
            NSMutableString *ids=[NSMutableString string];
            for (int i=plates ? 0 : 8;i<(plates ? 8 : 11);i++) {
                NSString *key=plates ? [NSString stringWithFormat:@"full/E%02d",i==0?2:i==1?1:i+1] : faceName(i);
                check([images[key][3] isEqual:@543] && [images[key][4] isEqual:@724],"motion surface");
                [ids appendString:images[key][2]];
            }
            uint64_t next=0;
            for (NSArray *record in images.allValues)
                next=max(next,uint64_t([record[0] unsignedLongLongValue]+[record[1] unsignedLongLongValue]));
            for (int i=0;i<insets.count;i++) @autoreleasepool {
                NSArray *a=insets[i];
                check([a isKindOfClass:NSArray.class] && a.count==5 && positive(a[0]) && positive(a[1])
                      && [a[0] unsignedLongLongValue]==next && [a[1] doubleValue]<=8<<20
                      && hexID(a[2],64) && [a[3] isEqual:@(plates && i<6 ? 1040 : 800)]
                      && [a[4] isEqual:@(i>=6 ? 456 : plates ? 640 : 568)],"motion page");
                next+=[a[1] unsignedLongLongValue];
                check(start+next<=size && Inset::covered(decode(file,start,a),i,plates),"motion occlusion");
                [ids appendString:a[2]];
            }
            check(start+next==size,"motion extent");
            verify([ids dataUsingEncoding:NSASCIIStringEncoding],plates ?
                   @"6f904f288039cf27d1fa00720691d40a599bfdff66a587376edc5bb5c8a9f9d4" :
                   @"34a50a3407dcc279584d6f37ae42a5b97e67971678bf347a8632cbf59f47264f");
        }
        if (plates) {
            floating=index[@"rig"];
            validateFloatRig(floating,images);
            check(!insets || floating[@"eyeAtlases"],"motion portrait");
            if (NSString *key=floating[@"portrait"]) @autoreleasepool {
                if (auto issue=Coverage::portrait(decode(file,start,images[key]))) check(false,issue);
            }
            for (NSString *key in [floating[@"eyeAtlases"] allValues]) @autoreleasepool {
                if (auto issue=Coverage::portrait(decode(file,start,images[key]))) check(false,issue);
            }
            return true;
        }
        validate();
        check([images[@"mouth"][3] isEqual:@1360] && [images[@"mouth"][4] isEqual:@80],"mouth atlas");
        @autoreleasepool {
            if (auto issue=Coverage::stage(index,decode(file,start,images[@"eyes"]),
                                           decode(file,start,images[@"mouth"]))) check(false,issue);
        }
#ifdef NATIVE_DESKTOP
        prepareWalk();
#endif
        return true;
    }
    void validate() {
        auto controls = [](NSArray *row, int n) {
            check([row isKindOfClass:NSArray.class] && row.count == n,"control count");
            for (id v in row)
                check([v isKindOfClass:NSNumber.class] && abs([v doubleValue]) < 8192,"control value");
        };
        for (int i=0;i<11;i++) check(images[faceName(i)],"expression");
        for (NSString *key in images) {
            NSArray *a=images[key];
            check([a[3] intValue]!=1086 || [a[4] intValue]!=1448,"full-size stage source");
        }
        for (NSString *key in @[@"eyes",@"mouth",@"original",@"torsoWave",@"torsoFront",
              @"StrideL",@"StrideR",@"ShortsFront",@"UpperL",@"ForeL",@"RestL",@"PalmL",@"BandL",
              @"cape",@"hem",@"liner",@"hip",@"donor",@"farLeg",@"fragment",@"seam",@"nearRoot",
              @"nearLeg",@"nearBoot",@"upper",@"torso",@"sleeve",@"rearTrim",@"rootTrim",
              @"right0",@"right1",@"right2",@"right3",@"right4"])
            check(images[key],"stage layer");
        check(images[@"hair"] && [index[@"colors"] isKindOfClass:NSNumber.class],"hair controls");
        if ([index[@"colors"] boolValue]) {
            for (NSString *name in images) {
                NSArray *a=images[name];
                bool left=[name isEqual:@"original"];
                bool turn=[name hasPrefix:@"in"] || [name hasPrefix:@"out"];
                if (turn) {
                    bool out=[name hasPrefix:@"out"];
                    int i=[[name substringFromIndex:out?3:2] intValue];
                    if (out ? i>30 : i<7) continue;
                } else if ([name hasPrefix:@"right"] || [a[3] intValue]!=543 || [a[4] intValue]!=724) continue;
                NSArray *patch=images[[@"ice" stringByAppendingString:name]];
                check([patch[3] intValue]==(left?175:turn?200:150) &&
                      [patch[4] intValue]==(left?360:turn?390:330),"palette view");
            }
        }
        controls(index[@"columns"],416*3*8);
        controls(index[@"curves"],275*2*3*6);
        controls(index[@"optics"],48);
        check([images[@"eyes"][3] isEqual:@416] && [images[@"eyes"][4] isEqual:@1740],"eye atlas");
        controls(index[@"left"],20);
        controls(index[@"arms"],12);
        controls(index[@"legs"],8);
        check([index[@"wave"] isKindOfClass:NSArray.class] && [index[@"wave"] count]==78,"wave track");
        for (NSArray *row in index[@"wave"]) controls(row,36);
        NSArray *walk = index[@"walk"];
        check([walk isKindOfClass:NSArray.class] && walk.count && walk.count<=900,"walk track");
        int next[3]={}, views=0;
        for (NSArray *row in walk) {
            check([row isKindOfClass:NSArray.class] && (row.count==4 || row.count==20),"gait row");
            controls(row,(int)row.count);
            int k=[row[0] intValue];
            check(k>=0 && k<=5 && [row[0] doubleValue]==k,"view");
            views|=1<<k;
            if (k==1 || k==2) {
                int i=next[k]++;
                NSString *name=[NSString stringWithFormat:@"%@%d",k==1?@"out":@"in",i];
                check(i==[row[1] doubleValue] && images[name],"turn frame");
            }
        }
        check(next[1]==43 && next[2]==43 && (views&62)==62,"turn tracks");
        for (NSString *key in @[@"base",@"work"]) {
            bool work=[key isEqual:@"work"];
            NSArray *a=index[key];
            check([a isKindOfClass:NSArray.class] && a.count==(work?16:32),"book track");
            NSMutableSet *unique = [NSMutableSet set];
            for (NSArray *row in a) {
                check([row isKindOfClass:NSArray.class] && row.count==2 && hexID(row[0],64) &&
                      images[row[0]] && positive(row[1]) && [row[1] doubleValue]<=30000,"book phase");
                [unique addObject:row[0]];
            }
            if (work) {
                NSString *reading=@"640b1bf72ad4c09026760baf54eb6a9ce828fc0fbe52b35fd7f848c4dfcab5b7";
                check([a[0] isEqual:a[2]] && [a[1][0] isEqual:reading] &&
                      [images[reading][3] isEqual:@543] && [images[reading][4] isEqual:@724],"WP02");
            }
            check(unique.count==(work?15:27),"book frames");
        }
    }
    size_t decodes = 0;
    // Positional reads let the warm-up job share the verified descriptor
    // without racing foreground seeks or reopening the original pathname.
    static NSData *decode(NSFileHandle *source, uint64_t base, NSArray *a) {
        auto data = [NSMutableData dataWithLength:[a[1] unsignedIntegerValue]];
        auto offset = base + [a[0] unsignedLongLongValue];
        check(pread(source.fileDescriptor,data.mutableBytes,data.length,offset) == (ssize_t)data.length,
              "short stage frame");
        verify(data,a[2]);
        int w = [a[3] intValue], h = [a[4] intValue];
        auto provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
        auto image = CGImageCreateWithPNGDataProvider(provider, nullptr, false, kCGRenderingIntentDefault);
        check(image && CGImageGetWidth(image)==w && CGImageGetHeight(image)==h, "stage PNG");
        auto pixels = [NSMutableData dataWithLength:size_t(w)*h*4];
        auto space = CGColorSpaceCreateDeviceRGB();
        auto ctx = CGBitmapContextCreate(pixels.mutableBytes,w,h,8,w*4,space,
                      kCGBitmapByteOrder32Little | uint32_t(kCGImageAlphaPremultipliedFirst));
        check(ctx, "stage bitmap");
        CGContextDrawImage(ctx,CGRectMake(0,0,w,h),image);
        CGContextRelease(ctx);
        CGColorSpaceRelease(space);
        CGImageRelease(image);
        CGDataProviderRelease(provider);
        return pixels;
    }
#ifdef NATIVE_DESKTOP
    // This scratch file is private to one verified snapshot. No Metal objects
    // live here. Publish the immutable index only after the last complete write.
    struct Walk {
        unique_ptr<FILE, decltype(&fclose)> scratch{tmpfile(), fclose};
        map<string, pair<off_t, size_t>> ranges;
        atomic<bool> ready{false};
        NSData *read(const string &name, size_t bytes) const {
            if (!ready.load()) return nil;
            auto it = ranges.find(name);
            if (it == ranges.end()) return nil;
            auto [offset,length] = it->second;
            auto packed = [NSMutableData dataWithLength:length];
            if (pread(fileno(scratch.get()),packed.mutableBytes,length,offset) != (ssize_t)length) return nil;
            NSData *raw = [packed decompressedDataUsingAlgorithm:NSDataCompressionAlgorithmLZ4 error:nil];
            return raw.length == bytes ? raw : nil;
        }
    };
    shared_ptr<Walk> walk;
    void prepareWalk() {
        auto job = make_shared<Walk>();
        if (!job->scratch || fcntl(fileno(job->scratch.get()),F_SETFD,FD_CLOEXEC) < 0) return;
        walk = job;
        auto source = file;
        auto frames = images;
        auto base = start;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
            @autoreleasepool {
                auto keys = [NSMutableArray arrayWithObjects:@"baseE02",@"eyes",@"hair",@"original",
                    @"hem",@"liner",@"hip",@"donor",@"farLeg",@"fragment",@"seam",@"nearRoot",
                    @"nearLeg",@"nearBoot",@"upper",@"torso",@"sleeve",@"rearTrim",@"rootTrim",
                    @"right0",@"right1",@"right2",@"right3",@"right4",@"torsoFront",
                    @"StrideL",@"StrideR",@"ShortsFront",nil];
                for (int i=0;i<43;++i) {
                    [keys addObject:[NSString stringWithFormat:@"out%d",i]];
                    [keys addObject:[NSString stringWithFormat:@"in%d",i]];
                }
                for (NSString *key in [keys copy]) {
                    NSString *overlay = [@"ice" stringByAppendingString:key];
                    if (frames[overlay]) [keys addObject:overlay];
                }
                off_t end = 0;
                size_t total = 0;
                for (NSString *key in keys) @autoreleasepool {
                    NSArray *a = frames[key];
                    total += [a[3] unsignedIntegerValue]*[a[4] unsignedIntegerValue]*4;
                    if (total > (224u<<20) || job.use_count()==1) break;
                    NSData *raw = decode(source,base,a);
                    NSData *packed = [raw compressedDataUsingAlgorithm:NSDataCompressionAlgorithmLZ4 error:nil];
                    size_t n = packed.length;
                    if (!n || end+n > (96u<<20) ||
                        pwrite(fileno(job->scratch.get()),packed.bytes,n,end) != (ssize_t)n) break;
                    job->ranges.emplace(key.UTF8String,make_pair(end,n));
                    end += n;
                }
                job->ready.store(true);
            }
        });
    }
#endif
    void begin() { frame = ++clock; }
    void trim(size_t limit) {
        while (resident > limit) {
            auto it = min_element(cache.begin(), cache.end(), [](auto &a, auto &b) {
                return a.second.used < b.second.used;
            });
            if (it == cache.end() || it->second.used >= frame) break;
            resident -= it->second.texture.allocatedSize;
            cache.erase(it);
#ifdef METAL_PROFILE
            ++costs.evictions;
#endif
        }
    }
    Texture inset(id<MTLDevice> device,int page) {
        check(page>=0 && page<insets.count,"motion page index");
        return loadTexture(device,{true,to_string(page)},insets[page]);
    }
    Texture get(id<MTLDevice> device, NSString *key) {
        return loadTexture(device,{false,key.UTF8String},images[key]);
    }
    Texture loadTexture(id<MTLDevice> device,const CacheKey &name,NSArray *a) {
        auto it = cache.find(name);
        if (it != cache.end()) {
            it->second.used = ++clock;
            return it->second.texture;
        }
        double before = CACurrentMediaTime();
        check(a != nil, "missing stage frame");
        @autoreleasepool {
            int w = [a[3] intValue], h = [a[4] intValue];
            auto desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                       width:w height:h mipmapped:NO];
            desc.storageMode = MTLStorageModeShared;
            desc.usage = MTLTextureUsageShaderRead;
            auto size = [device heapTextureSizeAndAlignWithDescriptor:desc].size;
            check(size <= budget, "stage allocation");
            trim(budget-size);
            check(resident <= budget-size, "stage working set");
            Texture tex = [device newTextureWithDescriptor:desc];
            auto actual = tex.allocatedSize;
            check(tex && actual <= budget, "texture allocation");
            if (actual > size) trim(budget-actual);
            check(resident <= budget-actual, "texture budget");
#ifdef METAL_PROFILE
            double readStart=CACurrentMediaTime();
#endif
            NSData *pixels = nil;
#ifdef NATIVE_DESKTOP
            if (walk && !name.first) pixels = walk->read(name.second, size_t(w)*h*4);
#endif
            if (!pixels) {
                pixels = decode(file,start,a);
                decodes++;
            }
#ifdef METAL_PROFILE
            double decoded=CACurrentMediaTime();
#endif
            [tex replaceRegion:MTLRegionMake2D(0,0,w,h) mipmapLevel:0 withBytes:pixels.bytes bytesPerRow:4*w];
#ifdef METAL_PROFILE
            costs.decode+=decoded-readStart;
            costs.upload+=readStart-before+(CACurrentMediaTime()-decoded);
            ++costs.misses;
            if (w==1152 && h==1152) ++costs.atlases;
#endif
            resident += actual;
            peak = max(peak,resident);
            misses++;
            cache.emplace(name,Entry{tex,++clock});
        }
        worstMS = max(worstMS,(CACurrentMediaTime()-before)*1000);
        return cache.at(name).texture;
    }
};
