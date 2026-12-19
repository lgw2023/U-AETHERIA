#pragma once

#include <CoreGraphics/CoreGraphics.h>
#include <algorithm>

namespace perch {
constexpr CGFloat width = 132, height = 260, depth = 52, lift = 8;

// Bottom-left origin. Only the fill closes along the screen edge.
inline CGPathRef contour(CGFloat extension, bool close) CF_RETURNS_RETAINED {
    CGMutablePathRef p = CGPathCreateMutable();
    const CGFloat edge = width, waist = edge - depth - extension;
    CGPathMoveToPoint(p, nullptr, edge, 0);
    CGPathAddCurveToPoint(p, nullptr, edge, 65, waist, 52, waist, height / 2);
    CGPathAddCurveToPoint(p, nullptr, waist, height - 52, edge, height - 65, edge, height);
    if (close) CGPathCloseSubpath(p);
    return p;
}

inline CGPoint origin(CGRect visible, CGFloat centerY) {
    CGFloat low = CGRectGetMinY(visible);
    CGFloat high = std::max(low, CGRectGetMaxY(visible) - height);
    return {CGRectGetMaxX(visible) - width, std::clamp(centerY - height / 2, low, high)};
}

inline bool inGlass(CGPathRef path, CGPoint point) {
    return CGRectContainsPoint(CGRectMake(0, 0, width, height), point)
        && CGPathContainsPoint(path, nullptr, point, false);
}

constexpr CGFloat hysteresis = 6, breath = 1.5;

inline bool nearWindow(CGRect frame, CGPoint p, CGFloat inset = hysteresis) {
    return p.x >= frame.origin.x - inset && p.x < frame.origin.x + frame.size.width + inset
        && p.y >= frame.origin.y - inset && p.y < frame.origin.y + frame.size.height + inset;
}

inline bool crossedThreshold(CGPoint start, CGPoint now) {
    CGFloat dx = now.x - start.x, dy = now.y - start.y;
    return dx * dx + dy * dy >= 25;
}

inline CGFloat ratio(CGRect visible, CGFloat bottom) {
    CGFloat travel = visible.size.height - height;
    return travel > 0 ? std::clamp((bottom - visible.origin.y) / travel, 0., 1.) : .5;
}

inline CGFloat centerY(CGRect visible, CGFloat ratio) {
    return visible.origin.y + height / 2 + std::max(0., visible.size.height - height) * ratio;
}
}
