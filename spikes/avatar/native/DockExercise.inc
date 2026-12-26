// Synthetic managed Core only. No text, identifiers, local paths or keys in the log.
- (void)exerciseDock {
    __block NSInteger step = 0;
    __block NSString *original;
    __block id<DockTurnStream> stream;
    __block BOOL partial = NO, completed = NO;
    __block NSUInteger polls = 0, revision = 0;
    [NSTimer scheduledTimerWithTimeInterval:.2 repeats:YES block:^(NSTimer *timer) {
        DesktopDockBridge *dock = self->_dock;
        if (++polls > 400) {
            fprintf(stderr,"dock timeout step=%ld\n",(long)step);
            [timer invalidate];
            return;
        }
        if (!dock.ready) return;
        NSString *key = dock.currentConversation.identifier;
        switch (step) {
        case 0: {
            NSCAssert(!self.audio.readReplies && !self.audio.reading, @"default off");
            revision = self.audio.speechRevision;
            self.audio.readReplies = YES;
            original = key;
            NSCAssert(dock.currentConversation.messages.count >= 2, @"seed history");
            [dock saveDraft:@"A"];
            [self.audio readReply:@"离线提交"];
            stream = [dock replyTo:@"hold" update:^(DockMessage *msg, BOOL final) {
                NSCAssert(!final, @"hold must remain active");
                partial = [msg.text isEqual:@"mock"];
            }];
            NSCAssert(!self.audio.reading && self.audio.speechRevision == revision+2, @"submit interruption");
            revision = self.audio.speechRevision;
            break;
        }
        case 1:
            if (!partial) return;
            [stream cancel];
            [stream cancel];
            [dock saveDraft:@"A"];
            [self.audio readReply:@"离线切换会话"];
            [dock createConversation];
            NSCAssert(!self.audio.reading && self.audio.speechRevision == revision+2, @"bind interruption");
            revision = self.audio.speechRevision;
            break;
        case 2:
            NSCAssert(![key isEqual:original] && !dock.currentConversation.draft.length, @"new thread");
            [dock saveDraft:@"B"];
            NSCAssert([dock selectConversation:original], @"rebind original");
            break;
        case 3:
            NSCAssert([key isEqual:original] && [dock.currentConversation.draft isEqual:@"A"], @"draft isolation");
            NSCAssert(self.audio.speechRevision == revision, @"history, cancel and rebind silent");
            stream = [dock replyTo:@"你好" update:^(DockMessage *msg, BOOL final) {
                if (final) completed = msg.text.length && ![msg.text containsString:@"核对"];
            }];
            break;
        case 4:
            if (!completed) return;
            NSCAssert(self.audio.speechRevision == revision+1 && self.audio.reading, @"one local reply");
            [dock open];
            // Keep the fixture open if the panel loses focus during expansion.
            ((PerchView *)dock.panel.contentView).chat.pinned = YES;
            break;
        case 5: {
            if (!dock.panel.expanded || !self.audio.viseme || !self.mouthOpen) return;
            DockChatView *chat = ((PerchView *)dock.panel.contentView).chat;
            [chat refreshConversation];
            NSCAssert(self.audio.speechRevision == revision+1, @"refresh silent");
            NSCAssert([chat.voiceService isKindOfClass:DockMockVoiceInputService.class], @"no TCC");
            [chat toggleVoice:nil];
            NSCAssert(chat.listening && !self.audio.reading && !self.mouthOpen && !self.audio.viseme,
                      @"voice barge-in");
            [chat handleCommandKey:53];
            [self.audio readReply:@"离线取消"];
            [chat handleShortcut:@"." repeated:NO];
            NSCAssert(!self.audio.reading && !self.audio.viseme && !self.mouthOpen, @"shortcut stop");
            fprintf(stderr,"PASS dock local read once, mock voice and shortcut interruption\n");
            ((NSSegmentedControl *)[chat valueForKey:@"mode"]).selectedSegment = 1;
            [chat selectTab:[chat valueForKey:@"memories"]];
            break;
        }
        case 6: {
            if (![dock memoriesMatching:@"咖啡"].count) return;
            DockChatView *chat = ((PerchView *)dock.panel.contentView).chat;
            NSCAssert([chat valueForKey:@"sky"] && [chat valueForKey:@"preview"], @"archive hit");
            [chat selectTab:[chat valueForKey:@"dialogue"]];
            NSCAssert(![chat valueForKey:@"sky"] && ![dock memoriesMatching:@""].count, @"retire archive");
            [self.audio readReply:@"离线收起"];
            chat.pinned = NO;
            [dock.panel collapse];
            NSCAssert(!self.audio.reading && !self.mouthOpen && !self.audio.viseme, @"collapse stop");
            self.audio.readReplies = NO;
            fprintf(stderr,"dock stream cancel create bind draft final memory passed slots=%lu dual=%d\n",
                (unsigned long)((PerchView *)dock.panel.contentView).slotCount,((PerchView *)dock.panel.contentView).dualPose);
            break;
        }
        case 7: {
            if (![[self->_companion metrics][@"event_displayed"] boolValue]) return;
            DockWhisperPanel *pill = [dock.panel valueForKey:@"pill"];
            NSCAssert(pill.visible && pill.drawnText.length, @"real invitation");
            pill.choose(YES);
            fprintf(stderr,"dock invitation displayed and closed\n");
            [timer invalidate];
            break;
        }
        }
        ++step;
    }];
}
