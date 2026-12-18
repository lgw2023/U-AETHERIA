#pragma once
#include <cmath>
#include <algorithm>
using namespace std;
static inline void check(bool ok, const char *why) {
    if (!ok) {
        fprintf(stderr, "rejected %s\n", why);
        exit(8);
    }
}
static bool exact(id d, NSArray *keys) {
    if (![d isKindOfClass:NSDictionary.class] || [d count] != keys.count)
        return false;
    for (NSString *k in keys)
        if (!d[k])
            return false;
    return true;
}
static bool hexID(id s, int n) {
    return [s isKindOfClass:NSString.class] && [s length] == n &&
           [s rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"]
                                          .invertedSet]
                   .location == NSNotFound;
}
static bool positive(id n) {
    return [n isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)n) != CFBooleanGetTypeID() &&
           [n doubleValue] > 0 && [n doubleValue] <= 9007199254740991. &&
           [n doubleValue] == [n longLongValue];
}
static double wall() { return NSDate.date.timeIntervalSince1970 * 1000; }
struct Pose {
    double h = 0, g = 0;
    bool touch = false;
};
static double smooth(double x) {
    x = clamp(x, 0., 1.);
    return x * x * (3 - 2 * x);
}
static double ease(double x) {
    x = clamp(x, 0., 1.);
    return x < .5 ? 2 * x * x : 1 - 2 * (1 - x) * (1 - x);
}
struct Motion {
    NSDictionary *binding, *packet = nil;
    NSMutableSet *seen = [NSMutableSet set], *retired = [NSMutableSet set];
    double invite = -1, start = -1, last = -1;
    Pose from, shown;
    bool changed = true;
    bool accept(NSDictionary *p, double now) {
        if (!exact(p, @[
                @"core_epoch", @"presentation_generation", @"sequence", @"command_id", @"expires_at",
                @"style", @"phase", @"invite"
            ]))
            return false;
        for (NSString *k in binding)
            if (![binding[k] isEqual:p[k]])
                return false;
        id seq = p[@"sequence"], cmd = p[@"command_id"], expiry = p[@"expires_at"], style = p[@"style"],
           phase = p[@"phase"], inv = p[@"invite"];
        if (!positive(p[@"presentation_generation"]) || !positive(seq) ||
            [seq longLongValue] <= [packet[@"sequence"] longLongValue] || !hexID(cmd, 64) ||
            [retired containsObject:cmd] || !positive(expiry) || [expiry doubleValue] <= now ||
            [expiry doubleValue] > now + 2000 ||
            ![@[ @"idle", @"listening", @"speaking" ] containsObject:phase])
            return false;
        if (style != NSNull.null &&
            (!exact(style, @[ @"state", @"intensity" ]) ||
             ![(@{@"engaged" : @"moderate", @"settled" : @"moderate", @"fading" : @"low"})[style[@"state"]]
                 isEqual:style[@"intensity"]]))
            return false;
        if (inv != NSNull.null &&
            (![phase isEqual:@"idle"] || !exact(inv, @[ @"event_id" ]) || !hexID(inv[@"event_id"], 32)))
            return false;
        if (packet && ![cmd isEqual:packet[@"command_id"]]) {
            [retired addObject:packet[@"command_id"]];
            invite = -1;
        }
        if (inv == NSNull.null || ![packet[@"invite"] isEqual:inv])
            invite = -1;
        if (inv != NSNull.null && ![seen containsObject:inv[@"event_id"]]) {
            [seen addObject:inv[@"event_id"]];
            invite = -2;
        }
        packet = p;
        changed = true;
        return true;
    }
    double expiry() { return [packet[@"expires_at"] doubleValue]; }
    bool active = false;
    bool next(double t, bool tap, Pose &p) {
        double u = fmod(t, 8.);
        auto pulse = [&](double a, double b, double c, double d) {
            return smooth((u - a) / b) - smooth((u - a - b - c) / d);
        };
        double h = .54 * pulse(.45, 1.2, .65, 1.1) - .42 * pulse(4.3, 1, .6, 1.35);
        double g = .55 * pulse(.25, .23, 1.8, .36) - .44 * pulse(4.1, .21, 1.44, .45);
        bool live = expiry() > wall(), speaking = false;
        if (live) {
            id style = packet[@"style"], s = style == NSNull.null ? nil : style[@"state"];
            if ([s isEqual:@"engaged"])
                g = g * 1.04 + .035;
            if ([s isEqual:@"settled"]) {
                h *= .85;
                g *= .9;
            }
            if ([s isEqual:@"fading"]) {
                h *= .8;
                g *= .8;
            }
            if ([packet[@"phase"] isEqual:@"listening"])
                g = .9 * g + .045;
            speaking = [packet[@"phase"] isEqual:@"speaking"];
            if (speaking) {
                double b = sin(4 * M_PI * t);
                g += .035 * b;
                h += .025 * (1 + b);
            }
        }
        if (!live || tap || start >= 0)
            invite = -1;
        if (invite == -2)
            invite = t;
        if (invite >= 0) {
            double r = (t - invite) / .6;
            if (r >= 1) {
                invite = -1;
                changed = true;
            } else {
                double c = pow(sin(M_PI * r), 2);
                h += .08 * c;
                g += .05 * c;
            }
        }
        if (tap) {
            start = t;
            from = shown;
        }
        // Center tap on a positive-only checked head. Breath and blink are bound to zero.
        if (start >= 0) {
            double age = t - start;
            if (age < 1.8 - 1e-10) {
                double fall = smooth((age - 1.08) / .72);
                h = age < .86 ? (from.h + (.58 - from.h) * ease(age / .34)) * (1 - ease((age - .46) / .40))
                              : max(h, 0.) * fall;
                g = age < .175 ? from.g * (1 - smooth(age / .175)) : g * fall;
            } else
                start = -1;
        }
        p = {max(0., h), g, start >= 0};
        double eye = abs(g - shown.g), head = abs(p.h - shown.h);
        bool due = changed || active != live || speaking || invite >= 0 || shown.touch || p.touch ||
                   last < 0 || eye > .052 || head > .012 ||
                   ((eye > .002 || head > .001) ? t * 1000 - last * 1000 >= 32
                                                : ((eye || head) && t * 1000 - last * 1000 >= 240));
        active = live;
        changed = false;
        return due;
    }
};
