#pragma once
#import <AppKit/AppKit.h>

static inline bool metalVisible(bool ordered, bool minimized, bool hidden, bool onSpace,
                                NSWindowOcclusionState occlusion) {
    return ordered && !minimized && !hidden && onSpace && (occlusion & NSWindowOcclusionStateVisible);
}
