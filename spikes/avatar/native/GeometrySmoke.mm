#import "DesktopGeometry.h"
#import "DesktopAppearance.h"
#import "../pet/ProactiveCompanion.h"
#include <cassert>
#include <initializer_list>

static void appearance() {
    for (NSNumber *n in @[@(-5),@0,@3,@15,@100,@250])
        assert(petOpacityPercent(n) == clampPetOpacity(n.integerValue));
    assert(clampPetOpacity(-5)==3 && clampPetOpacity(0)==3 && clampPetOpacity(250)==100);
    assert(petOpacityPercent(nil)==100 && petOpacityPercent(@"30")==100);
    for (id bad in @[@YES,@NO,@30.0,@30.5,@(NAN),@(INFINITY),@[],@{}])
        assert(petOpacityPercent(bad)==100);
    DesktopAppearance defaults;
    assert([DesktopAppearance::read(nil).dictionary() isEqual:defaults.dictionary()]);
    DesktopAppearance prefs = {2,40,YES,YES,UINT32_MAX,{.25,.75}};
    NSURL *file = [NSURL fileURLWithPath:[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString]];
    for (NSInteger step = 0; step < 4; ++step) {
        prefs.zoomStep = step;
        assert([prefs.dictionary() writeToURL:file atomically:YES]);
        auto restored = DesktopAppearance::read([NSDictionary dictionaryWithContentsOfURL:file error:nil]);
        assert([restored.dictionary() isEqual:prefs.dictionary()]);
        assert(restored.positionLocked && restored.hasSavedPlacement && restored.opacityPercent==40);
    }
    assert([NSFileManager.defaultManager removeItemAtURL:file error:nil]);
    for (id bad in @[@(-1),@(1.1),@(NAN),@YES,@"0"]) {
        NSMutableDictionary *damaged = [prefs.dictionary() mutableCopy];
        damaged[@"anchorX"] = bad;
        assert(!DesktopAppearance::read(damaged).hasSavedPlacement);
    }
    for (id bad in @[@0,@(-1),@4294967296LL,@1.5,@YES,@"1"]) {
        NSMutableDictionary *damaged = [prefs.dictionary() mutableCopy];
        damaged[@"displayID"] = bad;
        assert(!DesktopAppearance::read(damaged).hasSavedPlacement);
    }
    puts("appearance: opacity, malformed values and atomic multi-field roundtrip passed");
}

int main() {
    @autoreleasepool { appearance(); }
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
    NSArray *screens = @[@51,@73];
    assert([desktopDisplay(@[@51],@51,@73,NO) isEqual:@51]);
    assert([desktopDisplay(screens,@51,@73,NO) isEqual:@73]);
    assert([desktopDisplay(screens,@51,@51,YES) isEqual:@73]);
    assert([desktopDisplay(screens,@51,@73,YES) isEqual:@51]);
    assert(NSEqualPoints(desktopAnchor(work,work),NSZeroPoint));
    NSRect main = NSMakeRect(0,26,1024,700);
    NSPoint anchor = NSMakePoint(.25,.75);
    for (NSRect screen : {main,work,main}) {
        NSRect restored = desktopFrame(screen,pixels,1.5,NSZeroRect);
        restored.origin = desktopRestore(screen,restored.size,anchor);
        assert(NSContainsRect(screen,restored) && NSEqualPoints(desktopAnchor(screen,restored),anchor));
        restored.origin = desktopRestore(screen,restored.size,NSMakePoint(-1,2));
        assert(NSMinX(restored)==NSMinX(screen) && NSMaxY(restored)==NSMaxY(screen));
    }
    puts("geometry: negative origin, disconnect, soft snap, zoom and tip passed");
}
