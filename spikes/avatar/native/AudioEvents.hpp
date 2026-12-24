#pragma once
#import <AppKit/NSWorkspace.h>
#import <AVFoundation/AVFoundation.h>

// Owned by one playback or one capture generation. Notifications may arrive
// off main, so handlers must route work back to the owner's queue.
struct AudioEvents {
    id configuration = nil, sleep = nil;
    NSNotificationCenter *workspace = nil;

    void watchSleep(dispatch_block_t handler) {
        workspace = NSWorkspace.sharedWorkspace.notificationCenter;
        sleep = [workspace addObserverForName:NSWorkspaceWillSleepNotification object:nil queue:nil
                                  usingBlock:^(NSNotification *) { handler(); }];
    }
    void watchDevice(AVAudioEngine *engine, dispatch_block_t handler) {
        configuration = [NSNotificationCenter.defaultCenter
            addObserverForName:AVAudioEngineConfigurationChangeNotification object:engine queue:nil
            usingBlock:^(NSNotification *) { handler(); }];
    }
    void clear() {
        if (configuration) [NSNotificationCenter.defaultCenter removeObserver:configuration];
        if (sleep) [workspace removeObserver:sleep];
        configuration = sleep = workspace = nil;
    }
    ~AudioEvents() { clear(); }
};
