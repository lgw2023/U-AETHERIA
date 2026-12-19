#import "DesktopGeometry.h"
#import "../pet/ProactiveCompanion.h"
#include <cassert>

int main() {
    NSRect work = NSMakeRect(-1440,-90,1440,860);
    NSSize pixels = NSMakeSize(576,768);
    NSRect frame = desktopFrame(work,pixels,1,NSZeroRect);
    assert(frame.size.height == 280);
    assert(edgeDistance(5)==0 && edgeDistance(12)==6 && edgeDistance(19)==19);
    assert(NSEqualPoints(desktopOrigin(work,frame.size,NSMakePoint(-1436,-85),YES),work.origin));
    frame.origin = desktopOrigin(work,frame.size,NSMakePoint(-215,900),YES);
    assert(NSMaxX(frame)==0 && NSMaxY(frame)==NSMaxY(work));
    for (int step=0; step<4; ++step) {
        frame = desktopFrame(work,pixels,.75+.25*step,frame);
        assert(NSMaxX(frame)==0 && frame.size.height==210+70*step && NSContainsRect(work,frame));
        NSSize tip = NSMakeSize(340,120);
        NSPoint p = companionOrigin(work,frame,tip);
        assert(p.x==NSMinX(frame)-tip.width-10 && NSContainsRect(work,NSMakeRect(p.x,p.y,340,120)));
        NSRect remaining = NSMakeRect(0,25,512,320);
        assert(NSContainsRect(remaining,desktopFrame(remaining,pixels,1.5,frame)));
    }
    puts("geometry: negative origin, disconnect, soft snap, zoom and tip passed");
}
