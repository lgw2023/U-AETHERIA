#import "DockConstellation.h"
#import <QuartzCore/QuartzCore.h>

@implementation DockConstellation {
    NSMutableArray<DockMemoryLink *> *_links;
    NSMutableArray<NSString *> *_labels;
    NSInteger _hover;
}
- (BOOL)isFlipped { return YES; }

// Each arc has a conversation hub between two memories. A single memory
// gets a date satellite. Preserve archive order even after a thread jump.
- (void)load:(id<DockChatService>)service query:(NSString *)query {
    NSMutableOrderedSet *ids = [NSMutableOrderedSet orderedSet];
    NSMutableDictionary *titles = [NSMutableDictionary dictionary];
    for (DockConversation *thread in service.conversations) titles[thread.identifier] = thread.title;
    NSArray *all = [service memoriesMatching:@""];
    for (DockMemoryLink *link in all) [ids addObject:link.conversationID];
    NSArray *filtered = [service memoriesMatching:query];
    NSMutableIndexSet *hits = [NSMutableIndexSet indexSet];
    _links = [NSMutableArray array];
    _labels = [NSMutableArray array];
    for (NSString *key in ids) {
        NSMutableArray<DockMemoryLink *> *group = [NSMutableArray array];
        for (DockMemoryLink *link in all) if ([key isEqual:link.conversationID]) [group addObject:link];
        for (NSUInteger i=0; i<group.count; i+=2) {
            DockMemoryLink *a = group[i], *b = group[MIN(i+1,group.count-1)];
            NSString *date = [a.card.source componentsSeparatedByString:@" "].firstObject;
            NSUInteger base = _links.count;
            BOOL first = NO, last = NO;
            for (DockMemoryLink *hit in filtered) if ([key isEqual:hit.conversationID]) {
                first |= hit.messageIndex == a.messageIndex;
                last |= hit.messageIndex == b.messageIndex;
            }
            [_links addObjectsFromArray:@[a, first ? a : b, b]];
            [_labels addObjectsFromArray:@[a.card.title,titles[key] ?: @"会话",a == b ? date : b.card.title]];
            if (first) [hits addIndex:base];
            if (first || last) [hits addIndex:base+1];
            if (last) [hits addIndex:base+2];
        }
    }
    _matches = hits;
    _hover = -1;
    self.needsDisplay = YES;
}
- (CGFloat)arrange:(CGFloat)width height:(CGFloat)height {
    NSInteger rows = _links.count/3;
    CGFloat step = MAX(100.,MIN(152.,height/MAX(1,rows)));
    NSMutableArray *rects = [NSMutableArray array];
    const CGFloat offsets[][3] = {{.56,.19,.39},{.19,.56,.33},{.35,.17,.58}};
    const CGFloat drift[][3] = {{0,-.04,-.035},{.045,.04,.005},{0,-.025,-.01}};
    for (NSInteger r=0; r<rows; ++r) for (int j=0;j<3;++j) {
        CGFloat x = width*((j+.5)/3+drift[r%3][j]);
        CGFloat y = step*(r+offsets[r%3][j]);
        [rects addObject:[NSValue valueWithRect:NSMakeRect(x-width*.123,y-14,width*.246,48)]];
    }
    _targets = rects;
    self.needsDisplay = YES;
    return step*rows;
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
    _hover = i;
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
    for (NSInteger i=0;i<(NSInteger)_targets.count;++i) {
        if (i%3==2) continue;
        BOOL lit = i==_hover || i+1==_hover;
        BOOL match = [_matches containsIndex:i] && [_matches containsIndex:i+1];
        [[(lit ? flare : tone) colorWithAlphaComponent:lit ? 1 : match ? .82 : _light ? .35 : .19] setStroke];
        NSBezierPath *arc = [NSBezierPath bezierPath];
        arc.lineWidth = lit ? 1.65 : .95;
        [arc moveToPoint:[self center:i]];
        [arc lineToPoint:[self center:i+1]];
        [arc stroke];
    }
    for (NSInteger i=0;i<(NSInteger)_targets.count;++i) {
        NSPoint p = [self center:i];
        BOOL lit = i==_hover, bright = lit || [_matches containsIndex:i];
        CGFloat r = lit ? 11 : i%3==1 ? 6 : 8;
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
        NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
        style.alignment = NSTextAlignmentCenter;
        style.lineBreakMode = NSLineBreakByTruncatingTail;
        NSRect box = _targets[i].rectValue;
        [_labels[i] drawInRect:NSMakeRect(NSMinX(box),p.y+15,NSWidth(box),19) withAttributes:@{
            NSFontAttributeName:[NSFont systemFontOfSize:i%3==1 ? 11 : 12.5 weight:NSFontWeightMedium],
            NSForegroundColorAttributeName:ink,NSParagraphStyleAttributeName:style}];
    }
}
@end
