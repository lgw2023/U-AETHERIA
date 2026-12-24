#pragma once
#import "PetOpacity.h"

struct DesktopAppearance {
    NSInteger zoomStep = 1;
    NSInteger opacityPercent = 100;
    BOOL positionLocked = NO;
    BOOL hasSavedPlacement = NO;
    uint32_t displayID = 0;
    NSPoint anchor = {};

    NSDictionary *dictionary() const {
        return @{@"zoomStep":@(zoomStep), @"opacityPercent":@(opacityPercent),
                 @"positionLocked":@(positionLocked), @"hasSavedPlacement":@(hasSavedPlacement),
                 @"displayID":@(displayID), @"anchorX":@(anchor.x), @"anchorY":@(anchor.y)};
    }

    static DesktopAppearance read(NSDictionary *saved) {
        DesktopAppearance prefs;
        id zoom = saved[@"zoomStep"];
        if (petInteger(zoom) && [@[@0,@1,@2,@3] containsObject:zoom])
            prefs.zoomStep = [zoom integerValue];
        prefs.opacityPercent = petOpacityPercent(saved[@"opacityPercent"]);
        prefs.positionLocked = saved[@"positionLocked"] == (__bridge id)kCFBooleanTrue;
        id screen = saved[@"displayID"], x = saved[@"anchorX"], y = saved[@"anchorY"];
        if (saved[@"hasSavedPlacement"] == (__bridge id)kCFBooleanTrue && petInteger(screen) &&
            [screen doubleValue] > 0 && [screen doubleValue] <= UINT32_MAX &&
            petNumber(x) && petNumber(y) &&
            [x doubleValue] >= 0 && [x doubleValue] <= 1 && [y doubleValue] >= 0 && [y doubleValue] <= 1) {
            prefs.hasSavedPlacement = YES;
            prefs.displayID = [screen unsignedIntValue];
            prefs.anchor = NSMakePoint([x doubleValue], [y doubleValue]);
        }
        return prefs;
    }
};
