// Run only in a disposable profile with a random synthetic credential.
#ifndef PET_INSTRUMENTATION
#error Requires the isolated probe Keychain service
#endif
#import "Welcome.h"

static NSButton *button(NSView *view, NSString *label) {
    if ([view isKindOfClass:NSButton.class] && [((NSButton *)view).title isEqual:label]) return (NSButton *)view;
    for (NSView *child in view.subviews)
        if (NSButton *target = button(child,label)) return target;
    return nil;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 2;
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        alarm(12);
        NSString *root = @(argv[1]), *mode = @(argv[2]);
        OSStatus status;
        if ([mode isEqual:@"clear"]) return clearDialogueKey(root) ? 0 : 3;
        if ([mode isEqual:@"read"]) {
            if (welcome(root,@"",YES,nil)) return 4;
            return validDialogueKey(welcome(root,@"",NO,nil)) ? 0 : 5;
        }
        BOOL save = [mode isEqual:@"save"];
        if (loadDialogueKey(root,&status) || status != errSecItemNotFound) return 6;
        NSString *fake = [@"sk-" stringByAppendingString:NSUUID.UUID.UUIDString];
        __block BOOL clicked = NO;
        NSTimer *timer = [NSTimer timerWithTimeInterval:.1 repeats:YES block:^(NSTimer *t){
            NSView *v = NSApp.modalWindow.contentView;
            NSButton *check = button(v,@"将密钥保存到本机钥匙串");
            if (!check || clicked) return;
            if (!check.enabled || check.state != NSControlStateValueOff) exit(7);
            for (NSView *field in check.superview.subviews)
                if ([field isKindOfClass:NSSecureTextField.class]) [(NSSecureTextField *)field setStringValue:fake];
            clicked = YES;
            if (save) check.state = NSControlStateValueOn;
            [button(v,save ? @"同意上述范围并连接" : @"离线进入") performClick:nil];
        }];
        [NSRunLoop.mainRunLoop addTimer:timer forMode:NSRunLoopCommonModes];
        NSString *value = welcome(root,@"",NO,nil);
        [timer invalidate];
        if (!clicked) return 8;
        if (save) return [value isEqual:fake] && [loadDialogueKey(root,&status) isEqual:fake] ? 0 : 9;
        return !value && !loadDialogueKey(root,&status) && status == errSecItemNotFound ? 0 : 10;
    }
}
