#pragma once
// A private, indexed PNG archive. Neither file paths nor executable code in the index.
struct StagePool {
    static constexpr size_t budget = 24 << 20;
    struct Entry {
        Texture texture;
        uint64_t used;
    };
    NSFileHandle *file = nil;
    NSDictionary *index, *images;
    uint64_t start, clock = 0, frame = 0;
    size_t resident = 0, peak = 0, misses = 0;
    double worstMS = 0;
    map<string, Entry> cache;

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
        if (header.length != 80 || memcmp(header.bytes, "C03METAL", 8)) return false;
        file = input;
        uint64_t length;
        memcpy(&length, (char *)header.bytes + 8, 8);
        check(length && length <= 2<<20, "stage index");
        NSData *raw = [file readDataOfLength:length];
        check(raw.length == length, "short index");
        verify(raw, [[NSString alloc] initWithData:[header subdataWithRange:NSMakeRange(16,64)]
                                         encoding:NSASCIIStringEncoding]);
        index = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
        check([index isKindOfClass:NSDictionary.class] && [index[@"adapter"] isEqual:@"c03-stage-v1"]
              && [index[@"version"] isEqual:@1], "stage version");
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
        validate();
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
    void begin() { frame = ++clock; }
    void trim(size_t limit) {
        while (resident > limit) {
            auto it = min_element(cache.begin(), cache.end(), [](auto &a, auto &b) {
                return a.second.used < b.second.used;
            });
            if (it == cache.end() || it->second.used >= frame) break;
            resident -= it->second.texture.allocatedSize;
            cache.erase(it);
        }
    }
    Texture get(id<MTLDevice> device, NSString *key) {
        string name(key.UTF8String);
        auto it = cache.find(name);
        if (it != cache.end()) {
            it->second.used = ++clock;
            return it->second.texture;
        }
        double before = CACurrentMediaTime();
        NSArray *a = images[key];
        check(a != nil, "missing stage frame");
        @autoreleasepool {
            [file seekToFileOffset:start+[a[0] unsignedLongLongValue]];
            NSData *data = [file readDataOfLength:[a[1] unsignedIntegerValue]];
            check(data.length == [a[1] unsignedIntegerValue], "short stage frame");
            verify(data,a[2]);
            int w = [a[3] intValue], h = [a[4] intValue];
            auto provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
            auto image = CGImageCreateWithPNGDataProvider(provider, nullptr, false, kCGRenderingIntentDefault);
            check(image && CGImageGetWidth(image)==w && CGImageGetHeight(image)==h, "stage PNG");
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
            vector<uint32_t> pixels(w*h);
            auto space = CGColorSpaceCreateDeviceRGB();
            auto ctx = CGBitmapContextCreate(pixels.data(),w,h,8,w*4,space,
                          kCGBitmapByteOrder32Little | uint32_t(kCGImageAlphaPremultipliedFirst));
            check(ctx, "stage bitmap");
            CGContextDrawImage(ctx,CGRectMake(0,0,w,h),image);
            CGContextRelease(ctx);
            CGColorSpaceRelease(space);
            CGImageRelease(image);
            CGDataProviderRelease(provider);
            [tex replaceRegion:MTLRegionMake2D(0,0,w,h) mipmapLevel:0 withBytes:pixels.data() bytesPerRow:4*w];
            resident += actual;
            peak = max(peak,resident);
            misses++;
            cache.emplace(name,Entry{tex,++clock});
        }
        worstMS = max(worstMS,(CACurrentMediaTime()-before)*1000);
        return cache.at(name).texture;
    }
};
