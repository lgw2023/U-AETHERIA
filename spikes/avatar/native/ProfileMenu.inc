// Shared by the status item and the pet. Only one explicit job at a time.
- (void)installProfileMenu {
    NSMenu *menu = [NSMenu new];
    [_menu insertItemWithTitle:@"数据体检与备份" action:nil keyEquivalent:@""
                       atIndex:_menu.numberOfItems-1].submenu = menu;
    for (NSString *title in @[@"运行本机资料库体检…", @"创建一致性备份…", @"校验已有备份归档…"]) {
        NSMenuItem *item = [menu addItemWithTitle:title action:@selector(profileAction:) keyEquivalent:@""];
        item.target = self;
        item.tag = menu.numberOfItems-1;
    }
}

- (void)dismissProfileResult:(id)sender {
    [_profileResult.window orderOut:nil];
    _profileResult = nil;
}

- (void)showProfileResult:(NSDictionary *)report action:(NSInteger)action {
    _profileBusy = NO;
    [self dismissProfileResult:nil];
    NSAlert *alert = _profileResult = [NSAlert new];
    if ([report[@"healthy"] isEqual:@YES]) {
        alert.messageText = @[@"资料库体检通过", @"备份已创建并通过校验", @"备份隔离恢复验证通过"][action];
        alert.informativeText = [NSString stringWithFormat:
            @"Schema %@ · 完整性、外键、全文索引与记忆账本均通过。\n角色 %@ · 会话 %@ · 活跃记忆 %@%@",
            report[@"schema_version"], report[@"characters"], report[@"conversations"],
            report[@"active_memories"], action == 1 ? @"\n备份包含聊天和记忆，请妥善保管。" : @""];
    } else {
        alert.alertStyle = NSAlertStyleWarning;
        alert.messageText = @[@"资料库体检未通过", @"未能创建备份", @"备份校验未通过"][action];
        NSDictionary *messages = @{
            @"unsupported_schema_version":@"资料库版本不受支持。",
            @"credential_detected":@"发现疑似密钥，已停止导出。",
            @"target_exists":@"目标已存在，请另选一个新名称。",
            @"nested_target":@"请在资料库目录之外保存备份。",
            @"snapshot_busy":@"资料库正在持续写入，请稍后再试。",
            @"integrity_failed":@"数据库完整性检查未通过。",
            @"foreign_keys_failed":@"数据关联检查未通过。",
            @"fts5_failed":@"全文索引检查未通过。",
            @"memory_restore_failed":@"记忆账本与快照不一致。",
            @"checksum_mismatch":@"归档文件与清单摘要不一致。"
        };
        alert.informativeText = messages[report[@"error"] ?: @""] ?: @"请检查目录权限和文件完整性。";
    }
    NSButton *ok = [alert addButtonWithTitle:@"好"];
    ok.target = self;
    ok.action = @selector(dismissProfileResult:);
    [alert.window center];
    [alert.window makeKeyAndOrderFront:nil];
}

- (void)runProfileAction:(NSInteger)action path:(NSString *)path {
    NSString *command = @[@"health", @"backup", @"verify"][action];
    NSMutableArray *args = [@[@"-B", @"-S", @"-E", @"-m", @"spikes.avatar.profile_backup", command] mutableCopy];
    if (action != 2) [args addObjectsFromArray:@[@"--state", _root]];
    if (action) [args addObjectsFromArray:@[action == 1 ? @"--output" : @"--archive", path]];
    NSString *python = _python, *runtime = _runtime;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        NSTask *task = [NSTask new];
        task.executableURL = [NSURL fileURLWithPath:python];
        if (runtime) task.currentDirectoryURL = [NSURL fileURLWithPath:runtime];
        task.arguments = args;
        task.environment = @{@"PATH":@"/usr/bin:/bin"};
        NSPipe *pipe = [NSPipe pipe];
        task.standardOutput = pipe;
        task.standardError = NSFileHandle.fileHandleWithNullDevice;
        NSDictionary *report = nil;
        if ([task launchAndReturnError:nil]) {
            NSData *data = [pipe.fileHandleForReading readDataToEndOfFile];
            [task waitUntilExit];
            id result = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([result isKindOfClass:NSDictionary.class] &&
                [result[@"format"] isEqual:@"u-aetheria.db-health-report-v1"] &&
                (!task.terminationStatus || [result[@"healthy"] isEqual:@NO])) report = result;
        }
        dispatch_async(dispatch_get_main_queue(), ^{ [self showProfileResult:report action:action]; });
    });
}

- (void)profileAction:(NSMenuItem *)sender {
    if (_profileBusy) return;
    _profileBusy = YES;
    NSInteger action = sender.tag;
    if (!action) return [self runProfileAction:action path:nil];
    NSSavePanel *panel;
    if (action == 1) {
        panel = NSSavePanel.savePanel;
        NSDateFormatter *date = [NSDateFormatter new];
        date.locale = [NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"];
        date.dateFormat = @"yyyyMMdd-HHmmss";
        panel.nameFieldStringValue = [@"U-AETHERIA-Backup-" stringByAppendingString:[date stringFromDate:NSDate.date]];
        panel.message = @"请选择新目录名。备份包含聊天和记忆，请保存在私有位置。";
    } else {
        NSOpenPanel *open = NSOpenPanel.openPanel;
        open.canChooseFiles = NO;
        open.canChooseDirectories = YES;
        open.resolvesAliases = NO;
        panel = open;
    }
    [panel beginWithCompletionHandler:^(NSModalResponse response) {
        if (response == NSModalResponseOK && panel.URL.isFileURL) [self runProfileAction:action path:panel.URL.path];
        else self->_profileBusy = NO;
    }];
}
