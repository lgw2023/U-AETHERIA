#pragma once

#import "PerchDockAnchor.h"
#include <algorithm>

namespace perch {
constexpr CGFloat width = 132, height = 260, depth = 57, lift = 12, pocket = 24;

inline NSRect pillFrame(NSRect safe, NSRect perch, PerchDockSide side, CGFloat h = 76) {
    CGFloat available = side == PerchRight ? NSMinX(perch)-NSMinX(safe) : NSMaxX(safe)-NSMaxX(perch);
    CGFloat w = std::min(266., available+4);
    if (w < 176 || NSHeight(safe) < h) return NSZeroRect;
    CGFloat x = side == PerchRight ? NSMinX(perch)-w+8 : NSMaxX(perch)-8;
    CGFloat y = std::clamp(NSMidY(perch)+12-h/2, NSMinY(safe), NSMaxY(safe)-h);
    return NSMakeRect(x,y,w,h);
}

inline CGFloat direction(PerchDockSide side) { return side == PerchLeft ? -1 : 1; }

inline CGFloat dockX(CGFloat rightX, PerchDockSide side) {
    return side == PerchLeft ? width - rightX : rightX;
}

inline CGPoint peak(CGFloat extension, PerchDockSide side) {
    return {dockX(width - depth - extension, side), height / 2};
}

// Sample the lower glass cubic so the star travels along the moving rim.
inline CGPoint glintPoint(CGFloat extension, PerchDockSide side, bool reduced) {
    CGFloat u = reduced ? .437 : .437 - .034*extension/lift, v = 1-u;
    return {dockX(width-(depth+extension)*u*u*(3-2*u),side),
            195*u*v*v+156*u*u*v+height/2*u*u*u};
}

// A short reversal should not replay an entire opening spring. Keep excursions
// between whisper and blade proportional to the remaining frame distance too.
inline CGFloat morphDuration(CGRect from, CGRect to, CGFloat start, CGFloat end, CGRect compact, CGRect blade) {
    CGFloat duration = start == end ? .36 : (end ? .46 : .39);
    auto travel = [](CGRect a, CGRect b) {
        return std::max({fabs(CGRectGetWidth(a)-CGRectGetWidth(b)),fabs(CGRectGetMinY(a)-CGRectGetMinY(b)),
                         fabs(CGRectGetMaxY(a)-CGRectGetMaxY(b))});
    };
    CGFloat fraction = start == end ? travel(from,to)/std::max(1.,travel(compact,blade)) : fabs(end-start);
    return duration * (.35 + .65*sqrt(std::min(1.,fraction)));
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

constexpr CGFloat expandedWidth = 448, expandedHeight = 552, margin = 72;

constexpr CGFloat restInset = 34, ledge = 76 + restInset, restCenter = margin + 69;

inline CGRect expandedFrame(PerchDockAnchor a, bool dual = false) {
    const CGRect safe = a.safeFrame;
    CGFloat w = std::min(expandedWidth, safe.size.width);
    CGFloat h = std::min(expandedHeight + (dual ? restInset : 0), safe.size.height);
    CGFloat x = a.side == PerchLeft ? CGRectGetMinX(safe) : CGRectGetMaxX(safe) - w;
    CGFloat y = std::clamp(a.peakCenter.y - h / 2, CGRectGetMinY(safe), CGRectGetMaxY(safe) - h);
    return CGRectMake(x, y, w, h);
}

// Leave breathing room around both tips. The transparent portrait overhang
// is outside the 412 pt reading surface, but inside the safe frame.
inline CGRect bladeFrame(CGRect safe, PerchDockSide side) {
    CGFloat w = std::min(412 + margin, safe.size.width);
    CGFloat gap = std::min(14., safe.size.height / 4);
    return CGRectMake(side == PerchLeft ? CGRectGetMinX(safe) : CGRectGetMaxX(safe) - w,
                      CGRectGetMinY(safe) + gap, w, safe.size.height - 2 * gap);
}

inline CGFloat mix(CGFloat a, CGFloat b, CGFloat t) { return a + (b - a) * t; }

// Split each original cubic at 1/2 and 3/4. Matching control points let
// the edge, shoulder and wall unfold without changing the M3 silhouette.
inline CGPathRef liquid(CGSize size, CGFloat extension, CGFloat t, bool close,
                        PerchDockSide side, bool dual = false) CF_RETURNS_RETAINED {
    if (!t) return contour(extension, close, side);
    CGFloat w = size.width, h = size.height;
    CGFloat d = depth + extension, span = width - margin + (w - width) / t;
    CGFloat mid = h / 2;
    CGPoint target[] = {
        {0,0}, {0,23}, {14,32}, {43,32},
        {span * .43,32}, {span - 58,32}, {span - 25,50},
        {span,63.64}, {span,96}, {span,mid}
    };
    CGMutablePathRef path = CGPathCreateMutable();
    // Coordinates measured inward from the hardware edge.
    for (int half : {0,1}) {
        // Flat landing for the palms. Keep the edge tip and round the
        // far shoulder with a horizontal tangent into the vertical wall.
        if (dual && half) {
            for (int i = 1; i <= 8; ++i) target[i].y += restInset;
            target[6] = {span - 38,32 + restInset};
            target[7] = {span,32 + restInset};
        }
        CGPoint points[10];
        for (int i = 0; i < 10; ++i) {
            int segment = std::min(i / 3, 2);
            CGFloat knots[] = {0, .5, .75, 1};
            CGFloat a = knots[segment], b = knots[segment + 1];
            CGFloat u = i % 3 == 2 || i == 9 ? b : a, v = 1 - u;
            CGFloat k = (i % 3 == 1 ? 1 : i % 3 == 2 ? -1 : 0) * (b - a);
            CGFloat x = d * (u*u*(3-2*u) + k*2*u*v);
            CGFloat y = 195*u*v*v + 156*u*u*v + 130*u*u*u + k*(65*v*v - 26*u*v + 78*u*u);
            x = mix(x, target[i].x, t);
            y = i == 9 ? mid : mix(y, target[i].y + (half ? 44. : 0.), t);
            points[half ? 9-i : i] = {side == PerchLeft ? x : w-x, half ? h-y : y};
        }
        if (!half) CGPathMoveToPoint(path, nullptr, points[0].x, points[0].y);
        for (int i : {1,4,7}) {
            CGPathAddCurveToPoint(path, nullptr, points[i].x, points[i].y,
                points[i+1].x, points[i+1].y, points[i+2].x, points[i+2].y);
        }
    }
    if (close) CGPathCloseSubpath(path);
    return path;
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
