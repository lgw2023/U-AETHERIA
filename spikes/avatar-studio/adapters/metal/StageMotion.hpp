#pragma once
static inline NSString *faceName(int n) {
    return (@[@"baseE02",@"baseE01",@"baseE03",@"baseE04",@"baseE05",@"baseE06",
              @"baseE07",@"baseE08",@"workW01",@"workE01",@"workE07"])[n];
}
// Copied with the candidate frame. Advance only on successful publication.
struct StageMotion {
    NSDictionary *index = nil;
    double blinkAt = 0, hold = -1, speechAt = -1;
    int expression = 0;
    void step(Pose &p, double t, Event event, NSDictionary *packet, bool greeting) {
        bool speaking = [packet[@"phase"] isEqual:@"speaking"];
        bool listening = [packet[@"phase"] isEqual:@"listening"];
        id style = packet[@"style"];
        id mood = style == NSNull.null ? nil : style[@"state"];
        if (event.type == Input::press) {
            expression = (expression+1)%11;
            hold = t+4;
        }
        if (speaking && speechAt < 0) speechAt = t;
        if (!speaking) speechAt = -1;
        if (speaking) {
            double u = t-speechAt;
            p.open = (.5-.5*cos(u*2*M_PI*3.7))*(.64+.25*sin(11*u));
            p.smile = [mood isEqual:@"engaged"] ? .84 : .22;
        }
        p.face = speaking ? 0 : t < hold ? expression : listening ? 6 :
                 [mood isEqual:@"engaged"] ? 1 : [mood isEqual:@"fading"] ? 4 : 0;
        if (!blinkAt || t >= blinkAt+.22) blinkAt = t+4+arc4random_uniform(5001)*.001;
        if (!p.face && t >= blinkAt) {
            double ms = (t-blinkAt)*1000;
            p.blink = ms < 70 ? 1 : ms < 150 ? 2 : 1;
        }
    }
};
