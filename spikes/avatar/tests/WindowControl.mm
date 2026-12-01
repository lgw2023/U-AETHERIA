// Test-only accessibility interaction with the single PID supplied by the parent harness.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#include <initializer_list>

static id attr(AXUIElementRef node, CFStringRef key) {
    CFTypeRef value = NULL;
    if (node && AXUIElementCopyAttributeValue(node, key, &value) == kAXErrorSuccess)
        return CFBridgingRelease(value);
    return nil;
}
static NSArray *children(id node) { return attr((__bridge AXUIElementRef)node, kAXChildrenAttribute) ?: @[]; }
static BOOL press(id node) {
    return node && AXUIElementPerformAction((__bridge AXUIElementRef)node, kAXPressAction) == kAXErrorSuccess;
}
static id named(id node, NSString *title, int depth) {
    if (!depth)
        return nil;
    if ([attr((__bridge AXUIElementRef)node, kAXTitleAttribute) isEqual:title])
        return node;
    for (id child in children(node))
        if (id found = named(child, title, depth - 1))
            return found;
    return nil;
}
int main(int argc, const char **argv) {
    @autoreleasepool {
        if ([NSBundle.mainBundle.bundleIdentifier isEqual:@"org.uaetheria.test.chathandoff"]) {
            NSURL *marker = [[NSBundle.mainBundle.bundleURL URLByDeletingLastPathComponent]
                URLByAppendingPathComponent:@"chat-opened"];
            return [@"opened" writeToURL:marker atomically:YES encoding:NSUTF8StringEncoding error:nil] ? 0
                                                                                                        : 1;
        }
        if (argc != 3)
            return 2;
        pid_t pid = atoi(argv[1]);
        NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
        if (![app.bundleIdentifier isEqual:@"org.uaetheria.petwindow"])
            return 3;
        NSString *command = [NSString stringWithUTF8String:argv[2]];
        if ([command isEqual:@"terminate"])
            return [app terminate] ? 0 : 4;
        if (!AXIsProcessTrusted())
            return 5;
        id node = CFBridgingRelease(AXUIElementCreateApplication(pid));
        if ([command isEqual:@"shortcut"] || [command isEqual:@"app-shortcut"]) {
            BOOL local = [command isEqual:@"app-shortcut"];
            if (local) {
                [app activateWithOptions:0];
                NSDate *end = [NSDate dateWithTimeIntervalSinceNow:3];
                while (!app.active && end.timeIntervalSinceNow > 0)
                    [NSThread sleepForTimeInterval:.03];
            }
            // Post to the system only if the target test application owns a registered recovery key.
            if (!CGPreflightPostEventAccess())
                return 5;
            CGEventSourceRef source = CGEventSourceCreate(kCGEventSourceStateHIDSystemState);
            auto stroke = [&](CGKeyCode code, bool down, CGEventFlags flags) {
                CGEventRef key = CGEventCreateKeyboardEvent(source, code, down);
                CGEventSetFlags(key, flags);
                if (local)
                    CGEventPostToPid(pid, key);
                else
                    CGEventPost(kCGHIDEventTap, key);
                CFRelease(key);
                [NSThread sleepForTimeInterval:.035];
            };
            CGEventFlags cmd = kCGEventFlagMaskCommand, chord = local ? cmd : cmd | kCGEventFlagMaskAlternate;
            stroke(55, true, cmd);
            if (!local)
                stroke(58, true, chord);
            stroke(15, true, chord);
            stroke(15, false, chord);
            if (!local)
                stroke(58, false, cmd);
            stroke(55, false, 0);
            CFRelease(source);
            return 0;
        }
        id extras = attr((__bridge AXUIElementRef)node, CFSTR("AXExtrasMenuBar"));
        id status = children(extras).firstObject;
        if ([command isEqual:@"describe"]) {
            printf("extras=%d status=%d children=%ld role=%s\n", extras != nil, status != nil,
                   (long)children(node).count,
                   [attr((__bridge AXUIElementRef)status, kAXRoleAttribute) UTF8String] ?: "");
            return 0;
        }
        if (!status)
            return 6;
        // AppKit can enter the menu tracking run loop before the synchronous AX press replies.
        BOOL outfitAction = [command containsString:@"合书至空手"] || [command containsString:@"取书、阅读、放书"];
        // The status item's AXPress may return only after menu tracking finishes.
        // Look for the requested item while the menu is still open.
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            AXUIElementPerformAction((__bridge AXUIElementRef)status, kAXPressAction);
        });
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:3];
        while (deadline.timeIntervalSinceNow > 0) {
            id item = nil;
            if (outfitAction) {
                id group = named(children(status).firstObject, @"栖光外观", 2);
                item = named(group, command, 3);
            } else {
                id menu = children(status).firstObject;
                for (id child in children(menu))
                    if ([attr((__bridge AXUIElementRef)child, kAXTitleAttribute) isEqual:command]) {
                        item = child;
                        break;
                    }
                if (!item && menu) item = named(menu, command, 4);
            }
            if (item) {
                AXError result = AXUIElementPerformAction((__bridge AXUIElementRef)item, kAXPressAction);
                return result == kAXErrorSuccess || result == kAXErrorCannotComplete ? 0 : 7;
            }
            [NSThread sleepForTimeInterval:.04];
        }
        AXUIElementPerformAction((__bridge AXUIElementRef)status, kAXCancelAction);
        return 8;
    }
}
