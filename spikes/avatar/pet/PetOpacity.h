#pragma once
#import <AppKit/AppKit.h>

namespace Pet {
inline constexpr NSInteger minOpacity = 3;

// Old or malformed preferences must leave the character easy to find.
inline NSInteger opacityPercent(id value) {
    if (![value isKindOfClass:NSNumber.class]) return 100;
    double percent = [value doubleValue];
    return percent >= minOpacity && percent <= 100 ? lround(percent) : 100;
}

inline void applyOpacity(NSWindow *panel, id value) {
    panel.alphaValue = opacityPercent(value) / 100.0;
}
} // namespace Pet
