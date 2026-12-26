// Test-only driver. Read the displayed row, animation and real scene state.
// Emit fixed markers only. Host requests are made by the ordinary dock.
- (void)exerciseLiveDock {
    verifyDockRoutes();
    __block int step = 0;
    __block NSUInteger speech = 0;
    __block BOOL spoke = NO;
    AudioPose poseCallback = self.audio.onPose;
    __weak AudioEngine *audio = self.audio;
    self.audio.onPose = ^(double seconds, float open) {
        if (poseCallback) poseCallback(seconds, open);
        if (open && audio.viseme) spoke = YES;
    };
    __block double began = 0;
    __block BOOL glint = NO;
    [NSTimer scheduledTimerWithTimeInterval:.08 repeats:YES block:^(NSTimer *timer) {
        DesktopDockBridge *dock = self->_dock;
        NSDictionary *scene = self.dockProbe ? self.dockProbe() : nil;
        if (!dock.ready || !scene) return;
        PerchView *view = (PerchView *)dock.panel.contentView;
        DockChatView *chat = view.chat;
        NSView *stack = [chat valueForKey:@"stack"];
        DockMessage *row = [stack.subviews.lastObject valueForKey:@"message"];
        DockConstellation *sky = [chat valueForKey:@"sky"];
        NSInteger edge = [scene[@"edge"] integerValue], pose = [scene[@"pose"] integerValue];
        BOOL standing = !edge && !pose;
        auto send = ^(NSString *prompt) {
            chat.editor.string = prompt;
            [chat submit];
            NSCAssert(chat.streaming, @"composer submission");
        };
        if (row && !row.fromUser) NSCAssert(![row.text containsString:@"<face"], @"internal markup");
        switch (step) {
        case 0:
            NSCAssert([self.menu itemWithTitle:@"文字服务设置…"], @"settings entry");
            [dock open];
            // Keep the fixture open if the panel loses focus during expansion.
            view.chat.pinned = YES;
            break;
        case 1:
            if (!chat || view.expansion < .99) return;
            send(@"缺凭据测试");
            break;
        case 2:
            if (chat.streaming) return;
            NSCAssert([row.text containsString:@"缺少本机凭据"], @"missing credential");
            fprintf(stderr,"PASS credential_missing\n");
            break;
        case 3: {
            if (chat.routeNotice) return;
            NSMenu *menu = [self.menu itemWithTitle:@"栖光场景"].submenu;
            [menu performActionForItemAtIndex:[menu indexOfItemWithTag:71]];
            break;
        }
        case 4:
            if (edge < 10 || edge > 12) return;
            self.audio.readReplies = YES;
            speech = self.audio.speechRevision;
            spoke = NO;
            send(@"我喜欢茉莉花茶");
            break;
        case 5:
            if (!standing || ![row.text isEqual:@"收到。"] || !chat.streaming || !spoke) return;
            self.audio.onPose = poseCallback;
            NSCAssert(self.audio.speechRevision == speech+1, @"first clause before commit");
            [self->_sounds performActionForItemAtIndex:0];
            [self->_sounds performActionForItemAtIndex:0];
            NSCAssert(!self.audio.muted && !self.audio.reading && !self.audio.viseme && !self.mouthOpen,
                      @"mute closes the streaming turn");
            fprintf(stderr,"PASS stripped prefix, first clause before final, mute and unmute\n");
            break;
        case 6:
            if (chat.streaming || !standing || [scene[@"face"] integerValue] != 3 ||
                view.expression != DockExpressionHappy) return;
            NSCAssert(!self.audio.reading && self.audio.speechRevision == speech+2, @"late final silent");
            self.audio.readReplies = NO;
            NSCAssert([row.text isEqual:@"收到。明白啦"] && [view.projectedMood isEqual:@(DockExpressionHappy)]
                && [[view valueForKey:@"tone"] isEqual:@(DockExpressionHappy)], @"projection and aura");
            fprintf(stderr,"PASS gait stop and warm_laugh\n");
            ((NSSegmentedControl *)[chat valueForKey:@"mode"]).selectedSegment = 1;
            [chat selectTab:[chat valueForKey:@"memories"]];
            break;
        case 7:
            if (sky.targets.count != 1) return;
            NSCAssert([sky.firstMatch.card.detail.model isEqual:@"本机模拟"], @"fixture metadata");
            fprintf(stderr,"PASS archive open\n");
            break;
        case 8: {
            CALayer *layer = [view valueForKey:@"glint"];
            glint |= fabs([layer animationForKey:@"memory"].duration - .6) < .001;
            if (!glint || sky.targets.count != 2 || ![dock memoriesMatching:@"周一"].count) return;
            fprintf(stderr,"PASS pulse glint=600 stars=1->2\n");
            [chat selectTab:[chat valueForKey:@"dialogue"]];
            send(@"cancel-me");
            break;
        }
        case 9:
            if (!chat.streaming || ![row.text isEqual:@"synthetic"]) return;
            NSCAssert([chat handleShortcut:@"." repeated:NO] && !chat.streaming, @"command period");
            fprintf(stderr,"PASS shortcut cancel\n");
            break;
        case 10:
            if (view.projectedMood || chat.routeNotice) return;
            send(@"disable-me");
            break;
        case 11:
            if (!chat.streaming || ![row.text isEqual:@"synthetic"]) return;
            fprintf(stderr,"PASS disable in stream\n");
            break;
        case 12:
            if (chat.streaming || ![chat.routeNotice containsString:@"停用"]) return;
            send(@"停用后测试");
            break;
        case 13:
            if (chat.streaming) return;
            NSCAssert([row.text containsString:@"停用"], @"disabled");
            fprintf(stderr,"PASS disabled refusal\n");
            chat.command(@"/专注 25");
            break;
        case 14:
            if (edge || pose != 3) return;
            [chat toggleVoice:nil];
            NSCAssert(chat.listening, @"focus voice interruption");
            break;
        case 15:
            if (edge || pose != ([scene[@"hasHold"] boolValue] ? 3 : 2) ||
                ![scene[@"canReopen"] boolValue] || ![scene[@"bookmark"] boolValue] || ![scene[@"autoPaused"] boolValue]) return;
            NSCAssert([scene[@"holdingBook"] boolValue] == [scene[@"hasHold"] boolValue], @"hold pose");
            fprintf(stderr,"PASS parked pose=%ld hold=%d\n",(long)pose,[scene[@"holdingBook"] boolValue]);
            NSCAssert([chat handleCommandKey:53] && !chat.listening, @"end focus voice");
            break;
        case 16:
            if (edge || pose != 3 || [scene[@"bookmark"] boolValue] ||
                [scene[@"restores"] integerValue] != 1 || [scene[@"autoPaused"] boolValue]) return;
            fprintf(stderr,"PASS reading auto-close and bookmark restore\n");
            chat.command(@"/结束专注");
            break;
        case 17:
            if (!standing) return;
            fprintf(stderr,"PASS early end\n");
            [dock.panel collapse];
            began = NSProcessInfo.processInfo.systemUptime;
            [dock.panel startFocus:62];
            break;
        case 18:
            if (edge || pose != 3) return;
            fprintf(stderr,"PASS seated reading\n");
            break;
        case 19: {
            if ([scene[@"page"] doubleValue] <= 0) return;
            double elapsed = NSProcessInfo.processInfo.systemUptime - began;
            if (elapsed < 45 || elapsed > 60) {
                fprintf(stderr,"unexpected page seconds=%.2f\n",elapsed);
                abort();
            }
            fprintf(stderr,"PASS page seconds=%.2f\n",elapsed);
            break;
        }
        case 20:
            if (edge != 8) return;
            fprintf(stderr,"PASS stretch\n");
            break;
        case 21:
            if (!standing) return;
            NSCAssert([scene[@"peak"] unsignedLongValue] <= (19u<<20)+(1u<<19), @"scene charge");
            fprintf(stderr,"PASS return to stand peak=%lu\n",[scene[@"peak"] unsignedLongValue]);
            [timer invalidate];
            break;
        }
        fprintf(stderr,"live step=%d\n",++step);
    }];
}
