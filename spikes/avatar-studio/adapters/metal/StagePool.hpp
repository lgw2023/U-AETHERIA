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
        return true;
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
            check(resident+size <= budget, "stage working set");
            Texture tex = [device newTextureWithDescriptor:desc];
            check(tex && tex.allocatedSize <= budget-resident, "texture budget");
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
            resident += tex.allocatedSize;
            peak = max(peak,resident);
            misses++;
            cache.emplace(name,Entry{tex,++clock});
        }
        worstMS = max(worstMS,(CACurrentMediaTime()-before)*1000);
        return cache.at(name).texture;
    }
};
