#include <initializer_list>
#import "DockWhisperPanel.h"
#import "PerchGeometry.h"
#import <QuartzCore/QuartzCore.h>

namespace {
NSFont *pillFont() { return [NSFont systemFontOfSize:14 weight:NSFontWeightMedium]; }

NSBezierPath *pillOutline(NSRect bounds) {
    return [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(bounds,1,1) xRadius:27 yRadius:27];
}
NSRect closeBox(NSRect bounds) { return NSMakeRect(NSMaxX(bounds)-34,NSMaxY(bounds)-33,24,24); }
NSColor *tone(unsigned rgb, CGFloat a = 1) {
    return [NSColor colorWithSRGBRed:(rgb>>16)/255. green:((rgb>>8)&255)/255. blue:(rgb&255)/255. alpha:a];
}
}

@interface DockPillInk : NSView
@end
@implementation DockPillInk
- (BOOL)isAccessibilityElement { return YES; }
- (NSAccessibilityRole)accessibilityRole { return NSAccessibilityButtonRole; }
- (NSString *)accessibilityLabel {
    return [@"轻语，点击展开对话，" stringByAppendingString:((DockWhisperPanel *)self.window).text ?: @""];
}
- (BOOL)accessibilityPerformPress {
    DockWhisperPanel *panel = (DockWhisperPanel *)self.window;
    if (!panel.choose) return NO;
    panel.choose(NO);
    return YES;
}
- (void)drawRect:(NSRect)dirty { [(DockWhisperPanel *)self.window drawPill]; }
@end

@implementation DockWhisperPanel {
    NSVisualEffectView *_glass;
    DockPillInk *_ink;
    BOOL _down, _closing;
}
+ (NSRect)frameForText:(NSString *)text safe:(NSRect)safe perch:(NSRect)panel side:(PerchDockSide)side {
    NSRect compact = perch::pillFrame(safe,panel,side,56);
    BOOL wraps = [text sizeWithAttributes:@{NSFontAttributeName:pillFont()}].width > NSWidth(compact)-72 ||
        [text rangeOfCharacterFromSet:NSCharacterSet.newlineCharacterSet].location != NSNotFound;
    return wraps ? perch::pillFrame(safe,panel,side) : compact;
}

- (instancetype)init {
    if (!(self = [super initWithContentRect:NSMakeRect(0,0,266,76)
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO])) return nil;
    self.backgroundColor = NSColor.clearColor;
    self.opaque = self.hasShadow = self.hidesOnDeactivate = self.releasedWhenClosed = NO;
    self.level = NSFloatingWindowLevel;
    self.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.acceptsMouseMovedEvents = self.ignoresMouseEvents = YES;
    _glass = [[NSVisualEffectView alloc] initWithFrame:NSInsetRect(self.contentView.bounds,1,1)];
    _glass.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    _glass.state = NSVisualEffectStateActive;
    _glass.wantsLayer = YES;
    _glass.layer.cornerRadius = 27;
    _glass.layer.masksToBounds = YES;
    _ink = [[DockPillInk alloc] initWithFrame:self.contentView.bounds];
    for (NSView *v in @[_glass,_ink]) {
        v.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        [self.contentView addSubview:v];
    }
    self.mode = PerchDark;
    return self;
}

- (BOOL)canBecomeKeyWindow { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }

- (void)setMode:(PerchAppearance)mode {
    _mode = mode;
    _glass.appearance = mode == PerchFollowSystem ? nil : [NSAppearance appearanceNamed:
        mode == PerchLight ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
    _glass.material = NSVisualEffectMaterialPopover;
    _ink.needsDisplay = YES;
}

- (void)setHovered:(BOOL)value {
    if (_hovered == value) return;
    _hovered = value;
    _ink.needsDisplay = YES;
}

- (BOOL)trackScreenPoint:(NSPoint)point {
    BOOL hit = NSPointInRect(point,self.frame) &&
        [pillOutline(_ink.bounds) containsPoint:[self convertPointFromScreen:point]];
    if (self.ignoresMouseEvents == hit) self.ignoresMouseEvents = !hit;
    self.hovered = hit;
    return hit;
}

- (void)sendEvent:(NSEvent *)event {
    NSPoint p = event.locationInWindow;
    BOOL hit = [pillOutline(_ink.bounds) containsPoint:p];
    BOOL close = _hovered && NSPointInRect(p,closeBox(_ink.bounds));
    switch (event.type) {
        case NSEventTypeRightMouseDown:
            if (hit && _contextMenu) _contextMenu(event);
            break;
        case NSEventTypeLeftMouseDown:
            _down = hit;
            _closing = close;
            break;
        case NSEventTypeLeftMouseUp:
            if (_down && hit && close == _closing && _choose) _choose(close);
            _down = NO;
            break;
        default: [super sendEvent:event];
    }
}

// Also used by the offline renderer, with only the system blur replaced.
- (void)drawPill {
    BOOL light = [[_glass.effectiveAppearance bestMatchFromAppearancesWithNames:
        @[NSAppearanceNameAqua,NSAppearanceNameDarkAqua]] isEqual:NSAppearanceNameAqua];
    NSRect b = _ink.bounds;
    NSBezierPath *rim = pillOutline(b);
    NSGradient *mist = [[NSGradient alloc] initWithStartingColor:light ? tone(0xfffaff,.81) : tone(0x383558,.88)
        endingColor:light ? tone(0xe6e7fb,.72) : tone(0x171c33,.9)];
    [mist drawInBezierPath:rim angle:-35];
    rim.lineWidth = .85;
    [(light ? tone(0x73698f,.64) : tone(0xd4ccff,.82)) setStroke];
    [rim stroke];
    NSBezierPath *shine = pillOutline(NSInsetRect(b,1,1));
    shine.lineWidth = .75;
    [tone(0xffffff,light ? .95 : .21) setStroke];
    [shine stroke];

    NSColor *accent = light ? tone(0x7661ad) : tone(0xffdf9e);
    NSShadow *glow = [NSShadow new];
    glow.shadowColor = [accent colorWithAlphaComponent:.45];
    glow.shadowBlurRadius = 6;
    glow.shadowOffset = NSZeroSize;
    // Both layouts share the first baseline. The second line grows downwards.
    CGFloat top = NSHeight(b)-10;
    [@"✦" drawAtPoint:{15,top-23} withAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:20],
        NSForegroundColorAttributeName:accent, NSShadowAttributeName:glow}];
    [accent setFill];
    [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(31,top-3,2.6,2.6)] fill];
    [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(15,top-22,1.7,1.7)] fill];

    NSDictionary *style = @{NSFontAttributeName:pillFont(),
        NSForegroundColorAttributeName:light ? tone(0x282445) : tone(0xfcf9ff)};
    CGFloat w = NSWidth(b)-72;
    CGFloat h = NSHeight(b)-35;
    [_text drawWithRect:NSMakeRect(39,top-h,w,h)
        options:NSStringDrawingUsesLineFragmentOrigin | NSStringDrawingTruncatesLastVisibleLine
        attributes:style context:nil];
    _drawnText = [_text copy];
    NSColor *hint = light ? tone(0x655887) : tone(0xd4cafa);
    [@"聊聊  ›" drawAtPoint:{NSWidth(b)-60,7} withAttributes:@{
        NSFontAttributeName:[NSFont systemFontOfSize:11], NSForegroundColorAttributeName:hint}];
    if (_hovered) {
        NSRect r = closeBox(b);
        [hint setStroke];
        NSBezierPath *x = [NSBezierPath bezierPath];
        x.lineWidth = 1.2;
        x.lineCapStyle = NSLineCapStyleRound;
        for (int d : {-4,4}) {
            [x moveToPoint:{NSMidX(r)-4,NSMidY(r)-d}];
            [x lineToPoint:{NSMidX(r)+4,NSMidY(r)+d}];
        }
        [x stroke];
    }
}
@end
