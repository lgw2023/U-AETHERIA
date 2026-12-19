// Included only in the instrumented candidate. Exercise the actual AppKit actions.
static void exerciseLooks(NSMenu *looks) {
    if (![NSProcessInfo.processInfo.environment[@"H01_EXERCISE"] isEqual:@"menu"]) return;
    __block NSInteger step = 0, frames = 0;
    [NSTimer scheduledTimerWithTimeInterval:.2 repeats:YES block:^(NSTimer *timer) {
        NSDictionary *health = desktop.health();
        NSInteger count = [health[@"frames"] integerValue];
        NSUInteger bytes = [health[@"poolPeak"] unsignedIntegerValue];
        NSInteger route = step % 3;
        if ([looks itemAtIndex:route].state != NSControlStateValueOn) return;
        if (route == 2) {
            NSCAssert(!bytes && ![health[@"visible"] boolValue], @"chat must release the stage");
        } else {
            if (![health[@"visible"] boolValue] || count < frames+4) return;
            NSCAssert(bytes && bytes <= (24u<<20) && (bytes == 15575040) == (route == 0), @"stage mismatch");
        }
        frames = count;
        fprintf(stderr,"H01 step=%ld route=%ld frames=%ld bytes=%lu\n",step,route,count,bytes);
        if (step == 60) { [timer invalidate]; return; }
        [looks performActionForItemAtIndex:++step % 3];
    }];
}
