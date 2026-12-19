#pragma once

#import "PerchDockAnchor.h"
#include <algorithm>

namespace perch {
constexpr CGFloat width = 132, height = 260, depth = 57, lift = 12;

inline CGFloat direction(PerchDockSide side) { return side == PerchLeft ? -1 : 1; }

inline CGFloat dockX(CGFloat rightX, PerchDockSide side) {
    return side == PerchLeft ? width - rightX : rightX;
}

inline CGPoint peak(CGFloat extension, PerchDockSide side) {
    return {dockX(width - depth - extension, side), height / 2};
}

inline CGRect safeFrame(CGRect frame, CGRect visible, NSEdgeInsets insets) {
    CGRect safe = CGRectMake(frame.origin.x + insets.left, frame.origin.y + insets.bottom,
                             frame.size.width - insets.left - insets.right,
                             frame.size.height - insets.top - insets.bottom);
    return CGRectIntersection(visible, safe);
}

// Bottom-left origin. Only the fill closes along the screen edge.
inline CGPathRef contour(CGFloat extension, bool close, PerchDockSide side = PerchRight) CF_RETURNS_RETAINED {
    CGMutablePathRef p = CGPathCreateMutable();
    const CGFloat edge = dockX(width, side), waist = peak(extension, side).x;
    CGPathMoveToPoint(p, nullptr, edge, 0);
    CGPathAddCurveToPoint(p, nullptr, edge, 65, waist, 52, waist, height / 2);
    CGPathAddCurveToPoint(p, nullptr, waist, height - 52, edge, height - 65, edge, height);
    if (close) CGPathCloseSubpath(p);
    return p;
}

inline CGPoint origin(CGRect visible, CGFloat centerY, PerchDockSide side = PerchRight) {
    CGFloat low = CGRectGetMinY(visible);
    CGFloat high = std::max(low, CGRectGetMaxY(visible) - height);
    CGFloat x = side == PerchLeft ? CGRectGetMinX(visible) : CGRectGetMaxX(visible) - width;
    return {x, std::clamp(centerY - height / 2, low, high)};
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
