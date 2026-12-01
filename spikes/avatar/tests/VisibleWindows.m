// Validate known test windows using WindowServer bounds only; no pixels or titles.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>

static CGRect bounds(NSDictionary *window) {
    CGRect rect = CGRectZero;
    CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)window[(id)kCGWindowBounds], &rect);
    return rect;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 2) return 2;
        for (int i=1; i<argc; i++) {
            CGWindowID number = (CGWindowID)strtoul(argv[i], NULL, 10);
            NSArray *own = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionIncludingWindow, number));
            NSDictionary *window = own.firstObject;
            CGRect target = bounds(window);
            CGDirectDisplayID display = kCGNullDirectDisplay;
            uint32_t matches = 0;
            CGDirectDisplayID first = kCGNullDirectDisplay;
            if (CGGetDisplaysWithRect(target, 1, &first, &matches) == kCGErrorSuccess &&
                matches && CGRectContainsRect(CGDisplayBounds(first), target)) display = first;
            const char *expectedDisplay = getenv("AETHERIA_VISIBLE_DISPLAY_ID");
            if (getenv("AETHERIA_WINDOW_GEOMETRY")) {
                fprintf(stderr, "test_window=%u display=%u frame=%.0f,%.0f %.0fx%.0f\n", number, display,
                        target.origin.x, target.origin.y, target.size.width, target.size.height);
            }
            if (!window || ![window[(id)kCGWindowIsOnscreen] boolValue] || CGRectIsEmpty(target)) return 3;
            if (expectedDisplay && (!display || display != strtoul(expectedDisplay, NULL, 10))) return 6;
            NSArray *above = CFBridgingRelease(CGWindowListCopyWindowInfo(
                kCGWindowListOptionOnScreenAboveWindow | kCGWindowListExcludeDesktopElements, number));
            if (!above) return 4;
            for (NSDictionary *other in above) {
                if ([other[(id)kCGWindowAlpha] doubleValue] > 0 && CGRectIntersectsRect(target, bounds(other))) {
                    if (getenv("AETHERIA_WINDOW_GEOMETRY")) {
                        CGRect cover = bounds(other);
                        fprintf(stderr, "cover_frame=%.0f,%.0f %.0fx%.0f\n",
                                cover.origin.x, cover.origin.y, cover.size.width, cover.size.height);
                    }
                    CGRect part = CGRectIntersection(target,bounds(other));
                    fprintf(stderr, "target=%d layer=%d foreground_layer=%d same_owner=%d intersection=%.0fx%.0f area=%.1f%%\n",
                            i,[window[(id)kCGWindowLayer] intValue],[other[(id)kCGWindowLayer] intValue],
                            [other[(id)kCGWindowOwnerPID] isEqual:window[(id)kCGWindowOwnerPID]],
                            part.size.width,part.size.height,100*part.size.width*part.size.height/(target.size.width*target.size.height));
                    if ([other[(id)kCGWindowOwnerPID] isEqual:window[(id)kCGWindowOwnerPID]])
                        fprintf(stderr, "own_overlap=%u\n", [other[(id)kCGWindowNumber] unsignedIntValue]);
                    return 5;
                }
            }
        }
        return 0;
    }
}
