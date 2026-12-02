#import <AppKit/AppKit.h>

@interface PortraitView : NSImageView
@property(copy) void (^didDraw)(void);
- (void)displayForReceipt;
@property(readonly) double lastVisibleDrawMs;
@property(readonly) NSUInteger drawCount;
- (BOOL)containsArtworkAtWindowPoint:(NSPoint)point;
#ifdef PET_INSTRUMENTATION
@property BOOL preventDraw;
@property BOOL delayNextReceipt;
#endif
@end

// Shared by the desktop pet and the native review tools. Keep the NSImageView
// defaults (including centered alignment) identical to the desktop portrait.
NSImageView *makePortraitView(NSImage *image, NSRect frame, NSString *label);

#ifdef PET_INSTRUMENTATION
// Draw this NSImageView into a bitmap at an explicit offscreen render scale.
// The view must have 186 x 248 pt bounds and scale must be 1 or 2. This does not
// capture a desktop/window or measure a monitor's actual backing scale.
// Pass NSColor.clearColor to retain transparency. Run on the AppKit main thread.
NSBitmapImageRep *nativePortraitSnapshot(NSImageView *view, NSInteger scale, NSColor *background);
#endif
