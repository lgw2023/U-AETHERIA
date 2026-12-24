#pragma once
#import <AppKit/AppKit.h>

static inline NSInteger clampPetOpacity(NSInteger percent) {
    return MAX(3, MIN(100, percent));
}

static inline BOOL petNumber(id value) {
    return [value isKindOfClass:NSNumber.class] &&
           CFGetTypeID((__bridge CFTypeRef)value) != CFBooleanGetTypeID() &&
           isfinite([value doubleValue]);
}

static inline BOOL petInteger(id value) {
    return petNumber(value) && !CFNumberIsFloatType((__bridge CFNumberRef)value);
}

static inline NSInteger petOpacityPercent(id value) {
    if (!petInteger(value)) return 100;
    // Bound large unsigned plist integers before converting to NSInteger.
    double n = [value doubleValue];
    return n > 100 ? 100 : n < 3 ? 3 : (NSInteger)n;
}

static inline void applyPetOpacity(NSPanel *panel, NSPanel *badges, NSInteger percent) {
    panel.alphaValue = clampPetOpacity(percent) / 100.0;
    if (badges) badges.alphaValue = 1.0;
}
