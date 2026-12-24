// Compile only for local acceptance. No event monitor or desktop capture.
#include "AppearanceExercise.inc"
- (void)exercise:(NSPanel *)panel {
    config = @{@"probe":@YES};
    NSString *mode = NSProcessInfo.processInfo.environment[@"NATIVE_EXERCISE"];
#ifdef AETHERIA_SIDE_DOCK
    if ([mode isEqual:@"dock-live"]) [self exerciseLiveDock];
    if ([mode isEqual:@"dock"]) [self exerciseDock];
#endif
    if ([mode isEqual:@"appearance"] && !_bundled) [self exerciseAppearance:panel];
    if ([mode isEqual:@"switch"]) {
        NSString *first = _activeStage;
        __block NSString *second;
        __block int step = 0;
        __block NSInteger frames = 0;
        [NSTimer scheduledTimerWithTimeInterval:.25 repeats:YES block:^(NSTimer *timer) {
            NSDictionary *health = self.health();
            if (self->_switching || [health[@"frames"] integerValue] < frames+5 || !panel.visible) return;
            NSCAssert([health[@"poolPeak"] unsignedIntegerValue] <= (24u<<20), @"LRU");
            frames = [health[@"frames"] integerValue];
            fprintf(stderr,"switch step=%d pid=%d frames=%ld active=%.8s peak=%lu\n",step,getpid(),
                    (long)frames,self->_activeStage.UTF8String,(unsigned long)[health[@"poolPeak"] unsignedIntegerValue]);
            if (step==0) {
                NSCAssert(first.length && self->_stages, @"signed start");
                [self changeAvatar:[self->_root stringByAppendingPathComponent:@"second.avatar"] key:nil];
            } else if (step==1) {
                second = self->_activeStage;
                NSCAssert(![second isEqual:first] && self->_stages.numberOfItems==4, @"second package");
                NSDictionary *bad = [self loadStage:[self->_root stringByAppendingPathComponent:@"bad.avatar"] key:nil];
                NSString *key = nil, *status = nil;
                NSCAssert(bad[@"error"] && verifiedStage(self->_root,self->_stageRoot,&status,&key) &&
                    [key isEqual:second], @"signed broken package must not replace current");
                NSInteger index = [self->_stages indexOfItemWithRepresentedObject:first];
                NSCAssert(index >= 0, @"library");
                [self->_stages performActionForItemAtIndex:index];
            } else {
                NSCAssert([self->_activeStage isEqual:first], @"menu restore");
                NSString *file = stagePath(self->_root,second);
                NSCAssert([[@"invalid" dataUsingEncoding:NSUTF8StringEncoding] writeToFile:file atomically:YES],
                          @"corrupt test copy");
                NSCAssert([self loadStage:nil key:second][@"error"], @"reject tamper");
                fprintf(stderr,"switch complete: two signed packages, invalid render, menu restore, tamper, frames=%ld\n",
                        (long)frames);
                [timer invalidate];
            }
            ++step;
        }];
    }
    if ([mode isEqual:@"desktop"]) {
        __block int step = 0;
        __block NSInteger hits, misses;
        [NSTimer scheduledTimerWithTimeInterval:.4 repeats:YES block:^(NSTimer *t) {
            if (!self->_companion.binding.count || !panel.visible || ![self.health()[@"frames"] integerValue]) return;
            NSView *view = panel.contentView;
            NSArray *buttons = self->_badges.contentView.subviews;
            if (step && step <= 4) {
                NSCAssert([[view valueForKey:@"hits"] integerValue] > hits &&
                          [[view valueForKey:@"misses"] integerValue] > misses, @"scaled alpha");
            }
            if (step < 4) {
                if (step==1) {
                    panel.ignoresMouseEvents = NO;
                    CGEventRef event = CGEventCreateScrollWheelEvent(nullptr,kCGScrollEventUnitLine,1,1);
                    [view scrollWheel:[NSEvent eventWithCGEvent:event]];
                    CFRelease(event);
                } else [self->_sizes performActionForItemAtIndex:step];
                NSCAssert(self.zoom==.75+.25*step && self->_badges.visible &&
                    !NSIntersectsRect(panel.frame,self->_badges.frame), @"zoom and strip");
                hits = [[view valueForKey:@"hits"] integerValue];
                misses = [[view valueForKey:@"misses"] integerValue];
                for (double u : {.01,.5}) {
                    NSPoint pt = NSMakePoint(view.bounds.size.width*u,view.bounds.size.height*(1-u));
                    for (auto type : {NSEventTypeLeftMouseDown,NSEventTypeLeftMouseUp}) {
                        NSEvent *e = [NSEvent mouseEventWithType:type location:pt modifierFlags:0 timestamp:0
                            windowNumber:panel.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1];
                        if (type==NSEventTypeLeftMouseDown) [view mouseDown:e]; else [view mouseUp:e];
                    }
                }
            } else if (step==4) {
                [buttons[0] performClick:nil];
                NSCAssert(self->_commands[0].state && !self->_companion.presentationScope(), @"quiet");
                [buttons[0] performClick:nil];
                [buttons[2] performClick:nil];
                NSCAssert(self.passThrough && self->_commands[2].state && panel.ignoresMouseEvents, @"pass");
                NSButton *escape = buttons[2];
                NSCAssert([escape.title containsString:@"关闭"] && escape.imagePosition != NSImageOnly &&
                    NSContainsRect(self->_badges.contentView.bounds,escape.frame) &&
                    !NSIntersectsRect(escape.frame,[buttons[3] frame]), @"visible escape");
                [escape performClick:nil];
                NSCAssert(!escape.title.length && self->_badges.frame.size.width==100, @"compact strip");
                NSCAssert(!self.passThrough && !self->_quiet, @"restore");
                fprintf(stderr,"zoom: 4 scales, wheel, GPU alpha, quiet and pass passed\n");
                exerciseDrop(panel,self->_chat,self->_root);
                [buttons[3] performClick:nil];
            } else if (step==5) {
                id persona = [self->_chat valueForKey:@"persona"];
                if ([[persona valueForKey:@"pane"] integerValue]!=6 || ![[persona valueForKey:@"window"] isVisible]) return;
                fprintf(stderr,"inbox visible\n");
                if (![self->_currentStatus[@"settings"][@"enabled"] boolValue]) { self->_nextStatus = 0; return; }
                [buttons[1] performClick:nil];
            } else if (step==6) {
                if (!self->_commands[1].state) return;
                [buttons[1] performClick:nil];
            } else {
                if (self->_commands[1].state) return;
                fprintf(stderr,"pause, resume and desktop complete\n");
                [t invalidate];
            }
            ++step;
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
                [self->_sizes performActionForItemAtIndex:3];
            } else {
                [self->_companion probe:@{@"action":@"close"}];
                NSCAssert(!tip.visible, @"close revokes draw");
                [timer invalidate];
            }
        }];
    }
    if ([mode isEqual:@"audio"]) {
        // Synthetic Core and isolated profile. Test the UI boundary without
        // prompting for Focus access or driving a physical output device.
        __block NSInteger deliveries = 0, stops = 0;
        __weak Desktop *weak = self;
        _chat.readReply = ^(NSString *text) {
            NSCAssert(text.length && weak.audio.readReplies, @"opted-in reply");
            ++deliveries;
        };
        _chat.stopAudio = ^{ ++stops; [weak.audio stop]; };
        __block int step = 0;
        [NSTimer scheduledTimerWithTimeInterval:.25 repeats:YES block:^(NSTimer *timer) {
            if (!self->_companion.binding.count) return;
            NSMenu *menu = self->_sounds;
            if (!step) {
                NSCAssert(!self.audio.readReplies && self.audio.feedback && !self.audio.muted, @"audio defaults");
                [menu performActionForItemAtIndex:1];
                [[menu itemAtIndex:3].submenu performActionForItemAtIndex:1];
                [[menu itemAtIndex:4].submenu performActionForItemAtIndex:0];
                NSCAssert(self.audio.rate == .4f && self.audio.volume == .2f, @"rate and volume");
                [menu performActionForItemAtIndex:0];
                NSCAssert(self.audio.muted, @"mute");
                [menu performActionForItemAtIndex:0];
                [self shortcut:self->_commands[0]];
                NSCAssert(self.audio.quiet, @"quiet");
                [self shortcut:self->_commands[0]];
                [self chat:nil];
            } else if (step == 1) {
                [self->_chat probe:@{@"chat":@"inspect"}];
                if (!chatReady) return;
                NSTextView *input = [self->_chat valueForKey:@"input"];
                [input.window makeFirstResponder:input];
                NSEvent *shortcut = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint
                    modifierFlags:NSEventModifierFlagCommand timestamp:0 windowNumber:input.window.windowNumber
                    context:nil characters:@"\r" charactersIgnoringModifiers:@"\r" isARepeat:NO keyCode:36];
                [input setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
                NSCAssert(![input performKeyEquivalent:shortcut] && input.hasMarkedText, @"keep IME composition");
                [input insertText:@"你好" replacementRange:NSMakeRange(NSNotFound,0)];
                [input insertNewline:nil];
                NSCAssert([input.string hasSuffix:@"\n"], @"Return inserts a newline");
                NSCAssert([input performKeyEquivalent:shortcut], @"Command-Return sends");
                fprintf(stderr,"composer: marked text, newline and shortcut passed\n");
            } else if (step == 2) {
                if (!deliveries) return;
            } else if (step == 7) {
                NSCAssert(deliveries == 1, @"no snapshot replay");
                stops = 0;
                [self->_chat probe:@{@"chat":@"input",@"text":@"下一条"}];
                NSCAssert(stops, @"typing stops");
                stops = 0;
                [self->_chat probe:@{@"chat":@"close"}];
                NSCAssert(stops, @"close stops");
                fprintf(stderr,"audio menu, single reply, typing and close passed\n");
                [timer invalidate];
            }
            ++step;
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
