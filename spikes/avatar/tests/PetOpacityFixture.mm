#import "../pet/PetOpacity.h"
#import "../pet/PetSettingsWindow.h"
#include <cassert>
#include <initializer_list>

static NSControl *findControl(NSView *view, NSString *key) {
    if ([view isKindOfClass:NSControl.class] && [view.identifier isEqual:key]) return (NSControl *)view;
    for (NSView *child in view.subviews) {
        NSControl *match = findControl(child, key);
        if (match) return match;
    }
    return nil;
}

int main() {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        NSPanel *pet = [[NSPanel alloc] initWithContentRect:NSMakeRect(0,0,186,248)
            styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:NO];
        PetSettingsWindow *settings = [[PetSettingsWindow alloc] initWithPerception:YES appearance:YES];
        NSSlider *slider = (NSSlider *)findControl(settings.contentView, @"opacity");
        NSButton *reset = (NSButton *)findControl(settings.contentView, @"reset_opacity");
        assert(slider && reset && slider.continuous && slider.minValue == 3 && slider.maxValue == 100);
        assert(slider.accessibilityLabel.length);
        assert(Pet::opacityPercent(nil) == 100);
        for (id bad in @[@0, @1, @101, @(NAN), @(INFINITY), @"3", @[], NSNull.null])
            assert(Pet::opacityPercent(bad) == 100);

        __block NSUInteger actions = 0;
        settings.perform = ^(NSString *command, NSNumber *value) {
            ++actions;
            if ([command isEqual:@"reset_opacity"]) Pet::applyOpacity(pet, @100);
            else {
                assert([command isEqual:@"opacity"]);
                Pet::applyOpacity(pet, value);
            }
        };
        auto refresh = [&] {
            [settings displayFlags:@{} size:pet.frame.size screen:@"Test" opacity:lround(100 * pet.alphaValue)
                canMove:NO gaze:NO expressions:YES resume:NO motion:@"" status:@"" saveFailed:NO];
        };
        refresh();
        assert(!reset.enabled && actions == 0 && slider.doubleValue == 100);
        for (BOOL pass : {NO, YES}) {
            pet.ignoresMouseEvents = pass;
            pet.level = pass ? NSFloatingWindowLevel : NSNormalWindowLevel;
            for (double value : {63.6, 25., 3.}) {
                slider.doubleValue = value;
                NSUInteger before = actions;
                [slider sendAction:slider.action to:slider.target];
                refresh();
                assert(actions == before + 1 && reset.enabled && slider.doubleValue == round(value));
                assert(fabs(pet.alphaValue - round(value) / 100.) < 0.0001);
                assert(settings.alphaValue == 1 && !settings.ignoresMouseEvents);
                assert(pet.ignoresMouseEvents == pass && pet.level == (pass ? NSFloatingWindowLevel : NSNormalWindowLevel));
            }
            [reset sendAction:reset.action to:reset.target];
            refresh();
            assert(pet.alphaValue == 1 && !reset.enabled && pet.ignoresMouseEvents == pass);
        }
        assert(!pet.visible && !settings.visible);
        puts("PASS: offline pet opacity controls, malformed preferences, reset and interaction independence");
    }
}
