- (NSWindow *)chatWindow {
    for (NSWindow *w in NSApp.windows) if ([w.title isEqual:@"快捷聊天"]) return w;
    return nil;
}
- (void)openChat {
    [_chat open];
    NSWindow *w=[self chatWindow];
    NSRect screen=_panel.screen.visibleFrame;
    [w setFrameOrigin:NSMakePoint(NSMinX(screen)+12,NSMidY(screen)-NSHeight(w.frame)/2)];
}
- (void)installChat {
    _controls=dispatch_queue_create("org.uaetheria.c03.controls",DISPATCH_QUEUE_SERIAL);
    ::config=_config;
    __weak Candidate *target=self;
    mediaFence=^(NSString *command,dispatch_block_t done){
        Candidate *panel=target;
        if (!panel || !panel->_view || !panel->_ready || panel->_finishing) { done(); return; }
        [panel->_view callAsyncJavaScript:@"await window.control(command); return true"
                                arguments:@{@"command":command}
                                  inFrame:nil inContentWorld:WKContentWorld.pageWorld
                        completionHandler:^(id result, NSError *error){
            if (!error && [result boolValue]) done();
            else record(@"barrierUnavailable", @{@"command":command});
        }];
    };
    [NSUserDefaults.standardUserDefaults registerDefaults:@{@"petPreferences":[_folder stringByAppendingPathComponent:@"preferences.plist"]}];
    chatFD=[_config[@"chatFD"] intValue];
    int yes=1;
    setsockopt(chatFD,SOL_SOCKET,SO_NOSIGPIPE,&yes,sizeof(yes));
    struct timeval timeout={12,0};
    setsockopt(chatFD,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));
    _chat=[[QuickChat alloc] initWithBind:^(NSDictionary *body,ChatBindingCompletion done){
        dispatch_async(_controls,^{
            NSDictionary *reply=post(@"chat_bind",body);
            dispatch_async(dispatch_get_main_queue(),^{done(reply?:@{@"error":@"unavailable"});});
        });
    }];
    _statusItem=[NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    _statusItem.button.title=@"栖光 R35";
    NSMenu *m=[NSMenu new];
    for(NSArray *p in @[@[@"快捷聊天",@"chat"],@[@"停止语音",@"stop"],@[@"暂停语音",@"pause"],@[@"继续语音",@"resume"],@[@"隐藏栖光",@"hide"],
                       @[@"显示栖光",@"show"],@[@"重置位置",@"place"],@[@"撤销栖光授权（归档测试角色）",@"revoke"],
                       @[@"恢复测试角色",@"restore"],@[@"断开测试宿主",@"disconnect"],
                       @[@"重启测试宿主",@"connect"],@[@"退出候选",@"quit"]]){
        NSMenuItem *i=[m addItemWithTitle:p[0] action:@selector(controlItem:) keyEquivalent:@""];
        i.target=self;
        i.representedObject=p[1];
    }
    _statusItem.menu=m;
    // Local unattended shutdown uses exactly the menu's normal quit path.
    signal(SIGUSR1, SIG_IGN);
    _quitSignal=dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL,SIGUSR1,0,dispatch_get_main_queue());
    __weak Candidate *owner=self;
    dispatch_source_set_event_handler(_quitSignal,^{[owner controlItem:m.itemArray.lastObject];});
    dispatch_resume(_quitSignal);
    record(@"interactive",@{@"pid":@(getpid()),@"qa":_config[@"qa"]});
    dispatch_sync(logger,^{fflush(stdout);});
    [self openChat];
    if([_config[@"options"][@"chatCapture"] boolValue]) [self sampleChat];
}
- (void)sampleChat {
    if(_finishing) return;
    NSView *v=self.chatWindow.contentView;
    if (v.window.visible && CACurrentMediaTime() >= captureAfter && !_writingChat) {
        _writingChat=YES;
        record(@"chatCaptureStart",@{});
        NSBitmapImageRep *rep=[v bitmapImageRepForCachingDisplayInRect:v.bounds];
        [v cacheDisplayInRect:v.bounds toBitmapImageRep:rep];
        NSString *file=[NSString stringWithFormat:@"chat-%ld.png",(long)++_capture];
        record(@"chatCapture",@{@"file":file,@"window":@(v.window.windowNumber)});
        NSString *path=[_folder stringByAppendingPathComponent:file];
        dispatch_async(logger,^{
            if(![[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:NO])
                record(@"saveFailed",@{@"file":file});
            record(@"chatWritten",@{@"file":file});
            dispatch_async(dispatch_get_main_queue(), ^{self->_writingChat=NO;});
        });
    }
    after(.26,^{[self sampleChat];});
}
- (void)controlItem:(NSMenuItem *)item {
    NSString *op=item.representedObject;
    record(@"menu",@{@"action":op});
    if ([op isEqual:@"chat"]) { [self openChat]; return; }
    if ([op isEqual:@"place"]) { [self place:564 move:NO];return; }
    if ([@[@"hide",@"disconnect",@"revoke",@"quit"] containsObject:op]) {
        _stage.layer.opacity=0;
        _panel.ignoresMouseEvents=YES;
        [self state:@"concealed"];
    }
    if (![op isEqual:@"show"] && ![op isEqual:@"connect"] && ![op isEqual:@"restore"])
        [self dispatch:op];
    if ([op isEqual:@"pause"] || [op isEqual:@"resume"]) return;
    dispatch_async(_controls,^{
        NSDictionary *r=post(@"surface",@{@"action":op});
        dispatch_async(dispatch_get_main_queue(),^{
            if ([op isEqual:@"connect"] || [op isEqual:@"restore"]) [self->_chat coreRestarted];
            record(@"menuResult",@{@"action":op,@"result":r?:@{}});
        });
    });
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    [self dispatch:@"quit"];
    return NSTerminateCancel;
}
- (void)exercise:(NSDictionary *)data reply:(Reply)reply {
    if(![_config[@"qa"] boolValue]) { reply(nil,@"QA disabled");return; }
    if ([data[@"chat"] isEqual:@"windowclose"]) {
        reply(@YES,nil);
        after(.02,^{[self->_panel close];});
        return;
    }
    if ([data[@"chat"] isEqual:@"webgone"]) {
        reply(@YES,nil);
        after(.02,^{[self recover:@"simulatedWebLoss"];});
        return;
    }
    if ([data[@"chat"] isEqual:@"forced"] || [data[@"chat"] isEqual:@"crash"]) {
        reply(@YES,nil);
        after(.02,^{ if ([data[@"chat"] isEqual:@"forced"]) kill(getpid(),SIGKILL); else _exit(71); });
        return;
    }
    if ([data[@"chat"] isEqual:@"reflow"]) {
        NSWindow *w = self.chatWindow;
        NSRect f = w.frame;
        f.size.width += [data[@"delta"] doubleValue];
        [w setFrame:f display:YES];
        [self place:[data[@"width"] integerValue] move:NO];
        record(@"reflow", @{@"chatWidth":@(w.frame.size.width), @"petWidth":@(_panel.frame.size.width)});
        reply(@YES,nil); return;
    }
    if ([data[@"chat"] isEqual:@"blockMain"]) {
        record(@"blockedStart",@{});
        [NSThread sleepForTimeInterval:.62];
        record(@"blockedEnd",@{});
        reply(@YES,nil); return;
    }
    if(data[@"menu"]){
        for(NSMenuItem *item in _statusItem.menu.itemArray) if([item.representedObject isEqual:data[@"menu"]]){
            [NSApp sendAction:item.action to:item.target from:item];
            reply(@YES,nil);return;
        }
        reply(nil,@"No menu action");return;
    }
    if ([data[@"chat"] isEqual:@"compete"]) {
        NSPanel *peer = [[NSPanel alloc] initWithContentRect:NSMakeRect(0,0,64,64)
            styleMask:NSWindowStyleMaskNonactivatingPanel backing:NSBackingStoreBuffered defer:NO];
        peer.releasedWhenClosed=NO;
        NSDictionary *request=@{@"action":@"compete",@"peer":@(peer.windowNumber)};
        record(@"peerWindow",request);
        dispatch_async(_controls,^{
            NSDictionary *r=post(@"surface",request);
            dispatch_async(dispatch_get_main_queue(),^{
                [peer close];
                reply(r,[r[@"ok"] boolValue]?nil:@"replacement was not fenced");
            });
        });
        return;
    }
    if ([data[@"chat"] isEqual:@"drag"]) {
        for (NSNumber *kind in @[@(NSEventTypeLeftMouseDown),@(NSEventTypeLeftMouseDragged),@(NSEventTypeLeftMouseUp)]) {
            NSEventType type=(NSEventType)kind.unsignedIntegerValue;
            NSPoint pt=type==NSEventTypeLeftMouseDragged?NSMakePoint(126,272):NSMakePoint(200,200);
            [_panel sendEvent:[NSEvent mouseEventWithType:type location:pt modifierFlags:0
                                 timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:_panel.windowNumber
                                 context:nil eventNumber:1 clickCount:1 pressure:1]];
        }
        reply(@YES,nil);return;
    }
    record(@"uiEntry",@{@"action":data[@"chat"]});
    if ([data[@"chat"] isEqual:@"send"] || [data[@"chat"] isEqual:@"cancel"]) attentiveUntil=0;
    [_chat probe:data];
    reply(@{@"ready":probe[@"send_enabled"]?:@NO,@"cancel":probe[@"cancel_enabled"]?:@NO,
            @"busy":probe[@"busy"]?:@YES,@"scope":probe[@"scope"]?:@{},@"character":probe[@"character_id"]?:@""},nil);
}
