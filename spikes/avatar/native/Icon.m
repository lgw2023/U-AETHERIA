#import <Cocoa/Cocoa.h>

// Original geometric fish mark. Produce both screen scales for iconutil.
int main(int argc, char **argv) {
    for (int size=16; size<=512; size*=2) for (int scale=1; scale<=2; scale++) @autoreleasepool {
        if (size==64) continue;
        int pixels=size*scale;
        NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil pixelsWide:pixels
            pixelsHigh:pixels bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
            colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
        [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithBitmapImageRep:rep]];
        NSAffineTransform *t = [NSAffineTransform transform];
        [t scaleBy:pixels/100.];
        [t concat];
        NSBezierPath *tile = [NSBezierPath bezierPathWithRoundedRect:NSMakeRect(6,6,88,88) xRadius:20 yRadius:20];
        NSGradient *ocean = [[NSGradient alloc] initWithStartingColor:[NSColor colorWithSRGBRed:.06 green:.20 blue:.55 alpha:1]
            endingColor:[NSColor colorWithSRGBRed:.07 green:.72 blue:.86 alpha:1]];
        [ocean drawInBezierPath:tile angle:75];
        [NSColor.whiteColor setFill];
        NSBezierPath *tail = [NSBezierPath bezierPath];
        [tail moveToPoint:NSMakePoint(54,48)];
        [tail lineToPoint:NSMakePoint(81,66)];
        [tail lineToPoint:NSMakePoint(78,48)];
        [tail lineToPoint:NSMakePoint(81,30)];
        [tail closePath];
        [tail fill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(21,29,46,38)] fill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(26,68,7,7)] fill];
        [[NSColor colorWithSRGBRed:.02 green:.24 blue:.50 alpha:1] setFill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(31,48,8,8)] fill];
        [NSGraphicsContext setCurrentContext:nil];
        NSString *path = [NSString stringWithFormat:@"%s/icon_%dx%d%@.png",argv[1],size,size,scale==2?@"@2x":@""];
        if (![[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES]) return 1;
    }
}
