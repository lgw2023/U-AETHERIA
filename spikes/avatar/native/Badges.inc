// A separate non-activating strip stays reachable during click-through.
- (void)positionBadges {
    if (!_panel.visible || !_panel.screen || !_badges) return;
    NSRect work = _panel.screen.visibleFrame, pet = _panel.frame;
    NSSize size = _badges.frame.size;
    NSPoint point = NSMakePoint(NSMidX(pet)-size.width/2,NSMaxY(pet)+3);
    if (point.y+size.height > NSMaxY(work)) point.y = NSMinY(pet)-size.height-3;
    [_badges setFrameOrigin:desktopOrigin(work,size,point,NO)];
    if (!_badges.parentWindow) [_panel addChildWindow:_badges ordered:NSWindowAbove];
}
- (void)refreshBadges {
    id until = _currentStatus[@"settings"][@"paused_until"];
    _pausedUntil = [until isKindOfClass:NSNumber.class] ? [until doubleValue]/1000 : 0;
    BOOL paused = _pausedUntil > NSDate.date.timeIntervalSince1970;
    if (!paused) _pausedUntil = 0;
    NSArray *states = @[@(_quiet),@(paused),@(_passThrough),@NO];
    NSArray *titles = @[_quiet ? @"解除勿扰" : @"勿扰模式",
                        paused ? @"恢复此角色搭话" : @"暂停此角色搭话 1 小时",
                        _passThrough ? @"关闭鼠标穿透" : @"鼠标穿透", @"反思待审…"];
    // Keep the escape action on the interactive strip, outside the transparent pet.
    CGFloat extra = _passThrough ? 64 : 0;
    [_badges setContentSize:NSMakeSize(100+extra,26)];
    for (NSUInteger i=0; i<_commands.count; ++i) {
        NSMenuItem *entry = _commands[i];
        NSButton *button = _badges.contentView.subviews[i];
        BOOL active = [states[i] boolValue];
        button.frame = NSMakeRect(2+i*24+(i==3 ? extra : 0),1,24+(i==2 ? extra : 0),24);
        if (i==2) {
            button.title = active ? @"关闭穿透" : @"";
            button.imagePosition = active ? NSImageLeading : NSImageOnly;
        }
        entry.title = titles[i];
        button.toolTip = i==2 && !active ? @"让鼠标穿过桌宠。再点这里或菜单栏的小鱼即可关闭。" : titles[i];
        [button setAccessibilityLabel:titles[i]];
        entry.state = active ? NSControlStateValueOn : NSControlStateValueOff;
        button.contentTintColor = active ? NSColor.controlAccentColor : NSColor.secondaryLabelColor;
        button.layer.backgroundColor = active ? [NSColor.controlAccentColor colorWithAlphaComponent:.16].CGColor : nullptr;
    }
    [self positionBadges];
}
- (void)installBadges:(NSPanel *)panel {
    _panel = panel;
    _badges = [[NSPanel alloc] initWithContentRect:NSMakeRect(0,0,100,26)
        styleMask:NSWindowStyleMaskBorderless|NSWindowStyleMaskNonactivatingPanel backing:NSBackingStoreBuffered defer:NO];
    _badges.opaque = NO;
    _badges.backgroundColor = NSColor.clearColor;
    _badges.hasShadow = NO;
    _badges.hidesOnDeactivate = NO;
    _badges.level = panel.level;
    _badges.collectionBehavior = panel.collectionBehavior;
    NSVisualEffectView *strip = [[NSVisualEffectView alloc] initWithFrame:_badges.contentView.bounds];
    strip.material = NSVisualEffectMaterialHUDWindow;
    strip.state = NSVisualEffectStateActive;
    strip.wantsLayer = YES;
    strip.layer.cornerRadius = 13;
    _badges.contentView = strip;
    NSMutableArray *commands = [NSMutableArray array];
    for (NSString *symbol in @[@"moon.fill",@"pause.fill",@"cursorarrow.rays",@"tray.fill"]) {
        NSInteger i = commands.count;
        SEL action = @selector(shortcut:);
        NSMenuItem *entry = [_menu insertItemWithTitle:@"" action:action keyEquivalent:@"" atIndex:2+i];
        entry.tag = i;
        entry.target = self;
        entry.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:nil];
        [commands addObject:entry];
        NSButton *button = [NSButton buttonWithImage:entry.image target:self action:action];
        button.tag = i;
        button.frame = NSMakeRect(2+i*24,1,24,24);
        button.bordered = NO;
        button.wantsLayer = YES;
        button.layer.cornerRadius = 12;
        [strip addSubview:button];
    }
    _commands = commands;
    [self refreshBadges];
}
- (void)shortcut:(id)sender {
    switch ([sender tag]) {
        case 0:
            _quiet = !_quiet;
            _audio.quiet = _quiet;
            if (_quiet) [_chat interruptAudio];
            if (_quiet) [_companion interrupt];
            [_companion poll];
            break;
        case 1:
            if (!_companion.binding.count) { [self chat:nil]; return; }
            [_companion shortcutPause:_pausedUntil <= NSDate.date.timeIntervalSince1970 status:_currentStatus];
            break;
        case 2:
            _passThrough = !_passThrough;
            self.layoutPet(PetResize);
            break;
        case 3:
            [_companion interrupt];
            [_chat openInbox:_companion.binding];
            break;
    }
    [self refreshBadges];
}
- (void)syncStatus {
    if (_pausedUntil && _pausedUntil <= NSDate.date.timeIntervalSince1970) {
        _currentStatus = nil;
        [self refreshBadges];
        _nextStatus = 0;
    }
    NSDictionary *binding = _companion.binding;
    if (!binding.count || _readingStatus || nowMs() < _nextStatus) return;
    _readingStatus = YES;
    _nextStatus = nowMs()+15000;
    NSUInteger revision = _statusRevision;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        NSDictionary *status = post(@"proactive_status",@{@"binding":binding});
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_readingStatus = NO;
            if (self->_finished || revision != self->_statusRevision || ![binding isEqual:self->_companion.binding]) return;
            self->_currentStatus = status;
            [self refreshBadges];
        });
    });
}
