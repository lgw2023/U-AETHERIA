#import "probe.h"

// Independent input layout: premultiplied BGRA with padding after every row.
static CGImageRef fixture(NSString *sample) CF_RETURNS_RETAINED {
    size_t width = [sample isEqual:@"wrong_width"] ? WIDTH - 1 : WIDTH;
    size_t height = [sample isEqual:@"wrong_height"] ? HEIGHT - 1 : HEIGHT;
    size_t stride = 4 * width + 16;
    NSMutableData *data = [NSMutableData dataWithLength:height * stride];
    uint8_t *bytes = data.mutableBytes;
    memset(bytes, 0xAD, data.length);
    BOOL swapped = [sample isEqual:@"swapped"];
    for (size_t y = 0; y < height; ++y) {
        for (size_t x = 0; x < width; ++x) {
            BOOL blue = (x < width / 2) != swapped;
            uint8_t *p = bytes + y * stride + x * 4;
            p[0] = blue ? 255 : 0;
            p[1] = blue ? 0 : 255;
            p[2] = 0;
            p[3] = 255;
        }
    }
    if ([sample isEqual:@"one_lsb"]) bytes[0] = 254;
    if ([sample isEqual:@"delta_16"]) bytes[0] = 239;
    if ([sample isEqual:@"transparent"]) memset(bytes, 0, 4);
    if ([sample isEqual:@"partial_alpha"]) bytes[0] = bytes[3] = 128;
    if ([sample isEqual:@"decoy_red"]) {
        bytes[0] = 0;
        bytes[2] = 255;
    }
    CGDataProviderRef provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image = CGImageCreate(width, height, 8, 32, stride, space,
        kCGBitmapByteOrder32Little | kCGImageAlphaPremultipliedFirst, provider, NULL, false,
        kCGRenderingIntentDefault);
    CGColorSpaceRelease(space);
    CGDataProviderRelease(provider);
    return image;
}

static BOOL exercise(NSString *sample) {
    CGImageRef image = fixture(sample);
    if (!image) return NO;
    CGImageRef held = NULL;
    NSDictionary *row = validatePixels(image, &held);
    NSDictionary *select = validatePixels(image, NULL);
    CGImageRelease(image);
    BOOL positive = [sample isEqual:@"exact"];
    BOOL acquired = held != NULL;
    BOOL passed = [row isEqual:select] && acquired == positive &&
                  [row[@"matches_fixture"] isEqual:@(positive)];
    if (held) CGImageRelease(held);
    if (positive)
        passed &= [row[@"rgba_sha256"] isEqual:@"c5af899c1ceced31f81690c048c1313350f264c03d7a6dd9a75f25c1bd049067"];
    else
        passed &= row[@"rgba_sha256"] == nil;
    if ([sample hasPrefix:@"wrong_"]) {
        passed &= [row[@"validation_error"] isEqual:@"dimensions"] && row[@"blue_pixels"] == nil &&
                  [row[@"width"] isEqual:@(WIDTH - [sample isEqual:@"wrong_width"])] &&
                  [row[@"height"] isEqual:@(HEIGHT - [sample isEqual:@"wrong_height"])];
    } else {
        BOOL swapped = [sample isEqual:@"swapped"];
        NSUInteger total = WIDTH * HEIGHT;
        NSUInteger changed = positive || swapped ? 0 : 1;
        NSUInteger misplaced = swapped ? total : changed;
        NSUInteger partial = [sample isEqual:@"partial_alpha"], zero = [sample isEqual:@"transparent"];
        NSDictionary *alpha = @{@"zero": @(zero), @"partial": @(partial), @"opaque": @(total - partial - zero)};
        NSDictionary *delta = @{@"0": @(total - misplaced), @"1_4": @([sample isEqual:@"one_lsb"]),
            @"5_16": @([sample isEqual:@"delta_16"]), @"17_255": @(swapped ? total : [sample isEqual:@"decoy_red"])};
        passed &= [row[@"misplaced_pixels"] isEqual:@(misplaced)] &&
                  [row[@"blue_pixels"] isEqual:@(total / 2 - changed)] &&
                  [row[@"green_pixels"] isEqual:@(total / 2)] &&
                  [row[@"other_pixels"] isEqual:@(changed)] &&
                  [row[@"decoy_red_pixels"] isEqual:@([sample isEqual:@"decoy_red"])] &&
                  [row[@"alpha_pixels"] isEqual:alpha] && [row[@"opaque_rgb_max_delta"] isEqual:delta] &&
                  [row[@"rgba_buffer_released"] isEqual:@YES];
    }
    NSDictionary *result = @{@"sample": sample, @"input": @"memory_cgimage", @"hold_acquired": @(acquired),
                             @"passed": @(passed), @"validation": row};
    NSData *json = [NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingSortedKeys error:NULL];
    fwrite(json.bytes, 1, json.length, stdout);
    fputc('\n', stdout);
    return passed;
}

int main(void) {
    @autoreleasepool {
        BOOL passed = YES;
        for (NSString *sample in @[@"exact", @"one_lsb", @"swapped", @"transparent", @"wrong_width",
                                   @"wrong_height", @"partial_alpha", @"delta_16", @"decoy_red"])
            passed &= exercise(sample);
        return passed ? 0 : 1;
    }
}
