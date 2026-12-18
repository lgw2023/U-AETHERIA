#import <Foundation/Foundation.h>
#include "Motion.hpp"
int main() {
    @autoreleasepool {
        Motion m;
        for (int k = 0; k <= 11040; k++) {
            double t = k / 60.;
            bool tap = k >= 180 && (k - 180) % 300 == 0 && k < 10980;
            Pose p;
            if (!m.next(t, tap, p))
                continue;
            printf("%d %.15f %.15f %d\n", k, p.h, p.g, p.touch);
            m.shown = p;
            m.last = t;
        }
    }
}
