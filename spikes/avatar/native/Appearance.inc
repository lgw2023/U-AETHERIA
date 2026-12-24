// All appearance changes are main-thread menu or window actions.
- (void)saveAppearancePreferences {
    if (![_appearance.dictionary() writeToURL:_preferences atomically:YES])
        NSLog(@"无法保存桌宠外观设置");
}

- (CGFloat)zoom { return .75 + .25*_appearance.zoomStep; }
- (BOOL)positionLocked { return _appearance.positionLocked; }

- (void)petMoved {
    NSScreen *screen = _panel.screen;
    NSNumber *number = screen.deviceDescription[@"NSScreenNumber"];
    if (!number.unsignedIntValue || NSIsEmptyRect(screen.visibleFrame)) return;
    _appearance.hasSavedPlacement = YES;
    _appearance.displayID = number.unsignedIntValue;
    _appearance.anchor = desktopAnchor(screen.visibleFrame,_panel.frame);
    [self saveAppearancePreferences];
}

- (NSRect)frameForPixels:(NSSize)pixels layout:(PetLayout)layout {
    NSScreen *screen = NSScreen.mainScreen;
    BOOL restore = layout == PetRestore && _appearance.hasSavedPlacement;
    if (restore) {
        NSArray *screens = NSScreen.screens;
        NSArray *ids = [screens valueForKeyPath:@"deviceDescription.NSScreenNumber"];
        NSNumber *target = desktopDisplay(ids,screen.deviceDescription[@"NSScreenNumber"],
                                          @(_appearance.displayID),NO);
        NSUInteger index = target ? [ids indexOfObject:target] : NSNotFound;
        if (index != NSNotFound) screen = screens[index];
    } else if (layout == PetResize && _panel.screen) screen = _panel.screen;
    NSRect work = screen.visibleFrame;
    if (NSIsEmptyRect(work)) return NSZeroRect;
    NSRect previous = layout == PetResize && _panel.visible ? _panel.frame : NSZeroRect;
    NSRect frame = desktopFrame(work,pixels,self.zoom,previous);
    if (restore) frame.origin = desktopRestore(work,frame.size,_appearance.anchor);
    return frame;
}

- (void)nextDisplay:(id)sender {
    NSArray *screens = NSScreen.screens;
    NSScreen *screen = _panel.screen ?: NSScreen.mainScreen;
    if (screens.count < 2 || !screen || !_panel.visible) return;
    NSArray *ids = [screens valueForKeyPath:@"deviceDescription.NSScreenNumber"];
    NSNumber *target = desktopDisplay(ids,NSScreen.mainScreen.deviceDescription[@"NSScreenNumber"],
                                      screen.deviceDescription[@"NSScreenNumber"],YES);
    if (!target.unsignedIntValue) return;
    _appearance.anchor = desktopAnchor(screen.visibleFrame,_panel.frame);
    _appearance.displayID = target.unsignedIntValue;
    _appearance.hasSavedPlacement = YES;
    self.layoutPet(PetRestore);
    [self saveAppearancePreferences];
}

- (BOOL)validateMenuItem:(NSMenuItem *)item {
    if (item.action == @selector(profileAction:)) return !_profileBusy;
    if (item.action == @selector(nextDisplay:)) return NSScreen.screens.count >= 2 && _panel.visible;
    if (item.action == @selector(restoreOpacity:)) return _appearance.opacityPercent < 100;
    return YES;
}

- (void)refreshAppearance {
    for (NSMenuItem *item in _sizes.itemArray) item.state = item.tag == _appearance.zoomStep;
    for (NSMenuItem *item in _opacities.itemArray) item.state = item.tag == _appearance.opacityPercent;
    _lockPosition.state = self.positionLocked;
    applyPetOpacity(_panel,_badges,_appearance.opacityPercent);
}

- (void)chooseZoom:(NSMenuItem *)sender { [self stepZoom:sender.tag-_appearance.zoomStep]; }
- (void)stepZoom:(NSInteger)direction {
    NSInteger next = MAX(0,MIN(3,_appearance.zoomStep+direction));
    if (next == _appearance.zoomStep) return;
    _appearance.zoomStep = next;
    [self refreshAppearance];
    self.layoutPet(PetResize);
    if (_appearance.hasSavedPlacement && _panel.visible &&
        [_panel.screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue] == _appearance.displayID)
        [self petMoved];
    else [self saveAppearancePreferences];
}

- (void)chooseOpacity:(NSMenuItem *)sender {
    _appearance.opacityPercent = clampPetOpacity(sender.tag);
    [self refreshAppearance];
    [self saveAppearancePreferences];
}
- (void)restoreOpacity:(id)sender { [self chooseOpacity:[_opacities itemWithTag:100]]; }

- (void)togglePositionLock:(id)sender {
    _appearance.positionLocked = !self.positionLocked;
    [self refreshAppearance];
    [self saveAppearancePreferences];
}

- (void)resetAppearance:(id)sender {
    _appearance = {};
    [self refreshAppearance];
    self.layoutPet(PetReset);
    [self saveAppearancePreferences];
}

- (void)installAppearance {
    _appearance = DesktopAppearance::read([NSDictionary dictionaryWithContentsOfURL:_preferences error:nil]);
    _sizes = [NSMenu new];
    for (NSString *title in @[@"0.75×",@"1.0×",@"1.25×",@"1.5×"]) {
        NSMenuItem *size = [_sizes addItemWithTitle:title action:@selector(chooseZoom:) keyEquivalent:@""];
        size.tag = _sizes.numberOfItems-1;
        size.target = self;
    }
    _opacities = [NSMenu new];
    NSMutableArray *values = [@[@100,@85,@70,@50,@30,@15] mutableCopy];
    if (![values containsObject:@(_appearance.opacityPercent)]) [values addObject:@(_appearance.opacityPercent)];
    for (NSNumber *n in values) {
        NSString *title = n.integerValue == 100 ? @"100%（不透明）" : [NSString stringWithFormat:@"%@%%",n];
        NSMenuItem *entry = [_opacities addItemWithTitle:title action:@selector(chooseOpacity:) keyEquivalent:@""];
        entry.tag = n.integerValue;
        entry.target = self;
    }
    [_menu insertItemWithTitle:@"桌宠大小" action:nil keyEquivalent:@"" atIndex:1].submenu = _sizes;
    [_menu insertItemWithTitle:@"桌宠不透明度" action:nil keyEquivalent:@"" atIndex:2].submenu = _opacities;
    [_menu insertItemWithTitle:@"恢复 100% 不透明度" action:@selector(restoreOpacity:) keyEquivalent:@"" atIndex:3].target = self;
    _lockPosition = [_menu insertItemWithTitle:@"锁定桌宠位置" action:@selector(togglePositionLock:) keyEquivalent:@"" atIndex:4];
    _lockPosition.target = self;
    [_menu insertItemWithTitle:@"移至下一显示器" action:@selector(nextDisplay:) keyEquivalent:@"" atIndex:5].target = self;
    [_menu insertItemWithTitle:@"恢复默认位置与外观显示" action:@selector(resetAppearance:) keyEquivalent:@"" atIndex:6].target = self;
    [self refreshAppearance];
}
