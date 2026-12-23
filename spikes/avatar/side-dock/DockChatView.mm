#import "DockConstellation.h"
#import "DockFeed.h"
#import "DockMarkdown.h"
#import "DockHaptics.h"
#import "DockChatView.h"
#import <QuartzCore/QuartzCore.h>
#include <algorithm>

namespace {
NSColor *ink(BOOL light, CGFloat alpha = 1) {
    return light ? [NSColor colorWithSRGBRed:.14 green:.13 blue:.26 alpha:alpha]
                 : [NSColor colorWithSRGBRed:.99 green:.98 blue:1 alpha:alpha];
}

NSColor *lilac(BOOL light, CGFloat alpha = 1) {
    return light ? [NSColor colorWithSRGBRed:.33 green:.22 blue:.65 alpha:alpha]
                 : [NSColor colorWithSRGBRed:.83 green:.77 blue:1 alpha:alpha];
}

void glass(NSView *view, CGFloat radius, NSColor *fill, NSColor *edge) {
    view.wantsLayer = YES;
    view.layer.cornerRadius = radius;
    view.layer.backgroundColor = fill.CGColor;
    view.layer.borderWidth = .75;
    view.layer.borderColor = edge.CGColor;
    view.layer.masksToBounds = YES;
}

NSTextField *label(NSView *parent, NSString *text, CGFloat size) {
    NSTextField *field = [NSTextField wrappingLabelWithString:text];
    field.font = [NSFont systemFontOfSize:size];
    [parent addSubview:field];
    return field;
}

NSButton *button(NSView *parent, id target, SEL action, NSString *hint) {
    NSButton *b = [NSButton buttonWithTitle:@"" target:target action:action];
    b.bordered = NO;
    b.accessibilityElement = YES;
    b.accessibilityRole = NSAccessibilityButtonRole;
    b.focusRingType = NSFocusRingTypeNone;
    b.toolTip = hint;
    b.accessibilityLabel = hint;
    b.font = [NSFont systemFontOfSize:12 weight:NSFontWeightMedium];
    [parent addSubview:b];
    return b;
}

void symbol(NSButton *b, NSString *name, CGFloat size) {
    b.image = [[NSImage imageWithSystemSymbolName:name accessibilityDescription:b.toolTip]
        imageWithSymbolConfiguration:[NSImageSymbolConfiguration configurationWithPointSize:size
            weight:NSFontWeightMedium]];
}

CGFloat measure(NSTextField *field, CGFloat width) {
    return ceil([field.cell cellSizeForBounds:NSMakeRect(0,0,width,CGFLOAT_MAX)].height);
}

NSScrollView *scroll(NSView *parent, NSView *content) {
    NSScrollView *s = [NSScrollView new];
    s.drawsBackground = NO;
    s.borderType = NSNoBorder;
    s.scrollerStyle = NSScrollerStyleOverlay;
    s.autohidesScrollers = YES;
    s.hasVerticalScroller = YES;
    s.documentView = content;
    [parent addSubview:s];
    return s;
}
}

@interface DockStack : NSView
@end
@implementation DockStack
- (BOOL)isFlipped { return YES; }
@end

@interface DockEditor : NSTextView
@property(nonatomic, copy) void (^submit)(void), (^compositionChanged)(void);
@end
@implementation DockEditor
- (void)setMarkedText:(id)string selectedRange:(NSRange)selected replacementRange:(NSRange)replacement {
    [super setMarkedText:string selectedRange:selected replacementRange:replacement];
    if (_compositionChanged) _compositionChanged();
}
- (void)unmarkText {
    [super unmarkText];
    if (_compositionChanged) _compositionChanged();
}
- (void)keyDown:(NSEvent *)event {
    // Decide before interpretKeyEvents can commit the candidate and clear markedRange.
    if ((event.keyCode == 36 || event.keyCode == 76) && !self.hasMarkedText) {
        if (event.modifierFlags & NSEventModifierFlagShift) [self insertNewlineIgnoringFieldEditor:self];
        else self.submit();
        return;
    }
    [super keyDown:event];
}
@end

@interface DockTool : NSButton
@property(nonatomic) BOOL hovering, active, light;
@end

@implementation DockTool
- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    for (NSTrackingArea *area in self.trackingAreas)
        if (area.owner == self) [self removeTrackingArea:area];
    [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect
        options:NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        owner:self userInfo:nil]];
}
- (void)mouseEntered:(NSEvent *)event { _hovering = YES; self.needsDisplay = YES; }
- (void)mouseExited:(NSEvent *)event { _hovering = NO; self.needsDisplay = YES; }
- (void)drawRect:(NSRect)rect {
    if (_active || _hovering) {
        NSBezierPath *disc = [NSBezierPath bezierPathWithOvalInRect:NSInsetRect(self.bounds,.5,.5)];
        [(_active ? lilac(_light,.24) : [NSColor colorWithWhite:1 alpha:_light ? .64 : .16]) setFill];
        [disc fill];
        [lilac(_light,.25) setStroke];
        [disc stroke];
    }
    [super drawRect:rect];
}
@end

static DockTool *tool(NSView *parent, SEL action, NSString *hint) {
    DockTool *b = [DockTool buttonWithTitle:@"" target:parent action:action];
    b.bordered = NO;
    b.accessibilityElement = YES;
    b.accessibilityRole = NSAccessibilityButtonRole;
    b.imagePosition = NSImageOnly;
    b.focusRingType = NSFocusRingTypeNone;
    b.toolTip = b.accessibilityLabel = hint;
    [parent addSubview:b];
    return b;
}

static NSAttributedString *prose(NSString *text, CGFloat size) {
    NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
    style.minimumLineHeight = style.maximumLineHeight = round(size * 1.47);
    style.lineBreakMode = NSLineBreakByWordWrapping;
    style.lineBreakStrategy = NSLineBreakStrategyPushOut;
    return [[NSAttributedString alloc] initWithString:text attributes:@{
        NSFontAttributeName: [NSFont systemFontOfSize:size], NSParagraphStyleAttributeName: style
    }];
}

// One card surface for both the inline citation and the chronological archive.
@interface DockBookmark : DockStack
@property(nonatomic) BOOL disclosed;
@property(nonatomic, copy) void (^resize)(void);
@property(nonatomic, copy) void (^jump)(void);
- (instancetype)initWithMemory:(DockMemoryCard *)memory archived:(BOOL)archived;
- (CGFloat)arrange:(CGFloat)width light:(BOOL)light;
@end

@implementation DockBookmark {
    NSTextField *_title, *_body, *_source, *_tech;
    NSButton *_details, *_return;
    BOOL _light;
}
- (instancetype)initWithMemory:(DockMemoryCard *)memory archived:(BOOL)archived {
    if (!(self = [super init])) return nil;
    if (archived) {
        _title = label(self, [@"✦  " stringByAppendingString:memory.title], 14);
        _title.font = [NSFont systemFontOfSize:14 weight:NSFontWeightSemibold];
        _return = button(self,self,@selector(back:),@"回到对应对话");
        _return.title = @"回到对应对话  ↗";
        _return.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightMedium];
    }
    _body = label(self, @"", 13);
    _body.attributedStringValue = prose(memory.body,13);
    _source = label(self, memory.source, 11);
    _details = button(self,self,@selector(toggleDetails:),@"技术详情");
    _details.font = [NSFont systemFontOfSize:11];
    DockTechDetail *d = memory.detail;
    _tech = label(self, [NSString stringWithFormat:@"模型  %@\n路由  %@\n人格  %@",d.model,d.route,d.persona],11);
    return self;
}
- (void)back:(id)sender { if (_jump) _jump(); }
- (void)toggleDetails:(id)sender { _disclosed = !_disclosed; _resize(); }

- (void)drawRect:(NSRect)dirty {
    CGFloat w = NSWidth(self.bounds), h = NSHeight(self.bounds);
    if (h < 2) return;
    [[NSColor colorWithWhite:1 alpha:_light ? .87 : .28] setFill];
    NSRectFill(NSMakeRect(13,0,w-26,1));
    if (h < 26) return;
    NSGradient *glint = [[NSGradient alloc] initWithStartingColor:
        [NSColor colorWithSRGBRed:.62 green:.59 blue:1 alpha:1]
        endingColor:[NSColor colorWithSRGBRed:.99 green:.81 blue:.51 alpha:1]];
    [glint drawInBezierPath:[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(1,12,2,h-24)
        xRadius:1 yRadius:1] angle:90];
}

- (CGFloat)arrange:(CGFloat)width light:(BOOL)light {
    _light = light;
    CGFloat inner = MAX(1,width-34), y = 11;
    if (_title) {
        _title.frame = NSMakeRect(16,y,inner,21);
        _title.textColor = lilac(light);
        y += 24;
    }
    _body.frame = NSMakeRect(16,y,inner,measure(_body,inner));
    _body.textColor = ink(light);
    y = NSMaxY(_body.frame)+4;
    _source.frame = NSMakeRect(16,y,inner,16);
    _source.textColor = ink(light,.67);
    _details.frame = NSMakeRect(13,y+18,68,20);
    _details.title = _disclosed ? @"技术详情  ▾" : @"技术详情  ▸";
    _details.contentTintColor = ink(light,.72);
    _return.hidden = !_jump;
    _return.frame = NSMakeRect(width-114,y+18,103,20);
    _return.contentTintColor = lilac(light);
    _tech.frame = NSMakeRect(16,y+43,inner,measure(_tech,inner));
    _tech.textColor = ink(light,.83);
    _tech.hidden = !_disclosed;
    glass(self,14,[NSColor colorWithWhite:1 alpha:light ? .55 : .084],lilac(light,.16));
    self.needsDisplay = YES;
    return _disclosed ? NSMaxY(_tech.frame)+11 : y+46;
}
@end

// The composer and the transcript share the same label, but only the draft
// owns a removal button. No drag source or file URL is retained by a chip.
@interface DockTag : DockStack
- (instancetype)initWithItem:(DockAttachment *)item owner:(id)owner index:(NSUInteger)index;
- (void)style:(BOOL)light;
@end
@implementation DockTag {
    NSString *_host;
    NSImageView *_icon;
    NSTextField *_name, *_detail;
    NSButton *_remove;
}
- (instancetype)initWithItem:(DockAttachment *)item owner:(id)owner index:(NSUInteger)index {
    if (!(self = [super init])) return nil;
    NSString *symbolName = @[@"doc.text",@"chevron.left.forwardslash.chevron.right",@"photo",@"link",@"text.quote"][item.kind];
    _icon = [NSImageView imageViewWithImage:[[NSImage imageWithSystemSymbolName:symbolName accessibilityDescription:item.detail]
        imageWithSymbolConfiguration:[NSImageSymbolConfiguration configurationWithPointSize:12 weight:NSFontWeightMedium]]];
    [self addSubview:_icon];
    _name = [NSTextField labelWithString:item.displayName];
    _name.lineBreakMode = item.kind == DockText ? NSLineBreakByTruncatingTail : NSLineBreakByTruncatingMiddle;
    if (item.kind == DockLink) {
        _host = item.displayName;
        _name.lineBreakMode = NSLineBreakByClipping;
    }
    self.toolTip = item.previewText.length ? item.previewText : item.displayName;
    _name.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightMedium];
    [self addSubview:_name];
    if (owner) {
        _detail = [NSTextField labelWithString:item.detail];
        _detail.font = [NSFont systemFontOfSize:10];
        _detail.lineBreakMode = NSLineBreakByTruncatingTail;
        [self addSubview:_detail];
        _remove = button(self,owner,@selector(removeAttachment:),@"移除附件");
        _remove.tag = index;
        symbol(_remove,@"xmark",9);
    }
    return self;
}
- (void)style:(BOOL)light {
    CGFloat w = NSWidth(self.bounds);
    _icon.frame = NSMakeRect(8,6,16,16);
    _name.frame = NSMakeRect(27,5,MAX(1,w-(_remove ? 49 : 34)),17);
    if (_host) _name.stringValue = DockFitHost(_host,_name.font,NSWidth(_name.frame)-4);
    _detail.frame = NSMakeRect(9,23,w-14,15);
    _remove.frame = NSMakeRect(w-23,3,21,21);
    _icon.contentTintColor = lilac(light);
    _name.textColor = ink(light,.95);
    _remove.contentTintColor = _detail.textColor = ink(light,.71);
    glass(self,13,[NSColor colorWithWhite:1 alpha:light ? .58 : .09],lilac(light,.25));
}
@end

static void layoutTags(DockStack *strip, CGFloat width, BOOL draft, BOOL light) {
    NSUInteger n = strip.subviews.count;
    if (!n) return;
    CGFloat w = MIN(draft ? 194. : 148.,floor((width-6*(n-1))/n));
    CGFloat x = draft ? 0 : width - (w+6)*n + 6;
    for (DockTag *tag in strip.subviews) {
        tag.frame = NSMakeRect(x,0,w,draft ? 44 : 27);
        [tag style:light];
        x += w+6;
    }
}

@interface DockCommandRow : NSButton
@property(nonatomic, copy) void (^hover)(NSInteger);
@end
@implementation DockCommandRow
- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    for (NSTrackingArea *area in self.trackingAreas)
        if (area.owner == self) [self removeTrackingArea:area];
    [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect options:NSTrackingInVisibleRect |
        NSTrackingMouseMoved | NSTrackingActiveAlways owner:self userInfo:nil]];
}
// Keyboard scrolling can move rows under a stationary pointer.
- (void)mouseMoved:(NSEvent *)event { if (_hover) _hover(self.tag); }
@end

@interface DockCommands : NSVisualEffectView
@property(nonatomic, readonly) DockStack *rows;
- (void)arrange:(CGFloat)width bottom:(CGFloat)bottom;
@property(nonatomic, copy) void (^execute)(NSString *);
@property(nonatomic) NSInteger selection;
@property(nonatomic) BOOL light;
- (void)filter:(NSString *)term reduced:(BOOL)reduced;
- (BOOL)handle:(unsigned short)code;
@end

@implementation DockCommands
- (BOOL)isFlipped { return YES; }
- (instancetype)init {
    if (!(self=[super init])) return nil;
    self.hidden = YES;
    _rows = [DockStack new];
    scroll(self,_rows);
    self.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    self.material = NSVisualEffectMaterialPopover;
    self.state = NSVisualEffectStateActive;
    return self;
}
- (void)setLight:(BOOL)light {
    _light = light;
    glass(self,17,light ? [NSColor colorWithWhite:1 alpha:.94] :
        [NSColor colorWithSRGBRed:.12 green:.13 blue:.22 alpha:.96],lilac(light,.38));
    self.selection = _selection;
}
- (void)setSelection:(NSInteger)selection {
    _selection = selection;
    for (NSButton *row in _rows.subviews) {
        BOOL active = row.tag == selection;
        glass(row,9,active ? lilac(_light,.17) : NSColor.clearColor,NSColor.clearColor);
        row.contentTintColor = active ? lilac(_light) : ink(_light,.94);
    }
}
- (void)arrange:(CGFloat)width bottom:(CGFloat)bottom {
    NSUInteger count = _rows.subviews.count;
    CGFloat visible = MIN(count,5UL);
    CGFloat step = MAX(18.,MIN(29.,floor((bottom-66)/MAX(visible,1.))));
    CGFloat height = step*visible;
    self.frame = NSMakeRect(0,bottom-height-14,width,height+14);
    _rows.enclosingScrollView.frame = NSMakeRect(0,7,width,height);
    _rows.frame = NSMakeRect(0,0,width,step*count);
    for (NSButton *row in _rows.subviews) row.frame = NSMakeRect(8,row.tag*step,width-16,step);
}
- (void)choose:(NSButton *)row { _execute(row.toolTip); }
- (BOOL)handle:(unsigned short)code {
    NSInteger n = _rows.subviews.count;
    if (self.hidden || !n) return NO;
    if (code==53) self.hidden = YES;
    else if (code==125 || code==126) {
        self.selection = (_selection+n+(code==125 ? 1 : -1))%n;
        [_rows scrollRectToVisible:_rows.subviews[_selection].frame];
    }
    else if (code==36 || code==76 || code==48) [self choose:(NSButton *)_rows.subviews[_selection]];
    else return NO;
    return YES;
}
- (void)filter:(NSString *)term reduced:(BOOL)reduced {
    static NSArray *commands = @[
        @[@"专注 25",@"timer",@"25 分钟"], @[@"专注 45",@"timer",@"45 分钟"],
        @[@"结束专注",@"stop.circle",@"提前结束"], @[@"临时",@"star",@"临时轻语"],
        @[@"语音",@"mic",@"模拟口述"],
        @[@"白噪",@"waveform",@"伴随开关"], @[@"白噪 雨",@"cloud.rain",@"静夜细雨"],
        @[@"白噪 风",@"wind",@"轻风拂林"], @[@"白噪 炉",@"flame",@"暖炉余温"],
        @[@"代码",@"chevron.left.forwardslash.chevron.right",@"排版示例"],
        @[@"记忆",@"bookmark",@"打开星匣"], @[@"换边",@"arrow.left.arrow.right",@"切换停靠侧"],
        @[@"深浅",@"circle.lefthalf.filled",@"切换外观"], @[@"清空",@"trash",@"草稿与附件"]];
    _rows.subviews = @[];
    [_rows scrollPoint:NSZeroPoint];
    __weak DockCommands *weak = self;
    for (NSArray<NSString *> *item in commands) {
        if (term.length && ![item[0] containsString:term] && ![item[2] containsString:term]) continue;
        DockCommandRow *row = [DockCommandRow buttonWithTitle:@"" target:self action:@selector(choose:)];
        row.tag = _rows.subviews.count;
        row.bordered = NO;
        row.focusRingType = NSFocusRingTypeNone;
        row.toolTip = [@"/" stringByAppendingString:item[0]];
        row.title = [NSString stringWithFormat:@"   %@    ·    %@",row.toolTip,item[2]];
        row.font = [NSFont systemFontOfSize:12.5 weight:NSFontWeightMedium];
        row.alignment = NSTextAlignmentLeft;
        symbol(row,item[1],12);
        row.imagePosition = NSImageLeft;
        row.hover = ^(NSInteger i) { if (weak.selection!=i) weak.selection = i; };
        [_rows addSubview:row];
    }
    self.selection = 0;
    if (self.hidden && _rows.subviews.count && !reduced) {
        CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
        fade.fromValue = @0;
        fade.duration = .15;
        [self.layer addAnimation:fade forKey:@"open"];
    }
    self.hidden = _rows.subviews.count == 0;
}
@end

static void copyText(NSString *text, NSPasteboard *board, DockHaptics *haptics) {
    board = board ?: NSPasteboard.generalPasteboard;
    [board clearContents];
    [board setString:text forType:NSPasteboardTypeString];
    [haptics play:NSHapticFeedbackPatternGeneric];
}

@interface DockNote : NSObject
@property(nonatomic, copy) NSString *thread, *text;
@property(nonatomic) NSUInteger index;
@end
@implementation DockNote
@end

@interface DockRow : DockStack
@property(nonatomic, copy) void (^pinReply)(DockRow *);
@property(nonatomic) NSPasteboard *pasteboard;
@property(nonatomic) DockHaptics *haptics;
@property(nonatomic) DockMessage *message;
@property(nonatomic) NSTextField *divider;
@property(nonatomic, readonly) NSButton *chip;
@property(nonatomic, readonly) DockBookmark *card;
- (void)prepareCard;
@property(nonatomic) BOOL opened;
@property(nonatomic) CGFloat reveal;
@property(nonatomic, copy) void (^resize)(void);
- (CGFloat)arrange:(CGFloat)width light:(BOOL)light;
@end

@implementation DockRow {
    BOOL _light;
    DockStack *_actions;
    NSButton *_pinAction, *_copyAction;
    DockMarkdown *_rich;
    NSTextField *_copy;
    DockBookmark *_card;
    DockStack *_echo, *_tags;
}

- (instancetype)init {
    if (!(self = [super init])) return nil;
    _echo = [DockStack new];
    [self addSubview:_echo];
    _copy = label(self, @"", 15);
    _copy.selectable = YES;
    return self;
}

- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    for (NSTrackingArea *area in self.trackingAreas)
        if (area.owner == self) [self removeTrackingArea:area];
    if (!_message.fromUser) [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect
        options:NSTrackingInVisibleRect|NSTrackingMouseEnteredAndExited|NSTrackingActiveAlways owner:self userInfo:nil]];
}
- (void)styleActions:(CGFloat)width {
    _actions.frame = NSMakeRect(width-48,0,47,21);
    _pinAction.contentTintColor = _copyAction.contentTintColor = lilac(_light);
    glass(_actions,10,lilac(_light,.09),lilac(_light,.18));
}
- (void)mouseEntered:(NSEvent *)event {
    if (_message.fromUser) return;
    if (!_actions) {
        _actions = [DockStack new];
        [self addSubview:_actions];
        _pinAction = button(_actions,self,@selector(pinReply:),@"钉为便签");
        _copyAction = button(_actions,self,@selector(copyReply:),@"复制回复");
        symbol(_pinAction,@"pin",11);
        symbol(_copyAction,@"doc.on.doc",11);
        _pinAction.frame = NSMakeRect(1,0,22,21);
        _copyAction.frame = NSMakeRect(24,0,22,21);
        [self styleActions:NSWidth(self.bounds)];
    }
    _actions.hidden = NO;
}
- (void)mouseExited:(NSEvent *)event { _actions.hidden = YES; }
- (void)pinReply:(id)sender { if (_pinReply) _pinReply(self); }
- (void)copyReply:(id)sender { copyText(_message.text,_pasteboard,_haptics); }
- (void)setMessage:(DockMessage *)message {
    _message = message;
    if (message.attachments.count) {
        _tags = [DockStack new];
        [self addSubview:_tags];
        for (DockAttachment *item in message.attachments)
            [_tags addSubview:[[DockTag alloc] initWithItem:item owner:nil index:0]];
    }
    if (!message.fromUser && !_rich && ([message.text rangeOfCharacterFromSet:
        [NSCharacterSet characterSetWithCharactersInString:@"*`>"]].location != NSNotFound ||
        [message.text rangeOfString:@"(?m)^(?:[-+]|[0-9]+[.)]) " options:NSRegularExpressionSearch].length)) {
        _rich = [DockMarkdown new];
        [self addSubview:_rich];
        _copy.hidden = YES;
    }
    if (!_rich) _copy.attributedStringValue = prose(message.text,message.fromUser ? 13.5 : 15);
    DockMemoryCard *memory = message.memory;
    if (!memory || _chip) return;
    _chip = button(self, self, @selector(toggleMemory:), @"查看记忆");
}

// Most inline citations never open. Avoid building their text and controls.
- (void)prepareCard {
    if (_card || !_message.memory) return;
    _card = [[DockBookmark alloc] initWithMemory:_message.memory archived:NO];
    __weak DockRow *weak = self;
    _card.resize = ^{ weak.resize(); };
    [self addSubview:_card];
}

- (void)toggleMemory:(id)sender {
    [_haptics play:NSHapticFeedbackPatternGeneric];
    _opened = !_opened;
    _card.disclosed = NO;
    _resize();
}

- (CGFloat)arrange:(CGFloat)width light:(BOOL)light {
    BOOL user = _message.fromUser;
    CGFloat w = user ? std::min(ceil(_copy.intrinsicContentSize.width) + 4, width * .8) : MAX(1,width - 55);
    CGFloat h = measure(_copy, w);
    _light = light;
    if (_actions) [self styleActions:width];
    _copy.textColor = ink(light, user ? .88 : 1);
    CGFloat inset = _divider ? 22 : 0;
    _divider.frame = NSMakeRect(1,0,width-4,16);
    _divider.textColor = ink(light,.50);
    if (_tags) {
        _tags.frame = NSMakeRect(0,0,width,27);
        layoutTags(_tags,width,NO,light);
        if (!_message.text.length) {
            _echo.hidden = _copy.hidden = YES;
            return 27;
        }
        inset = 32;
    }
    _copy.frame = NSMakeRect(user ? width - w - 13 : 1, (user ? 8 : 0)+inset, w, h);
    if (_rich) {
        _rich.haptics = _haptics;
        _rich.pasteboard = _pasteboard;
        h = [_rich arrange:_message.text width:w light:light];
        _rich.frame = NSMakeRect(1,inset,w,h);
    }
    h += inset;
    _echo.hidden = !user;
    if (user) {
        _echo.frame = NSMakeRect(width-w-26,inset,w+26,h+16-inset);
        glass(_echo,17,lilac(light,.12),lilac(light,.14));
        return h + 16;
    }
    h = MAX(h,21.);
    if (!_chip) return h;
    _chip.accessibilityLabel = [(_opened ? @"收起记忆，" : @"展开记忆，") stringByAppendingString:_message.memory.title];
    _chip.title = [NSString stringWithFormat:@"✦  %@  %@", _message.memory.title, _opened ? @"⌃" : @"⌄"];
    _chip.contentTintColor = lilac(light);
    _chip.wantsLayer = YES;
    _chip.layer.shadowOpacity = .28;
    _chip.layer.shadowRadius = 5;
    _chip.layer.shadowOffset = CGSizeZero;
    _chip.layer.shadowColor = lilac(light).CGColor;
    _chip.frame = NSMakeRect(2,h+7,MIN(width, MAX(84., _chip.intrinsicContentSize.width+20)),25);
    glass(_chip, 12.5, lilac(light,.12), lilac(light,.34));
    _chip.layer.masksToBounds = NO;
    h += 32;
    if (_reveal && !_card) [self prepareCard];
    CGFloat full = [_card arrange:width-8 light:light];
    _card.frame = NSMakeRect(2,h+7,width-8,round(full * _reveal));
    _card.hidden = !_reveal;
    return h + round((full+7) * _reveal);
}
@end

@interface DockChatView () <NSTextViewDelegate, NSTextFieldDelegate>
@end

@implementation DockChatView {
    id<DockChatService> _service, _mainService;
    DockCommands *_commands;
    NSMutableArray<DockNote *> *_notes, *_savedNotes;
    DockStack *_strip, *_detail;
    NSScrollView *_noteScroll;
    NSTextField *_noteText;
    DockNote *_selected;
    NSButton *_mic;
    DockStack *_wave;
    NSTextField *_transcript;
    CAGradientLayer *_ribbon;
    BOOL _restoreCommands;
    NSUInteger _voiceToken;
    NSString *_voiceNotice;
    NSButton *_temporary;
    NSString *_beforeCommand;
    id<DockTurnStream> _stream;
    NSUInteger _generation;
    DockExpressionState _lastState;
    NSButton *_end;
    NSTextField *_time, *_status, *_star, *_placeholder, *_spark;
    DockTool *_pin, *_fold, *_expand;
    NSButton *_send, *_dialogue, *_memories, *_title, *_create;
    DockStack *_tabs, *_threads, *_timeline, *_searchBar;
    DockConstellation *_sky;
    NSString *_savedTopic;
    NSDictionary<NSNumber *, NSNumber *> *_openCards;
    NSPoint _savedScroll;
    DockBookmark *_preview;
    NSSegmentedControl *_mode;
    NSScrollView *_drawer, *_archive;
    NSTextField *_search, *_empty;
    BOOL _browsing, _choosing;
    NSScrollView *_flow, *_input;
    CAGradientLayer *_edges;
    NSHashTable<DockMessage *> *_openings;
    DockStack *_stack, *_composer, *_tray;
    NSMutableDictionary<NSString *,NSArray<DockAttachment *> *> *_drafts;
    NSString *_threadID;
    DockEditor *_entry;
    NSTimer *_animation;
    CGFloat _inputHeight;
}

- (BOOL)isFlipped { return YES; }
- (NSTextView *)editor { return _entry; }
- (BOOL)streaming { return _stream != nil; }

- (instancetype)initWithServices:(DockRuntimeServices *)services {
    id<DockChatService> service = services.chat;
    if (!(self = [super initWithFrame:NSMakeRect(0,0,336,412)])) return nil;
    self.wantsLayer = YES;
    _service = service;
    _star = label(self, @"✦", 13);
    _star.wantsLayer = YES;
    _status = [NSTextField labelWithString:@"栖光  ·  在你桌边"];
    [self addSubview:_status];
    _status.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    _time = label(self,@"",11);
    _time.hidden = YES;
    _end = tool(self,@selector(stopFocus:),@"提前结束专注");
    symbol(_end,@"stop.circle",13);
    _end.hidden = YES;
    _pin = tool(self, @selector(pin:), @"固定展开");
    _expand = tool(self, @selector(expand:), @"展开侧刃");
    _fold = tool(self, @selector(fold:), @"收起  Esc");
    _notes = [NSMutableArray array];
    _strip = [DockStack new];
    _strip.wantsLayer = YES;
    [self addSubview:_strip];
    _detail = [DockStack new];
    [self addSubview:_detail];
    _noteText = label(nil,@"",12);
    _noteScroll = scroll(_detail,_noteText);
    for (NSString *name in @[@"复制便签",@"跳回原消息",@"取消钉选"]) {
        NSButton *b = button(_detail,self,@selector(noteAction:),name);
        b.tag = _detail.subviews.count-2;
        symbol(b,@[@"doc.on.doc",@"arrow.up.right",@"pin.slash"][b.tag],12);
    }
    _stack = [DockStack new];
    _flow = scroll(self, _stack);
    _openings = [NSHashTable weakObjectsHashTable];
    _edges = [CAGradientLayer layer];
    id clear = (id)NSColor.clearColor.CGColor, solid = (id)NSColor.blackColor.CGColor;
    _edges.colors = @[clear,solid,solid,clear];
    _flow.wantsLayer = YES;
    _flow.layer.mask = _edges;
    _drafts = [NSMutableDictionary dictionary];
    _threadID = service.currentConversation.identifier;
    _tray = [DockStack new];
    [self addSubview:_tray];
    _composer = [DockStack new];
    [self addSubview:_composer];
    _entry = [[DockEditor alloc] initWithFrame:NSMakeRect(0,0,264,20)];
    _entry.drawsBackground = NO;
    _entry.richText = NO;
    _entry.allowsUndo = YES;
    _entry.font = [NSFont systemFontOfSize:14];
    _entry.textContainer.lineFragmentPadding = 0;
    _entry.textContainer.widthTracksTextView = YES;
    _entry.verticallyResizable = YES;
    _entry.horizontallyResizable = NO;
    _entry.autoresizingMask = NSViewWidthSizable;
    _entry.delegate = self;
    // Let the enclosing destination handle text drops even on first contact.
    if ([service respondsToSelector:@selector(replyTo:attachments:update:)]) [_entry unregisterDraggedTypes];
    __weak DockChatView *weak = self;
    _entry.compositionChanged = ^{ [weak updateCommands]; };
    _entry.submit = ^{ [weak submit]; };
    _placeholder = label(_composer, @"回应栖光…", 14);
    _input = scroll(_composer, _entry);
    _input.hasVerticalScroller = NO;
    _send = button(_composer, self, @selector(sendOrStop:), @"发送");
    _voiceService = services.voice;
    _wave = [DockStack new];
    [_composer addSubview:_wave];
    _wave.hidden = YES;
    _wave.wantsLayer = YES;
    _ribbon = [CAGradientLayer layer];
    _ribbon.startPoint = CGPointMake(0,.5);
    _ribbon.endPoint = CGPointMake(1,.5);
    [_wave.layer addSublayer:_ribbon];
    _transcript = label(_wave,@"",12);
    _transcript.alignment = NSTextAlignmentCenter;
    _mic = button(_composer,self,@selector(toggleVoice:),self.voiceLabel);
    symbol(_mic,@"mic",14);
    _spark = label(nil, @"✦", 17);
    _spark.wantsLayer = YES;
    _inputHeight = 20;
    for (DockMessage *m in service.initialMessages) [self append:m];
    _tabs = [DockStack new];
    [self addSubview:_tabs];
    _dialogue = button(_tabs,self,@selector(selectTab:),@"对话");
    _memories = button(_tabs,self,@selector(selectTab:),@"记忆星匣");
    _dialogue.title = @"对话";
    _memories.title = @"记忆星匣";
    _title = button(self,self,@selector(toggleDrawer:),@"切换会话");
    _title.font = [NSFont systemFontOfSize:14 weight:NSFontWeightSemibold];
    _title.alignment = NSTextAlignmentLeft;
    _threads = [DockStack new];
    _drawer = scroll(self,_threads);
    _searchBar = [DockStack new];
    [self addSubview:_searchBar];
    _search = [NSTextField textFieldWithString:@""];
    _search.bordered = NO;
    _search.drawsBackground = NO;
    _search.usesSingleLineMode = YES;
    _search.placeholderString = @"按关键词查找记忆…";
    _search.accessibilityLabel = @"过滤记忆";
    _search.focusRingType = NSFocusRingTypeNone;
    _search.delegate = self;
    [_searchBar addSubview:_search];
    _mode = [NSSegmentedControl segmentedControlWithLabels:@[@"卡片",@"星象"]
        trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(changeMode:)];
    _mode.segmentStyle = NSSegmentStyleRounded;
    _mode.selectedSegment = 0;
    [_searchBar addSubview:_mode];
    _timeline = [DockStack new];
    _archive = scroll(self,_timeline);
    _temporary = button(_composer,self,@selector(toggleTemporary:),@"切换临时轻语");
    symbol(_temporary,@"star",12);
    _temporary.wantsLayer = YES;
    CAShapeLayer *ring = [CAShapeLayer layer];
    ring.path = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(1,1,23,23)].CGPath;
    ring.fillColor = nil;
    ring.lineDashPattern = @[@2,@2];
    [_temporary.layer addSublayer:ring];
    _commands = [DockCommands new];
    _commands.execute = ^(NSString *command) { [weak execute:command]; };
    [self addSubview:_commands];
    _entry.string = service.currentConversation.draft;
    _placeholder.hidden = _entry.string.length > 0;
    self.light = NO;
    [self refreshStream];
    return self;
}

- (DockRow *)append:(DockMessage *)message {
    DockRow *row = [DockRow new];
    DockRow *previous = (DockRow *)_stack.subviews.lastObject;
    if (previous && !previous.message.fromUser && [_openings containsObject:message])
        row.divider = label(row,@"刚才 · 主动搭话",11);
    row.haptics = _haptics;
    row.pasteboard = _pasteboard;
    row.message = message;
    __weak DockChatView *weak = self;
    row.resize = ^{ [weak resizeContent]; };
    row.pinReply = ^(DockRow *source) { [weak pinRow:source]; };
    [_stack addSubview:row];
    return row;
}

- (void)setPasteboard:(NSPasteboard *)board {
    _pasteboard = board;
    for (DockRow *row in _stack.subviews) row.pasteboard = board;
    self.needsLayout = YES;
}

- (void)setHaptics:(DockHaptics *)haptics {
    _haptics = haptics;
    for (DockRow *row in _stack.subviews) row.haptics = haptics;
}

- (void)stopFocus:(id)sender { if (_endFocus) _endFocus(); }

- (void)setSoundName:(NSString *)name {
    _soundName = [name copy];
    [self showStatus:_lastState];
}

- (void)setFocusSeconds:(NSInteger)seconds {
    _focusSeconds = seconds;
    _end.hidden = !seconds;
    [self showStatus:_lastState];
}

- (void)setRouteNotice:(NSString *)notice {
    if (_routeNotice == notice || [_routeNotice isEqual:notice]) return;
    _routeNotice = [notice copy];
    [self showStatus:_lastState];
}

- (void)showStatus:(DockExpressionState)state {
    if (state == DockExpressionBlink) return;
    NSString *word = @[@"在你桌边",@"在听呢",@"想一想",@"有点开心",@"想和你说"][state];
    _lastState = state;
    _time.hidden = !_soundName && (!_ephemeral || !_focusSeconds);
    NSString *clock = _ephemeral && _focusSeconds ? [NSString stringWithFormat:@"专注 %02ld:%02ld  ",_focusSeconds/60,_focusSeconds%60] : @"";
    _time.stringValue = [clock stringByAppendingString:_soundName ? [@"✦ " stringByAppendingString:_soundName] : @""];
    _status.toolTip = _voiceNotice ?: _routeNotice;
    _status.stringValue = _voiceNotice ?: (_ephemeral ? @"临时轻语 · 不入星匣" : _focusSeconds ? [NSString stringWithFormat:@"专注中 · %02ld:%02ld",_focusSeconds/60,_focusSeconds%60]
        : _routeNotice ?: [@"栖光  ·  " stringByAppendingString:word]);
    self.needsLayout = YES;
}

- (void)receiveOpening:(DockMessage *)message {
    if (_ephemeral && message.memory) return;
    [_openings addObject:message];
    [_service appendOpening:message];
    DockRow *row = [self append:message];
    if (message.memory) {
        row.opened = YES;
        row.reveal = 1;
    }
    [self arrange:YES];
}

- (void)setLight:(BOOL)light {
    _light = light;
    self.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    _entry.textColor = _entry.insertionPointColor = ink(light);
    _placeholder.textColor = ink(light,.58);
    _star.textColor = lilac(light);
    _commands.light = light;
    _transcript.textColor = ink(light);
    _mic.contentTintColor = lilac(light);
    _ribbon.colors = @[(id)lilac(light).CGColor,(id)(light ? NSColor.systemBlueColor : NSColor.cyanColor).CGColor,
        (id)lilac(light).CGColor];
    [self rebuildNotes];
    _temporary.contentTintColor = lilac(light);
    ((CAShapeLayer *)_temporary.layer.sublayers.firstObject).strokeColor = lilac(light,.72).CGColor;
    _time.textColor = _end.contentTintColor = lilac(light);
    _status.textColor = ink(light,.82);
    _spark.textColor = lilac(light);
    for (DockTool *b in @[_pin,_expand,_fold]) {
        b.light = light;
        b.contentTintColor = ink(light,.78);
        b.needsDisplay = YES;
    }
    _title.contentTintColor = _search.textColor = ink(light);
    glass(_tabs,16,ink(light,.06),ink(light,.12));
    glass(_drawer,16,[NSColor colorWithWhite:1 alpha:light ? .48 : .07],lilac(light,.18));
    glass(_searchBar,17,[NSColor colorWithWhite:1 alpha:light ? .56 : .08],ink(light,light ? .21 : .14));
    if (_choosing) [self populateDrawer];
    _send.contentTintColor = light ? NSColor.whiteColor : ink(YES);
    glass(_send,16,lilac(light,.95),lilac(light,.35));
    glass(_composer,23,[NSColor colorWithWhite:1 alpha:light ? .64 : .105],ink(light,.18));
    self.pinned = _pinned;
    self.needsLayout = YES;
}

- (void)setPinned:(BOOL)pinned {
    _pinned = pinned;
    _pin.active = pinned;
    _pin.needsDisplay = YES;
    _pin.toolTip = pinned ? @"取消固定" : @"固定展开";
    _pin.accessibilityLabel = _pin.toolTip;
    symbol(_pin, pinned ? @"pin.fill" : @"pin", 14);
    _pin.contentTintColor = pinned ? lilac(_light) : ink(_light,.7);
}

- (void)setMirrored:(BOOL)mirrored {
    if (_mirrored == mirrored) return;
    _mirrored = mirrored;
    self.needsLayout = YES;
}

- (void)pin:(id)sender { self.pinned = !_pinned; }
- (void)fold:(id)sender { if (_collapse) _collapse(); }

- (void)expand:(id)sender { if (_toggleBlade) _toggleBlade(); }

// Keep the editor (including undo/selection), drafts, notes and service.
// Only the current conversation has a view tree. Stable message indices
// recover its open citations without retaining rows or code panels.
- (void)discardExpandedViews {
    if (!self.hidden || _stream || _listening || _openCards) return;
    if (_sky) _savedTopic = _sky.topic;
    _timeline.subviews = @[];
    _sky = nil;
    _preview = nil;
    _empty = nil;
    _threads.subviews = @[];
    _commands.rows.subviews = @[];
    _create = nil;
    _savedScroll = _flow.documentVisibleRect.origin;
    NSMutableDictionary *cards = [NSMutableDictionary dictionary];
    NSUInteger index = 0;
    for (DockRow *row in _stack.subviews) {
        if (row.opened) cards[@(index)] = @(row.card.disclosed);
        ++index;
    }
    _openCards = cards;
    _stack.subviews = @[];
}

- (void)restoreExpandedViews {
    if (!_openCards) return;
    NSUInteger index = 0;
    for (DockMessage *message in _service.currentConversation.messages) {
        DockRow *row = [self append:message];
        NSNumber *details = _openCards[@(index++)];
        if (details && message.memory) {
            row.opened = YES;
            row.reveal = 1;
            [row prepareCard];
            row.card.disclosed = details.boolValue;
        }
    }
    _openCards = nil;
    [self arrange:NO];
    [_stack scrollPoint:_savedScroll];
}

- (void)closeArchive {
    if (!_browsing || ![_service respondsToSelector:@selector(closeArchive)]) return;
    [_service closeArchive];
    _timeline.subviews = @[];
    _sky = nil;
    _preview = nil;
    _empty = nil;
}

- (void)setBlade:(BOOL)blade {
    [self closeArchive];
    _blade = blade;
    _choosing = _browsing = NO;
    [self arrange:NO];
    self.needsLayout = YES;
}

- (void)selectTab:(NSButton *)sender {
    BOOL archive = sender == _memories;
    if (archive == _browsing) return;
    _commands.hidden = YES;
    if (!archive) [self closeArchive];
    _browsing = archive;
    _choosing = NO;
    if (archive && _listening) [self finishVoice:NO];
    if (archive) [self populateArchive];
    [self arrange:NO];
    [self.window makeFirstResponder:archive ? (NSView *)_search : _entry];
}

- (void)controlTextDidChange:(NSNotification *)note {
    if (note.object == _search) [self populateArchive];
}

- (void)setPreferences:(NSUserDefaults *)preferences {
    _preferences = preferences;
    _mode.selectedSegment = [preferences boolForKey:@"constellation"] ? 1 : 0;
}
- (void)changeMode:(id)sender {
    [_preferences setBool:_mode.selectedSegment==1 forKey:@"constellation"];
    [self populateArchive];
}
- (DockBookmark *)bookmark:(DockMemoryLink *)link {
    __weak DockChatView *weak = self;
    DockBookmark *card = [[DockBookmark alloc] initWithMemory:link.card archived:YES];
    card.resize = ^{ [weak arrangeArchive]; };
    if (link.messageIndex != NSNotFound) card.jump = ^{ [weak switchTo:link.conversationID message:link.messageIndex]; };
    [_timeline addSubview:card];
    return card;
}
- (void)previewLink:(DockMemoryLink *)link {
    [_haptics play:NSHapticFeedbackPatternAlignment];
    [_preview removeFromSuperview];
    _preview = [self bookmark:link];
    [self arrangeArchive];
    if (!_reducedMotion) {
        CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
        fade.fromValue = @.25;
        fade.duration = .16;
        [_preview.layer addAnimation:fade forKey:@"hover"];
    }
}

- (void)populateArchive {
    _timeline.subviews = @[];
    __weak DockChatView *weak = self;
    NSString *topic = _sky.topic ?: _savedTopic;
    _savedTopic = nil;
    _sky = nil;
    _preview = nil;
    NSArray *hits = [_service memoriesMatching:_search.stringValue];
    if (_mode.selectedSegment==1) {
        _sky = [DockConstellation new];
        _sky.topic = topic;
        _sky.selectTopic = ^(NSString *key, BOOL clear) {
            DockChatView *chat = weak;
            if (!chat) return;
            chat->_sky.topic = key;
            if (clear) chat->_search.stringValue = @"";
            [chat populateArchive];
        };
        _sky.preview = ^(DockMemoryLink *link) { [weak previewLink:link]; };
        _sky.jump = ^(DockMemoryLink *link) {
            if (link.messageIndex == NSNotFound) [weak previewLink:link];
            else [weak switchTo:link.conversationID message:link.messageIndex];
        };
        [_sky load:_service query:_search.stringValue];
        [_timeline addSubview:_sky];
        if (_sky.firstMatch) _preview = [self bookmark:_sky.firstMatch];
    } else for (DockMemoryLink *link in hits) [self bookmark:link];
    _empty = (_sky || hits.count) ? nil : label(_timeline,@"没有找到这条记忆，换个词试试。",13);
    [self arrangeArchive];
    [_timeline scrollPoint:NSZeroPoint];
}

- (void)arrangeArchive {
    CGFloat w = NSWidth(self.bounds), y = 2;
    for (DockBookmark *card in _timeline.subviews) {
        if ((NSView *)card == _sky) {
            _sky.light = _light;
            CGFloat height = [_sky arrange:w-8 height:NSHeight(_archive.bounds)-165];
            _sky.frame = NSMakeRect(2,y,w-8,height);
            glass(_sky,18,NSColor.clearColor,lilac(_light,.2));
            y += height+12;
            continue;
        }
        if ((NSView *)card == _empty) {
            _empty.frame = NSMakeRect(4,y+12,w-8,22);
            y += 45;
            _empty.textColor = ink(_light,.74);
            break;
        }
        CGFloat height = [card arrange:w-8 light:_light];
        card.frame = NSMakeRect(2,y,w-8,height);
        y += height + 12;
    }
    _timeline.frame = NSMakeRect(0,0,w,MAX(y-10,NSHeight(_archive.bounds)));
}

- (void)toggleDrawer:(id)sender {
    _choosing = !_choosing;
    if (_choosing) [self populateDrawer];
    [self arrange:NO];
    if (_choosing) [_threads scrollPoint:NSZeroPoint];
}

- (void)populateDrawer {
    _threads.subviews = @[];
    _create = button(_threads,self,@selector(newThread:),@"新建会话");
    _create.title = @"＋  新建会话";
    _create.contentTintColor = lilac(_light);
    NSString *current = _service.currentConversation.identifier;
    for (DockConversation *thread in _service.conversations) {
        BOOL selected = [thread.identifier isEqual:current];
        NSButton *b = button(_threads,self,@selector(choose:),thread.title);
        b.identifier = thread.identifier;
        b.alignment = NSTextAlignmentLeft;
        b.cell.wraps = YES;
        NSString *name = [NSString stringWithFormat:@"  %@%@\n",thread.title,selected ? @"   ✓" : @""];
        NSMutableAttributedString *text = [[NSMutableAttributedString alloc] initWithString:name attributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:13 weight:NSFontWeightSemibold],
            NSForegroundColorAttributeName:selected ? lilac(_light) : ink(_light)
        }];
        NSString *preview = thread.messages.lastObject.text ?: @"还没有消息";
        preview = [[preview componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]
            componentsJoinedByString:@" "];
        NSMutableParagraphStyle *line = [NSMutableParagraphStyle new];
        line.lineBreakMode = NSLineBreakByTruncatingTail;
        [text appendAttributedString:[[NSAttributedString alloc] initWithString:[@"  " stringByAppendingString:preview]
            attributes:@{NSFontAttributeName:[NSFont systemFontOfSize:11.5],
                NSParagraphStyleAttributeName:line, NSForegroundColorAttributeName:ink(_light,.69)}]];
        b.attributedTitle = text;
        if (selected) glass(b,10,lilac(_light,.12),lilac(_light,.08));
    }
}

- (void)newThread:(id)sender { [self switchTo:nil message:NSNotFound]; }
- (void)choose:(NSButton *)sender {
    if ([sender.identifier isEqual:_service.currentConversation.identifier]) [self toggleDrawer:sender];
    else [self switchTo:sender.identifier message:NSNotFound];
}

- (void)switchTo:(NSString *)identifier message:(NSUInteger)index {
    [self.window makeFirstResponder:nil];
    [self stop];
    [_animation invalidate];
    [_service saveDraft:_entry.string];
    if (identifier) {
        if (![_service selectConversation:identifier]) return;
    } else [_service createConversation];
    [self loadThread:_service.currentConversation message:index];
}

- (void)loadThread:(DockConversation *)thread message:(NSUInteger)index {
    _beforeCommand = nil;
    _commands.hidden = YES;
    [self closeArchive];
    _choosing = _browsing = NO;
    _stack.subviews = @[];
    for (DockMessage *m in thread.messages) [self append:m];
    [_entry.undoManager removeAllActionsWithTarget:_entry];
    _threadID = thread.identifier;
    [self reloadTray];
    _entry.string = thread.draft;
    _placeholder.hidden = thread.draft.length > 0;
    _entry.selectedRange = NSMakeRange(thread.draft.length,0);
    DockRow *target = index < _stack.subviews.count ? (DockRow *)_stack.subviews[index] : nil;
    if (target.message.memory) {
        target.opened = YES;
        target.reveal = 1;
    }
    [self arrange:YES];
    [self resizeContent];
    [self.window makeFirstResponder:_entry];
    if (!target) return;
    NSClipView *clip = _flow.contentView;
    CGFloat y = std::clamp(NSMinY(target.frame)-14,0.,MAX(0.,NSHeight(_stack.frame)-NSHeight(clip.bounds)));
    if (_reducedMotion) [_stack scrollPoint:NSMakePoint(0,y)];
    else {
        // Even on a tall display where the whole story fits, reveal its citation in place.
        target.wantsLayer = YES;
        CABasicAnimation *reveal = [CABasicAnimation animationWithKeyPath:@"opacity"];
        reveal.fromValue = @.28;
        reveal.toValue = @1;
        reveal.duration = .35;
        [target.layer addAnimation:reveal forKey:@"source"];
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
            context.duration = .28;
            [clip.animator setBoundsOrigin:NSMakePoint(0,y)];
        } completionHandler:nil];
    }
}

- (void)layout {
    [super layout];
    CGFloat w = NSWidth(self.bounds);
    CGFloat inset = _mirrored ? 76 : 72;
    _status.alignment = _mirrored ? NSTextAlignmentRight : NSTextAlignmentLeft;
    CGFloat textWidth = MIN(ceil(_status.intrinsicContentSize.width)+6, MAX(1,w-inset-105));
    CGFloat textX = _mirrored ? w-inset-textWidth : inset+16;
    _star.frame = NSMakeRect(textX-16,6,16,22);
    _status.frame = NSMakeRect(textX,6,textWidth,22);
    _time.frame = NSMakeRect(_mirrored ? w-inset-153 : textX,28,153,16);
    _time.alignment = _status.alignment;
    _end.frame = NSMakeRect(_mirrored ? 83 : w-107,3,24,24);
    _pin.frame = NSMakeRect(_mirrored ? 56 : w-80,3,24,24);
    _expand.frame = NSMakeRect(_mirrored ? 28 : w-52,3,24,24);
    _fold.frame = NSMakeRect(_mirrored ? 0 : w-24,3,24,24);
    _expand.toolTip = _expand.accessibilityLabel = _blade ? @"收窄侧刃" : @"展开侧刃";
    symbol(_expand,_blade ? @"arrow.down.right.and.arrow.up.left" : @"arrow.up.left.and.arrow.down.right",13);
    symbol(_fold, _mirrored ? @"chevron.left" : @"chevron.right", 13);
    [self arrange:NO];
}

- (CGFloat)arrangeBlade:(CGFloat)w height:(CGFloat)h bar:(CGFloat)bar {
    _tabs.hidden = !_blade || _ephemeral;
    _title.hidden = !_blade || _browsing || _ephemeral;
    _drawer.hidden = !_choosing;
    _archive.hidden = _searchBar.hidden = !_browsing;
    _flow.hidden = _composer.hidden = _browsing;
    if (!_blade || _ephemeral) return [self arrangeNotes:w top:61];
    CGFloat shift = [self arrangeNotes:w top:52]-52;
    _tabs.frame = NSMakeRect(round((w-196)/2),52+shift,196,32);
    _dialogue.frame = NSMakeRect(3,3,92,26);
    _memories.frame = NSMakeRect(97,3,96,26);
    for (NSButton *b in @[_dialogue,_memories]) {
        BOOL active = (b == _memories) == _browsing;
        b.contentTintColor = active ? lilac(_light) : ink(_light,.75);
        glass(b,13,active ? [NSColor colorWithWhite:1 alpha:_light ? .88 : .14] : NSColor.clearColor,
              active ? lilac(_light,.18) : NSColor.clearColor);
    }
    if (_browsing) {
        _searchBar.frame = NSMakeRect(2,99+shift,w-8,34);
        _search.frame = NSMakeRect(14,7,MAX(1,w-145),20);
        _mode.frame = NSMakeRect(w-126,2,113,30);
        _archive.frame = NSMakeRect(0,148+shift,w,MAX(1,h-148-shift));
        [self arrangeArchive];
        return 148+shift;
    }
    _title.frame = NSMakeRect(1,96+shift,w-6,26);
    _title.title = [NSString stringWithFormat:@"%@  ·  %lu 条消息   %@",_service.currentConversation.title,
        _stack.subviews.count,_choosing ? @"⌃" : @"⌄"];
    if (!_choosing) return 137+shift;
    CGFloat y = 6;
    for (NSButton *b in _threads.subviews) {
        if (b == _create) continue;
        b.frame = NSMakeRect(9,y,w-26,44);
        y += 46;
    }
    _create.frame = NSMakeRect(9,y,w-26,29);
    _threads.frame = NSMakeRect(0,0,w-6,y+35);
    CGFloat limit = MAX(40,(h-137-bar-shift)*.6);
    _drawer.frame = NSMakeRect(1,127+shift,w-6,MIN(limit,y+35));
    return NSMaxY(_drawer.frame)+14;
}

- (void)arrange:(BOOL)forceBottom {
    NSRect visible = _flow.documentVisibleRect;
    BOOL follow = forceBottom || NSMaxY(visible) >= NSHeight(_stack.frame)-3;
    CGFloat w = NSWidth(self.bounds), h = NSHeight(self.bounds);
    CGFloat bar = _listening ? 65 : 26 + _inputHeight;
    CGFloat extra = _tray.subviews.count ? 52 : 0;
    CGFloat top = [self arrangeBlade:w height:h bar:bar+extra];
    _tray.hidden = _browsing || !extra;
    _tray.frame = NSMakeRect(0,h-bar-extra,w,44);
    layoutTags(_tray,w,YES,_light);
    _composer.frame = NSMakeRect(0,h-bar,w,bar);
    _temporary.frame = NSMakeRect(10,bar-35,25,25);
    _input.frame = NSMakeRect(43,13,MAX(1,w-120),_inputHeight);
    _placeholder.frame = NSMakeRect(43,13,MAX(1,w-120),21);
    _mic.frame = NSMakeRect(_listening ? w-43 : w-70,bar/2-14,28,28);
    if (_listening) [self arrangeWave:w];
    if (!_commands.hidden) [_commands arrange:w bottom:h-bar-7];
    _send.frame = NSMakeRect(w-39,bar-39,32,32);
    _flow.frame = NSMakeRect(0,top,w,MAX(1,h-bar-extra-top-12));
    constexpr CGFloat fade = 14;
    if (!CGSizeEqualToSize(_edges.bounds.size,_flow.bounds.size)) {
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        _edges.frame = _flow.bounds;
        CGFloat stop = MIN(.5,fade/NSHeight(_flow.bounds));
        _edges.locations = @[@0,@(stop),@(1-stop),@1];
        [CATransaction commit];
    }
    CGFloat y = fade;
    for (DockRow *row in _stack.subviews) @autoreleasepool {
        CGFloat height = [row arrange:w-4 light:_light];
        if (_stream && row == _stack.subviews.lastObject) {
            if (_spark.superview != row) [row addSubview:_spark];
            _spark.frame = NSMakeRect(2,height+2,24,23);
            height += 26;
        }
        row.frame = NSMakeRect(0,y,w-4,height);
        y += height;
        if (row != _stack.subviews.lastObject) y += row.message.fromUser ? 9 : 14;
    }
    _stack.frame = NSMakeRect(0,0,w,MAX(y+fade,NSHeight(_flow.bounds)));
    if (follow) [_stack scrollPoint:NSMakePoint(0, NSHeight(_stack.frame)-NSHeight(_flow.bounds))];
}

- (NSUInteger)noteCount { return _notes.count; }

- (void)pinRow:(DockRow *)row {
    NSUInteger index = [_stack.subviews indexOfObject:row];
    if (index==NSNotFound || row.message.fromUser || !row.message.text.length) return;
    for (DockNote *note in _notes) {
        if (note.index==index && [note.thread isEqual:_threadID]) {
            _selected = note;
            [self rebuildNotes];
            return;
        }
    }
    if (_notes.count+_savedNotes.count>=3) {
        [_strip.layer removeAnimationForKey:@"limit"];
        if (!_reducedMotion) {
            CABasicAnimation *pulse = [CABasicAnimation animationWithKeyPath:@"opacity"];
            pulse.fromValue = @.4;
            pulse.duration = .25;
            [_strip.layer addAnimation:pulse forKey:@"limit"];
        }
        [_haptics play:NSHapticFeedbackPatternLevelChange];
        return;
    }
    DockNote *note = [DockNote new];
    note.index = index;
    note.thread = _threadID;
    note.text = row.message.text;
    [_notes addObject:note];
    _selected = nil;
    [_haptics play:NSHapticFeedbackPatternAlignment];
    [self rebuildNotes];
}
- (void)openNote:(NSButton *)sender {
    DockNote *note = _notes[sender.tag];
    _selected = note==_selected ? nil : note;
    [self rebuildNotes];
}
- (void)noteAction:(NSButton *)sender {
    DockNote *note = _selected;
    if (!note) return;
    if (!sender.tag) { copyText(note.text,_pasteboard,_haptics); return; }
    _selected = nil;
    if (sender.tag==2) [_notes removeObject:note];
    [self rebuildNotes];
    if (sender.tag==1) [self switchTo:note.thread message:note.index];
}
- (void)rebuildNotes {
    _strip.subviews = @[];
    _strip.toolTip = _notes.count+_savedNotes.count==3 ? @"已钉满 3 条，请先取消一条" : nil;
    for (DockNote *note in _notes) {
        NSButton *b = button(_strip,self,@selector(openNote:),@"展开便签");
        b.tag = _strip.subviews.count-1;
        b.title = [@"  " stringByAppendingString:[note.text componentsSeparatedByString:@"\n"].firstObject];
        b.lineBreakMode = NSLineBreakByTruncatingTail;
        b.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightMedium];
        b.contentTintColor = lilac(_light);
        symbol(b,@"pin.fill",10);
        b.imagePosition = NSImageLeft;
        glass(b,11,lilac(_light,note==_selected ? .21 : .09),lilac(_light,.22));
    }
    if (!_selected) _noteText.stringValue = @"";
    if (_selected) {
        glass(_detail,12,lilac(_light,.08),lilac(_light,.2));
        _noteText.textColor = ink(_light);
        _noteText.stringValue = _selected.text;
        [_noteText scrollPoint:NSZeroPoint];
    }
    [self arrange:NO];
}
- (CGFloat)arrangeNotes:(CGFloat)w top:(CGFloat)top {
    _strip.hidden = !_notes.count;
    _detail.hidden = _strip.hidden || !_selected;
    if (_strip.hidden) return top;
    CGFloat span = (w-2)/_notes.count;
    _strip.frame = NSMakeRect(0,top,w,24);
    for (NSButton *b in _strip.subviews) b.frame = NSMakeRect(1+b.tag*span,0,span-4,23);
    top += 29;
    if (_detail.hidden) return top;
    CGFloat width = MAX(1,w-103);
    CGFloat height = MAX(20.,measure(_noteText,width));
    CGFloat visible = MIN(78.,height);
    _detail.frame = NSMakeRect(1,top,w-6,visible+14);
    _noteScroll.frame = NSMakeRect(10,7,width,visible);
    _noteText.frame = NSMakeRect(0,0,width,height);
    for (NSButton *b in _detail.subviews) if ([b isKindOfClass:NSButton.class]) {
        b.frame = NSMakeRect(w-86+b.tag*24,6,23,22);
        b.contentTintColor = lilac(_light);
    }
    return top+visible+20;
}

- (void)arrangeWave:(CGFloat)w {
    _wave.frame = NSMakeRect(6,2,w-52,61);
    _transcript.frame = NSMakeRect(8,4,w-68,20);
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    _ribbon.frame = NSMakeRect(12,25,w-76,32);
    CGMutablePathRef path = CGPathCreateMutable();
    for (int i=0;i<53;++i) {
        CGFloat x = i/52.;
        CGFloat h = 3+sin(M_PI*x)*(6+18*pow(sin(i*.43+_transcript.stringValue.length*.27),2));
        CGPathAddRoundedRect(path,nil,CGRectMake(1+x*(w-81),16-h/2,3,h),1.5,1.5);
    }
    CAShapeLayer *mask = [CAShapeLayer layer];
    mask.frame = _ribbon.bounds;
    mask.path = path;
    CGPathRelease(path);
    _ribbon.mask = mask;
    _ribbon.shadowColor = NSColor.systemBlueColor.CGColor;
    _ribbon.shadowRadius = 6;
    _ribbon.shadowOpacity = .6;
    [CATransaction commit];
}
- (NSString *)voiceLabel {
    return [_voiceService respondsToSelector:@selector(finish)] ? @"语音输入  ⌥V" : @"语音预览  ⌥V";
}

- (void)voiceAppearance {
    _wave.hidden = !_listening;
    _input.hidden = _send.hidden = _temporary.hidden = _listening;
    _placeholder.hidden = _listening || _entry.string.length;
    symbol(_mic,_listening ? @"checkmark.circle.fill" : @"mic",_listening ? 21 : 14);
    _mic.toolTip = _mic.accessibilityLabel = _listening ? @"完成口述  ↩" : self.voiceLabel;
    [_ribbon removeAllAnimations];
    if (!_reducedMotion) {
        CATransition *fade = [CATransition animation];
        fade.duration = .21;
        [_composer.layer addAnimation:fade forKey:@"voice"];
        if (_listening) {
            CABasicAnimation *glow = [CABasicAnimation animationWithKeyPath:@"locations"];
            glow.fromValue = @[@(-.55),@0,@.55];
            glow.toValue = @[@.45,@1,@1.55];
            glow.duration = 1.8;
            glow.autoreverses = YES;
            glow.repeatCount = HUGE_VALF;
            [_ribbon addAnimation:glow forKey:@"glow"];
        }
    }
    [self arrange:NO];
}
- (void)interruptAudio {
    id<DockChatService> owner = _mainService ?: _service;
    if ([owner respondsToSelector:@selector(interruptAudio)]) [owner interruptAudio];
    _voiceNotice = nil;
    [self showStatus:_lastState];
}

- (void)toggleVoice:(id)sender {
    if (_listening) { [self finishVoice:YES]; return; }
    if (_entry.hasMarkedText || _browsing) return;
    [self interruptAudio];
    _restoreCommands = !_commands.hidden;
    _commands.hidden = YES;
    _listening = YES;
    _transcript.stringValue = @"";
    [self.window makeFirstResponder:nil];
    [self voiceAppearance];
    if (_feedback) _feedback(DockListening);
    NSUInteger token = ++_voiceToken;
    __weak DockChatView *weak = self;
    if ([_voiceService respondsToSelector:@selector(setCompletion:)]) {
        _voiceService.completion = ^(NSString *notice) {
            DockChatView *chat = weak;
            if (!chat || chat->_voiceToken != token || !chat.listening) return;
            [chat endVoice:!notice];
            chat->_voiceNotice = notice;
            [chat showStatus:chat->_lastState];
        };
    }
    [_voiceService start:^(NSString *text) {
        DockChatView *chat = weak;
        if (!chat || chat->_voiceToken!=token || !chat.listening) return;
        chat->_transcript.stringValue = text;
        [chat arrangeWave:NSWidth(chat.bounds)];
    }];
}
- (void)finishVoice:(BOOL)commit {
    if (commit && [_voiceService respondsToSelector:@selector(finish)]) {
        _voiceNotice = @"正在识别…";
        [self showStatus:_lastState];
        [_voiceService finish];
        return;
    }
    [self endVoice:commit];
}

- (void)endVoice:(BOOL)commit {
    _voiceNotice = nil;
    _listening = NO;
    ++_voiceToken;
    [_voiceService stop];
    if (commit && _transcript.stringValue.length) {
        NSString *base = _restoreCommands ? (_beforeCommand ?: @"") : _entry.string;
        [_entry.undoManager removeAllActionsWithTarget:_entry];
        _entry.string = [base stringByAppendingString:_transcript.stringValue];
        _entry.selectedRange = NSMakeRange(_entry.string.length,0);
        _beforeCommand = nil;
        [_service saveDraft:_entry.string];
    } else if (_restoreCommands && !_browsing) _commands.hidden = NO;
    _transcript.stringValue = @"";
    [self voiceAppearance];
    [self resizeContent];
    [self.window makeFirstResponder:_entry];
    if (_feedback) _feedback(_stream ? DockThinking : DockQuiet);
}

- (BOOL)handleShortcut:(NSString *)key repeated:(BOOL)repeated {
    if (repeated) return [@[@"1",@"2",@"f",@"n",@"."] containsObject:key];
    if ([key isEqual:@"."]) {
        [self stop];
    } else if ([key isEqual:@"n"]) {
        [self newThread:nil];
    } else if ([key isEqual:@"1"]) {
        if (_listening) [self finishVoice:NO];
        [self selectTab:_dialogue];
        if (_choosing) [self toggleDrawer:nil];
        [self.window makeFirstResponder:_entry];
    } else if ([key isEqual:@"2"] || [key isEqual:@"f"]) {
        // Never expose the main archive from a temporary conversation.
        if (_ephemeral) return YES;
        if (!_blade && _toggleBlade) _toggleBlade();
        if (_blade) {
            [self selectTab:_memories];
            [self.window makeFirstResponder:_search];
            if ([key isEqual:@"f"]) [_search selectText:nil];
        }
    } else return NO;
    return YES;
}

- (BOOL)handleCommandKey:(unsigned short)code {
    if (_listening) {
        if (code==53 || code==36 || code==76) [self finishVoice:code!=53];
        return YES;
    }
    if (_entry.hasMarkedText || _browsing) return NO;
    return [_commands handle:code];
}

- (void)updateCommands {
    NSString *text = _entry.string;
    if (![text hasPrefix:@"/"] || _entry.hasMarkedText || _browsing) {
        _commands.hidden = YES;
        return;
    }
    [_commands filter:[[text substringFromIndex:1] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet]
              reduced:_reducedMotion];
    [self arrange:NO];
}

- (void)execute:(NSString *)command {
    if (_entry.hasMarkedText) return;
    _commands.hidden = YES;
    [_entry.undoManager removeAllActionsWithTarget:_entry];
    _entry.string = _beforeCommand ?: @"";
    _beforeCommand = nil;
    _placeholder.hidden = _entry.string.length > 0;
    [_service saveDraft:_entry.string];
    if ([command isEqual:@"/语音"]) [self toggleVoice:nil];
    else if ([command isEqual:@"/临时"]) [self toggleTemporary:nil];
    else if ([command isEqual:@"/清空"]) {
        _entry.string = @"";
        [_service saveDraft:@""];
        _placeholder.hidden = NO;
        [_drafts removeObjectForKey:_threadID];
        [self reloadTray];
    } else if ([command isEqual:@"/代码"]) {
        [self stop];
        [self beginReply:command items:@[]];
        [_service saveDraft:_entry.string];
    } else if ([command isEqual:@"/记忆"]) {
        if (_ephemeral) {
            if (!_entry.string.length) {
                _entry.string = @"刚才聊到了什么？";
                _placeholder.hidden = YES;
                [_service saveDraft:_entry.string];
            }
        } else {
            if (!_blade && _toggleBlade) _toggleBlade();
            if (_blade) [self selectTab:_memories];
        }
    } else if (_command) _command(command);
    [self resizeContent];
    if (!_browsing && !_listening) [self.window makeFirstResponder:_entry];
}

- (void)toggleTemporary:(id)sender {
    if (_entry.hasMarkedText) return;
    [self stop];
    [_service saveDraft:_entry.string];
    [self closeArchive];
    if (_ephemeral) {
        [_drafts removeObjectForKey:_threadID];
        _notes = _savedNotes;
        _savedNotes = nil;
        _service = _mainService;
        _mainService = nil;
    } else {
        _savedNotes = _notes;
        _notes = [NSMutableArray array];
        _mainService = _service;
        _service = [DockRuntimeServices isolatedTemporaryChat];
    }
    _ephemeral = !_ephemeral;
    _selected = nil;
    [self rebuildNotes];
    [self loadThread:_service.currentConversation message:NSNotFound];
    [self showStatus:_lastState];
    if (_modeChanged) _modeChanged(_ephemeral);
    if (!_reducedMotion) {
        CATransition *fade = [CATransition animation];
        fade.duration = .19;
        [_flow.layer addAnimation:fade forKey:@"mode"];
    }
}

- (void)textDidChange:(NSNotification *)notification {
    if (![_entry.string hasPrefix:@"/"]) _beforeCommand = nil;
    else if (!_beforeCommand) _beforeCommand = _service.currentConversation.draft;
    [self updateCommands];
    _placeholder.hidden = _entry.string.length > 0;
    [_service saveDraft:_entry.string];
    if (_feedback && !_stream) _feedback(DockTyping);
    [self resizeContent];
}

- (void)resizeContent {
    [_animation invalidate];
    _animation = nil;
    [_entry.layoutManager ensureLayoutForTextContainer:_entry.textContainer];
    NSRect used = [_entry.layoutManager usedRectForTextContainer:_entry.textContainer];
    CGFloat line = ceil([_entry.layoutManager defaultLineHeightForFont:_entry.font]);
    CGFloat bottom = MAX(NSMaxY(used), NSMaxY(_entry.layoutManager.extraLineFragmentRect));
    CGFloat target = std::clamp(ceil(bottom), 20., line * 4);
    CGFloat start = _inputHeight;
    BOOL resizing = NO;
    for (DockRow *row in _stack.subviews)
        if (row.reveal != (row.opened ? 1 : 0)) resizing = YES;
    if (!resizing && target == start) {
        [self arrange:NO];
        return;
    }
    __weak DockChatView *weak = self;
    CFTimeInterval began = CACurrentMediaTime();
    void (^step)(CGFloat) = ^(CGFloat t) {
        DockChatView *view = weak;
        if (!view) return;
        view->_inputHeight = round(start + (target-start)*t);
        for (DockRow *row in view->_stack.subviews) {
            row.reveal += ((row.opened ? 1 : 0) - row.reveal) * t;
        }
        [view arrange:NO];
    };
    if (_reducedMotion || self.hidden) { step(1); return; }
    _animation = [NSTimer scheduledTimerWithTimeInterval:1./60 repeats:YES block:^(NSTimer *timer) {
        CGFloat t = MIN(1.,(CACurrentMediaTime()-began)/.2);
        step(1 - pow(1-t,3));
        if (t >= 1 || !weak) [timer invalidate];
    }];
}

- (void)setReducedMotion:(BOOL)reduced {
    _reducedMotion = reduced;
    if (_listening) [self voiceAppearance];
    if (reduced) {
        [_animation invalidate];
        [self resizeContent];
        [_send.layer removeAllAnimations];
    }
    [self refreshStream];
}

- (void)refreshStream {
    if (!_reducedMotion && !self.hidden) {
        CATransition *fade = [CATransition animation];
        fade.duration = .16;
        [_send.layer addAnimation:fade forKey:@"icon"];
    }
    _send.toolTip = _stream ? @"停止" : @"发送";
    _send.accessibilityLabel = _send.toolTip;
    symbol(_send, _stream ? @"stop.fill" : @"arrow.up", 15);
    _spark.hidden = !_stream;
    [_spark.layer removeAllAnimations];
    [_star.layer removeAnimationForKey:@"pulse"];
    if (_stream && !_reducedMotion) {
        CABasicAnimation *pulse = [CABasicAnimation animationWithKeyPath:@"opacity"];
        pulse.fromValue = @.32;
        pulse.toValue = @1;
        pulse.duration = .68;
        pulse.autoreverses = YES;
        pulse.repeatCount = HUGE_VALF;
        pulse.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseInEaseOut];
        [_spark.layer addAnimation:pulse forKey:@"pulse"];
        [_star.layer addAnimation:pulse forKey:@"pulse"];
    }
    if (_stream && _feedback) _feedback(DockThinking);
}

- (BOOL)browsing { return _browsing && !_ephemeral; }
- (NSString *)memoryQuery { return _search.stringValue; }
- (void)refreshArchive { if (self.browsing) [self populateArchive]; }
- (void)refreshConversation {
    if (!_ephemeral && !_stream) {
        _openCards = nil;
        [self loadThread:_service.currentConversation message:NSNotFound];
    }
}

- (void)revokeAccess {
    [self stop];
    _browsing = _choosing = NO;
    _search.stringValue = @"";
    _entry.string = @"";
    [_entry.undoManager removeAllActionsWithTarget:_entry];
    [_drafts removeAllObjects];
    [self reloadTray];
    _savedTopic = nil;
    _sky.preview = nil;
    _sky.jump = nil;
    _sky.selectTopic = nil;
    _sky = nil;
    _preview = nil;
    _empty = nil;
    _timeline.subviews = @[];
    _threads.subviews = @[];
    _commands.rows.subviews = @[];
    _openCards = nil;
    _beforeCommand = nil;
    _stack.subviews = @[];
    [_notes removeAllObjects];
    [_savedNotes removeAllObjects];
    _selected = nil;
    [self rebuildNotes];
}

- (void)stop {
    [self interruptAudio];
    if (_listening) [self finishVoice:NO];
    _commands.hidden = YES;
    if (_feedback) _feedback(DockQuiet);
    if (_animation.valid) {
        BOOL reduced = _reducedMotion;
        _reducedMotion = YES;
        [self resizeContent];
        _reducedMotion = reduced;
    }
    _animation = nil;
    [_send.layer removeAllAnimations];
    if (!_stream) return;
    ++_generation;
    [_stream cancel];
    _stream = nil;
    DockRow *row = (DockRow *)_stack.subviews.lastObject;
    if (!row.message.text.length) [row removeFromSuperview];
    [self refreshStream];
    [_send.layer removeAllAnimations];
    [self arrange:NO];
}

- (void)sendOrStop:(id)sender {
    if (_stream) [self stop];
    else if (![self handleCommandKey:36]) [self submit];
    [self.window makeFirstResponder:_entry];
}

- (NSArray<DockAttachment *> *)draftAttachments { return _drafts[_threadID] ?: @[]; }

- (void)reloadTray {
    _tray.subviews = @[];
    for (DockAttachment *item in self.draftAttachments)
        [_tray addSubview:[[DockTag alloc] initWithItem:item owner:self index:_tray.subviews.count]];
    symbol(_temporary,_ephemeral ? @"star.fill" : @"star",12);
    _placeholder.stringValue = _ephemeral ? @"临时聊聊，不留记忆..." : _tray.subviews.count == DockMaxAttachments ? @"已放满 3 个附件，回车发送" :
        _tray.subviews.count ? @"说点什么，或直接回车发送…" : @"回应栖光…";
}

- (BOOL)attach:(NSArray<DockAttachment *> *)items {
    if (!items.count || ![_service respondsToSelector:@selector(replyTo:attachments:update:)]) return NO;
    [self closeArchive];
    _browsing = _choosing = NO;
    NSArray *current = self.draftAttachments;
    NSUInteger n = MIN(items.count,DockMaxAttachments-current.count);
    _drafts[_threadID] = [current arrayByAddingObjectsFromArray:[items subarrayWithRange:NSMakeRange(0,n)]];
    [self reloadTray];
    [self arrange:YES];
    return n > 0;
}

- (void)removeAttachment:(NSButton *)sender {
    NSMutableArray *items = [self.draftAttachments mutableCopy];
    if ((NSUInteger)sender.tag >= items.count) return;
    [items removeObjectAtIndex:sender.tag];
    _drafts[_threadID] = items.count ? [items copy] : nil;
    [self reloadTray];
    [self arrange:NO];
}

- (void)submit {
    if ([self handleCommandKey:36] || _stream || _entry.hasMarkedText) return;
    NSString *text = [_entry.string stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    NSArray *items = self.draftAttachments;
    if (!text.length && !items.count) return;
    if ([_service respondsToSelector:@selector(canSubmit)] && ![_service canSubmit]) {
        NSBeep();
        return;
    }
    [_drafts removeObjectForKey:_threadID];
    [self reloadTray];
    _beforeCommand = nil;
    _entry.string = @"";
    [_entry.undoManager removeAllActionsWithTarget:_entry];
    _placeholder.hidden = NO;
    [self resizeContent];
    [self beginReply:text items:items];
}

- (void)beginReply:(NSString *)text items:(NSArray *)items {
    [self interruptAudio];
    [self append:[[DockMessage alloc] initWithText:text fromUser:YES memory:nil attachments:items]];
    DockRow *row = [self append:[[DockMessage alloc] initWithText:@"" fromUser:NO memory:nil]];
    NSUInteger generation = ++_generation;
    __weak DockChatView *weak = self;
    void (^update)(DockMessage *, BOOL) = ^(DockMessage *message, BOOL final) {
        DockChatView *view = weak;
        if (!view || generation != view->_generation || !view.streaming) return;
        row.message = message;
        if (final) {
            view->_stream = nil;
            [view refreshStream];
            if (view.feedback) view.feedback(message.memory ? DockRemembered : DockReplied);
        }
        [view arrange:NO];
    };
    _stream = items.count ? [_service replyTo:text attachments:items update:update] : [_service replyTo:text update:update];
    [self refreshStream];
    [self arrange:YES];
}
@end
