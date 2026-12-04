#ifdef PET_INSTRUMENTATION
#import <AppKit/AppKit.h>

// Capture only the requested controls in the QA renderer's own view tree.
static inline BOOL captureGuidance(NSArray<NSView *> *views, NSString *name) {
    NSView *root = views.firstObject.window.contentView;
    if (!root) return NO;
    [root layoutSubtreeIfNeeded];
    NSRect rect = NSZeroRect;
    for (NSView *view in views)
        if (!view.hidden) rect = NSUnionRect(rect, [view convertRect:view.bounds toView:root]);
    rect = NSIntersectionRect(root.bounds, NSInsetRect(NSIntegralRect(rect), -6, -4));
    if (NSIsEmptyRect(rect)) return NO;
    NSBitmapImageRep *bitmap = [root bitmapImageRepForCachingDisplayInRect:rect];
    if (!bitmap) return NO;
    [root cacheDisplayInRect:rect toBitmapImageRep:bitmap];
    NSString *prefs = [NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"];
    NSString *path = [[prefs stringByDeletingLastPathComponent] stringByAppendingPathComponent:name];
    return [[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
}
#endif
