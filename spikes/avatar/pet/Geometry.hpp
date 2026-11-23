#pragma once
#include <algorithm>
#include <cmath>

namespace Pet {
struct Rect {
    double x, y, w, h;
};
struct Anchor {
    double x, y, width;
};
// Window preference in AppKit points and fractions of the remaining visible work area.
inline constexpr Anchor defaultPlacement{.9743, .00955, 186};
inline constexpr double metalComparisonX = .94566;

inline double unit(double x, double fallback) { return std::isfinite(x) ? std::clamp(x, 0., 1.) : fallback; }
inline Anchor remember(Rect r, Rect work) {
    return {unit((r.x - work.x) / (work.w - r.w), 1), unit((r.y - work.y) / (work.h - r.h), 0), r.w};
}
// Cocoa screen points (including negative origins); backing pixels never enter preferences.
inline Rect place(Anchor a, Rect work) {
    double wanted = std::isfinite(a.width) && a.width > 0 ? a.width : defaultPlacement.width;
    double width = std::min({std::clamp(wanted, 144., 840.), work.w, work.h * .75});
    double height = width / .75;
    return {work.x + unit(a.x, defaultPlacement.x) * (work.w - width),
            work.y + unit(a.y, defaultPlacement.y) * (work.h - height), width,
            height};
}
class Gesture {
    double x, y;
    bool dragged = false;

  public:
    Gesture(double x = 0, double y = 0) : x(x), y(y) {}
    bool move(double px, double py) {
        dragged |= std::hypot(px - x, py - y) >= 5.;
        return dragged;
    }
    bool tap() const { return !dragged; }
};
} // namespace Pet
