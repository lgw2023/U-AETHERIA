#import "AppearanceWindow.h"
#import "../apple/Spike.h"
#import <ImageIO/ImageIO.h>

@interface AppearanceDocument : NSView
@end
@implementation AppearanceDocument
- (BOOL)isFlipped { return YES; }
@end

// Capture the binding at mouse-down. A rebind while AppKit tracks the button retires that click.
@interface AppearanceButton : NSButton
@property NSUInteger session;
@property NSNumber *trackingSession;
@end
@implementation AppearanceButton
- (void)mouseDown:(NSEvent *)event {
    self.trackingSession = @(self.session);
    [super mouseDown:event];
    self.trackingSession = nil;
}
@end

@interface AppearancePanel : NSWindow
@property(copy) NSArray<NSButton *> *controls;
@end
@implementation AppearancePanel
- (void)sendEvent:(NSEvent *)event {
    if (event.type == NSEventTypeKeyDown && event.keyCode == 48 &&
        !(event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagOption | NSEventModifierFlagControl))) {
        NSInteger step = event.modifierFlags & NSEventModifierFlagShift ? -1 : 1;
        NSInteger count = self.controls.count;
        NSInteger index = [self.controls indexOfObjectIdenticalTo:(id)self.firstResponder];
        if (index == NSNotFound) index = step > 0 ? -1 : 0;
        for (NSInteger i=0; i<count; ++i) {
            index = (index + step + count) % count;
            NSButton *button = self.controls[index];
            if (button.enabled && !button.isHiddenOrHasHiddenAncestor && [self makeFirstResponder:button]) {
                [button scrollRectToVisible:NSInsetRect(button.bounds,-4,-4)];
                return;
            }
        }
    }
    [super sendEvent:event];
}
- (void)cancelOperation:(id)sender { [self performClose:sender]; }
@end

static NSString *resourceName(NSString *value) {
    return @{@"" : @"尚未检查", @"ready":@"已安装", @"damaged":@"损坏，需修复",
             @"missing":@"未安装"}[value ?: @""] ?: @"尚未检查";
}
static NSTextField *heading(NSString *value) {
    NSTextField *label = [NSTextField labelWithString:value];
    label.font = [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold];
    return label;
}

#ifdef PET_INSTRUMENTATION
static NSHashTable *panels, *images, *tasks;
#endif
@implementation AppearanceWindow {
    NSTextField *_identity, *_current, *_mode, *_notice, *_expressionTitle, *_motionTitle;
    NSTextField *_importDescription, *_importStatus;
    NSStackView *_stack, *_expressions;
    NSMutableDictionary<NSString *, NSButton *> *_buttons;
    NSMutableArray<NSButton *> *_order;
    NSMutableDictionary<NSString *, NSTextField *> *_labels;
    NSMutableDictionary<NSString *, NSImageView *> *_portraits;
    NSMutableDictionary<NSString *, NSURLSessionDataTask *> *_reads;
    NSMutableDictionary<NSString *, NSData *> *_thumbnailCache;
    NSURLSession *_thumbnails;
    NSDictionary *_state;
    NSString *_selection;
}
- (instancetype)initWithThumbnailCache:(NSMutableDictionary<NSString *,NSData *> *)cache {
    if ((self = [super init])) _thumbnailCache = cache;
    return self;
}
- (NSButton *)button:(NSString *)title command:(NSString *)command {
    NSButton *b = [AppearanceButton buttonWithTitle:title target:self action:@selector(choose:)];
    [_order addObject:b];
    b.identifier = command;
    _buttons[command] = b;
    return b;
}
- (void)choose:(AppearanceButton *)button {
    if (button.trackingSession && button.trackingSession.unsignedIntegerValue != button.session) return;
    NSString *command = button.identifier;
    if ([command hasPrefix:@"select/"]) {
        _selection = command.lastPathComponent;
        [self render];
    } else if (button.enabled && self.perform) {
        self.perform([command stringByReplacingOccurrencesOfString:@"$" withString:_selection],
                     [_state[@"session"] unsignedIntegerValue]);
    }
}
- (void)add:(NSView *)view to:(NSStackView *)stack {
    [stack addArrangedSubview:view];
    [view.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active = YES;
}
- (NSStackView *)column {
    NSStackView *v = [NSStackView new];
    v.orientation = NSUserInterfaceLayoutOrientationVertical;
    v.alignment = NSLayoutAttributeLeading;
    v.spacing = 7;
    return v;
}
- (void)openBeside:(NSWindow *)pet state:(NSDictionary *)state {
    if (_window) {
        [NSApp activateIgnoringOtherApps:YES];
        [_window makeKeyAndOrderFront:nil];
        return;
    }
    _buttons = [NSMutableDictionary new];
    _order = [NSMutableArray new];
    _portraits = [NSMutableDictionary new];
    _labels = [NSMutableDictionary new];
    _reads = [NSMutableDictionary new];
    _thumbnails = [NSURLSession sessionWithConfiguration:NSURLSessionConfiguration.ephemeralSessionConfiguration];
    _selection = [state[@"active"] isEqual:@"work"] ? @"work" : @"base";
    _window = [[AppearancePanel alloc] initWithContentRect:NSMakeRect(0,0,516,655)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.contentMinSize = NSMakeSize(435,320);
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
#ifdef PET_INSTRUMENTATION
    if (!panels) {
        panels = [NSHashTable weakObjectsHashTable];
        images = [NSHashTable weakObjectsHashTable];
        tasks = [NSHashTable weakObjectsHashTable];
    }
    [panels addObject:_window];
#endif
    _window.title = @"栖光外观管理";
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    scroll.autohidesScrollers = YES;
    scroll.drawsBackground = NO;
    _window.contentView = scroll;
    NSView *doc = [AppearanceDocument new];
    doc.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.documentView = doc;
    _stack = [self column];
    _stack.translatesAutoresizingMaskIntoConstraints = NO;
    [doc addSubview:_stack];
    [NSLayoutConstraint activateConstraints:@[
        [doc.leadingAnchor constraintEqualToAnchor:scroll.contentView.leadingAnchor],
        [doc.topAnchor constraintEqualToAnchor:scroll.contentView.topAnchor],
        [doc.widthAnchor constraintEqualToAnchor:scroll.contentView.widthAnchor],
        [_stack.leadingAnchor constraintEqualToAnchor:doc.leadingAnchor constant:18],
        [_stack.trailingAnchor constraintEqualToAnchor:doc.trailingAnchor constant:-18],
        [_stack.topAnchor constraintEqualToAnchor:doc.topAnchor constant:14],
        [_stack.bottomAnchor constraintEqualToAnchor:doc.bottomAnchor constant:-16]]];
    [_stack addArrangedSubview:heading(@"角色与会话")];
    _identity = [NSTextField wrappingLabelWithString:@""];
    _identity.selectable = YES;
    [self add:_identity to:_stack];
    _current = [NSTextField wrappingLabelWithString:@""];
    [self add:_current to:_stack];
    _mode = [NSTextField wrappingLabelWithString:@""];
    [self add:_mode to:_stack];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"恢复自动表现" command:@"workshop_resume"], [self button:@"刷新状态" command:@"refresh"],
        [self button:@"重试恢复" command:@"outfit/restore"], [self button:@"显示桌宠" command:@"restore"]]]];
    [_stack addArrangedSubview:[self button:@"绑定角色与会话…" command:@"chat"]];
    [_stack addArrangedSubview:[self button:@"返回默认形象（DeepSeek）" command:@"outfit/apply/default"]];
    [_stack addArrangedSubview:heading(@"衣装")];
    NSStackView *cards = [NSStackView new];
    cards.distribution = NSStackViewDistributionFillEqually;
    for (NSString *key in @[@"base",@"work"]) {
        NSImageView *image = [NSImageView new];
        image.imageScaling = NSImageScaleProportionallyUpOrDown;
        [image.widthAnchor constraintEqualToConstant:56].active = YES;
        [image.heightAnchor constraintEqualToConstant:74].active = YES;
        _portraits[key] = image;
        NSButton *choice = [self button:[key isEqual:@"base"] ? @"基础装 E02" : @"工作装 W01"
                                command:[@"select/" stringByAppendingString:key]];
        [choice setButtonType:NSButtonTypePushOnPushOff];
        NSTextField *label = [NSTextField labelWithString:@""];
        _labels[key] = label;
        NSStackView *description = [self column];
        [description addArrangedSubview:choice];
        [description addArrangedSubview:label];
        [cards addArrangedSubview:[NSStackView stackViewWithViews:@[image,description]]];
    }
    [self add:cards to:_stack];
    _importDescription = [NSTextField wrappingLabelWithString:@""];
    [self add:_importDescription to:_stack];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"安装或修复整套资源…" command:@"import/$"],
        [self button:@"取消安装" command:@"import/cancel"]]]];
    _importStatus = [NSTextField wrappingLabelWithString:@""];
    [self add:_importStatus to:_stack];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"在桌宠中预览" command:@"outfit/preview/$"], [self button:@"应用衣装" command:@"outfit/apply/$"],
        [self button:@"安装或修复衣装…" command:@"outfit/repair/$"]]]];
    [_stack addArrangedSubview:[self button:@"取消预览或应用" command:@"outfit/cancel"]];
    _expressions = [self column];
    _expressionTitle = heading(@"全身八表情");
    [_expressions addArrangedSubview:_expressionTitle];
    NSArray *entries = config[@"base_expressions"][@"entries"];
    NSStackView *row;
    for (NSUInteger i=0; i<entries.count; ++i) {
        if (i % 4 == 0) { row = [NSStackView new]; [_expressions addArrangedSubview:row]; }
        NSDictionary *e = entries[i];
        [row addArrangedSubview:[self button:e[@"name"] command:[@"outfit/expression/" stringByAppendingString:e[@"id"]]]];
    }
    [_expressions addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"恢复平静" command:@"outfit/neutral"], [self button:@"安装或修复表情包…" command:@"outfit/expression-install"]]]];
    [_stack addArrangedSubview:_expressions];
    _motionTitle = heading(@"动作");
    [_stack addArrangedSubview:_motionTitle];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"播放动作" command:@"outfit/play/$"], [self button:@"停止动作" command:@"outfit/stop/$"],
        [self button:@"安装或修复动作包…" command:@"outfit/motion-install/$"]]]];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _notice.textColor = NSColor.secondaryLabelColor;
    [self add:_notice to:_stack];
    NSRect area = (pet.screen ?: NSScreen.mainScreen).visibleFrame, frame = _window.frame;
    CGFloat right = NSMaxX(pet.frame) + 12, left = NSMinX(pet.frame) - frame.size.width - 12;
    CGFloat x = NSMaxX(area)-right >= NSMinX(pet.frame)-NSMinX(area) ? right : left;
    frame.origin.x = MAX(NSMinX(area), MIN(x, NSMaxX(area)-frame.size.width));
    frame.size.height = MIN(frame.size.height, area.size.height);
    frame.origin.y = NSMidY(area) - frame.size.height/2;
    [_window setFrame:frame display:NO];
    [self update:state];
    ((AppearancePanel *)_window).controls = _order;
    [_window recalculateKeyViewLoop];
    [_window makeFirstResponder:_buttons[[@"select/" stringByAppendingString:_selection]]];
    [NSApp activateIgnoringOtherApps:YES];
    [_window makeKeyAndOrderFront:nil];
}
- (void)thumbnail:(NSString *)key {
    NSData *cached = _thumbnailCache[key];
    if (cached) {
        _portraits[key].image = [[NSImage alloc] initWithData:cached];
#ifdef PET_INSTRUMENTATION
        if (_portraits[key].image) [images addObject:_portraits[key].image];
#endif
        return;
    }
    NSURL *url = [baseURL URLByAppendingPathComponent:[@"static/" stringByAppendingString:key]];
    __weak AppearanceWindow *weak = self;
    __weak NSImageView *view = _portraits[key];
    NSURLRequest *request = [NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:4];
    __block __weak NSURLSessionDataTask *pending;
    NSURLSessionDataTask *task = [_thumbnails dataTaskWithRequest:request completionHandler:
        ^(NSData *bytes, NSURLResponse *response, NSError *error) {
            CGImageSourceRef src = bytes && !error ? CGImageSourceCreateWithData((__bridge CFDataRef)bytes,NULL) : NULL;
            CGImageRef cg = src ? CGImageSourceCreateThumbnailAtIndex(src,0,(__bridge CFDictionaryRef)@{
                (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways:@YES,
                (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize:@148}) : NULL;
            NSImage *image = cg ? [[NSImage alloc] initWithCGImage:cg size:NSMakeSize(56,74)] : nil;
            NSData *thumbnail = image.TIFFRepresentation;
            if (cg) CGImageRelease(cg);
            if (src) CFRelease(src);
            dispatch_async(dispatch_get_main_queue(), ^{
                AppearanceWindow *s = weak;
                if (!s || !view || pending != s->_reads[key] || view != s->_portraits[key] || ![s->_state[@"resources"][key] isEqual:@"ready"]) return;
                if (thumbnail) s->_thumbnailCache[key] = thumbnail;
                view.image = image;
#ifdef PET_INSTRUMENTATION
                if (image) [images addObject:image];
#endif
                [s->_reads removeObjectForKey:key];
            });
        }];
    pending = task;
#ifdef PET_INSTRUMENTATION
    [tasks addObject:task];
#endif
    _reads[key] = task;
    [task resume];
}
- (void)update:(NSDictionary *)state {
    if (!_window || [_state isEqual:state]) return;
    NSDictionary *old = _state[@"resources"];
    _state = [state copy];
    for (NSString *key in _portraits) {
        NSString *status = state[@"resources"][key];
        if ([status isEqual:old[key]]) continue;
        [_reads[key] cancel];
        [_reads removeObjectForKey:key];
        _portraits[key].image = nil;
        if ([status isEqual:@"ready"]) [self thumbnail:key];
        else if (status) [_thumbnailCache removeObjectForKey:key];
    }
    [self render];
}
- (void)render {
    NSDictionary *resources = _state[@"resources"];
    _buttons[@"chat"].hidden = ![_state[@"can_bind"] boolValue];
    _buttons[@"restore"].hidden = [_state[@"visible"] boolValue];
    _identity.stringValue = _state[@"identity"];
    NSDictionary *binding = _state[@"binding"];
    _identity.toolTip = [NSString stringWithFormat:@"角色 ID　%@\n会话 ID　%@",
                         binding[@"character_id"] ?: @"", binding[@"conversation_id"] ?: @""];
    [_identity setAccessibilityHelp:_identity.toolTip];
    NSString *active = _state[@"active"];
    NSString *name = [active isEqual:@"base"] ? @"基础装 E02" : ([active isEqual:@"work"] ? @"工作装 W01" : @"默认形象（DeepSeek）");
    _current.stringValue = [NSString stringWithFormat:@"当前使用　%@\n当前画面　%@",name,_state[@"picture"]];
    _mode.stringValue = _state[@"mode"];
    BOOL base = [_selection isEqual:@"base"];
    _importDescription.stringValue = base ? @"包含 E02 静态衣装、全身八表情、取书阅读放书动作" :
        @"包含 W01 静态衣装、合书至空手动作";
    NSDictionary *task = _state[@"import_task"];
    NSMutableArray *lines = [NSMutableArray new];
    if (task.count) {
        NSString *name = [task[@"outfit"] isEqual:@"base"] ? @"基础装" : @"工作装";
        NSDictionary *parts = @{@"static":@"静态衣装", @"expressions":@"八表情", @"motion":@"动作"};
        NSString *stage = task[@"stage"], *target = parts[task[@"target"] ?: @""] ?: @"";
        NSString *title = @{@"verify":@"正在核验样本", @"prepare":@"正在准备资源", @"wait":@"等待发布",
                            @"complete":@"资源已就绪", @"cancelled":@"已取消", @"failed":@"安装失败"}[stage];
        if (!title) title = [([stage isEqual:@"publish"] ? @"正在安装" : @"正在核验") stringByAppendingString:target];
        [lines addObject:[NSString stringWithFormat:@"%@ · %@", name, title]];
        NSDictionary *status = @{@"installed":@"安装并核验成功", @"reused":@"已就绪，无需改动",
                                 @"ready":@"已就绪", @"pending":@"待补齐"};
        for (NSString *key in @[@"static", @"expressions", @"motion"]) {
            NSString *value = task[@"components"][key];
            if (value) [lines addObject:[NSString stringWithFormat:@"%@　%@",parts[key],status[value]]];
        }
        if ([stage isEqual:@"failed"] || [stage isEqual:@"cancelled"]) {
            if ([stage isEqual:@"failed"]) [lines addObject:task[@"error"]];
            [lines addObject:[NSString stringWithFormat:@"如需重试，选中%@并再次点击整套安装。",name]];
        }
    }
    if ([_state[@"import_feedback"] length]) [lines addObject:_state[@"import_feedback"]];
    _importStatus.stringValue = [lines componentsJoinedByString:@"\n"];
    _importStatus.hidden = !lines.count;
    _buttons[@"import/cancel"].hidden = ![task[@"running"] boolValue];
    _expressions.hidden = !base;
    _expressionTitle.stringValue = [@"全身八表情 · " stringByAppendingString:resourceName(resources[@"expressions"])];
    _motionTitle.stringValue = [NSString stringWithFormat:@"%@ · %@", config[@"outfit_motions"][_selection][@"title"],
                                resourceName(resources[[_selection stringByAppendingString:@"-motion"]])];
    for (NSString *key in _labels) {
        _labels[key].stringValue = resourceName(resources[key]);
        _buttons[[@"select/" stringByAppendingString:key]].state = [_selection isEqual:key];
    }
    NSMutableOrderedSet *notes = [NSMutableOrderedSet new];
    if ([_state[@"feedback"] length]) [notes addObject:_state[@"feedback"]];
    for (NSString *identifier in [_buttons.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        NSButton *b = _buttons[identifier];
        NSString *cmd = [identifier stringByReplacingOccurrencesOfString:@"$" withString:_selection];
        NSString *why = _state[@"reasons"][cmd];
        ((AppearanceButton *)b).session = [_state[@"session"] unsignedIntegerValue];
        b.enabled = !why.length;
        b.toolTip = why.length ? why : nil;
        [b setAccessibilityHelp:b.toolTip];
        if (why.length && ![b isHiddenOrHasHiddenAncestor] && ![cmd hasPrefix:@"outfit/stop"] &&
            ![cmd isEqual:@"outfit/cancel"]) [notes addObject:why];
    }
    _notice.stringValue = [notes.array componentsJoinedByString:@" · "];
}
#ifdef PET_INSTRUMENTATION
+ (NSDictionary *)liveResources {
    @autoreleasepool {
    NSUInteger active = 0, delegates = 0, visible = 0;
    for (NSWindow *window in panels.allObjects) {
        delegates += window.delegate != nil;
        visible += window.visible;
    }
    for (NSURLSessionTask *task in tasks.allObjects) active += task.state != NSURLSessionTaskStateCompleted;
    return @{@"windows":@(visible), @"retained_windows":@(panels.allObjects.count), @"delegates":@(delegates),
             @"images":@(images.allObjects.count), @"tasks":@(active)};
    }
}
- (void)press:(NSString *)command {
    NSButton *button = _buttons[command];
    if (button.enabled && ![button isHiddenOrHasHiddenAncestor]) [button performClick:nil];
}
#endif
- (void)windowWillClose:(NSNotification *)note {
    for (NSURLSessionTask *task in _reads.allValues) [task cancel];
    [_thumbnails invalidateAndCancel];
    _thumbnails = nil;
    _reads = nil;
    for (NSImageView *portrait in _portraits.allValues) portrait.image = nil;
    _window.delegate = nil;
    ((AppearancePanel *)_window).controls = nil;
    _order = nil;
    _window.contentView = nil;
    _window = nil;
    _portraits = nil;
    _buttons = nil;
    _stack = _expressions = nil;
    _state = nil;
    if (self.closed) self.closed();
}
@end
