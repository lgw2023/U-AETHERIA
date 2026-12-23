// Synthetic managed Core only. No text, identifiers, local paths or keys in the log.
- (void)exerciseDock {
    __block NSInteger step = 0;
    __block NSString *original;
    __block id<DockTurnStream> stream;
    __block BOOL partial = NO, completed = NO;
    __block NSUInteger polls = 0;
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
            original = key;
            NSCAssert(dock.currentConversation.messages.count >= 2, @"seed history");
            [dock saveDraft:@"A"];
            stream = [dock replyTo:@"hold" update:^(DockMessage *msg, BOOL final) {
                NSCAssert(!final, @"hold must remain active");
                partial = [msg.text isEqual:@"mock"];
            }];
            break;
        }
        case 1:
            if (!partial) return;
            [stream cancel];
            [stream cancel];
            [dock saveDraft:@"A"];
            [dock createConversation];
            break;
        case 2:
            NSCAssert(![key isEqual:original] && !dock.currentConversation.draft.length, @"new thread");
            [dock saveDraft:@"B"];
            NSCAssert([dock selectConversation:original], @"rebind original");
            break;
        case 3:
            NSCAssert([key isEqual:original] && [dock.currentConversation.draft isEqual:@"A"], @"draft isolation");
            stream = [dock replyTo:@"你好" update:^(DockMessage *msg, BOOL final) {
                if (final) completed = msg.text.length && ![msg.text containsString:@"核对"];
            }];
            break;
        case 4:
            if (!completed) return;
            [dock open];
            break;
        case 5: {
            if (!dock.panel.expanded) return;
            DockChatView *chat = ((PerchView *)dock.panel.contentView).chat;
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
            [dock.panel collapse];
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
