#import "DockMarkdown.h"
#import <QuartzCore/QuartzCore.h>

namespace {
NSColor *tone(BOOL light, unsigned day, unsigned night, CGFloat alpha = 1) {
    unsigned c = light ? day : night;
    return [NSColor colorWithSRGBRed:(c>>16)/255. green:((c>>8)&255)/255. blue:(c&255)/255. alpha:alpha];
}

NSRegularExpression *pattern(NSString *p) {
    return [NSRegularExpression regularExpressionWithPattern:p options:0 error:nil];
}
NSRange all(NSString *s) { return NSMakeRange(0,s.length); }
}

NSAttributedString *DockProse(NSString *source, BOOL light) {
    static NSRegularExpression *list = pattern(@"^(?:[-+*]|[0-9]+[.)]) +");
    static NSRegularExpression *inlineStyle = pattern(@"(`[^`]+`|\\*\\*[^*]+\\*\\*|(?<!\\*)\\*[^*]+\\*(?!\\*))");
    NSMutableAttributedString *out = [NSMutableAttributedString new];
    for (NSString *raw in [source componentsSeparatedByString:@"\n"]) {
        NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
        style.minimumLineHeight = 22;
        style.paragraphSpacing = 3;
        BOOL quote = [raw hasPrefix:@">"];
        NSString *line = quote ? [raw substringFromIndex:[raw hasPrefix:@"> "] ? 2 : 1] : raw;
        NSRange marker = [list rangeOfFirstMatchInString:line options:0 range:all(line)];
        if (quote) style.firstLineHeadIndent = style.headIndent = 12;
        if (marker.length) {
            if (![[NSCharacterSet decimalDigitCharacterSet] characterIsMember:[line characterAtIndex:0]])
                line = [@"•  " stringByAppendingString:[line substringFromIndex:NSMaxRange(marker)]];
            NSUInteger end = [line hasPrefix:@"•"] ? 3 : NSMaxRange(marker);
            style.headIndent = style.firstLineHeadIndent + ceil([[line substringToIndex:end]
                sizeWithAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:15]}].width);
        }
        if (out.length) [out appendAttributedString:[[NSAttributedString alloc] initWithString:@"\n"
            attributes:@{NSParagraphStyleAttributeName:[out attribute:NSParagraphStyleAttributeName
                atIndex:out.length-1 effectiveRange:nil]}]];
        NSMutableAttributedString *row = [[NSMutableAttributedString alloc] initWithString:line attributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:15], NSParagraphStyleAttributeName:style,
            NSForegroundColorAttributeName:quote ? tone(light,0x524873,0xccc6e7) : tone(light,0x24213c,0xfaf9ff),
            @"DockQuote":@(quote)}];
        // Only consume paired delimiters. Incomplete tokens stay selectable as typed.
        for (NSTextCheckingResult *m in [[inlineStyle matchesInString:line options:0 range:all(line)] reverseObjectEnumerator]) {
            NSString *span = [line substringWithRange:m.range];
            BOOL mono = [span hasPrefix:@"`"], bold = [span hasPrefix:@"**"];
            NSUInteger n = bold ? 2 : 1;
            [row deleteCharactersInRange:NSMakeRange(NSMaxRange(m.range)-n,n)];
            [row deleteCharactersInRange:NSMakeRange(m.range.location,n)];
            NSRange r = NSMakeRange(m.range.location,m.range.length-2*n);
            NSFont *font = mono ? [NSFont monospacedSystemFontOfSize:13 weight:NSFontWeightMedium]
                : bold ? [NSFont boldSystemFontOfSize:15] : [NSFont systemFontOfSize:15];
            [row addAttribute:NSFontAttributeName value:font range:r];
            if (mono) {
                [row addAttribute:@"DockInline" value:@YES range:r];
                [row addAttribute:NSForegroundColorAttributeName value:tone(light,0x5334a1,0xe2d8ff) range:r];
            } else if (!bold) [row addAttribute:NSObliquenessAttributeName value:@.19 range:r];
        }
        [out appendAttributedString:row];
    }
    return out;
}

@interface DockReadView : NSTextView
@property(nonatomic) BOOL light;
@end
@implementation DockReadView
- (instancetype)init {
    if (!(self = [super initWithFrame:NSMakeRect(0,0,200,20)])) return nil;
    self.editable = NO;
    self.selectable = YES;
    self.drawsBackground = NO;
    self.textContainer.lineFragmentPadding = 2;
    self.verticallyResizable = self.horizontallyResizable = NO;
    self.textContainer.widthTracksTextView = NO;
    self.textContainer.heightTracksTextView = NO;
    [self unregisterDraggedTypes];
    return self;
}
- (CGFloat)fit:(NSAttributedString *)text width:(CGFloat)w code:(BOOL)code {
    if (![self.textStorage isEqualToAttributedString:text]) [self.textStorage setAttributedString:text];
    self.textContainer.containerSize = NSMakeSize(code ? CGFLOAT_MAX : w,CGFLOAT_MAX);
    [self.layoutManager ensureLayoutForTextContainer:self.textContainer];
    NSSize size = [self.layoutManager usedRectForTextContainer:self.textContainer].size;
    CGFloat h = MAX(20,ceil(size.height)+2);
    self.frame = NSMakeRect(0,0,code ? MAX(w,ceil(size.width)+8) : w,h);
    return h;
}
- (void)drawRect:(NSRect)rect {
    for (NSString *key in @[@"DockInline",@"DockQuote"]) {
        BOOL quote = [key isEqual:@"DockQuote"];
        [self.textStorage enumerateAttribute:key inRange:all(self.string) options:0
            usingBlock:^(id flag, NSRange range, BOOL *) {
            if (![flag boolValue]) return;
            NSLayoutManager *layout = self.layoutManager;
            NSRange glyphs = [layout glyphRangeForCharacterRange:range actualCharacterRange:nullptr];
            [layout enumerateEnclosingRectsForGlyphRange:glyphs withinSelectedGlyphRange:NSMakeRange(NSNotFound,0)
                inTextContainer:self.textContainer usingBlock:^(NSRect box, BOOL *) {
                if (quote) { box.origin.x = 2; box.size.width = 2; }
                else box = NSInsetRect(box,-2,1);
                [tone(self.light,0x6845b0,0xbda9ff,quote ? .86 : .16) setFill];
                [[NSBezierPath bezierPathWithRoundedRect:box xRadius:4 yRadius:4] fill];
            }];
        }];
    }
    [super drawRect:rect];
}
@end

static NSAttributedString *highlight(NSString *code, BOOL light) {
    static NSRegularExpression *tokens = pattern(@"(//[^\\n]*|#[^\\n]*)|(\"(?:\\\\.|[^\"\\n])*\"|'[^'\\n]*')|\\b(let|var|func|return|if|else|in|for|def|import|print|class|struct|true|false|None|async|await)\\b");
    NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
    style.minimumLineHeight = 19;
    NSMutableAttributedString *out = [[NSMutableAttributedString alloc] initWithString:code attributes:@{
        NSFontAttributeName:[NSFont monospacedSystemFontOfSize:12.5 weight:NSFontWeightRegular],
        NSParagraphStyleAttributeName:style,NSForegroundColorAttributeName:tone(light,0x22203e,0xf3f4ff)}];
    for (NSTextCheckingResult *m in [tokens matchesInString:code options:0 range:all(code)]) {
        NSColor *ink = [m rangeAtIndex:1].length ? tone(light,0x53627d,0xb5c0dd)
            : [m rangeAtIndex:2].length ? tone(light,0x086257,0x8be7cf) : tone(light,0x763397,0xe2b2ff);
        [out addAttribute:NSForegroundColorAttributeName value:ink range:m.range];
    }
    return out;
}

@interface DockCodeCard : NSVisualEffectView
@end
@implementation DockCodeCard {
    NSScrollView *_scroll;
    DockReadView *_body;
    NSTextField *_language;
    NSButton *_copy;
    NSTimer *_reset;
}
- (BOOL)isFlipped { return YES; }
- (instancetype)init {
    if (!(self = [super init])) return nil;
    self.material = NSVisualEffectMaterialPopover;
    self.state = NSVisualEffectStateActive;
    self.blendingMode = NSVisualEffectBlendingModeWithinWindow;
    self.wantsLayer = YES;
    self.layer.cornerRadius = 14;
    self.layer.masksToBounds = YES;
    self.layer.borderWidth = .8;
    _language = [NSTextField labelWithString:@""];
    _language.font = [NSFont monospacedSystemFontOfSize:11 weight:NSFontWeightSemibold];
    [self addSubview:_language];
    _copy = [NSButton buttonWithTitle:@"" target:self action:@selector(copyBlock:)];
    _copy.bordered = NO;
    _copy.accessibilityElement = YES;
    _copy.accessibilityRole = NSAccessibilityButtonRole;
    _copy.font = [NSFont systemFontOfSize:11];
    _copy.toolTip = _copy.accessibilityLabel = @"复制代码";
    [self feedback:NO];
    [self addSubview:_copy];
    _scroll = [NSScrollView new];
    _scroll.drawsBackground = NO;
    _scroll.hasHorizontalScroller = YES;
    _scroll.scrollerStyle = NSScrollerStyleOverlay;
    _scroll.autohidesScrollers = YES;
    _scroll.documentView = _body = [DockReadView new];
    [self addSubview:_scroll];
    return self;
}
- (void)feedback:(BOOL)success {
    _copy.image = [NSImage imageWithSystemSymbolName:success ? @"checkmark" : @"doc.on.doc" accessibilityDescription:nil];
    _copy.title = success ? @" 已复制" : @"";
    _copy.imagePosition = success ? NSImageLeft : NSImageOnly;
}
- (void)copyBlock:(id)sender {
    DockMarkdown *owner = (DockMarkdown *)self.superview;
    NSPasteboard *board = owner.pasteboard ?: NSPasteboard.generalPasteboard;
    [board clearContents];
    if (![board setString:_body.string forType:NSPasteboardTypeString]) return;
    [owner.haptics play:NSHapticFeedbackPatternGeneric];
    [self feedback:YES];
    [_reset invalidate];
    __weak DockCodeCard *weak = self;
    _reset = [NSTimer scheduledTimerWithTimeInterval:1.5 repeats:NO block:^(NSTimer *) { [weak feedback:NO]; }];
}
- (void)dealloc { [_reset invalidate]; }
- (CGFloat)apply:(NSString *)code language:(NSString *)language width:(CGFloat)w light:(BOOL)light {
    self.layer.backgroundColor = tone(light,0xf6f6ff,0x101428,.89).CGColor;
    self.layer.borderColor = tone(light,0x7053b7,0xcab4ff,.29).CGColor;
    _language.stringValue = language.length ? language : @"code";
    _language.textColor = _copy.contentTintColor = tone(light,0x503893,0xd2c2ff);
    _language.frame = NSMakeRect(13,8,MAX(1,w-98),18);
    _copy.frame = NSMakeRect(w-76,3,71,26);
    CGFloat h = [_body fit:highlight(code,light) width:w-22 code:YES];
    _scroll.frame = NSMakeRect(11,32,w-22,h+6);
    return h+44;
}
@end

@implementation DockMarkdown {
    NSString *_source;
    CGFloat _width;
    BOOL _light;
}
- (BOOL)isFlipped { return YES; }
- (CGFloat)arrange:(NSString *)source width:(CGFloat)width light:(BOOL)light {
    if (width==_width && light==_light && [_source isEqual:source]) return NSHeight(self.frame);
    _source = [source copy];
    _width = width;
    _light = light;
    NSUInteger index = 0;
    CGFloat y = 0;
    auto emit = [&](NSArray *lines, NSString *language) {
        if (!lines.count && !language) return;
        NSString *text = [lines componentsJoinedByString:@"\n"];
        Class type = language ? DockCodeCard.class : DockReadView.class;
        NSView *block = index < self.subviews.count ? self.subviews[index] : nil;
        if (![block isKindOfClass:type]) {
            while (self.subviews.count>index) [self.subviews.lastObject removeFromSuperview];
            block = [type new];
            [self addSubview:block];
        }
        CGFloat height;
        if (language) height = [(DockCodeCard *)block apply:text language:language width:width light:light];
        else {
            DockReadView *body = (DockReadView *)block;
            body.light = light;
            height = [body fit:DockProse(text,light) width:width code:NO];
        }
        block.frame = NSMakeRect(0,y,width,height);
        y += height+8;
        ++index;
    };
    NSMutableArray *lines = [NSMutableArray array];
    NSString *language = nil;
    for (NSString *line in [source componentsSeparatedByString:@"\n"]) {
        if ([line hasPrefix:@"```"] && (!language || [line isEqual:@"```"])) {
            emit(lines,language);
            [lines removeAllObjects];
            language = language ? nil : [[line substringFromIndex:3] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet];
        } else [lines addObject:line];
    }
    emit(lines,language);
    while (self.subviews.count>index) [self.subviews.lastObject removeFromSuperview];
    return MAX(0,y-8);
}
@end
