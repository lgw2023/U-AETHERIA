// Local acceptance only. Restrict accessibility to the identified packaged Renderer and its chat.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>

static id attr(id node, CFStringRef key) {
    CFTypeRef value = NULL;
    if (AXUIElementCopyAttributeValue((__bridge AXUIElementRef)node,key,&value) != kAXErrorSuccess) return nil;
    return CFBridgingRelease(value);
}

static id find(id node, NSString *role, NSString *label, NSUInteger depth) {
    if (!node || !depth) return nil;
    if ([attr(node,kAXRoleAttribute) isEqual:role] &&
        (!label || [attr(node,kAXTitleAttribute) isEqual:label] || [attr(node,kAXDescriptionAttribute) isEqual:label]))
        return node;
    for (id child in attr(node,kAXChildrenAttribute)) {
        id match = find(child,role,label,depth-1);
        if (match) return match;
    }
    return nil;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 4 || !AXIsProcessTrusted()) return 2;
        NSString *expected = [NSString stringWithUTF8String:argv[1]];
        NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:atoi(argv[2])];
        if (![app.bundleIdentifier isEqual:@"org.uaetheria.petwindow"] ||
            ![app.bundleURL.path isEqual:expected]) return 3;
        id ax = CFBridgingRelease(AXUIElementCreateApplication(app.processIdentifier));
        NSString *action = [NSString stringWithUTF8String:argv[3]];
        for (id window in attr(ax,kAXWindowsAttribute)) {
            if (![attr(window,kAXTitleAttribute) isEqual:@"快捷聊天"]) continue;
            id input = find(window,@"AXTextArea",@"消息输入",12);
            id history = find(window,@"AXTextArea",@"聊天历史",12);
            if ([action isEqual:@"inspect"]) {
                NSDictionary *data = @{@"draft":input ? attr(input,kAXValueAttribute) ?: @"" : @"",
                    @"history":history ? attr(history,kAXValueAttribute) ?: @"" : @"",
                    @"preview":@(find(window,@"AXSheet",nil,8) != nil)};
                NSData *json = [NSJSONSerialization dataWithJSONObject:data options:0 error:nil];
                fwrite(json.bytes,1,json.length,stdout);
                return 0;
            }
            if (argc != 5) return 4;
            NSString *text = [NSString stringWithUTF8String:argv[4]];
            if ([action isEqual:@"input"] && input)
                return AXUIElementSetAttributeValue((__bridge AXUIElementRef)input,kAXValueAttribute,
                    (__bridge CFStringRef)text) == kAXErrorSuccess ? 0 : 5;
            id button = find(window,@"AXButton",text,12);
            if ([action isEqual:@"press"] && button && [attr(button,kAXEnabledAttribute) boolValue])
                return AXUIElementPerformAction((__bridge AXUIElementRef)button,kAXPressAction) == kAXErrorSuccess ? 0 : 6;
        }
        return 7;
    }
}
