#import <AppKit/AppKit.h>

typedef NS_ENUM(NSInteger, PerchDockSide) { PerchRight, PerchLeft };
typedef NS_ENUM(NSInteger, PerchAppearance) {
    PerchFollowSystem, PerchDark, PerchLight
};

// Main-thread snapshot. Both coordinates use AppKit global screen points,
// bottom-left origin. The peak follows the current spring, including mid-tap.
typedef struct {
    PerchDockSide side;
    NSRect safeFrame;
    NSPoint peakCenter;
    PerchAppearance appearance;
} PerchDockAnchor;
