#import "AppearanceWindow.h"
#import "AppearancePreview.h"
#import "OutfitImages.h"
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
@property(copy) NSString *resolvedCommand, *trackingCommand;
@end
@implementation AppearanceButton
- (void)mouseDown:(NSEvent *)event {
    self.trackingSession = @(self.session);
    self.trackingCommand = self.resolvedCommand;
    [super mouseDown:event];
    self.trackingCommand = nil;
    self.trackingSession = nil;
}
@end

@interface AppearancePanel : NSWindow
@property(copy) NSArray<NSButton *> *controls;
@property(copy) void (^visibilityChanged)(void);
@end
@implementation AppearancePanel
- (void)orderWindow:(NSWindowOrderingMode)place relativeTo:(NSInteger)other {
    [super orderWindow:place relativeTo:other];
    if (_visibilityChanged) _visibilityChanged();
}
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
static NSHashTable *panels, *images, *tasks, *detailTasks, *detailReports;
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
    AppearancePreview *_preview;
    NSImageView *_stage;
    NSStackView *_previewExpressions, *_defaultStage, *_defaultPet, *_outfitStageMotion;
    NSTextField *_previewStatus, *_previewMotion, *_previewFaces;
    NSLayoutConstraint *_stageWidth, *_stageHeight;
    NSStackView *_detailGroup;
    NSTextView *_detailText;
    NSURLSessionDataTask *_detailRead;
    NSSavePanel *_detailSave;
    NSDictionary *_report;
    NSString *_detailError;
    BOOL _technical;
    NSUInteger _detailGeneration;
    BOOL _dark, _large;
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
    NSString *command = button.identifier;
    if (!button.enabled || button.isHiddenOrHasHiddenAncestor ||
        (button.trackingCommand && ![button.trackingCommand isEqual:button.resolvedCommand])) return;
    if ([command hasPrefix:@"select/"]) {
        BOOL different = ![_selection isEqual:command.lastPathComponent];
        _selection = command.lastPathComponent;
        if (different && !_detailGroup.hidden) [self loadDetails:@"open"];
        [_preview selectOutfit:_selection];
        [self render];
    } else if ([command hasPrefix:@"details/"]) {
        if (button.trackingSession && button.trackingSession.unsignedIntegerValue != button.session) return;
        [self detailAction:command.lastPathComponent];
    } else if ([command hasPrefix:@"stage/"]) {
        NSString *action = command.lastPathComponent;
        if ([action isEqual:@"size"] || [action isEqual:@"background"]) {
            if ([action isEqual:@"size"]) _large = !_large;
            else _dark = !_dark;
            [self styleStage];
        } else [_preview perform:action];
    } else if (button.enabled && self.perform) {
        if (button.trackingSession && button.trackingSession.unsignedIntegerValue != button.session) return;
        self.perform(button.trackingCommand ?: button.resolvedCommand, button.session);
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
- (void)styleStage {
    _stageWidth.constant = _large ? 372 : 186;
    _stageHeight.constant = _large ? 496 : 248;
    _stage.layer.backgroundColor = [NSColor colorWithWhite:_dark ? 0.15 : 0.94 alpha:1].CGColor;
    _buttons[@"stage/size"].title = _large ? @"尺寸 372×496 pt" : @"尺寸 186×248 pt";
    _buttons[@"stage/background"].title = _dark ? @"背景 · 深" : @"背景 · 浅";
}
- (void)addExpressionRows:(NSStackView *)column preview:(BOOL)preview {
    for (NSString *outfit in @[@"base", @"work"]) {
        NSStackView *row = nil;
        for (NSDictionary *entry in expressionDescriptor(outfit)[@"entries"]) {
            if (!row || row.arrangedSubviews.count == 4) {
                row = [NSStackView new];
                row.identifier = outfit;
                [column addArrangedSubview:row];
            }
            NSString *code = entry[@"id"], *name = entry[@"name"];
            NSString *prefix = preview ? @"stage" : @"outfit/expression";
            NSString *command = [outfit isEqual:@"base"] ? [NSString stringWithFormat:@"%@/%@",prefix,code] :
                [NSString stringWithFormat:@"%@/%@/%@", prefix,outfit,code];
            NSButton *button = [self button:preview ? [@"预览" stringByAppendingString:name] : name command:command];
            if (preview) [button setAccessibilityLabel:[@"窗口预览 · " stringByAppendingString:name]];
            [row addArrangedSubview:button];
        }
    }
}
- (NSStackView *)workshopControlsForPreview:(BOOL)preview {
    NSStackView *column = [self column];
    NSDictionary *workshop = config[@"workshop"];
    NSString *prefix = preview ? @"stage/default" : @"workshop";
    NSButton *idle = [self button:preview ? @"停止／恢复全身待机" : @"停止／恢复桌宠全身待机"
                          command:[prefix stringByAppendingPathComponent:@"待机"]];
    [column addArrangedSubview:idle];
    NSArray *expressions = workshop[@"expressions"] ?: @[];
    NSArray *clips = [workshop[@"clips"] valueForKey:@"name"] ?: @[];
    for (NSUInteger i = 0; i < 2; ++i) {
        BOOL faces = i == 0;
        NSArray *group = faces ? expressions : clips;
        NSString *label = faces ? @"半身表情" : @"全身动作／等待";
        [column addArrangedSubview:heading([NSString stringWithFormat:@"%@　%lu/%d",label,
                                            (unsigned long)group.count,faces ? 8 : 7])];
        NSStackView *row = nil;
        for (NSString *name in group) {
            if (!row || row.arrangedSubviews.count == 4) {
                row = [NSStackView new];
                [column addArrangedSubview:row];
            }
            NSButton *button = [self button:name command:[prefix stringByAppendingPathComponent:name]];
            [button setAccessibilityLabel:[NSString stringWithFormat:@"%@ · %@ · %@",preview ? @"窗口预览" : @"实际桌宠",label,name]];
            [row addArrangedSubview:button];
        }
    }
    return column;
}
- (void)addDetails {
    [_stack addArrangedSubview:[self button:@"资源详情…" command:@"details/open"]];
    _detailGroup = [self column];
    [self add:_detailGroup to:_stack];
    [_detailGroup addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"刷新详情" command:@"details/refresh"], [self button:@"检查资源" command:@"details/check"],
        [self button:@"技术信息" command:@"details/technical"]]]];
    NSScrollView *scroll = [NSTextView scrollableTextView];
    _detailText = scroll.documentView;
    _detailText.editable = NO;
    _detailText.font = [NSFont systemFontOfSize:13];
    _detailText.textContainerInset = NSMakeSize(8,7);
    [_detailText setAccessibilityLabel:@"资源诊断结果"];
    [scroll.heightAnchor constraintEqualToConstant:255].active = YES;
    [self add:scroll to:_detailGroup];
    [_detailGroup addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"复制诊断摘要" command:@"details/copy"], [self button:@"导出诊断 JSON…" command:@"details/export"]]]];
    _detailGroup.hidden = YES;
}
- (void)retireDetails {
    ++_detailGeneration;
    [_detailRead cancel];
    _detailRead = nil;
    [_detailSave cancel:nil];
    _detailSave = nil;
    _report = nil;
    _detailError = nil;
    _detailText.string = @"";
}
- (void)loadDetails:(NSString *)mode {
    [self retireDetails];
    NSUInteger generation = _detailGeneration;
    NSString *card = _selection;
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:@"resource_details"]
        cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:20];
    req.HTTPMethod = @"POST";
    [req setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    req.HTTPBody = [NSJSONSerialization dataWithJSONObject:@{@"card":card, @"mode":mode} options:0 error:nil];
    __weak AppearanceWindow *weak = self;
    _detailRead = [_thumbnails dataTaskWithRequest:req completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        NSDictionary *report = !error && [(NSHTTPURLResponse *)response statusCode] == 200 && data ?
            [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            AppearanceWindow *s = weak;
            if (!s || !s->_window || s->_detailGroup.hidden || s->_detailGeneration != generation ||
                ![s->_selection isEqual:card]) return;
            s->_detailRead = nil;
            if ([report[@"card"] isEqual:card]) s->_report = report;
            else s->_detailError = @"本机检查未完成，请重试。";
#ifdef PET_INSTRUMENTATION
            if (s->_report) [detailReports addObject:s->_report];
#endif
            [s showDetails];
        });
    }];
#ifdef PET_INSTRUMENTATION
    [detailTasks addObject:_detailRead];
#endif
    [_detailRead resume];
    [self showDetails];
}
static NSString *diagnosticJSON(id value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:NSJSONWritingPrettyPrinted |
        NSJSONWritingSortedKeys | NSJSONWritingWithoutEscapingSlashes error:nil];
    return [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
}
- (NSString *)overview {
    if (!_report) return _detailError ?: @"检查中…";
    NSMutableArray *lines = [NSMutableArray new];
    [lines addObject:[NSString stringWithFormat:@"%@　%@", _report[@"title"], _report[@"status"]]];
    NSDictionary *loaded = _report[@"loaded"];
    if (loaded) {
        [lines addObject:[NSString stringWithFormat:@"运行来源 · %@　磁盘检查 · %@", loaded[@"source"], _report[@"disk_source"]]];
        if (_state[@"default_disk"]) [lines addObject:_state[@"default_disk"]];
        if (_report[@"installation_record"]) [lines addObject:[@"安装记录 · " stringByAppendingString:_report[@"installation_record"]]];
    }
    if (loaded) [lines addObject:[NSString stringWithFormat:@"本次运行已加载　全身待机%@，%lu 种表情，%@",
        [loaded[@"idle"] boolValue] ? @"可用" : @"缺失", (unsigned long)[loaded[@"expressions"] count],
        [loaded[@"clips"] componentsJoinedByString:@"、"]]];
    [lines addObject:[NSString stringWithFormat:@"本机来源最近检查　%@　%@", [_report[@"checked_at"] isKindOfClass:NSString.class] ?
        _report[@"checked_at"] : @"尚无完成记录", [_report[@"cached"] boolValue] ? @"复用缓存" : @"本次结果"]];
    if (_report[@"loaded"] && ![[_report[@"loaded"] objectForKey:@"idle"] boolValue])
        [lines addObject:@"动态结束所需的全身待机未加载。"];
    if (_report[@"reason"]) [lines addObject:_report[@"reason"]];
    if (_report[@"local_file_bytes"]) [lines addObject:[NSString stringWithFormat:@"本机文件大小　%@ 字节（已取得大小的文件）", _report[@"local_file_bytes"]]];
    if (_report[@"registered_archive_bytes"]) [lines addObject:[NSString stringWithFormat:
        @"八模型来源容器登记 %@ 字节。DeepSeek 登记 %@ 件，本机 %@ 字节。能力原件 %@ 件，本机 %@ 字节。",
        _report[@"registered_archive_bytes"],_report[@"registered_file_count"],_report[@"registered_local_bytes"],
        _report[@"capability_file_count"],_report[@"capability_local_bytes"]]];
    if ([_report[@"inventory_note"] length]) [lines addObject:_report[@"inventory_note"]];
    NSArray *parts = _report[@"components"];
    if (loaded && parts.count == 9) {
        NSUInteger ready = 0;
        for (NSUInteger i=2; i<8; ++i) ready += [parts[i][@"status"] isEqual:@"已就绪"];
        [lines addObject:[NSString stringWithFormat:@"待机%@ · 半身表情%@ · 动态 %lu/6 · 等待%@",
            parts[0][@"status"], parts[1][@"status"], (unsigned long)ready, parts[8][@"status"]]];
    }
    NSMutableOrderedSet *repairs = [NSMutableOrderedSet new];
    for (NSDictionary *c in _report[@"components"]) {
        NSString *time = c[@"checked_at"];
        NSString *clock = time.length >= 19 ? [time substringWithRange:NSMakeRange(11,8)] : @"";
        [lines addObject:[NSString stringWithFormat:@"%@　%@ · %@\n　%@ UTC · %@",
                          c[@"title"], c[@"status"], c[@"reason"], clock, c[@"cache_usage"]]];
        [repairs addObject:c[@"repair"]];
    }
    [lines addObjectsFromArray:repairs.array];
    return [lines componentsJoinedByString:@"\n"];
}
- (NSString *)technicalDetails {
    NSMutableArray *lines = [NSMutableArray arrayWithObject:@"技术信息　报告版本 1"];
    NSDictionary *input = _report[@"import_input"];
    if (input) {
        [lines addObject:@"本次核验输入"];
        [lines addObject:diagnosticJSON(input)];
        [lines addObject:@"当前已安装内容"];
    }
    for (NSDictionary *c in _report[@"components"]) {
        [lines addObject:[NSString stringWithFormat:@"%@　%@　版本 %@", c[@"title"], c[@"package_id"] ?: _report[@"package"][@"package_id"],
                          c[@"version"] ?: _report[@"package"][@"package_version"]]];
        if (c[@"canonical_spec_sha256"]) [lines addObject:[@"稳定内容 SHA-256（canonical spec）　" stringByAppendingString:c[@"canonical_spec_sha256"]]];
        if (c[@"expected_png_sha256"]) [lines addObject:[@"静态原件登记 SHA-256　" stringByAppendingString:c[@"expected_png_sha256"]]];
        if (c[@"dependency"]) [lines addObject:[@"静态依赖　" stringByAppendingString:c[@"dependency"]]];
        if (c[@"entry"]) [lines addObject:[NSString stringWithFormat:@"入口　%@", c[@"entry"]]];
        if (c[@"originals_bytes"]) [lines addObject:[NSString stringWithFormat:@"原图字节合计　%@", c[@"originals_bytes"]]];
        if (c[@"unique_images"]) [lines addObject:[NSString stringWithFormat:@"唯一原图 %@ 幅", c[@"unique_images"]]];
        if (c[@"source_record"]) [lines addObject:@"表情包安装时间、样本制包提交　未记录"];
    }
    for (NSDictionary *f in _report[@"files"]) {
        [lines addObject:f[@"path"]];
        if (f[@"originals_bytes"]) [lines addObject:[NSString stringWithFormat:@"原图字节合计　%@", f[@"originals_bytes"]]];
        if (f[@"file_sha256"]) [lines addObject:[@"实际读取时间　" stringByAppendingString:f[@"checked_at"]]];
        [lines addObject:[NSString stringWithFormat:@"本机文件大小 %@ 字节　实测文件 SHA-256　%@", f[@"bytes"] ?: @"未知", f[@"file_sha256"] ?: @"未取得"]];
    }
    return [lines componentsJoinedByString:@"\n"];
}
- (NSString *)technicalDetailsWithRecords {
    NSMutableArray *lines = [NSMutableArray arrayWithObject:[self technicalDetails]];
    [lines addObject:@"来源及检查明细（null 表示未记录，modified_ns 为文件修改时间）"];
    [lines addObject:diagnosticJSON(_report)];
    return [lines componentsJoinedByString:@"\n"];
}
- (void)showDetails {
    _buttons[@"details/check"].enabled = _buttons[@"details/refresh"].enabled = !_detailRead;
    _buttons[@"details/export"].enabled = _buttons[@"details/copy"].enabled = _report != nil;
    _buttons[@"details/technical"].title = _technical ? @"组件总览" : @"技术信息";
    _detailText.string = _technical && _report ? [self technicalDetailsWithRecords] : [self overview];
    [_detailText scrollRangeToVisible:NSMakeRange(0,0)];
}
- (void)detailAction:(NSString *)action {
    if ([action isEqual:@"open"]) {
        _detailGroup.hidden = !_detailGroup.hidden;
        _buttons[@"details/open"].title = _detailGroup.hidden ? @"资源详情…" : @"收起资源详情";
        if (_detailGroup.hidden) [self retireDetails];
        else {
            _technical = NO;
            [self loadDetails:@"open"];
            [_stack layoutSubtreeIfNeeded];
            [_detailGroup scrollRectToVisible:_detailGroup.bounds];
        }
    } else if ([action isEqual:@"check"] || [action isEqual:@"refresh"]) {
        if (!_detailRead) [self loadDetails:action];
    } else if ([action isEqual:@"technical"]) {
        _technical = !_technical;
        [self showDetails];
    } else if ([action isEqual:@"copy"] && _report) {
        NSMutableOrderedSet *sources = [NSMutableOrderedSet new];
        if (_report[@"source_record"]) [sources addObject:_report[@"source_record"]];
        for (NSDictionary *f in _report[@"files"]) {
            NSDictionary *registered = f[@"registered"];
            if (registered) [sources addObject:[NSString stringWithFormat:@"%@ · %@ · %@",
                [registered[@"attribution_chain"] componentsJoinedByString:@"、"], registered[@"license_statement"], registered[@"source_page"]]];
            if (f[@"source_record"]) [sources addObject:diagnosticJSON(f[@"source_record"])];
            if (f[@"sample_commit"]) [sources addObject:[@"动作 plist 样本制包提交　" stringByAppendingString:f[@"sample_commit"]]];
            if (f[@"source_indexes"]) [sources addObject:diagnosticJSON(f[@"source_indexes"])];
        }
        for (NSDictionary *c in _report[@"components"])
            if (c[@"source_record"]) [sources addObject:diagnosticJSON(c[@"source_record"])];
        NSString *summary = [NSString stringWithFormat:@"%@\n\n%@\n%@", [self overview], [self technicalDetails],
            [sources.array componentsJoinedByString:@"\n"]];
        [NSPasteboard.generalPasteboard clearContents];
        [NSPasteboard.generalPasteboard setString:summary forType:NSPasteboardTypeString];
    } else if ([action isEqual:@"export"] && _report && !_detailSave) {
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.allowedFileTypes = @[@"json"];
        panel.nameFieldStringValue = [NSString stringWithFormat:@"外观诊断-%@.json", _selection];
        NSString *contents = diagnosticJSON(_report);
        _detailSave = panel;
        __weak AppearanceWindow *weak = self;
        [panel beginSheetModalForWindow:_window completionHandler:^(NSModalResponse response) {
            AppearanceWindow *s = weak;
            if (!s || s->_detailSave != panel) return;
            s->_detailSave = nil;
            if (response != NSModalResponseOK) return;
            NSString *dest = panel.URL.URLByResolvingSymlinksInPath.path;
            for (NSString *root in config[@"diagnostic_private_roots"]) {
                NSString *resolved = root.stringByResolvingSymlinksInPath;
                if ([dest.lowercaseString isEqual:resolved.lowercaseString] ||
                    [dest.lowercaseString hasPrefix:[resolved.lowercaseString stringByAppendingString:@"/"]]) {
                    s->_detailText.string = @"请选择资源和应用资料目录之外的位置导出。";
                    return;
                }
            }
            NSError *error = nil;
            if (![contents writeToURL:panel.URL atomically:YES encoding:NSUTF8StringEncoding error:&error])
                s->_detailText.string = error.localizedDescription;
        }];
    }
}
- (void)addPreview {
    NSStackView *group = [self column];
    [self add:group to:_stack];
    [group addArrangedSubview:heading(@"窗口预览")];
    _previewStatus = [NSTextField wrappingLabelWithString:@""];
    [self add:_previewStatus to:group];
    [group addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"尺寸" command:@"stage/size"], [self button:@"背景" command:@"stage/background"]]]];
    _stage = [NSImageView new];
    _stage.imageScaling = NSImageScaleProportionallyUpOrDown;
    _stage.wantsLayer = YES;
    [_stage setAccessibilityLabel:@"外观窗口预览"];
    _stageWidth = [_stage.widthAnchor constraintEqualToConstant:186];
    _stageHeight = [_stage.heightAnchor constraintEqualToConstant:248];
    [NSLayoutConstraint activateConstraints:@[_stageWidth,_stageHeight]];
    [group addArrangedSubview:_stage];
    [self styleStage];
    _defaultStage = [self workshopControlsForPreview:YES];
    [group addArrangedSubview:_defaultStage];
    _previewExpressions = [self column];
    _previewFaces = [NSTextField labelWithString:@""];
    [_previewExpressions addArrangedSubview:_previewFaces];
    [self addExpressionRows:_previewExpressions preview:YES];
    [group addArrangedSubview:_previewExpressions];
    _previewMotion = [NSTextField labelWithString:@""];
    [group addArrangedSubview:_previewMotion];
    _outfitStageMotion = [NSStackView stackViewWithViews:@[
        [self button:@"预览播放动作" command:@"stage/play"], [self button:@"停止预览动作" command:@"stage/stop"]]];
    [group addArrangedSubview:_outfitStageMotion];
    _preview = [[AppearancePreview alloc] initWithView:_stage];
    __weak AppearanceWindow *weak = self;
    _preview.changed = ^{ [weak render]; };
    __weak AppearancePreview *preview = _preview;
    ((AppearancePanel *)_window).visibilityChanged = ^{ [preview visibilityChanged]; };
    for (NSString *name in @[NSApplicationDidHideNotification, NSApplicationDidUnhideNotification])
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(windowDidChangeOcclusionState:) name:name object:NSApp];
}
- (void)windowDidChangeOcclusionState:(NSNotification *)note { [_preview visibilityChanged]; }
- (void)windowDidMiniaturize:(NSNotification *)note { [_preview visibilityChanged]; }
- (void)windowDidDeminiaturize:(NSNotification *)note { [_preview visibilityChanged]; }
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
    _selection = [state[@"active"] length] ? state[@"active"] : @"default";
    _window = [[AppearancePanel alloc] initWithContentRect:NSMakeRect(0,0,516,655)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.contentMinSize = NSMakeSize(435,320);
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
#ifdef PET_INSTRUMENTATION
    if (!panels) {
        panels = [NSHashTable weakObjectsHashTable];
        images = [NSHashTable weakObjectsHashTable];
        tasks = [NSHashTable weakObjectsHashTable];
        detailTasks = [NSHashTable weakObjectsHashTable];
        detailReports = [NSHashTable weakObjectsHashTable];
    }
    [panels addObject:_window];
#endif
    _window.title = @"外观管理";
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
    [_stack addArrangedSubview:heading(@"外观")];
    NSStackView *cards = [self column];
    for (NSString *key in @[@"default",@"base",@"work"]) {
        NSImageView *image = [NSImageView new];
        image.imageScaling = NSImageScaleProportionallyUpOrDown;
        [image.widthAnchor constraintEqualToConstant:56].active = YES;
        [image.heightAnchor constraintEqualToConstant:74].active = YES;
        _portraits[key] = image;
        NSString *title = @{@"default":@"默认形象（DeepSeek）", @"base":@"栖光基础装 E02", @"work":@"栖光工作装 W01"}[key];
        NSButton *choice = [self button:title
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
    [self addDetails];
    [self addPreview];
    [_stack addArrangedSubview:heading(@"在桌宠上使用")];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"恢复自动表现" command:@"workshop_resume"], [self button:@"刷新状态" command:@"refresh"],
        [self button:@"重试恢复" command:@"outfit/restore"], [self button:@"显示桌宠" command:@"restore"]]]];
    [_stack addArrangedSubview:[self button:@"绑定角色与会话…" command:@"chat"]];
    [_stack addArrangedSubview:[self button:@"返回默认形象（DeepSeek）" command:@"outfit/apply/default"]];
    [_stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"在桌宠中预览" command:@"outfit/preview/$"], [self button:@"应用衣装" command:@"outfit/apply/$"],
        [self button:@"安装或修复衣装…" command:@"outfit/repair/$"]]]];
    [_stack addArrangedSubview:[self button:@"取消预览或应用" command:@"outfit/cancel"]];
    _defaultPet = [self workshopControlsForPreview:NO];
    [_stack addArrangedSubview:_defaultPet];
    _expressions = [self column];
    _expressionTitle = heading(@"全身八表情");
    [_expressions addArrangedSubview:_expressionTitle];
    [self addExpressionRows:_expressions preview:NO];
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
    [_preview selectOutfit:_selection];
    [self update:state];
    ((AppearancePanel *)_window).controls = _order;
    [_window recalculateKeyViewLoop];
    [_window makeFirstResponder:_buttons[[@"select/" stringByAppendingString:_selection]]];
    [NSApp activateIgnoringOtherApps:YES];
    [_window makeKeyAndOrderFront:nil];
    [_preview visibilityChanged];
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
    NSString *path = [key isEqual:@"default"] ? @"portrait" : [@"static/" stringByAppendingString:key];
    NSURL *url = [baseURL URLByAppendingPathComponent:path];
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
            NSImage *image = cg ? [[NSImage alloc] initWithCGImage:cg size:NSMakeSize(CGImageGetWidth(cg),CGImageGetHeight(cg))] : nil;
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
    NSDictionary *oldImport = _state[@"import_task"];
    BOOL sessionChanged = _state && ![_state[@"session"] isEqual:state[@"session"]];
    _state = [state copy];
    if (sessionChanged && !_detailGroup.hidden) [self loadDetails:@"open"];
    [_preview updateResources:state[@"resources"] motionAllowed:[state[@"preview_motion_allowed"] boolValue]];
    NSDictionary *task = state[@"import_task"];
    if (!_detailGroup.hidden && [task[@"outfit"] isEqual:_selection] && ![task isEqual:oldImport]) {
        if ([task[@"stage"] isEqual:@"publish"] || [task[@"stage"] isEqual:@"check"]) {
            [self retireDetails];
            _detailError = @"资源正在更新，请在安装结束后重新检查。";
            [self showDetails];
        } else if (![task[@"running"] boolValue]) {
            [self loadDetails:[_selection isEqual:@"default"] ? @"check" : @"refresh"];
        }
    }
    if (![_selection isEqual:@"default"] && [task[@"outfit"] isEqual:_selection] && [task[@"stage"] isEqual:@"complete"] && ![task isEqual:oldImport])
        [_preview installed];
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
    if (!_state) return;
    NSDictionary *resources = _state[@"resources"];
    for (NSStackView *column in @[_previewExpressions, _expressions])
        for (NSView *row in column.arrangedSubviews)
            if ([@[@"base", @"work"] containsObject:row.identifier ?: @""])
                row.hidden = ![row.identifier isEqual:_selection];
    BOOL workshop = [_selection isEqual:@"default"];
    _defaultStage.hidden = _defaultPet.hidden = !workshop;
    _outfitStageMotion.hidden = _previewExpressions.hidden = _previewMotion.hidden = workshop;
    _expressions.hidden = _motionTitle.hidden = workshop;
    _buttons[@"import/$"].title = workshop ? @"安装或修复默认资源…" : @"安装或修复整套资源…";
    for (NSString *identifier in @[@"outfit/preview/$", @"outfit/repair/$", @"outfit/play/$",
                                    @"outfit/stop/$", @"outfit/motion-install/$"])
        _buttons[identifier].hidden = workshop;
    _buttons[@"outfit/apply/default"].hidden = workshop;
    _buttons[@"outfit/apply/$"].title = workshop ? @"应用默认形象" : @"应用衣装";
    NSString *expressionStatus = workshop ? @"" : resourceName(resources[expressionDescriptor(_selection)[@"resource"]]);
    _previewStatus.stringValue = _preview.status;
    _previewFaces.stringValue = [@"预览表情 · " stringByAppendingString:expressionStatus];
    _previewMotion.stringValue = [NSString stringWithFormat:@"%@ · %@", config[@"outfit_motions"][_selection][@"title"],
                                  resourceName(resources[[_selection stringByAppendingString:@"-motion"]])];
    _buttons[@"chat"].hidden = ![_state[@"can_bind"] boolValue];
    _buttons[@"restore"].hidden = [_state[@"visible"] boolValue];
    _identity.stringValue = _state[@"identity"];
    NSDictionary *binding = _state[@"binding"];
    _identity.toolTip = [NSString stringWithFormat:@"角色 ID　%@\n会话 ID　%@",
                         binding[@"character_id"] ?: @"", binding[@"conversation_id"] ?: @""];
    [_identity setAccessibilityHelp:_identity.toolTip];
    NSString *active = _state[@"active"];
    NSString *name = [active isEqual:@"base"] ? @"基础装 E02" : ([active isEqual:@"work"] ? @"工作装 W01" : @"默认形象（DeepSeek）");
    if (!active.length) name = @"本窗口尚无成功绑定";
    _current.stringValue = [NSString stringWithFormat:@"桌宠当前使用　%@\n桌宠当前画面　%@",name,_state[@"picture"]];
    _mode.stringValue = _state[@"mode"];
    BOOL base = [_selection isEqual:@"base"];
    _importDescription.stringValue = workshop ? [NSString stringWithFormat:@"本次运行来源 · %@\n%@", config[@"default_source"], _state[@"default_disk"]] : base ? @"包含 E02 静态衣装、全身八表情、取书阅读放书动作" :
        @"完整样本包含 W01、全身三表情和合书至空手动作。旧十四源样本可安装 W01 和动作。";
    NSDictionary *task = _state[@"import_task"];
    NSMutableArray *lines = [NSMutableArray new];
    if ([task[@"outfit"] isEqual:_selection]) {
        NSString *name = workshop ? @"默认 DeepSeek" : [task[@"outfit"] isEqual:@"base"] ? @"基础装" : @"工作装";
        NSDictionary *parts = @{@"static":@"静态衣装", @"expressions":([task[@"outfit"] isEqual:@"work"] ? @"三表情" : @"八表情"), @"motion":@"动作"};
        NSString *stage = task[@"stage"], *target = parts[task[@"target"] ?: @""] ?: @"";
        NSString *title = @{@"archive":@"正在读取 ZIP", @"extract":@"正在展开 ZIP", @"verify":@"正在核验样本", @"prepare":@"正在准备资源", @"wait":@"等待发布",
                            @"complete":@"资源已就绪", @"cancelled":@"已取消", @"failed":@"安装失败"}[stage];
        if ([stage isEqual:@"complete"] && [task[@"outfit"] isEqual:@"work"] && !task[@"components"][@"expressions"])
            title = [NSString stringWithFormat:@"十四源样本已就绪 · 三表情%@", resourceName(resources[@"work-expressions"])];
        if (workshop && [stage isEqual:@"complete"]) title = @"磁盘资源读回成功";
        if (!title) title = [([stage isEqual:@"publish"] ? @"正在安装" : @"正在核验") stringByAppendingString:target];
        [lines addObject:[NSString stringWithFormat:@"%@ · %@", name, title]];
        NSDictionary *status = @{@"installed":@"安装并核验成功", @"reused":@"已就绪，无需改动",
                                 @"ready":@"已就绪", @"pending":@"待补齐", @"failed":@"发布或读回失败"};
        for (NSString *key in @[@"static", @"expressions", @"motion"]) {
            NSString *value = task[@"components"][key];
            if (value) [lines addObject:[NSString stringWithFormat:@"%@　%@",parts[key],status[value]]];
        }
        if ([stage isEqual:@"failed"] || [stage isEqual:@"cancelled"]) {
            if ([stage isEqual:@"failed"]) [lines addObject:task[@"error"]];
            [lines addObject:[NSString stringWithFormat:@"如需重试，选中%@并再次选择安装或修复。",name]];
        }
    }
    if ([_state[@"import_feedback"] length]) [lines addObject:_state[@"import_feedback"]];
    _importStatus.stringValue = [lines componentsJoinedByString:@"\n"];
    _importStatus.hidden = !lines.count;
    _buttons[@"import/cancel"].hidden = ![task[@"running"] boolValue];
    _expressionTitle.stringValue = [(base ? @"全身八表情 · " : @"全身三表情 · ") stringByAppendingString:expressionStatus];
    _motionTitle.stringValue = [NSString stringWithFormat:@"%@ · %@", config[@"outfit_motions"][_selection][@"title"],
                                resourceName(resources[[_selection stringByAppendingString:@"-motion"]])];
    for (NSString *key in _labels) {
        if ([key isEqual:@"default"]) {
            NSUInteger count = [config[@"workshop"][@"expressions"] count] + [config[@"workshop"][@"clips"] count]
                + [config[@"portrait_available"] boolValue];
            _labels[key].stringValue = count == 16 ? @"完整可用" : (count ? @"部分可用" : @"本机素材缺失");
        } else _labels[key].stringValue = resourceName(resources[key]);
        _buttons[[@"select/" stringByAppendingString:key]].state = [_selection isEqual:key];
    }
    NSMutableOrderedSet *notes = [NSMutableOrderedSet new];
    if ([_state[@"feedback"] length]) [notes addObject:_state[@"feedback"]];
    for (NSString *identifier in [_buttons.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        NSButton *b = _buttons[identifier];
        NSString *cmd = [identifier stringByReplacingOccurrencesOfString:@"$" withString:_selection];
        if ([cmd hasPrefix:@"outfit/expression/"] && [cmd componentsSeparatedByString:@"/"].count == 3)
            cmd = [@"outfit/expression/base/" stringByAppendingString:cmd.lastPathComponent];
        else if ([cmd isEqual:@"outfit/neutral"] || [cmd isEqual:@"outfit/expression-install"])
            cmd = [cmd stringByAppendingPathComponent:_selection];
        ((AppearanceButton *)b).session = [_state[@"session"] unsignedIntegerValue];
        if ([cmd hasPrefix:@"details/"] && ![cmd isEqual:@"details/open"]) {
            ((AppearanceButton *)b).resolvedCommand = [cmd stringByAppendingPathComponent:_selection];
            continue;
        }
        NSString *why = _state[@"reasons"][cmd];
        if ([cmd isEqual:@"workshop_resume"] && [@[@"work",@"base"] containsObject:active] && ![active isEqual:_selection])
            why = @"请先选择桌宠当前使用的衣装";
        if ([cmd hasPrefix:@"stage/"] && ![cmd isEqual:@"stage/size"] && ![cmd isEqual:@"stage/background"])
            why = [_preview reasonFor:cmd.lastPathComponent];
        if ([cmd isEqual:@"workshop_resume"]) {
            NSString *target = [active length] ? active : @"default";
            if (![target isEqual:_selection]) why = @"请先选择桌宠当前使用的外观";
            cmd = [@"appearance/resume/" stringByAppendingString:_selection];
        }
        ((AppearanceButton *)b).resolvedCommand = cmd;
        b.enabled = !why.length;
        b.toolTip = why.length ? why : nil;
        [b setAccessibilityHelp:b.toolTip];
        if (why.length && ![b isHiddenOrHasHiddenAncestor] && ![cmd isEqual:@"stage/stop"] && ![cmd hasPrefix:@"outfit/stop"] &&
            ![cmd isEqual:@"outfit/cancel"]) [notes addObject:why];
    }
    _notice.stringValue = [notes.array componentsJoinedByString:@" · "];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)previewMetrics { return [_preview metrics]; }
+ (NSDictionary *)liveResources {
    @autoreleasepool {
    NSUInteger active = 0, delegates = 0, visible = 0;
    for (NSWindow *window in panels.allObjects) {
        delegates += window.delegate != nil;
        visible += window.visible;
    }
    for (NSURLSessionTask *task in tasks.allObjects) active += task.state != NSURLSessionTaskStateCompleted;
    NSUInteger checking = 0;
    for (NSURLSessionTask *task in detailTasks.allObjects) checking += task.state != NSURLSessionTaskStateCompleted;
    NSMutableDictionary *counts = [[AppearancePreview liveResources] mutableCopy];
    counts[@"detail_tasks"] = @(checking);
    counts[@"detail_reports"] = @(detailReports.allObjects.count);
    [counts addEntriesFromDictionary:@{@"windows":@(visible), @"retained_windows":@(panels.allObjects.count), @"delegates":@(delegates),
             @"images":@(images.allObjects.count), @"tasks":@(active)}];
    return counts;
    }
}
- (void)press:(NSString *)command {
    if ([command isEqual:@"reveal-stage"]) { [_stage scrollRectToVisible:NSInsetRect(_stage.bounds,-5,-12)]; return; }
    if ([command isEqual:@"minimize"]) { [_window miniaturize:nil]; return; }
    if ([command isEqual:@"unminimize"]) { [_window deminiaturize:nil]; return; }
    if ([command isEqual:@"order-out"]) { [_window orderOut:nil]; return; }
    NSButton *button = _buttons[command];
    if (button.enabled && ![button isHiddenOrHasHiddenAncestor]) [button performClick:nil];
}
#endif
- (void)windowWillClose:(NSNotification *)note {
    [NSNotificationCenter.defaultCenter removeObserver:self];
    ((AppearancePanel *)_window).visibilityChanged = nil;
    [self retireDetails];
    [_preview close];
    _preview = nil;
    for (NSURLSessionTask *task in _reads.allValues) [task cancel];
    [_thumbnails invalidateAndCancel];
    _thumbnails = nil;
    _reads = nil;
    _detailText = nil;
    _detailGroup = nil;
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
