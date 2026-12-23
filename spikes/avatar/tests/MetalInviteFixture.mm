#import "../pet/ProactiveCompanion.h"
#include "../../avatar-studio/adapters/metal/Visibility.hpp"
#include <cassert>
#include <initializer_list>

int main() {
    const auto visible = NSWindowOcclusionStateVisible;
    assert(metalVisible(true, false, false, true, visible));
    for (unsigned flags = 0; flags < 32; ++flags) {
        assert(metalVisible(flags&1, flags&2, flags&4, flags&8,
                            flags&16 ? visible : NSWindowOcclusionState(0)) == (flags == 25));
    }
    NSSize size = NSMakeSize(370, 230);
    for (auto work : {NSMakeRect(-1600, -300, 1600, 900), NSMakeRect(0, 80, 1920, 980),
                      NSMakeRect(160, 1100, 1024, 748)}) {
        for (int x : {0, 380, 400, int(work.size.width)-210}) {
            for (int y : {-100, 50, int(work.size.height)-180}) {
                NSRect anchor = NSMakeRect(NSMinX(work)+x, NSMinY(work)+y, 210, 280);
                NSRect tip = {companionOrigin(work, anchor, size), size};
                assert(NSContainsRect(work, tip));
                assert(!NSIntersectsRect(anchor, tip));
                assert(x >= 380 ? NSMaxX(tip)+10 == NSMinX(anchor) : NSMinX(tip) == NSMaxX(anchor)+10);
            }
        }
    }
}
