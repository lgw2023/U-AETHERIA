#import "DockConstellation.h"
#import <QuartzCore/QuartzCore.h>

@interface DockStarElement : NSAccessibilityElement
@property(nonatomic, weak) DockConstellation *sky;
@property(nonatomic) DockMemoryLink *link;
@end

@implementation DockStarElement
- (BOOL)accessibilityPerformPress {
    DockConstellation *sky = self.sky;
    if (!sky.jump || sky.hiddenOrHasHiddenAncestor) return NO;
    sky.jump(_link);
    return YES;
}
@end

@implementation DockConstellation {
    NSArray<DockStarElement *> *_stars;
    NSMutableArray<DockMemoryLink *> *_links;
    NSMutableArray<NSString *> *_labels;
    NSInteger _hover;
    NSArray<NSString *> *_topics;
    NSMutableIndexSet *_starts;
    NSButton *_clear;
    BOOL _dense, _filtering;
    CGFloat _header, _rowHeight;
    NSInteger _columns;
}
- (BOOL)isAccessibilityElement { return YES; }
- (NSAccessibilityRole)accessibilityRole { return NSAccessibilityGroupRole; }
- (NSString *)accessibilityLabel { return @"记忆星象"; }
- (NSArray *)accessibilityChildren {
    return [self.subviews arrayByAddingObjectsFromArray:_stars ?: @[]];
}
- (BOOL)isFlipped { return YES; }

- (NSButton *)chip:(NSString *)title key:(NSString *)key {
    NSButton *b = [NSButton buttonWithTitle:title target:self action:@selector(choose:)];
    b.identifier = key;
    b.bordered = NO;
    b.accessibilityElement = YES;
    b.accessibilityRole = NSAccessibilityButtonRole;
    b.wantsLayer = YES;
    b.layer.cornerRadius = 11;
    b.font = [NSFont systemFontOfSize:11 weight:NSFontWeightMedium];
    b.lineBreakMode = NSLineBreakByTruncatingTail;
    b.toolTip = b.accessibilityLabel = title;
    [self addSubview:b];
    return b;
}
- (void)choose:(NSButton *)button {
    if (_selectTopic) _selectTopic(button.identifier, button == _clear);
}
- (void)load:(id<DockChatService>)service query:(NSString *)query {
    self.subviews = @[];
    _clear = nil;
    NSMutableOrderedSet *ids = [NSMutableOrderedSet orderedSet];
    NSMutableDictionary *titles = [NSMutableDictionary dictionary];
    for (DockConversation *thread in service.conversations) titles[thread.identifier] = thread.title;
    NSArray *all = [service memoriesMatching:@""];
    for (DockMemoryLink *link in all) [ids addObject:link.conversationID];
    _topics = ids.array;
    if (_topic && ![ids containsObject:_topic]) _topic = nil;
    if (all.count) {
        [self chip:@"全部" key:nil];
        for (NSString *key in ids) [self chip:titles[key] ?: @"会话" key:key];
    }
    _dense = all.count > 8;
    _filtering = [query stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet].length > 0;
    NSMutableDictionary<NSString *,NSMutableIndexSet *> *filtered = [NSMutableDictionary dictionary];
    for (DockMemoryLink *link in [service memoriesMatching:query]) {
        if (!filtered[link.conversationID]) filtered[link.conversationID] = [NSMutableIndexSet indexSet];
        [filtered[link.conversationID] addIndex:link.messageIndex];
    }
    NSMutableIndexSet *hits = [NSMutableIndexSet indexSet];
    _starts = [NSMutableIndexSet indexSet];
    _links = [NSMutableArray array];
    _labels = [NSMutableArray array];
    for (NSString *key in ids) {
        if (_topic && ![_topic isEqual:key]) continue;
        NSMutableArray<DockMemoryLink *> *group = [NSMutableArray array];
        for (DockMemoryLink *link in all) if ([key isEqual:link.conversationID]) [group addObject:link];
        if (_dense) {
            [_starts addIndex:_links.count];
            for (DockMemoryLink *link in group) {
                if ([filtered[key] containsIndex:link.messageIndex]) [hits addIndex:_links.count];
                [_links addObject:link];
                [_labels addObject:link.card.title];
            }
            continue;
        }
        // Small archives retain the M8 conversation hubs and date satellites.
        for (NSUInteger i=0; i<group.count; i+=2) {
            DockMemoryLink *a = group[i], *b = group[MIN(i+1,group.count-1)];
            NSString *date = [a.card.source componentsSeparatedByString:@" "].firstObject;
            NSUInteger base = _links.count;
            [_starts addIndex:base];
            BOOL first = [filtered[key] containsIndex:a.messageIndex];
            BOOL last = [filtered[key] containsIndex:b.messageIndex];
            [_links addObjectsFromArray:@[a, first ? a : b, b]];
            [_labels addObjectsFromArray:@[a.card.title,titles[key] ?: @"会话",a == b ? date : b.card.title]];
            if (first) [hits addIndex:base];
            if (first || last) [hits addIndex:base+1];
            if (last) [hits addIndex:base+2];
        }
    }
    _matches = hits;
    _firstMatch = hits.count ? _links[hits.firstIndex] : nil;
    if (!hits.count) {
        [_links removeAllObjects];
        if (_filtering || _topic) _clear = [self chip:@"清除筛选" key:nil];
    }
    NSMutableArray *stars = [NSMutableArray array];
    for (NSUInteger i=0;i<_links.count;++i) {
        DockStarElement *star = [DockStarElement new];
        star.sky = self;
        star.link = _links[i];
        star.accessibilityParent = self;
        star.accessibilityRole = NSAccessibilityButtonRole;
        star.accessibilityLabel = [NSString stringWithFormat:@"记忆星点，%@，回到%@的原文",_labels[i],star.link.card.title];
        [stars addObject:star];
    }
    _stars = stars;
    _hover = -1;
    self.needsDisplay = YES;
}

// Reserve one text lane per row. Hover takes precedence over search, then
// primary stars. The remaining points never move when the pointer moves.
- (void)placeLabels:(CGFloat)width {
    NSMutableArray<NSValue *> *labels = [NSMutableArray array];
    for (NSValue *value in _targets) {
        NSRect box = value.rectValue;
        NSRect label = NSMakeRect(NSMinX(box),NSMinY(box)+29,NSWidth(box),19);
        [labels addObject:[NSValue valueWithRect:_dense ? NSZeroRect : label]];
    }
    if (_dense) {
        CGFloat w = MIN(92.,width-16);
        for (int pass=0;pass<3;++pass) for (NSUInteger i=0;i<_targets.count;++i) {
            BOOL primary = [_starts containsIndex:i] || i%3==1;
            if (pass==0 ? (NSInteger)i!=_hover : pass==1 ? !_filtering || ![_matches containsIndex:i] : !primary)
                continue;
            NSPoint p = [self center:i];
            CGFloat lane = _header+_rowHeight*(i/_columns+.36)+21;
            NSRect rect = NSMakeRect(MAX(8,MIN(width-w-8,p.x-w/2)),lane,w,17);
            BOOL free = YES;
            for (NSValue *other in labels)
                if (NSIntersectsRect(NSInsetRect(rect,-3,-1),other.rectValue)) { free = NO; break; }
            if (free) labels[i] = [NSValue valueWithRect:rect];
        }
    }
    _labelRects = labels;
}
- (CGFloat)arrange:(CGFloat)width height:(CGFloat)height {
    CGFloat x = 8, y = 9;
    NSColor *ink = _light ? [NSColor colorWithSRGBRed:.2 green:.14 blue:.56 alpha:1] : NSColor.whiteColor;
    for (NSButton *b in self.subviews) {
        BOOL chosen = b == _clear || [b.identifier isEqual:_topic] || (!b.identifier && !_topic);
        b.contentTintColor = ink;
        b.layer.backgroundColor = [ink colorWithAlphaComponent:chosen ? .20 : .055].CGColor;
        CGFloat w = MIN(90,ceil([b.title sizeWithAttributes:@{NSFontAttributeName:b.font}].width)+20);
        if (x+w > width-8) { x = 8; y += 26; }
        b.frame = NSMakeRect(x,y,w,22);
        x += w+4;
    }
    _header = _topics.count ? y+31 : 0;
    CGFloat area = MAX(160,height-_header);
    if (_clear) _clear.frame = NSMakeRect((width-88)/2,_header+area/2+16,88,22);
    NSMutableArray *rects = [NSMutableArray array];
    if (_dense) {
        NSInteger columns = _columns = MAX(1,MIN(_topic ? 4 : 6,(NSInteger)(width/52)));
        NSInteger rows = (_links.count+columns-1)/columns;
        CGFloat dx = width/columns, dy = _rowHeight = MAX(72.,area/MAX(1,rows));
        for (NSInteger i=0;i<(NSInteger)_links.count;i++) {
            NSInteger row = i/columns, col = row%2 ? columns-1-i%columns : i%columns;
            CGFloat px = dx*(col+.5)+5*sin(2.3*i);
            CGFloat py = _header+dy*(row+.36)+6*cos(i*2.6);
            [rects addObject:[NSValue valueWithRect:NSMakeRect(px-15,py-14,30,29)]];
        }
        area = MAX(area,rows*dy);
    } else if (_links.count) {
        NSInteger rows = _links.count/3;
        CGFloat step = MAX(100.,MIN(_topic ? 260. : 152.,area/rows));
        const CGFloat offsets[][3] = {{.56,.19,.39},{.19,.56,.33},{.35,.17,.58}};
        const CGFloat drift[][3] = {{0,-.04,-.035},{.045,.04,.005},{0,-.025,-.01}};
        for (NSInteger r=0; r<rows; ++r) for (int j=0;j<3;++j) {
            CGFloat px = width*((j+.5)/3+drift[r%3][j]);
            CGFloat py = _header+step*(r+offsets[r%3][j]);
            [rects addObject:[NSValue valueWithRect:NSMakeRect(px-width*.123,py-14,width*.246,48)]];
        }
        area = step*rows;
    }
    _targets = rects;
    for (NSUInteger i=0;i<_stars.count;++i) _stars[i].accessibilityFrameInParentSpace = _targets[i].rectValue;
    [self placeLabels:width];
    self.needsDisplay = YES;
    return _header+area;
}
- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    for (NSTrackingArea *area in self.trackingAreas)
        if (area.owner == self) [self removeTrackingArea:area];
    [self addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect options:NSTrackingInVisibleRect |
        NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways owner:self userInfo:nil]];
}
- (NSInteger)indexAt:(NSPoint)point {
    for (NSUInteger i=0;i<_targets.count;++i) {
        NSRect box = _targets[i].rectValue;
        if (NSPointInRect(point,box) && (point.y >= NSMinY(box)+24 || fabs(point.x-NSMidX(box))<17))
            return i;
    }
    return -1;
}
- (void)highlight:(NSInteger)i {
    if (_hover == i) return;
    if (i >= (NSInteger)_links.count) return;
    _hover = i;
    [self placeLabels:NSWidth(self.bounds)];
    self.needsDisplay = YES;
    if (i>=0 && _preview) _preview(_links[i]);
}
- (void)mouseEntered:(NSEvent *)event { [self mouseMoved:event]; }
- (void)mouseMoved:(NSEvent *)event {
    [self highlight:[self indexAt:[self convertPoint:event.locationInWindow fromView:nil]]];
}
- (void)mouseExited:(NSEvent *)event { [self highlight:-1]; }
- (void)mouseDown:(NSEvent *)event {
    NSInteger i = [self indexAt:[self convertPoint:event.locationInWindow fromView:nil]];
    if (i>=0 && _jump) _jump(_links[i]);
}
- (NSPoint)center:(NSInteger)i {
    NSRect box = _targets[i].rectValue;
    return NSMakePoint(NSMidX(box),NSMinY(box)+14);
}
- (void)drawRect:(NSRect)dirty {
    NSColor *tone = _light ? [NSColor colorWithSRGBRed:.23 green:.16 blue:.62 alpha:1]
                           : [NSColor colorWithSRGBRed:.81 green:.79 blue:1 alpha:1];
    NSColor *flare = _light ? [NSColor colorWithSRGBRed:.15 green:.21 blue:.81 alpha:1] : NSColor.whiteColor;
    auto mist = ^(NSPoint p, CGFloat r, CGFloat a) {
        NSGradient *g = [[NSGradient alloc] initWithStartingColor:[tone colorWithAlphaComponent:a]
            endingColor:[tone colorWithAlphaComponent:0]];
        [g drawFromCenter:p radius:0 toCenter:p radius:r options:0];
    };
    CGFloat w = NSWidth(self.bounds), h = NSHeight(self.bounds);
    if (!_light) {
        [[NSColor colorWithSRGBRed:.04 green:.045 blue:.17 alpha:.44] setFill];
        NSRectFill(self.bounds);
    }
    mist({.28*w,.34*h},w*.53,_light ? .085 : .14);
    mist({.85*w,.73*h},w*.48,.11);
    for (int i=1;i<=105;++i) {
        CGFloat size = i%7 ? .9 : 1.7;
        [[tone colorWithAlphaComponent:.16+.06*(i%5)] setFill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(fmod(i*137.1,w),fmod(i*i*19.1,h),size,size)] fill];
    }
    if (!_targets.count) {
        NSString *message = _topics.count ? @"星光藏起来了，换个词找找看。" : @"聊过的点滴，会在这里慢慢成星。";
        NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
        style.alignment = NSTextAlignmentCenter;
        [message drawInRect:NSMakeRect(8,(h+_header)/2-15,w-16,24) withAttributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:13],NSForegroundColorAttributeName:tone,
            NSParagraphStyleAttributeName:style}];
        return;
    }
    [NSGraphicsContext saveGraphicsState];
    if (_dense) {
        NSBezierPath *rails = [NSBezierPath bezierPathWithRect:self.bounds];
        rails.windingRule = NSWindingRuleEvenOdd;
        for (NSValue *v in _labelRects)
            if (!NSIsEmptyRect(v.rectValue)) [rails appendBezierPathWithRect:v.rectValue];
        [rails addClip];
    }
    for (NSInteger i=0;i+1<(NSInteger)_targets.count;++i) {
        if ([_starts containsIndex:i+1]) continue;
        BOOL lit = i==_hover || i+1==_hover;
        BOOL match = [_matches containsIndex:i] && [_matches containsIndex:i+1];
        [[(lit ? flare : tone) colorWithAlphaComponent:lit ? 1 : match ? .82 : _light ? .35 : .19] setStroke];
        NSBezierPath *arc = [NSBezierPath bezierPath];
        arc.lineWidth = lit ? 1.65 : .95;
        [arc moveToPoint:[self center:i]];
        [arc lineToPoint:[self center:i+1]];
        [arc stroke];
    }
    [NSGraphicsContext restoreGraphicsState];
    for (NSInteger i=0;i<(NSInteger)_targets.count;++i) {
        NSPoint p = [self center:i];
        BOOL lit = i==_hover, bright = lit || [_matches containsIndex:i];
        NSRect label = _labelRects[i].rectValue;
        CGFloat r = lit ? 11 : _dense ? (NSIsEmptyRect(label) ? 3.6 : 8) : i%3==1 ? 6 : 8;
        mist(p,r*2.6,lit ? .55 : bright ? .31 : .08);
        NSColor *ink = [(lit || i%3!=1 ? flare : tone) colorWithAlphaComponent:bright ? 1 : _light ? .58 : .34];
        [ink setFill];
        NSBezierPath *star = [NSBezierPath bezierPath];
        for (int k=0;k<8;k++) {
            CGFloat d = k%2 ? r*.32 : r;
            NSPoint q = {p.x+d*cos(k*M_PI_4),p.y+d*sin(k*M_PI_4)};
            if (k) [star lineToPoint:q]; else [star moveToPoint:q];
        }
        [star closePath];
        [star fill];
        if (lit || (bright && _matches.count<_targets.count)) {
            [ink setStroke];
            NSBezierPath *ring = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(p.x-13,p.y-13,26,26)];
            ring.lineWidth = .75;
            [ring stroke];
        }
        if (NSIsEmptyRect(label)) continue;
        NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
        style.alignment = NSTextAlignmentCenter;
        style.lineBreakMode = NSLineBreakByTruncatingTail;
        [_labels[i] drawInRect:label withAttributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:_dense ? 11.5 : i%3==1 ? 11 : 12.5 weight:NSFontWeightMedium],
            NSForegroundColorAttributeName:ink,NSParagraphStyleAttributeName:style}];
    }
}
@end
