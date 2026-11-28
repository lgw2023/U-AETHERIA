// Validate two known test windows using WindowServer bounds only; no pixels or titles.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>

static CGRect bounds(NSDictionary *window) {
    CGRect rect = CGRectZero;
    CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)window[(id)kCGWindowBounds], &rect);
    return rect;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 3) return 2;
        for (int i=1; i<argc; i++) {
            CGWindowID number = (CGWindowID)strtoul(argv[i], NULL, 10);
            NSArray *own = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionIncludingWindow, number));
            NSDictionary *window = own.firstObject;
            CGRect target = bounds(window);
            if (!window || ![window[(id)kCGWindowIsOnscreen] boolValue] || CGRectIsEmpty(target)) return 3;
            NSArray *above = CFBridgingRelease(CGWindowListCopyWindowInfo(
                kCGWindowListOptionOnScreenAboveWindow | kCGWindowListExcludeDesktopElements, number));
            if (!above) return 4;
            for (NSDictionary *other in above) {
                if ([other[(id)kCGWindowAlpha] doubleValue] > 0 && CGRectIntersectsRect(target, bounds(other))) {
                    fprintf(stderr, "window %d intersects a foreground window\n", i);
                    return 5;
                }
            }
        }
        return 0;
    }
}
