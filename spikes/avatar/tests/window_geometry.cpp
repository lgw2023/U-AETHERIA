#include "../pet/Geometry.hpp"
#include <cassert>

int main() {
    using namespace Pet;
    const auto initial = place(defaultPlacement, {0, 0, 2560, 1400});
    assert(initial.w == 186 && initial.h == 248 && initial.x > 2200 && initial.y < 20);
    Rect left{-1920, -100, 1920, 1040}, retina{1440, 80, 1440, 860};
    auto anchor = remember({-670, 200, 384, 512}, left);
    auto restored = place(anchor, left);
    assert(std::abs(restored.x + 670) < .01 && std::abs(restored.y - 200) < .01);
    auto moved = place(anchor, retina);
    assert(moved.w == 384 && moved.x >= 1440 && moved.x + moved.w <= 2880);
    auto safe = place({NAN, INFINITY, -1}, {0, 23, 320, 200});
    assert(safe.x >= 0 && safe.y >= 23 && safe.h <= 200 && safe.w <= 320);
    // Explicit resize and reset share these constraints even on a small replacement display.
    const Rect narrow{-480, 48, 280, 160};
    const auto fit = place(defaultPlacement, narrow);
    assert(fit.w == 120 && fit.h == 160 && fit.x >= narrow.x && fit.y == narrow.y);
    assert(place({.5, .5, 80}, left).w == 144);
    assert(place({.5, .5, 1000}, {0, 0, 2560, 1400}).w == 840);
    Gesture drag(20, 30);
    assert(!drag.move(23, 31) && drag.move(28, 30) && drag.move(20, 30));
    assert(!drag.tap());
    Gesture click(0, 0);
    assert(!click.move(1, 1) && click.tap());
}
