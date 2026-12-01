#import "OutfitImages.h"
#import "../apple/Spike.h"
#import <ImageIO/ImageIO.h>
#import <CommonCrypto/CommonDigest.h>

NSString *outfitImageDigest(NSData *bytes) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes.bytes, (CC_LONG)bytes.length, digest);
    NSMutableString *text = [NSMutableString string];
    for (unsigned char byte : digest) [text appendFormat:@"%02x", byte];
    return text;
}

NSDictionary *expressionDescriptor(NSString *outfit) {
    return outfit ? config[@"outfit_expressions"][outfit] : nil;
}

NSString *expressionImagePath(NSString *outfit, NSString *code) {
    return [NSString stringWithFormat:@"expression/%@/%@", outfit, code];
}

static NSImage *decodedPortrait(NSData *bytes) {
    CGImageSourceRef source = bytes ? CGImageSourceCreateWithData((__bridge CFDataRef)bytes, NULL) : NULL;
    if (!source) return nil;
    CGImageRef cg = CGImageSourceCreateImageAtIndex(source, 0,
        (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCacheImmediately:@YES});
    CFRelease(source);
    if (!cg) return nil;
    NSImage *image = nil;
    if (CGImageGetWidth(cg) == 1086 && CGImageGetHeight(cg) == 1448)
        image = [[NSImage alloc] initWithCGImage:cg size:NSMakeSize(1086,1448)];
    CGImageRelease(cg);
    return image;
}

static NSData *readResource(NSString *path) {
    NSURLRequest *request = [NSURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:path]
        cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:4];
    return [NSURLConnection sendSynchronousRequest:request returningResponse:nil error:nil];
}

NSImage *readOutfitImage(NSString *path, NSString *digest) {
    NSData *bytes = readResource(path);
    return bytes.length && [outfitImageDigest(bytes) isEqual:digest] ? decodedPortrait(bytes) : nil;
}

NSDictionary *readNaturalIdleImages(void) {
    NSData *bytes = readResource(@"natural-idle");
    NSDictionary *pack = bytes ? [NSPropertyListSerialization propertyListWithData:bytes options:0 format:nil error:nil] : nil;
    NSDictionary *spec = config[@"natural_idle"];
    if (!spec || ![pack[@"spec"] isEqual:spec]) return nil;
    NSMutableDictionary *frames = [NSMutableDictionary new];
    for (NSString *key in @[@"B01", @"B02"]) {
        NSData *data = pack[@"images"][key];
        if (!data || ![outfitImageDigest(data) isEqual:spec[@"images"][key]]) return nil;
        NSImage *image = decodedPortrait(data);
        if (!image) return nil;
        frames[key] = image;
    }
    return frames;
}

NSDictionary *readOutfitMotion(NSString *outfit, NSDictionary *motion, NSImage *idle, NSOperation *operation) {
    if (!idle || operation.cancelled) return nil;
    NSData *bytes = readResource([@"motion/" stringByAppendingString:outfit]);
    if (operation.cancelled) return nil;
    NSDictionary *pack = bytes ? [NSPropertyListSerialization propertyListWithData:bytes options:0 format:nil error:nil] : nil;
    NSDictionary *spec = pack[@"spec"];
    NSArray *phases = spec[@"phases"], *sources = pack[@"images"];
    if (![pack[@"digest"] isEqual:motion[@"digest"]] || ![spec[@"package_id"] isEqual:motion[@"id"]] ||
        ![spec[@"dependency"] isEqual:motion[@"dependency"]] || phases.count != [motion[@"phases"] unsignedIntegerValue] ||
        sources.count != [motion[@"images"] unsignedIntegerValue]) return nil;
    NSMutableArray *frames = [NSMutableArray new];
    NSMutableDictionary *decoded = [NSMutableDictionary new];
    for (NSDictionary *phase in phases) {
        if (operation.cancelled) return nil;
        NSString *key = phase[@"sha256"];
        NSImage *image = decoded[key];
        if (!image) {
            if (decoded.count >= sources.count) return nil;
            NSData *data = sources[decoded.count];
            if (![outfitImageDigest(data) isEqual:key]) return nil;
            if ([key isEqual:motion[@"dependency"][@"digest"]]) image = idle;
            else image = decodedPortrait(data);
            if (!image) return nil;
            decoded[key] = image;
        }
        [frames addObject:image];
    }
    if (operation.cancelled || !decoded[motion[@"dependency"][@"digest"]] || decoded.count != sources.count) return nil;
    return @{@"unique":@(decoded.count), @"frames":frames, @"phases":phases};
}
