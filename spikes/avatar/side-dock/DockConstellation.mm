#import "DockConstellation.h"
#import <QuartzCore/QuartzCore.h>
#include <vector>
#include <algorithm>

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
    CGFloat _header, _bottom;
    NSSize _layoutSize;
    std::vector<NSInteger> _parents;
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
    for (DockMemoryLink *link in all) {
        if (link.messageIndex == NSNotFound) titles[link.conversationID] = @"角色记忆";
        [ids addObject:link.conversationID];
    }
    _topics = ids.array;
    if (_topic && ![ids containsObject:_topic]) _topic = nil;
    if (all.count) {
        [self chip:@"全部" key:nil];
        for (NSString *key in ids) [self chip:titles[key] ?: @"会话" key:key];
    }
    // A Core record has no message/date satellites. Keep one star per
    // approved memory, including when a second record joins the first.
    _dense = all.count > 8 || (all.count && ((DockMemoryLink *)all.firstObject).messageIndex == NSNotFound);
    _filtering = [query stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet].length > 0;
    // Core search does not supply a message index. Match the immutable
    // links from this archive snapshot, including cards with no source row.
    NSSet *filtered = [NSSet setWithArray:[service memoriesMatching:query]];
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
                if ([filtered containsObject:link]) [hits addIndex:_links.count];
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
            BOOL first = [filtered containsObject:a];
            BOOL last = [filtered containsObject:b];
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
        star.accessibilityLabel = star.link.messageIndex == NSNotFound ?
            [NSString stringWithFormat:@"查看记忆，%@",star.link.card.title] : [NSString stringWithFormat:@"记忆星点，%@，回到%@的原文",_labels[i],star.link.card.title];
        [stars addObject:star];
    }
    _stars = stars;
    _layoutSize = NSZeroSize;
    _targets = _labelRects = @[];
    _parents.clear();
    _hover = -1;
    self.needsDisplay = YES;
}

- (NSInteger)parentOfStar:(NSUInteger)i { return _parents.at(i); }

// The same hit boxes drive picking, accessibility and text exclusion.
// Moving the pointer changes only the order in which text gets space.
- (void)placeLabels:(CGFloat)width {
    std::vector<NSRect> slots(_targets.count,NSZeroRect);
    NSRect safe = NSMakeRect(7,_header,width-14,_bottom-_header-6);
    NSUInteger placed = 0;
    for (int pass=0;pass<5;++pass) for (NSUInteger i=0;i<_targets.count;++i) {
        if (_dense && placed>=(_targets.count+2)/3) break;
        int priority = (NSInteger)i==_hover ? 0 : _filtering && [_matches containsIndex:i] ? 1 :
            _parents[i]<0 ? 2 : [_starts containsIndex:_parents[i]] ? 3 : 4;
        if (priority!=pass) continue;
        NSPoint p = [self center:i];
        auto fits = [&](NSRect rect) {
            if (!NSContainsRect(safe,rect)) return false;
            NSRect padded = NSInsetRect(rect,-2,-1);
            for (NSValue *value in _targets) if (NSIntersectsRect(padded,value.rectValue)) return false;
            for (NSUInteger j=0;j<slots.size();++j) if (j!=i && NSIntersectsRect(padded,slots[j])) return false;
            slots[i] = rect;
            return true;
        };
        for (CGFloat w : {78.,62.,44.}) {
            if (w<78 && pass>2 && _dense) break;
            for (CGFloat offset : {0.,-.34,.34}) {
                CGFloat x = std::clamp(p.x-w/2+w*offset,7.,MAX(7.,width-w-7));
                if (fits({{x,p.y+18},{w,17}}) || fits({{x,p.y-35},{w,17}})) break;
            }
            if (!NSIsEmptyRect(slots[i]) || fits({{p.x+19,p.y-9},{w,17}}) ||
                fits({{p.x-w-19,p.y-9},{w,17}})) break;
        }
        if ((pass==0 || _parents[i]<0) && NSIsEmptyRect(slots[i])) {
            // In a tight pocket, choose the closest clear caption rather
            // than covering a sibling's hit box or changing the geometry.
            CGFloat best = CGFLOAT_MAX;
            for (CGFloat y=_header;y+17<=NSMaxY(safe);y+=4)
                for (CGFloat x=7;x+76<=width-7;x+=4) {
                    CGFloat d = hypot(x+38-p.x,y+8.5-p.y);
                    if (d<best && fits({{x,y},{76,17}})) best=d;
                }
        }
        if (!NSIsEmptyRect(slots[i])) ++placed;
    }
    NSMutableArray *labels = [NSMutableArray arrayWithCapacity:slots.size()];
    for (NSRect rect : slots) [labels addObject:[NSValue valueWithRect:rect]];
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
    // Replacing a hover preview reflows the archive. Keep one layout only.
    NSSize size = NSMakeSize(width,height);
    if (_targets.count && NSEqualSizes(_layoutSize,size)) {
        self.needsDisplay = YES;
        return _bottom;
    }
    _layoutSize = size;
    CGFloat area = MAX(160,height-_header);
    if (_clear) _clear.frame = NSMakeRect((width-88)/2,_header+area/2+16,88,22);
    NSMutableArray *rects = [NSMutableArray array];
    _parents.clear();
    // A theme grows outward from its brightest star. Each new point samples
    // a golden-angle spiral, accepting the first clear position in its orbit.
    // A short edge back to an inner point makes a tree, never an archive-wide path.
    NSUInteger groups = 0, length = 0;
    for (NSUInteger i=0;i<_links.count;++i) {
        if ([_starts containsIndex:i] || length==12) { ++groups; length=0; }
        ++length;
    }
    CGFloat step = MAX(_dense ? MAX(158.,52000./MAX(1.,width)) : 123.,area/MAX(groups,1UL));
    area = MAX(area,step*groups);
    _bottom = _header+area;
    const CGFloat golden = M_PI*(3.-sqrt(5.));
    NSPoint points[12];
    NSUInteger cluster = 0, base = 0;
    for (NSUInteger i=0;i<_links.count;++i) {
        if ([_starts containsIndex:i] || i-base==12) { base=i; ++cluster; }
        NSUInteger k = i-base;
        CGFloat phase = cluster*golden;
        CGFloat mid = _header+(cluster-.5)*step;
        NSPoint p;
        NSInteger parent = -1;
        if (!_dense) {
            // Preserve the conversation hub and date marker for small archives.
            CGFloat x = k==1 ? .5+.15*sin(phase) : k==0 ? .22+.09*cos(phase) : .78+.09*sin(phase);
            CGFloat y = .30*cos(phase+1.9*k);
            p = {width*x,mid+step*y};
            if (k!=1) parent=base+1;
        } else {
            CGFloat rx = MAX(0.,width/2-25), ry = step/2-20;
            p = {width/2+rx*.17*sin(phase),mid+ry*.19*cos(phase)};
            if (k) {
                CGFloat best = -1;
                for (int attempt=0;attempt<64;++attempt) {
                    CGFloat angle = phase+golden*(k+attempt);
                    CGFloat radius = MIN(1.,sqrt(k/11.)+.13*sin(attempt*1.7));
                    NSPoint q = {width/2+rx*radius*cos(angle),mid+ry*radius*sin(angle)};
                    CGFloat distance = CGFLOAT_MAX;
                    for (NSUInteger j=0;j<k;++j) {
                        CGFloat dx = q.x-points[j].x, dy = q.y-points[j].y;
                        if (fabs(dx)<32 && fabs(dy)<31) { distance=0; break; }
                        distance = MIN(distance,hypot(dx,dy));
                    }
                    if (distance>best) { p=q; best=distance; }
                    if (best>=MIN(65.,.36*step)) break;
                }
                CGFloat nearest = CGFLOAT_MAX;
                for (NSUInteger j=0;j<k;++j) {
                    CGFloat d = hypot(p.x-points[j].x,p.y-points[j].y);
                    if (d<nearest) { nearest=d; parent=base+j; }
                }
            }
        }
        points[k] = p;
        _parents.push_back(parent);
        [rects addObject:[NSValue valueWithRect:NSMakeRect(p.x-15,p.y-14,30,29)]];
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
        if (NSPointInRect(point,box) || (!_dense && NSPointInRect(point,_labelRects[i].rectValue))) return i;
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
    NSColor *deep = _light ? [NSColor colorWithSRGBRed:.86 green:.87 blue:1 alpha:.30]
                           : [NSColor colorWithSRGBRed:.025 green:.034 blue:.145 alpha:.83];
    [deep setFill];
    NSRectFill(self.bounds);
    // A static, oblique band of blue and violet dust behind the star groups.
    NSColor *blue = [NSColor colorWithSRGBRed:.22 green:.55 blue:1 alpha:1];
    NSGradient *cloud = [[NSGradient alloc] initWithStartingColor:[blue colorWithAlphaComponent:_light ? .06 : .085]
        endingColor:[blue colorWithAlphaComponent:0]];
    for (int i=0;i<7;++i) {
        CGFloat t = (i+.5)/7.;
        NSPoint q = {w*(.14+.74*t+.08*sin(7*t)),h*(.85-.7*t)};
        [cloud drawFromCenter:q radius:0 toCenter:q radius:w*(.27+.09*sin(i)) options:0];
    }
    mist({.28*w,.34*h},w*.53,_light ? .085 : .14);
    mist({.85*w,.73*h},w*.48,.11);
    for (int i=1;i<=230;++i) {
        CGFloat size = i%11 ? .8+.3*(i%3) : 2.;
        [[tone colorWithAlphaComponent:.19+.075*(i%5)] setFill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(fmod(i*137.1,w),_header+fmod(i*i*19.1,h-_header),size,size)] fill];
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
    {
        NSBezierPath *rails = [NSBezierPath bezierPathWithRect:self.bounds];
        rails.windingRule = NSWindingRuleEvenOdd;
        for (NSValue *v in _labelRects)
            if (!NSIsEmptyRect(v.rectValue)) [rails appendBezierPathWithRect:v.rectValue];
        [rails addClip];
    }
    for (NSInteger i=0;i<(NSInteger)_targets.count;++i) {
        NSInteger j = _parents[i];
        if (j<0) continue;
        BOOL lit = i==_hover || j==_hover;
        BOOL match = [_matches containsIndex:i] && [_matches containsIndex:j];
        [[(lit ? flare : tone) colorWithAlphaComponent:lit ? .98 : match ? .53 : _light ? .24 : .15] setStroke];
        NSBezierPath *arc = [NSBezierPath bezierPath];
        arc.lineWidth = lit ? 1.45 : .85;
        NSPoint a = [self center:j], b = [self center:i];
        CGFloat bend = .065*sin(i*2.4+.6);
        NSPoint c = {(a.x+b.x)*.5+(b.y-a.y)*bend,(a.y+b.y)*.5-(b.x-a.x)*bend};
        [arc moveToPoint:a];
        [arc curveToPoint:b controlPoint1:c controlPoint2:c];
        [arc stroke];
    }
    [NSGraphicsContext restoreGraphicsState];
    NSColor *gold = _light ? [NSColor colorWithSRGBRed:.45 green:.23 blue:.11 alpha:1]
                           : [NSColor colorWithSRGBRed:1 green:.85 blue:.60 alpha:1];
    for (NSInteger i=0;i<(NSInteger)_targets.count;++i) {
        NSPoint p = [self center:i];
        BOOL lit = i==_hover, bright = lit || [_matches containsIndex:i];
        NSRect label = _labelRects[i].rectValue;
        BOOL hub = _parents[i]<0;
        BOOL marker = !_dense && (hub || (i%3==2 && _links[i-2]==_links[i]));
        CGFloat r = lit ? 11 : marker ? 4 : hub ? 10 : _dense ? 3.2+1.5*(1+sin(i*2.4)) : 8;
        mist(p,r*2.6,lit ? .55 : bright ? .31 : .08);
        NSColor *ink = [(hub || lit ? gold : i%3!=1 ? flare : tone)
            colorWithAlphaComponent:bright ? 1 : _light ? .58 : .34];
        [ink setFill];
        NSBezierPath *star = [NSBezierPath bezierPath];
        for (int k=0;k<8;k++) {
            CGFloat d = k%2 ? r*.32 : r;
            NSPoint q = {p.x+d*cos(k*M_PI_4),p.y+d*sin(k*M_PI_4)};
            if (k) [star lineToPoint:q]; else [star moveToPoint:q];
        }
        [star closePath];
        if (marker) {
            [ink setStroke];
            [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(p.x-r,p.y-r,2*r,2*r)] stroke];
        } else {
            [star fill];
            if ((hub || lit) && bright) {
                [NSColor.whiteColor setFill];
                [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(p.x-2,p.y-2,4,4)] fill];
            }
        }
        if (hub && bright && !marker) {
            [[gold colorWithAlphaComponent:.42] setStroke];
            NSBezierPath *orbit = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(p.x-16,p.y-16,32,32)];
            orbit.lineWidth = .65;
            [orbit stroke];
        }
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
