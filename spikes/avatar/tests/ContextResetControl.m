// Local acceptance only. Restrict accessibility to windows owned by the identified packaged Renderer.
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

static int press(id node) {
    return node && [attr(node,kAXEnabledAttribute) boolValue] &&
        AXUIElementPerformAction((__bridge AXUIElementRef)node,kAXPressAction) == kAXErrorSuccess ? 0 : 6;
}

static void collectLabels(id node, NSMutableArray *labels, NSUInteger depth) {
    if (!node || !depth) return;
    if ([attr(node,kAXRoleAttribute) isEqual:@"AXStaticText"]) {
        id value = attr(node,kAXValueAttribute);
        if ([value isKindOfClass:NSString.class]) [labels addObject:value];
    }
    for (id child in attr(node,kAXChildrenAttribute)) collectLabels(child,labels,depth-1);
}

static void collectControls(id node, NSMutableArray *rows, NSUInteger depth) {
    if (!node || !depth) return;
    NSString *role = attr(node,kAXRoleAttribute);
    if (role && [@[@"AXButton",@"AXSheet",@"AXPopUpButton",@"AXMenu",@"AXMenuItem",@"AXStaticText"] containsObject:role])
        [rows addObject:@[role,attr(node,kAXTitleAttribute) ?: @"",attr(node,kAXDescriptionAttribute) ?: @"",
            attr(node,kAXValueAttribute) ?: @"",attr(node,kAXEnabledAttribute) ?: @NO]];
    for (id child in attr(node,kAXChildrenAttribute)) collectControls(child,rows,depth-1);
}

static int emit(NSDictionary *data) {
    NSData *json = [NSJSONSerialization dataWithJSONObject:data options:0 error:nil];
    fwrite(json.bytes,1,json.length,stdout);
    return 0;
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
        if ([action isEqual:@"open-companion"])
            return press(find(attr(ax,kAXMenuBarAttribute),@"AXMenuItem",@"主动陪伴…",8));
        if ([action hasPrefix:@"companion-"] || [action hasPrefix:@"memory-"] || [action isEqual:@"close-window"]) {
            if (argc < 5) return 4;
            NSString *title = [NSString stringWithUTF8String:argv[4]];
            if (![title hasPrefix:@"安装验收角色 · 角色人格 · "] && ![title hasPrefix:@"关系与情绪 · 安装验收角色 · "] && ![@[@"主动陪伴 · 本机实验", @"本机主动陪伴", @"快捷聊天", @"角色记忆"] containsObject:title]) return 4;
            for (id window in attr(ax,kAXWindowsAttribute)) {
                if (![attr(window,kAXTitleAttribute) isEqual:title]) continue;
                if ([action isEqual:@"companion-controls"]) {
                    NSMutableArray *rows = [NSMutableArray new];
                    collectControls(window,rows,16);
                    return emit(@{@"controls":rows});
                }
                if ([action isEqual:@"close-window"]) return press(attr(window,kAXCloseButtonAttribute));
                if (([action isEqual:@"companion-choice"] || [action isEqual:@"companion-selected"]) && argc==7) {
                    NSString *name = [NSString stringWithUTF8String:argv[5]];
                    NSString *choice = [NSString stringWithUTF8String:argv[6]];
                    id container = [name isEqual:@"观察主题"] ? find(window,@"AXSheet",nil,10) : window;
                    id menu = find(container,@"AXPopUpButton",[name isEqual:@"观察主题"] ? nil : name,14);
                    if ([attr(menu,kAXValueAttribute) isEqual:choice]) return 0;
                    if ([action isEqual:@"companion-selected"]) return 6;
                    id shown = find(menu,@"AXMenuItem",choice,6);
                    if (shown) return press(shown);
                    if (press(menu)) return 6;
                    for (int i=0; i<30; ++i) {
                        id entry = find(menu,@"AXMenuItem",choice,6);
                        if (entry) return press(entry);
                        [NSThread sleepForTimeInterval:.025];
                    }
                    return 6;
                }
                if ([action hasPrefix:@"memory-"] && [title isEqual:@"角色记忆"]) {
                    id area = find(window,@"AXTextArea",@"获准来源",12);
                    if ([action isEqual:@"memory-auto-detail"] && argc==6) {
                        NSString *label = [NSString stringWithUTF8String:argv[5]];
                        if (![@[@"自动续聊授权详情",@"自动续聊计划详情"] containsObject:label]) return 4;
                        id sheet = find(window,@"AXSheet",nil,12);
                        id detail = find(sheet,@"AXTextArea",label,14);
                        id scroll = find(sheet,@"AXScrollArea",nil,14);
                        if (!detail || !scroll) return 6;
                        CGSize size = CGSizeZero;
                        NSSize view = NSZeroSize;
                        id frame = attr(scroll,kAXSizeAttribute);
                        if (frame && AXValueGetValue((__bridge AXValueRef)frame,kAXValueCGSizeType,&size))
                            view = NSSizeFromCGSize(size);
                        return emit(@{@"text":attr(detail,kAXValueAttribute) ?: @"",
                                      @"width":@(view.width), @"height":@(view.height)});
                    }
                    if ([action isEqual:@"memory-capability"]) {
                        id assisted = find(window,@"AXButton",@"模型辅助提取…",12);
                        id local = find(window,@"AXButton",@"提取候选",12);
                        if (!assisted || !local) return 6;
                        return emit(@{@"assisted":attr(assisted,kAXEnabledAttribute), @"local":attr(local,kAXEnabledAttribute)});
                    }
                    if ([action isEqual:@"memory-read"]) {
                        NSMutableArray *labels = [NSMutableArray new];
                        collectLabels(window,labels,12);
                        id preview = find(window,@"AXButton",@"核对选段",12);
                        id value = attr(area,kAXSelectedTextRangeAttribute);
                        CFRange range;
                        NSArray *span = @[];
                        if (value && CFGetTypeID((__bridge CFTypeRef)value) == AXValueGetTypeID() &&
                            AXValueGetValue((__bridge AXValueRef)value,kAXValueCFRangeType,&range))
                            span = @[@(range.location), @(range.location + range.length)];
                        return emit(@{@"labels":labels, @"evidence":attr(area,kAXValueAttribute) ?: @"",
                            @"preview_enabled":attr(preview,kAXEnabledAttribute) ?: @NO, @"selection_utf16":span});
                    }
                    if (argc != 6) return 4;
                    NSString *text = [NSString stringWithUTF8String:argv[5]];
                    if ([action isEqual:@"memory-selected"]) {
                        id popup = find(window,@"AXPopUpButton",@"本会话已提交的用户消息",12);
                        return [attr(popup,kAXValueAttribute) isEqual:text] ? 0 : 6;
                    }
                    if ([action isEqual:@"memory-source"]) {
                        id popup = find(window,@"AXPopUpButton",@"本会话已提交的用户消息",12);
                        if (press(popup)) return 6;
                        for (int i=0; i<30; ++i) {
                            id entry = find(popup,@"AXMenuItem",text,5);
                            if (entry) return press(entry);
                            [NSThread sleepForTimeInterval:.025];
                        }
                        return 6;
                    }
                    if ([action isEqual:@"memory-select"] && area) {
                        NSString *message = attr(area,kAXValueAttribute);
                        NSRange range = [message rangeOfString:text];
                        if (!message || range.location == NSNotFound || !range.length) return 6;
                        CFRange span = CFRangeMake(range.location,range.length);
                        AXValueRef value = AXValueCreate(kAXValueCFRangeType,&span);
                        AXError error = AXUIElementSetAttributeValue((__bridge AXUIElementRef)area,kAXSelectedTextRangeAttribute,value);
                        CFRelease(value);
                        return error == kAXErrorSuccess ? 0 : 6;
                    }
                }
                id enabled = find(window,@"AXCheckBox",@"对此角色启用主动陪伴",12);
                if ([action isEqual:@"companion-state"]) {
                    NSMutableArray *labels = [NSMutableArray new];
                    collectLabels(window,labels,12);
                    return emit(@{@"labels":labels, @"enabled":attr(enabled,kAXValueAttribute) ?: NSNull.null,
                                  @"focused":attr(window,kAXMainAttribute) ?: @NO});
                }
                if ([action isEqual:@"companion-pacing-state"] && [title isEqual:@"主动陪伴 · 本机实验"]) {
                    id box = find(window,@"AXCheckBox",@"连续两次关闭气泡后，延长下次搭话间隔",12);
                    id save = find(window,@"AXButton",@"保存",12);
                    if (!box || !save) return 6;
                    NSMutableArray *labels = [NSMutableArray new];
                    collectLabels(window,labels,12);
                    return emit(@{@"labels":labels, @"adaptive":attr(box,kAXValueAttribute) ?: NSNull.null,
                                  @"ready":attr(save,kAXEnabledAttribute) ?: @NO});
                }
                if ([action isEqual:@"companion-model"]) {
                    id popup = find(window,@"AXPopUpButton",@"内容模式",12);
                    if (!popup) return 6;
                    if ([attr(popup,kAXValueAttribute) isEqual:@"模型生成短句"]) return 0;
                    if (find(window,@"AXSheet",nil,8) || press(popup)) return 6;
                    id choice = nil;
                    for (int i=0; i<30 && !choice; ++i) {
                        [NSThread sleepForTimeInterval:.025];
                        choice = find(popup,@"AXMenuItem",@"模型生成短句",6);
                    }
                    if (press(choice)) return 6;
                    for (int i=0; i<30; ++i) {
                        if ([attr(popup,kAXValueAttribute) isEqual:@"模型生成短句"]) return 0;
                        [NSThread sleepForTimeInterval:.025];
                    }
                    return 6;
                }
                if ([action isEqual:@"companion-persona"] && argc == 6) {
                    NSString *label = [NSString stringWithUTF8String:argv[5]];
                    if (![@[@"表达风格", @"互动偏好"] containsObject:label]) return 4;
                    id box = find(window,@"AXCheckBox",label,12);
                    return [attr(box,kAXValueAttribute) boolValue] ? 0 : press(box);
                }
                if ([action isEqual:@"companion-check"] && argc == 6 && enabled) {
                    BOOL current = [attr(enabled,kAXValueAttribute) boolValue];
                    return current == (atoi(argv[5]) != 0) ? 0 : press(enabled);
                }
                if ([action isEqual:@"companion-adaptive"] && argc == 6) {
                    id box = find(window,@"AXCheckBox",@"连续两次关闭气泡后，延长下次搭话间隔",12);
                    if (!box) return 6;
                    BOOL current = [attr(box,kAXValueAttribute) boolValue];
                    return current == (atoi(argv[5]) != 0) ? 0 : press(box);
                }
                if ([action isEqual:@"companion-segment"] && argc == 6) {
                    NSString *label = [NSString stringWithUTF8String:argv[5]];
                    return press(find(window,@"AXRadioButton",label,12) ?: find(window,@"AXButton",label,12));
                }
                if ([action isEqual:@"companion-press"] && argc == 6)
                    return press(find(window,@"AXButton",[NSString stringWithUTF8String:argv[5]],12));
            }
            return 7;
        }
        for (id window in attr(ax,kAXWindowsAttribute)) {
            if (![attr(window,kAXTitleAttribute) isEqual:@"快捷聊天"]) continue;
            id input = find(window,@"AXTextArea",@"消息输入",12);
            id history = find(window,@"AXTextArea",@"聊天历史",12);
            if ([action isEqual:@"social-capability"]) {
                id entry = find(window,@"AXButton",@"关系与情绪…",12);
                if (!entry) return 7;
                return emit(@{@"enabled":attr(entry,kAXEnabledAttribute) ?: @NO,
                              @"help":attr(entry,kAXHelpAttribute) ?: @""});
            }
            if ([action isEqual:@"inspect"]) {
                NSDictionary *data = @{@"draft":input ? attr(input,kAXValueAttribute) ?: @"" : @"",
                    @"history":history ? attr(history,kAXValueAttribute) ?: @"" : @"",
                    @"preview":@(find(window,@"AXSheet",nil,8) != nil)};
                return emit(data);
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
