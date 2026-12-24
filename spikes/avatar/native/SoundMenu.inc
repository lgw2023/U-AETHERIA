// Main thread only. Keep audio preferences local to this desktop profile.
- (void)refreshSoundMenu {
    [_sounds removeAllItems];
    for (NSString *label in @[@"静音", @"朗读回复", @"互动音效"]) {
        NSMenuItem *entry = [_sounds addItemWithTitle:label action:@selector(toggleSound:) keyEquivalent:@""];
        entry.target = self;
        entry.tag = _sounds.numberOfItems-1;
        entry.state = (entry.tag == 0 ? _audio.muted : entry.tag == 1 ? _audio.readReplies : _audio.feedback)
            ? NSControlStateValueOn : NSControlStateValueOff;
    }
    for (NSNumber *speed in @[@NO, @YES]) {
        BOOL rate = speed.boolValue;
        NSMenu *choices = [NSMenu new];
        [_sounds addItemWithTitle:rate ? @"语速" : @"音量" action:nil keyEquivalent:@""].submenu = choices;
        NSArray *levels = rate ? @[@40,@50,@60] : @[@10,@20,@35,@50,@75,@100];
        for (NSNumber *level in levels) {
            NSString *label = rate ? @[@"慢速",@"标准",@"快速"][choices.numberOfItems]
                                   : [NSString stringWithFormat:@"%@%%",level];
            NSMenuItem *item = [choices addItemWithTitle:label action:@selector(setSoundLevel:) keyEquivalent:@""];
            item.target = self;
            item.representedObject = speed;
            item.tag = level.integerValue;
            if (lround((rate ? _audio.rate : _audio.volume)*100) == item.tag) item.state = NSControlStateValueOn;
        }
    }
    [_sounds addItem:NSMenuItem.separatorItem];
    [_sounds addItemWithTitle:@"允许检查专注状态…" action:@selector(authorizeSound:) keyEquivalent:@""].target = self;
}
- (void)authorizeSound:(id)sender {
    [AudioEngine requestFocusAccess:^(BOOL granted) {
        NSAlert *alert = [NSAlert new];
        alert.messageText = granted ? @"已允许检查专注状态" : @"暂时保持静音";
        alert.informativeText = granted ? @"开启专注模式时，朗读和互动音效会暂停。" :
            @"请在系统设置中允许共享专注状态。无法确认时不会播放声音。";
        [alert runModal];
    }];
}
- (void)saveSound {
    [@{@"muted":@(_audio.muted), @"read":@(_audio.readReplies), @"feedback":@(_audio.feedback),
       @"volume":@(_audio.volume), @"rate":@(_audio.rate)} writeToURL:_soundPreferences error:nil];
    [self refreshSoundMenu];
}
- (void)toggleSound:(NSMenuItem *)sender {
    switch (sender.tag) {
        case 0: _audio.muted = !_audio.muted; break;
        case 1: _audio.readReplies = !_audio.readReplies; break;
        case 2: _audio.feedback = !_audio.feedback; break;
    }
    if (_audio.muted || !_audio.readReplies) {
        [_chat interruptAudio];
#ifdef AETHERIA_SIDE_DOCK
        [_dock interruptAudio];
#endif
    }
    [self saveSound];
}
- (void)setSoundLevel:(NSMenuItem *)sender {
    if ([sender.representedObject boolValue]) _audio.rate = sender.tag / 100.f;
    else _audio.volume = sender.tag / 100.f;
    [self saveSound];
}
- (void)installSoundMenu:(NSString *)ui {
    _soundPreferences = [NSURL fileURLWithPath:[ui stringByAppendingPathComponent:@"sound.plist"]];
    NSDictionary *prefs = [NSDictionary dictionaryWithContentsOfURL:_soundPreferences error:nil];
    _audio = [AudioEngine new];
    _audio.quiet = _quiet;
    _audio.muted = [prefs[@"muted"] isEqual:@YES];
    _audio.readReplies = [prefs[@"read"] isEqual:@YES];
    _audio.feedback = ![prefs[@"feedback"] isEqual:@NO];
    if ([prefs[@"volume"] isKindOfClass:NSNumber.class]) _audio.volume = [prefs[@"volume"] floatValue];
    if ([prefs[@"rate"] isKindOfClass:NSNumber.class]) _audio.rate = [prefs[@"rate"] floatValue];
    __weak Desktop *weak = self;
    _audio.onPose = ^(double seconds, float open) {
        Desktop *host = weak;
        if (host) host->_mouthOpen = static_cast<double>(open);
    };
    _sounds = [NSMenu new];
    [_menu insertItemWithTitle:@"声音" action:nil keyEquivalent:@"" atIndex:_menu.numberOfItems-1].submenu = _sounds;
    [self refreshSoundMenu];
}
