// Standalone installed-package test. Inspect only the exact requested running application.
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>

static id attribute(AXUIElementRef element, CFStringRef name) {
    CFTypeRef value = NULL;
    if (AXUIElementCopyAttributeValue(element,name,&value) != kAXErrorSuccess) return nil;
    return CFBridgingRelease(value);
}

static void visit(AXUIElementRef element, unsigned depth, NSMutableArray *controls, NSMutableArray *labels) {
    if (depth > 12) return;
    NSString *role = attribute(element,kAXRoleAttribute);
    if ([role isEqual:@"AXStaticText"]) {
        id label = attribute(element,kAXValueAttribute);
        if ([label isKindOfClass:NSString.class]) [labels addObject:label];
    }
    if ([role isEqual:@"AXButton"] || [role isEqual:@"AXTextField"] || [role isEqual:@"AXPopUpButton"] ||
        [role isEqual:@"AXMenuItem"]) [controls addObject:(__bridge id)element];
    for (id child in attribute(element,kAXChildrenAttribute)) visit((__bridge AXUIElementRef)child,depth+1,controls,labels);
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 3 || !AXIsProcessTrusted()) return 2;
        NSString *path = [NSString stringWithUTF8String:argv[1]];
        NSString *action = [NSString stringWithUTF8String:argv[2]];
        BOOL discovery = [action hasPrefix:@"discovery-"];
        if (discovery) action = [action substringFromIndex:10];
        for (NSRunningApplication *app in [NSRunningApplication runningApplicationsWithBundleIdentifier:@"org.uaetheria.local"]) {
            if (![app.bundleURL.path isEqual:path]) continue;
            if ([action isEqual:@"quit"]) return [app terminate] ? 0 : 3;
            AXUIElementRef ax = AXUIElementCreateApplication(app.processIdentifier);
            NSArray *windows = attribute(ax,kAXWindowsAttribute);
            CFRelease(ax);
            for (id item in windows) {
                AXUIElementRef window = (__bridge AXUIElementRef)item;
                NSString *title = discovery ? @"记忆发现服务" : @"开始使用 · 本机连接";
                if (![attribute(window,kAXTitleAttribute) isEqual:title]) continue;
                if ([action isEqual:@"close"]) {
                    id button = attribute(window,kAXCloseButtonAttribute);
                    return button && AXUIElementPerformAction((__bridge AXUIElementRef)button,kAXPressAction)
                                     == kAXErrorSuccess ? 0 : 9;
                }
                NSMutableArray *controls = [NSMutableArray array], *labels = [NSMutableArray array];
                visit(window,0,controls,labels);
                if ([action isEqual:@"status"]) {
                    NSMutableDictionary *buttons = [NSMutableDictionary new];
                    NSString *selection = @"";
                    for (id control in controls) {
                        AXUIElementRef node = (__bridge AXUIElementRef)control;
                        NSString *role = attribute(node,kAXRoleAttribute);
                        if ([role isEqual:@"AXPopUpButton"]) {
                            NSString *value = attribute(node,kAXValueAttribute);
                            if ([value isKindOfClass:NSString.class]) selection = value;
                        }
                        if (![role isEqual:@"AXButton"]) continue;
                        NSString *name = attribute(node,kAXTitleAttribute);
                        if (name.length) buttons[name] = attribute(node,kAXEnabledAttribute) ?: @NO;
                    }
                    NSDictionary *result = @{@"pid":@(app.processIdentifier),@"path":app.bundleURL.path,
                                             @"labels":labels,@"buttons":buttons,@"selection":selection};
                    NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
                    fwrite(json.bytes,1,json.length,stdout);
                    return 0;
                }
                for (id control in controls) {
                    AXUIElementRef element = (__bridge AXUIElementRef)control;
                    if (![attribute(element,kAXEnabledAttribute) boolValue]) continue;
                    NSString *role = attribute(element,kAXRoleAttribute);
                    if ([action isEqual:@"press"] && argc == 4 && [role isEqual:@"AXButton"] &&
                        [attribute(element,kAXTitleAttribute) isEqual:[NSString stringWithUTF8String:argv[3]]])
                        return AXUIElementPerformAction(element,kAXPressAction) == kAXErrorSuccess ? 0 : 4;
                    if (argc == 4 && [action isEqual:@"select"] && [role isEqual:@"AXPopUpButton"] &&
                        [attribute(element,kAXDescriptionAttribute) isEqual:discovery ? @"发现服务提供方" : @"连接方式"]) {
                        NSString *choice = [NSString stringWithUTF8String:argv[3]];
                        if ([attribute(element,kAXValueAttribute) isEqual:choice]) return 0;
                        if (AXUIElementPerformAction(element,kAXPressAction) != kAXErrorSuccess) return 10;
                        for (int i=0; i<30; ++i) {
                            [NSThread sleepForTimeInterval:.025];
                            NSMutableArray *items = [NSMutableArray new];
                            visit(element,0,items,[NSMutableArray new]);
                            for (id item in items) {
                                AXUIElementRef option = (__bridge AXUIElementRef)item;
                                if (![attribute(option,kAXRoleAttribute) isEqual:@"AXMenuItem"] ||
                                    ![attribute(option,kAXTitleAttribute) isEqual:choice]) continue;
                                if (AXUIElementPerformAction(option,kAXPressAction) != kAXErrorSuccess) return 11;
                                for (int j=0; j<30; ++j) {
                                    [NSThread sleepForTimeInterval:.025];
                                    if ([attribute(element,kAXValueAttribute) isEqual:choice]) return 0;
                                }
                                return 13;
                            }
                        }
                        return 12;
                    }
                    if (![role isEqual:@"AXTextField"]) continue;
                    if ([action isEqual:@"model"] && discovery && argc == 4 &&
                        [attribute(element,kAXDescriptionAttribute) isEqual:@"发现服务模型"])
                        return AXUIElementSetAttributeValue(element,kAXValueAttribute,
                            (__bridge CFStringRef)[NSString stringWithUTF8String:argv[3]]) == kAXErrorSuccess ? 0 : 5;
                    if ([action isEqual:@"core"] && argc == 4 &&
                        [attribute(element,kAXDescriptionAttribute) isEqual:@"Core 资料目录"])
                        return AXUIElementSetAttributeValue(element,kAXValueAttribute,
                            (__bridge CFStringRef)[NSString stringWithUTF8String:argv[3]]) == kAXErrorSuccess ? 0 : 5;
                    if ([action isEqual:@"input"] && [attribute(element,kAXSubroleAttribute) isEqual:@"AXSecureTextField"]) {
                        NSString *value = [[NSString alloc] initWithData:NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile
                                                                encoding:NSUTF8StringEncoding];
                        if (!value.length || value.length > 200) return 6;
                        // AX values are write-only for this fixture. Never read a secure field.
                        return AXUIElementSetAttributeValue(element,kAXValueAttribute,(__bridge CFStringRef)value)
                                == kAXErrorSuccess ? 0 : 7;
                    }
                }
            }
        }
        return 8;
    }
}
