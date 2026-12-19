// Compile only for local acceptance. No event monitor or desktop capture.
- (void)exercise:(NSPanel *)panel {
    config = @{@"probe":@YES};
    NSString *mode = NSProcessInfo.processInfo.environment[@"NATIVE_EXERCISE"];
    if ([mode isEqual:@"desktop"]) {
        [NSTimer scheduledTimerWithTimeInterval:.25 repeats:YES block:^(NSTimer *t) {
            if (!self->_companion.binding.count || !panel.visible) return;
            [t invalidate];
            exerciseDrop(panel,self->_chat,self->_root);
        }];
    }
    if ([mode isEqual:@"undrawn"]) [_companion probe:@{@"action":@"skip_draw"}];
    if ([mode isEqual:@"invite"]) {
        __block NSInteger step = 0;
        [NSTimer scheduledTimerWithTimeInterval:.1 repeats:YES block:^(NSTimer *timer) {
            NSDictionary *m = [self->_companion metrics];
            if (![m[@"event_displayed"] boolValue]) return;
            NSWindow *tip = [NSApp windowWithWindowNumber:[m[@"tip_window"] integerValue]];
            NSPoint origin = companionOrigin(panel.screen.visibleFrame,panel.frame,tip.frame.size);
            NSCAssert(tip.visible && NSEqualPoints(origin,tip.frame.origin), @"anchor");
            fprintf(stderr,"display %ld at %.1f %.1f\n",(long)step,origin.x,origin.y);
            if (!step++) {
                [panel setFrameOrigin:NSMakePoint(panel.frame.origin.x-80,panel.frame.origin.y+32)];
                NSCAssert(!tip.visible, @"move revokes draw");
            } else {
                [self->_companion probe:@{@"action":@"close"}];
                NSCAssert(!tip.visible, @"close revokes draw");
                [timer invalidate];
            }
        }];
    }
    if ([mode isEqual:@"chat"]) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,3*NSEC_PER_SEC),dispatch_get_main_queue(),^{
            NSView *view = panel.contentView;
            NSCAssert(view.menu == self->_item.menu && self->_item.button.image, @"shared native menu");
            panel.ignoresMouseEvents = NO;
            id observer = [NSNotificationCenter.defaultCenter addObserverForName:NSMenuDidBeginTrackingNotification
                object:view.menu queue:nil usingBlock:^(NSNotification *n) {
                    fprintf(stderr,"right-click menu\n");
                    [NSRunLoop.mainRunLoop addTimer:[NSTimer timerWithTimeInterval:.15 repeats:NO block:^(NSTimer *t){
                        [view.menu cancelTracking];
                    }] forMode:NSRunLoopCommonModes];
                }];
            [view rightMouseDown:[NSEvent mouseEventWithType:NSEventTypeRightMouseDown
                location:NSMakePoint(50,80) modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
                windowNumber:panel.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1]];
            [NSNotificationCenter.defaultCenter removeObserver:observer];
            [view.menu performActionForItemAtIndex:0];
        });
        [NSTimer scheduledTimerWithTimeInterval:.5 repeats:YES block:^(NSTimer *t) {
            if (!self->_chat.occupiesPresentation) return;
            [self->_chat probe:@{@"chat":@"inspect"}];
            if (!chatReady) return;
            [t invalidate];
            [self->_chat probe:@{@"chat":@"input",@"text":@"请用两句话讲讲小鱼和星星的故事。"}];
            [self->_chat probe:@{@"chat":@"send"}];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,45*NSEC_PER_SEC),dispatch_get_main_queue(),^{
                [self->_chat probe:@{@"chat":@"close"}];
            });
        }];
    }
}
