#import "PetSettingsWindow.h"
#import "PetOpacity.h"

@interface PetSettingsDocument : NSView
@end
@implementation PetSettingsDocument
- (BOOL)isFlipped { return YES; }
@end

@implementation PetSettingsWindow {
    NSStackView *_stack;
    NSMutableDictionary<NSString *, NSButton *> *_buttons;
    NSMutableArray<NSControl *> *_order;
    NSSlider *_width, *_opacity;
    NSTextField *_opacityLabel;
    NSTextField *_layout, *_motion, *_status, *_notice;
}
- (NSButton *)button:(NSString *)title key:(NSString *)key check:(BOOL)check {
    NSButton *b = check ? [NSButton checkboxWithTitle:title target:self action:@selector(choose:)] :
                          [NSButton buttonWithTitle:title target:self action:@selector(choose:)];
    b.identifier = key;
    b.accessibilityIdentifier = key;
    _buttons[key] = b;
    [_order addObject:b];
    return b;
}
- (void)choose:(NSControl *)sender {
    NSNumber *value = [sender isKindOfClass:NSSlider.class] ? @(round(sender.doubleValue)) :
                        @([(NSButton *)sender state] == NSControlStateValueOn);
    if (self.perform) self.perform(sender.identifier, value);
}
- (NSTextField *)label:(NSString *)text {
    NSTextField *label = [NSTextField wrappingLabelWithString:text];
    [_stack addArrangedSubview:label];
    [label.widthAnchor constraintEqualToAnchor:_stack.widthAnchor].active = YES;
    return label;
}
- (void)section:(NSString *)title {
    if (_stack.arrangedSubviews.count) {
        NSBox *line = [NSBox new];
        line.boxType = NSBoxSeparator;
        [_stack addArrangedSubview:line];
        [line.widthAnchor constraintEqualToAnchor:_stack.widthAnchor].active = YES;
    }
    [self label:title].font = [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold];
}
- (void)row:(NSArray<NSView *> *)views {
    NSStackView *row = [NSStackView stackViewWithViews:views];
    row.spacing = 16;
    [_stack addArrangedSubview:row];
}
- (instancetype)initWithPerception:(BOOL)perception appearance:(BOOL)appearance {
    self = [super initWithContentRect:NSMakeRect(0,0,426,650)
                            styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                              backing:NSBackingStoreBuffered defer:NO];
    if (!self) return nil;
    self.title = @"桌宠状态与设置";
    self.releasedWhenClosed = NO;
    self.contentMinSize = NSMakeSize(345,245);
    _buttons = [NSMutableDictionary new];
    _order = [NSMutableArray new];
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    scroll.autohidesScrollers = YES;
    scroll.drawsBackground = NO;
    self.contentView = scroll;
    NSView *doc = [PetSettingsDocument new];
    doc.translatesAutoresizingMaskIntoConstraints = NO;
    scroll.documentView = doc;
    _stack = [NSStackView new];
    _stack.translatesAutoresizingMaskIntoConstraints = NO;
    _stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    _stack.alignment = NSLayoutAttributeLeading;
    _stack.spacing = 9;
    [doc addSubview:_stack];
    [NSLayoutConstraint activateConstraints:@[
        [doc.leadingAnchor constraintEqualToAnchor:scroll.contentView.leadingAnchor],
        [doc.topAnchor constraintEqualToAnchor:scroll.contentView.topAnchor],
        [doc.widthAnchor constraintEqualToAnchor:scroll.contentView.widthAnchor],
        [_stack.leadingAnchor constraintEqualToAnchor:doc.leadingAnchor constant:20],
        [_stack.trailingAnchor constraintEqualToAnchor:doc.trailingAnchor constant:-20],
        [_stack.topAnchor constraintEqualToAnchor:doc.topAnchor constant:16],
        [_stack.bottomAnchor constraintEqualToAnchor:doc.bottomAnchor constant:-16]
    ]];
    [self section:@"显示与位置"];
    [self row:@[[self button:@"置顶" key:@"top" check:YES], [self button:@"锁定位置" key:@"position_locked" check:YES]]];
    _layout = [self label:@""];
    _width = [NSSlider sliderWithValue:186 minValue:144 maxValue:840 target:self action:@selector(choose:)];
    _width.identifier = @"width";
    _width.accessibilityLabel = @"桌宠宽度（点）";
    _width.accessibilityIdentifier = @"width";
    _width.continuous = YES;
    [_order addObject:_width];
    [_stack addArrangedSubview:_width];
    [_width.widthAnchor constraintEqualToAnchor:_stack.widthAnchor].active = YES;
    [self row:@[[self button:@"移至下一显示器" key:@"move" check:NO],
                [self button:@"恢复默认位置与大小" key:@"reset_layout" check:NO]]];
    _opacity = [NSSlider sliderWithValue:100 minValue:Pet::minOpacity maxValue:100 target:self action:@selector(choose:)];
    _opacity.identifier = @"opacity";
    _opacity.accessibilityLabel = @"角色不透明度（百分比）";
    _opacity.accessibilityIdentifier = @"opacity";
    _opacity.continuous = YES;
    [_order addObject:_opacity];
    _opacityLabel = [NSTextField labelWithString:@"角色不透明度　100%"];
    [_opacityLabel.widthAnchor constraintEqualToConstant:150].active = YES;
    [self row:@[_opacityLabel, [self button:@"恢复 100%" key:@"reset_opacity" check:NO]]];
    [_stack addArrangedSubview:_opacity];
    [_opacity.widthAnchor constraintEqualToAnchor:_stack.widthAnchor].active = YES;
    [self section:@"交互"];
    [self row:@[[self button:@"点击穿透" key:@"pass" check:YES], [self button:@"轻触反馈" key:@"touch_feedback" check:YES]]];
    [self label:@"穿透时，从鱼形菜单选「显示并恢复交互」，点 Dock 图标，或按 ⌘⌥R。"];
    [self section:@"表现"];
    [self row:@[[self button:@"暂停动作" key:@"still" check:YES], [self button:@"本机减少动态" key:@"reduce" check:YES]]];
    [self row:@[[self button:@"自动表情" key:@"expressions" check:YES], [self button:@"注视" key:@"gaze" check:YES]]];
    if (appearance) [self row:@[[self button:@"自然待机" key:@"natural_idle" check:YES],
                                [self button:@"安装或修复眨眼原画…" key:@"install_natural_idle" check:NO]]];
    _motion = [self label:@""];
    [self section:@"当前状态"];
    _status = [self label:@""];
    [self row:@[[self button:@"刷新状态" key:@"refresh" check:NO], [self button:@"恢复自动表现" key:@"workshop_resume" check:NO]]];
    if (appearance) [_stack addArrangedSubview:[self button:@"外观管理…" key:@"appearance" check:NO]];
    if (perception) [_stack addArrangedSubview:[self button:@"本机感知设置…" key:@"perception_settings" check:NO]];
    _notice = [self label:@"偏好保存失败。当前调整仅在本次运行生效。"];
    _notice.textColor = NSColor.systemRedColor;
    _notice.hidden = YES;
    return self;
}
- (void)displayFlags:(NSDictionary *)flags size:(NSSize)size screen:(NSString *)screen
           opacity:(NSInteger)opacity
           canMove:(BOOL)move gaze:(BOOL)gaze expressions:(BOOL)expressions resume:(BOOL)resume
            motion:(NSString *)motion status:(NSString *)status saveFailed:(BOOL)failed {
    for (NSString *key in flags) _buttons[key].state = [flags[key] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    _width.doubleValue = size.width;
    _opacity.doubleValue = opacity;
    _opacityLabel.stringValue = [NSString stringWithFormat:@"角色不透明度　%ld%%", (long)opacity];
    _buttons[@"reset_opacity"].enabled = opacity != 100;
    _layout.stringValue = [NSString stringWithFormat:@"实际尺寸　%g × %g pt\n显示器　%@",size.width,size.height,screen];
    _buttons[@"move"].enabled = move;
    _buttons[@"gaze"].enabled = gaze;
    _buttons[@"expressions"].enabled = expressions;
    _buttons[@"workshop_resume"].hidden = !resume;
    _motion.stringValue = motion;
    _status.stringValue = status;
    _notice.hidden = !failed;
}
- (void)sendEvent:(NSEvent *)event {
    if (event.type == NSEventTypeKeyDown && event.keyCode == 48 &&
        !(event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagControl | NSEventModifierFlagOption))) {
        NSInteger step = event.modifierFlags & NSEventModifierFlagShift ? -1 : 1;
        NSInteger index = [_order indexOfObjectIdenticalTo:(id)self.firstResponder], count = _order.count;
        if (index == NSNotFound) index = step > 0 ? -1 : 0;
        for (NSInteger i=0; i<count; i++) {
            index = (index + step + count) % count;
            NSControl *c = _order[index];
            if (!c.enabled || c.isHiddenOrHasHiddenAncestor || ![self makeFirstResponder:c]) continue;
            [c scrollRectToVisible:NSInsetRect(c.bounds,-4,-4)];
            return;
        }
    }
    [super sendEvent:event];
}
- (void)cancelOperation:(id)sender { [self performClose:sender]; }
@end
