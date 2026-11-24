#import "probe.h"

static NSString *colorSpaceLabel(CGColorSpaceRef space) {
    if (!space) return @"none";
    CFStringRef name = CGColorSpaceGetName(space);
    if (name && CFEqual(name, kCGColorSpaceSRGB)) return @"sRGB";
    if (name && CFEqual(name, kCGColorSpaceDisplayP3)) return @"Display P3";
    // Keep arbitrary ICC profile names out of receipts.
    return @"other";
}

NSDictionary *validatePixels(CGImageRef image, CGImageRef *validatedHold) {
    if (validatedHold) *validatedHold = NULL;
    size_t width = CGImageGetWidth(image), height = CGImageGetHeight(image);
    CGColorSpaceRef source = CGImageGetColorSpace(image);
    NSMutableDictionary *row = [@{
        @"matches_fixture": @NO, @"width": @(width), @"height": @(height),
        @"source_color_space": colorSpaceLabel(source),
        @"source_color_model": @(source ? CGColorSpaceGetModel(source) : kCGColorSpaceModelUnknown),
        @"source_bits_per_component": @(CGImageGetBitsPerComponent(image)),
        @"source_bits_per_pixel": @(CGImageGetBitsPerPixel(image)),
        @"source_bytes_per_row": @(CGImageGetBytesPerRow(image)),
        @"source_bitmap_info": @(CGImageGetBitmapInfo(image)),
        @"source_alpha_info": @(CGImageGetAlphaInfo(image))
    } mutableCopy];
    if (width != WIDTH || height != HEIGHT) {
        row[@"validation_error"] = @"dimensions";
        return row;
    }
    size_t length = width * height * 4;
    uint8_t *rgba = calloc(1, length);
    if (!rgba) {
        row[@"validation_error"] = @"allocation";
        return row;
    }
    CGColorSpaceRef colors = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef context = colors ? CGBitmapContextCreate(rgba, width, height, 8, width * 4, colors,
                                          kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big) : NULL;
    if (colors) CGColorSpaceRelease(colors);
    if (!context) {
        free(rgba);
        row[@"validation_error"] = @"rgba_context";
        return row;
    }
    CGContextSetBlendMode(context, kCGBlendModeCopy);
    CGContextDrawImage(context, CGRectMake(0, 0, width, height), image);
    CGContextRelease(context);

    NSUInteger blue = 0, green = 0, other = 0, misplaced = 0, decoyRed = 0;
    NSUInteger transparent = 0, partial = 0, opaque = 0;
    NSUInteger delta0 = 0, delta1to4 = 0, delta5to16 = 0, deltaOver16 = 0;
    for (size_t i = 0; i < width * height; ++i) {
        const uint8_t *p = rgba + i * 4;
        BOOL left = i % width < width / 2;
        BOOL isBlue = p[0] == 0 && p[1] == 0 && p[2] == 255 && p[3] == 255;
        BOOL isGreen = p[0] == 0 && p[1] == 255 && p[2] == 0 && p[3] == 255;
        blue += isBlue;
        green += isGreen;
        other += !isBlue && !isGreen;
        misplaced += left ? !isBlue : !isGreen;
        decoyRed += p[0] == 255 && p[1] == 0 && p[2] == 0 && p[3] == 255;
        if (p[3] == 0) ++transparent;
        else if (p[3] < 255) ++partial;
        else {
            ++opaque;
            int delta = MAX(p[0], MAX(abs(p[1] - (left ? 0 : 255)), abs(p[2] - (left ? 255 : 0))));
            if (!delta) ++delta0;
            else if (delta <= 4) ++delta1to4;
            else if (delta <= 16) ++delta5to16;
            else ++deltaOver16;
        }
    }
    if (misplaced == 0) {
        row[@"matches_fixture"] = @YES;
        row[@"rgba_sha256"] = sha256(rgba, length);
        if (validatedHold) *validatedHold = CGImageRetain(image);
    }
    clearBytes(rgba, length);
    free(rgba);
    [row addEntriesFromDictionary:@{
        @"rgba_format": @"sRGB_RGBA8_premultiplied_last_32Big", @"rgba_buffer_released": @YES,
        @"blue_pixels": @(blue), @"green_pixels": @(green), @"other_pixels": @(other),
        @"misplaced_pixels": @(misplaced), @"decoy_red_pixels": @(decoyRed),
        @"alpha_pixels": @{@"zero": @(transparent), @"partial": @(partial), @"opaque": @(opaque)},
        @"opaque_rgb_max_delta": @{@"0": @(delta0), @"1_4": @(delta1to4),
                                   @"5_16": @(delta5to16), @"17_255": @(deltaOver16)}
    }];
    return row;
}
