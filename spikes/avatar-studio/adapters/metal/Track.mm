#import <Foundation/Foundation.h>
#include "Motion.hpp"
int main(int argc, char **argv) {
    @autoreleasepool {
        Motion m;
        if (argc == 2) {
            char key[16];
            double t, x;
            for (int k = 0; scanf("%lf %15s %lf", &t, key, &x) == 3; k++) {
                const char *names[] = {"none","press","touch","redirect","move","release","cancel"};
                int i = 0;
                while (i < 7 && strcmp(key,names[i])) i++;
                check(i < 7 && abs(x) <= 1, "event");
                Pose p;
                if (!m.next(t, {Input(i),x}, p)) continue;
                printf("%d %.15f %.15f %s %d\n", k,p.h,p.g,m.attention.name(),m.attention.interrupt);
                m.shown = p;
                m.last = t;
            }
            return 0;
        }
        for (int k = 0; k <= 11040; k++) {
            double t = k / 60.;
            bool tap = k >= 180 && (k - 180) % 300 == 0 && k < 10980;
            Pose p;
            if (!m.next(t, {tap ? Input::touch : Input::none}, p))
                continue;
            printf("%d %.15f %.15f %d\n", k, p.h, p.g, p.touch);
            m.shown = p;
            m.last = t;
        }
    }
}
