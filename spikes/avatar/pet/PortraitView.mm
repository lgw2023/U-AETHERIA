#import "PortraitView.h"
#include <cstring>
#import <QuartzCore/QuartzCore.h>

@implementation PortraitView {
    BOOL _presenting;
}
// AppKit can refresh a layer while fulfilling cacheDisplayInRect:. Only the
// explicit display of the mounted presentation may consume its ticket.
- (void)displayForReceipt {
    _lastVisibleDrawMs = 0;
    _presenting = YES;
    @try {
        self.needsDisplay = YES;
        [self displayIfNeeded];
    } @finally {
        _presenting = NO;
    }
}
- (void)drawRect:(NSRect)dirty {
#ifdef PET_INSTRUMENTATION
    if (_preventDraw) return;
#endif
    [super drawRect:dirty];
    ++_drawCount;
    if (!_presenting || !NSGraphicsContext.currentContext.isDrawingToScreen ||
        !self.window.visible || !(self.window.occlusionState & NSWindowOcclusionStateVisible) ||
        self.isHiddenOrHasHiddenAncestor || self.alphaValue != 1 || NSIsEmptyRect(NSIntersectionRect(dirty,self.visibleRect))) return;
    _lastVisibleDrawMs = CACurrentMediaTime() * 1000.;
    if (!_didDraw) return;
    void (^receipt)(void) = _didDraw;
    _didDraw = nil;
#ifdef PET_INSTRUMENTATION
    if (_delayNextReceipt) {
        _delayNextReceipt = NO;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC), dispatch_get_main_queue(), receipt);
        return;
    }
#endif
    dispatch_async(dispatch_get_main_queue(), receipt);
}
- (BOOL)containsArtworkAtWindowPoint:(NSPoint)point {
    NSImage *image = self.image;
    if (!image || self.isHiddenOrHasHiddenAncestor || self.alphaValue != 1) return NO;
    NSPoint p = [self convertPoint:point fromView:nil];
    NSRect bounds = self.bounds;
    NSSize size = image.size;
    if (size.width <= 0 || size.height <= 0) return NO;
    CGFloat scale = MIN(bounds.size.width / size.width, bounds.size.height / size.height);
    NSSize fit = NSMakeSize(size.width * scale, size.height * scale);
    NSRect dest = NSMakeRect(NSMidX(bounds)-fit.width/2, NSMidY(bounds)-fit.height/2, fit.width, fit.height);
    CGFloat pixel = 1 / MAX(1., self.window.backingScaleFactor);
    return NSMouseInRect(p, dest, self.flipped) &&
        [image hitTestRect:NSMakeRect(p.x,p.y,pixel,pixel) withImageDestinationRect:dest
                   context:nil hints:nil flipped:self.flipped];
}
@end

NSImageView *makePortraitView(NSImage *image, NSRect frame, NSString *label) {
    NSImageView *view = [PortraitView imageViewWithImage:image];
    view.imageScaling = NSImageScaleProportionallyUpOrDown;
    [view setAccessibilityLabel:label];
    view.frame = frame;
    view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    return view;
}

#ifdef PET_INSTRUMENTATION
NSBitmapImageRep *nativePortraitSnapshot(NSImageView *view, NSInteger scale, NSColor *background) {
    NSRect bounds = NSMakeRect(0, 0, 186, 248);
    if (!NSThread.isMainThread || !view || !background || (scale != 1 && scale != 2) ||
        !NSEqualRects(view.bounds, bounds)) {
        [NSException raise:NSInvalidArgumentException
                    format:@"Portrait review requires a main-thread 186 x 248 pt view, background and scale 1 or 2"];
    }
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc]
        initWithBitmapDataPlanes:NULL pixelsWide:186 * scale pixelsHigh:248 * scale
        bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSCalibratedRGBColorSpace bitmapFormat:NSBitmapFormatAlphaFirst
        bytesPerRow:0 bitsPerPixel:0];
    bitmap = [bitmap bitmapImageRepByRetaggingWithColorSpace:NSColorSpace.sRGBColorSpace];
    if (!bitmap.bitmapData)
        [NSException raise:NSInternalInconsistencyException format:@"Cannot allocate portrait review bitmap"];
    std::memset(bitmap.bitmapData, 0, bitmap.bytesPerRow * bitmap.pixelsHigh);
    // NSGraphicsContext derives the point-to-pixel transform from this user size.
    // The view keeps its real logical geometry; 2x is not an enlarged 1x capture.
    bitmap.size = bounds.size;
    NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    if (!context)
        [NSException raise:NSInternalInconsistencyException format:@"Cannot create portrait review context"];
    [view layoutSubtreeIfNeeded];
    [NSGraphicsContext saveGraphicsState];
    @try {
        NSGraphicsContext.currentContext = context;
        [background setFill];
        NSRectFillUsingOperation(bounds, NSCompositingOperationCopy);
        // Unlike a screen cache, this API takes its scaling factors from context.
        // It calls the actual NSImageView drawing path, including its image cell.
        [view displayRectIgnoringOpacity:bounds inContext:context];
        [context flushGraphics];
    } @finally {
        [NSGraphicsContext restoreGraphicsState];
    }
    return bitmap;
}
#endif
