// The renderer's legacy format checks terminate the process on malformed input.
// Run them in an isolated copy, fed only the signed bytes, before switching.
- (BOOL)preflight:(NSData *)pair {
    NSFileHandle *input = stageHandle(pair);
    if (!input) return NO;
    NSTask *test = [NSTask new];
    test.executableURL = NSBundle.mainBundle.executableURL;
    test.arguments = @[@"--check-avatar"];
    test.standardInput = input;
    test.environment = @{@"PATH":@"/usr/bin:/bin", @"TMPDIR":NSTemporaryDirectory()};
    if (![test launchAndReturnError:nil]) return NO;
    __weak NSTask *weak = test;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,15*NSEC_PER_SEC),dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        if (weak.running) [weak terminate];
    });
    [test waitUntilExit];
    return test.terminationReason==NSTaskTerminationReasonExit && test.terminationStatus==0;
}
- (void)refreshStages {
    [_stages removeAllItems];
    NSMutableSet *keys = [NSMutableSet set];
    if (_activeStage) [keys addObject:_activeStage];
    for (NSString *name in [NSFileManager.defaultManager contentsOfDirectoryAtPath:_root error:nil])
        if ([name rangeOfString:@"^Avatar-[a-f0-9]{64}[.]bundledata\\z" options:NSRegularExpressionSearch].length)
            [keys addObject:[name substringWithRange:NSMakeRange(7,64)]];
    for (NSString *key in [keys.allObjects sortedArrayUsingSelector:@selector(compare:)]) {
        NSData *label = stageBytes([stagePath(_root,key) stringByAppendingString:@".name"],256);
        NSString *name = label ? [[NSString alloc] initWithData:label encoding:NSUTF8StringEncoding] : nil;
        NSString *title = [NSString stringWithFormat:@"%@ · %@",name.length ? name : @"角色包",[key substringToIndex:8]];
        NSMenuItem *entry = [_stages addItemWithTitle:title action:@selector(switchAvatar:) keyEquivalent:@""];
        entry.target = self;
        entry.representedObject = key;
        if ([key isEqual:_activeStage]) entry.state = NSControlStateValueOn;
    }
    if (keys.count) [_stages addItem:NSMenuItem.separatorItem];
    [_stages addItemWithTitle:@"导入角色包…" action:@selector(importAvatar:) keyEquivalent:@""].target = self;
}
- (NSDictionary *)loadStage:(NSString *)path key:(NSString *)key {
    NSFileHandle *file = nil;
    NSString *selected = nil;
    StageCheck verify = ^BOOL(NSData *pair){ return [self preflight:pair]; };
    NSString *error = path ? importStage(_root,_stageRoot,path,verify,&file,&selected) :
        activateStage(_root,_stageRoot,stageBytes(stagePath(_root,key),stageLimit+129),key,verify,&file,&selected);
    return error ? @{@"error":error} : @{@"file":file,@"key":selected};
}
- (void)takeStage:(NSDictionary *)result {
    _package = result[@"file"];
    _activeStage = result[@"key"];
    _stageStatus = @"桌宠外观已导入。聊天对象需在「快捷聊天」里选择。";
}
- (void)changeAvatar:(NSString *)path key:(NSString *)key {
    if (_switching || [key isEqual:_activeStage]) return;
    _switching = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        NSDictionary *result = [self loadStage:path key:key];
        dispatch_async(dispatch_get_main_queue(), ^{
            self->_switching = NO;
            if (self->_finished) return;
            if (NSString *error = result[@"error"]) {
                NSAlert *alert = [NSAlert new];
                alert.messageText = @"未更换桌宠外观";
                alert.informativeText = error;
                [alert runModal];
                return;
            }
            BOOL changed = ![self->_activeStage isEqual:result[@"key"]];
            if (changed) [self->_chat interruptAudio];
            [self takeStage:result];
            [self->_companion interrupt];
            self.replaceStage([NSString stringWithFormat:@"/dev/fd/%d",self->_package.fileDescriptor]);
            [self refreshStages];
            if (changed) [self.audio playCue:AudioCueCharacter];
        });
    });
}
- (void)importAvatar:(id)sender {
    NSString *path = chooseStage();
    if (path) [self changeAvatar:path key:nil];
}
- (void)switchAvatar:(NSMenuItem *)sender { [self changeAvatar:nil key:sender.representedObject]; }
