// Compiled only in the private Finder companion. All choices stay in its own
// profile. Opening the app never grants a provider, memory or microphone access.
static NSDictionary *companionArt(void) {
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    if ([env[@"AETHERIA_ENABLE_SIDE_DOCK"] isEqual:@"0"]) return nil;
    NSDictionary *args = [NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain];
    NSString *folder = args[@"perchRoot"] ?: env[@"AETHERIA_PERCH_ROOT"] ?:
        [NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"perch"].path;
    NSMutableDictionary *images = [args mutableCopy];
    images[@"avatarImage"] = args[@"avatarImage"] ?: env[@"PERCH_IMAGE"] ?:
        [folder stringByAppendingPathComponent:@"qiguang-perch-peek.png"];
    images[@"expandedAvatarImage"] = args[@"expandedAvatarImage"] ?: env[@"PERCH_EXPANDED_IMAGE"] ?:
        [folder stringByAppendingPathComponent:@"qiguang-dock-rest.png"];
    images[@"expressionDir"] = args[@"expressionDir"] ?: env[@"PERCH_EXPRESSION_DIR"] ?:
        [folder stringByAppendingPathComponent:@"expressions"];
    for (NSString *key in @[@"avatarImage",@"expandedAvatarImage",@"expressionDir"]) {
        NSString *path = images[key];
        struct stat st;
        if (![path isKindOfClass:NSString.class] || !path.isAbsolutePath ||
            lstat(path.fileSystemRepresentation,&st)) return nil;
        if ([key isEqual:@"expressionDir"] ? !S_ISDIR(st.st_mode) : !S_ISREG(st.st_mode)) return nil;
    }
    return images;
}

// Only for a brand new companion store. Never replace, select or resurrect an
// existing role. Use the same receipt and binding path as the chat windows.
static NSDictionary *firstConversation(NSDictionary *choices) {
    NSString *owner = choices[@"owner_id"];
    if (!owner.length || ![choices[@"characters"] isEqual:@[]] || [choices[@"binding"] count]) return nil;
    NSDictionary *role = post(@"profile_create",@{@"owner_id":owner, @"request_key":NSUUID.UUID.UUIDString,
        @"profile":@{@"display_name":@"栖光"}});
    NSString *character = role[@"receipt"][@"character_id"];
    if (!character || ![character isEqual:role[@"current"][@"character_id"]]) return nil;
    NSMutableDictionary *target = [@{@"owner_id":owner,@"character_id":character} mutableCopy];
    NSDictionary *created = post(@"chat_prepare_create",target);
    NSString *conversation = created[@"current"][@"conversation_id"];
    if (!conversation || !created[@"request_key"]) return nil;
    target[@"conversation_id"] = conversation;
    NSDictionary *scope = post(@"chat_bind",target)[@"binding"];
    if (![scope[@"character_id"] isEqual:character] || ![scope[@"conversation_id"] isEqual:conversation]) return nil;
    [target removeObjectForKey:@"conversation_id"];
    target[@"request_key"] = created[@"request_key"];
    post(@"chat_ack_create",target);
    return scope;
}

- (void)configureDialogue:(id)sender {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"重新启动并设置聊天密钥？";
    alert.informativeText = @"请先保存草稿。当前会话记录会保留，未发送的侧栏草稿将被清空。";
    [alert addButtonWithTitle:@"取消"];
    [alert addButtonWithTitle:@"重新启动"];
    if ([alert runModal] != NSAlertSecondButtonReturn) return;
    [self finish];
    const char *exe = NSBundle.mainBundle.executablePath.fileSystemRepresentation;
    execl(exe,exe,"-configureDialogue","YES",(char *)nullptr);
    startupError(@"请重新打开应用。");
}

- (void)chooseQuick:(NSMenuItem *)sender {
    [NSUserDefaults.standardUserDefaults setBool:YES forKey:@"companionQuickChat"];
    [self quickChat:sender];
}
- (void)chooseDock:(NSMenuItem *)sender {
    [NSUserDefaults.standardUserDefaults setBool:NO forKey:@"companionQuickChat"];
    _quickOnly = NO;
    [_chat interruptAudio];
    if (_companion.binding.count) [self installDock:_companion.binding];
    if (!_dock) [_chat open];
}

// Local startup diagnostics contain capabilities only. Do not persist body
// signals, service settings, user paths, conversation IDs or text.
- (void)updateCompanionStatus {
    NSDictionary *stage = self.companionStage ? self.companionStage() : @{};
    NSDictionary *status = @{@"pid":@(getpid()),@"C03":@(_package != nil),
                             @"stage":stage,@"dock":@(_dock.ready),@"quick":@(_quickOnly)};
    if ([_lastCapabilities isEqual:status]) return;
    _lastCapabilities = status;
    [status writeToFile:[_root stringByAppendingPathComponent:@"companion.plist"] atomically:YES];
    _dockMenu.state = _dock.ready ? NSControlStateValueOn : NSControlStateValueOff;
    _quickMenu.state = _dock.ready ? NSControlStateValueOff : NSControlStateValueOn;
}
