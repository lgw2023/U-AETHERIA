#import <Cocoa/Cocoa.h>

// Qiguang’s four-point star and moon-white collar. Produce both screen scales for iconutil.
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
        NSGradient *sky = [[NSGradient alloc] initWithStartingColor:[NSColor colorWithSRGBRed:.09 green:.12 blue:.28 alpha:1]
            endingColor:[NSColor colorWithSRGBRed:.30 green:.32 blue:.57 alpha:1]];
        [sky drawInBezierPath:tile angle:75];
        // The lower edges of the collar meet below the star.
        NSBezierPath *collar = [NSBezierPath bezierPath];
        [collar moveToPoint:NSMakePoint(16,43)];
        [collar curveToPoint:NSMakePoint(50,26) controlPoint1:NSMakePoint(26,42) controlPoint2:NSMakePoint(42,35)];
        [collar curveToPoint:NSMakePoint(84,43) controlPoint1:NSMakePoint(58,35) controlPoint2:NSMakePoint(74,42)];
        [collar curveToPoint:NSMakePoint(50,15) controlPoint1:NSMakePoint(78,31) controlPoint2:NSMakePoint(60,25)];
        [collar curveToPoint:NSMakePoint(16,43) controlPoint1:NSMakePoint(40,25) controlPoint2:NSMakePoint(22,31)];
        [collar closePath];
        [[NSColor colorWithSRGBRed:.94 green:.94 blue:1 alpha:1] setFill];
        [collar fill];
        NSBezierPath *star = [NSBezierPath bezierPath];
        [star moveToPoint:NSMakePoint(50,86)];
        [star lineToPoint:NSMakePoint(58,64)];
        [star lineToPoint:NSMakePoint(80,56)];
        [star lineToPoint:NSMakePoint(58,48)];
        [star lineToPoint:NSMakePoint(50,32)];
        [star lineToPoint:NSMakePoint(42,48)];
        [star lineToPoint:NSMakePoint(20,56)];
        [star lineToPoint:NSMakePoint(42,64)];
        [star closePath];
        NSGradient *gold = [[NSGradient alloc] initWithStartingColor:[NSColor colorWithSRGBRed:1 green:.65 blue:.23 alpha:1]
            endingColor:[NSColor colorWithSRGBRed:1 green:.95 blue:.7 alpha:1]];
        [gold drawInBezierPath:star angle:65];
        [NSGraphicsContext setCurrentContext:nil];
        NSString *path = [NSString stringWithFormat:@"%s/icon_%dx%d%@.png",argv[1],size,size,scale==2?@"@2x":@""];
        if (![[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES]) return 1;
    }
}
