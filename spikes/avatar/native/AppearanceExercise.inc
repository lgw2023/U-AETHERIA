// Test-only handshake with verify_appearance.py. Each marker is created only
// after the external observer has checked the previous helper's actual PID.
- (void)exerciseContext {
    __block int index = 0, step = 0;
    ProactiveCompanion *companion = _companion;
    [NSTimer scheduledTimerWithTimeInterval:.15 repeats:YES block:^(NSTimer *timer) {
        NSString *marker = [NSString stringWithFormat:@"lease-%d",index];
        if (![NSFileManager.defaultManager fileExistsAtPath:[self->_root stringByAppendingPathComponent:marker]]) return;
        if ([[companion valueForKey:@"settingsBusy"] boolValue]) return;
        NSDictionary *context = [companion valueForKey:@"settings"][@"context"];
        if (step == 0) {
            [self settings:nil];
        } else if (step == 1) {
            NSButton *enable = [companion valueForKey:@"contextEnable"];
            NSTextField *label = [companion valueForKey:@"contextLabel"];
            NSCAssert(enable.enabled && [context[@"supported"] boolValue] &&
                      ![label.stringValue containsString:@"未提供"], @"idle-only Host");
            [[companion valueForKey:@"hours"] selectItemAtIndex:2-index];
            [companion probe:@{@"action":@"context_grant"}];
        } else if (step == 2) {
            [companion probe:@{@"action":@"consent"}];
        } else if (step == 3) {
            if ([companion valueForKey:@"consent"] || ![context[@"enabled"] boolValue]) return;
            [companion probe:@{@"action":@"hide_settings"}];
        } else if (step == 4) {
            NSString *sample = [NSString stringWithFormat:@"sample-%d",index];
            if (![NSFileManager.defaultManager fileExistsAtPath:[self->_root stringByAppendingPathComponent:sample]]) return;
            [self settings:nil];
        } else if (step == 5) {
            NSString *key = @[@"contextPause",@"captureRevoke",@"contextOff"][index];
            NSButton *button = [companion valueForKey:key];
            NSCAssert(button.enabled, @"stop control");
            [button performClick:nil];
        } else if (step == 6 && index == 1) {
            [companion probe:@{@"action":@"consent"}];
        } else {
            if ([companion valueForKey:@"consent"]) return;
            [companion probe:@{@"action":@"hide_settings"}];
            fprintf(stderr,"idle controls complete %d\n",index);
            if (++index == 3) [timer invalidate];
            step = 0;
            return;
        }
        ++step;
    }];
}

- (void)exerciseAppearance:(NSPanel *)panel {
    __block NSInteger step = 0, taps = 0, hits = 0;
    __block BOOL checked = NO;
    __block NSPoint origin;
    NSView *view = panel.contentView;
    void (^gesture)(BOOL) = ^(BOOL drag) {
        NSPoint p = NSMakePoint(NSMidX(view.bounds),NSMidY(view.bounds));
        for (auto type : {NSEventTypeLeftMouseDown,NSEventTypeLeftMouseDragged,NSEventTypeLeftMouseUp}) {
            if (type == NSEventTypeLeftMouseDragged) {
                if (!drag) continue;
                p.x -= 80;
                p.y += 24;
            }
            NSEvent *e = [NSEvent mouseEventWithType:type location:p modifierFlags:0 timestamp:nowMs()/1000
                windowNumber:panel.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1];
            if (type == NSEventTypeLeftMouseDown) [view mouseDown:e];
            else if (type == NSEventTypeLeftMouseDragged) [view mouseDragged:e];
            else [view mouseUp:e];
        }
    };
    [NSTimer scheduledTimerWithTimeInterval:.3 repeats:YES block:^(NSTimer *timer) {
        if (!self->_companion.binding.count || !panel.visible || ![self.health()[@"frames"] integerValue]) return;
        NSMenu *menu = view.menu;
        NSMenu *data = [menu itemWithTitle:@"数据体检与备份"].submenu;
        NSCAssert(data.numberOfItems == 3 && [data itemAtIndex:2].action == @selector(profileAction:), @"data menu");
        if (!checked) {
            checked = YES;
            [data performActionForItemAtIndex:0];
            NSCAssert(self->_profileBusy, @"asynchronous health check");
            return;
        }
        if (self->_profileBusy) return;
        if (self->_profileResult) {
            NSCAssert([self->_profileResult.messageText isEqual:@"资料库体检通过"] &&
                      [self->_profileResult.informativeText containsString:@"活跃记忆 1"], @"profile report");
            [self dismissProfileResult:nil];
            fprintf(stderr,"PASS online health menu and redacted counts\n");
        }
        NSMenu *opacity = self->_opacities;
        auto saved = DesktopAppearance::read([NSDictionary dictionaryWithContentsOfURL:self->_preferences error:nil]);
        if (!step && saved.hasSavedPlacement) {
            NSPoint restored = desktopRestore(panel.screen.visibleFrame,panel.frame.size,saved.anchor);
            NSCAssert(self.positionLocked && fabs(panel.alphaValue-.3)<.001 && self.zoom==1.25 &&
                [panel.screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue]==saved.displayID &&
                hypot(restored.x-panel.frame.origin.x,restored.y-panel.frame.origin.y)<1, @"restart");
            [menu performActionForItemAtIndex:[menu indexOfItemWithTitle:@"恢复 100% 不透明度"]];
            NSCAssert(panel.alphaValue==1 && self.positionLocked, @"escape");
            [menu performActionForItemAtIndex:[menu indexOfItemWithTitle:@"恢复默认位置与外观显示"]];
            NSRect work = NSScreen.mainScreen.visibleFrame;
            NSCAssert(!self.positionLocked && self.zoom==1 && panel.alphaValue==1 &&
                NSMaxX(panel.frame)==NSMaxX(work)-32 && NSMinY(panel.frame)==NSMinY(work)+28, @"reset");
            fprintf(stderr,"PASS cold restore, escape and reset\n");
            [timer invalidate];
            return;
        }
        if (step == 0) {
            NSCAssert(menu == self->_item.menu && [opacity itemWithTag:40].state && panel.alphaValue==.4,
                      @"custom opacity");
            [opacity performActionForItemAtIndex:[opacity indexOfItemWithTag:30]];
            [menu performActionForItemAtIndex:[menu indexOfItem:self->_lockPosition]];
            [self stepZoom:1];
            NSCAssert(fabs(panel.alphaValue-.3)<.001 && self->_badges.alphaValue==1 && self.positionLocked &&
                      !self.passThrough && self.zoom==1.25, @"independent controls");
            origin = panel.frame.origin;
            taps = [self.health()[@"taps"] integerValue];
        } else if (step == 1) {
            gesture(NO);
        } else if (step == 2) {
            if ([self.health()[@"taps"] integerValue] <= taps) return;
            hits = [[view valueForKey:@"hits"] integerValue];
            gesture(YES);
        } else if (step == 3) {
            if ([[view valueForKey:@"hits"] integerValue] <= hits || [[view valueForKey:@"captured"] boolValue]) return;
            NSCAssert(NSEqualPoints(origin,panel.frame.origin) && saved.positionLocked && !saved.hasSavedPlacement,
                      @"locked drag");
            [menu performActionForItemAtIndex:[menu indexOfItem:self->_lockPosition]];
            gesture(YES);
        } else {
            if (!saved.hasSavedPlacement) return;
            NSCAssert(!NSEqualPoints(origin,panel.frame.origin) && !saved.positionLocked && saved.zoomStep==2 &&
                      saved.opacityPercent==30 && saved.displayID && NSEqualPoints(saved.anchor,
                      desktopAnchor(panel.screen.visibleFrame,panel.frame)), @"drag saved");
            [menu performActionForItemAtIndex:[menu indexOfItem:self->_lockPosition]];
            fprintf(stderr,"PASS opacity, badges, locked click and drag, unlocked drop\n");
            [timer invalidate];
            [self exerciseContext];
        }
        ++step;
    }];
}
