#include <mach/mach.h>
#include <sys/resource.h>
#import "DockChatView.h"
#import "DockMockChatService.h"
#import "PerchGeometry.h"
#import "PerchAvatarLayer.h"
#import "PerchView.h"
#import "PerchPanel.h"
#include <cassert>

@interface CountingView : PerchView
@property(nonatomic) NSUInteger probes;
@end
@implementation CountingView
- (BOOL)coversPoint:(NSPoint)p {
    ++_probes;
    return [super coversPoint:p];
}
- (BOOL)needsBreathingCheck:(NSPoint)p {
    ++_probes;
    return [super needsBreathingCheck:p];
}
- (BOOL)retainsHoverAt:(NSPoint)p {
    ++_probes;
    return [super retainsHoverAt:p];
}
@end

@interface PerchPanel (Tests)
- (void)lostFocus;
- (void)observeMovement:(NSPoint)point;
- (void)sampleProximity:(NSPoint)point at:(CFTimeInterval)time;
- (void)selectSide:(NSMenuItem *)item;
- (void)selectAppearance:(NSMenuItem *)item;
@end

// Drive focus loss and pointer coordinates explicitly in this test. Desktop
// mouse clicks during an animation must not cancel a synthetic test turn.
@interface WhisperTestPanel : PerchPanel
@end
@implementation WhisperTestPanel
- (void)monitorPointer {}
@end

namespace {
void spin(double seconds) {
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]];
}

void testService() {
    id<DockChatService> service = [DockMockChatService new];
    NSArray<DockMessage *> *seed = service.initialMessages;
    assert(seed.count == 4 && seed[0].fromUser && [seed[1].memory.title isEqual:@"晚舟"]);
    assert(!seed[3].memory && !seed[3].fromUser);
    DockConversation *story = service.currentConversation;
    assert(service.conversations.count == 3 && [service memoriesMatching:@""].count == 5);
    assert([service memoriesMatching:@"  河边 "].count == 1 && ![service memoriesMatching:@"不存在"].count);
    [service saveDraft:@"船"];
    for (DockMemoryLink *link in [service memoriesMatching:@""]) {
        assert([service selectConversation:link.conversationID]);
        assert(service.initialMessages[link.messageIndex].memory == link.card);
    }
    [service createConversation];
    assert(!service.initialMessages.count && !service.currentConversation.draft.length);
    [service saveDraft:@"新"];
    assert(![service selectConversation:@"missing"] && [service.currentConversation.draft isEqual:@"新"]);
    assert([service selectConversation:story.identifier] && [service.currentConversation.draft isEqual:@"船"]);
    assert(!story.draft.length);
    __block NSUInteger count = 0;
    __block DockMessage *last = nil;
    __block BOOL done = NO;
    void (^receive)(DockMessage *, BOOL) = ^(DockMessage *message, BOOL final) {
        assert(!done && (!last || [message.text hasPrefix:last.text]));
        assert(final || !message.memory);
        last = message;
        done = final;
        count++;
    };
    id<DockTurnStream> stream = [service replyTo:@"继续" update:receive];
    spin(.5);
    assert(count > 0 && !done);
    [stream cancel];
    NSUInteger stopped = count;
    spin(.32);
    assert(count == stopped && !done);
    assert(service.initialMessages.lastObject == last && !service.currentConversation.draft.length);
    assert(seed.count == 4 && service.initialMessages.count == 6);
    last = nil;
    stream = [service replyTo:@"晚舟" update:receive];
    spin(2);
    assert(done && [last.text isEqual:seed[1].text] && last.memory.detail.route.length);
    [stream cancel];
}

void testGeometry() {
    using namespace perch;
    assert(lift == 12 && depth == 57);
    for (CGFloat amount : {0., 6., lift}) {
        CGPathRef path = contour(amount, true);
        CGRect bounds = CGPathGetPathBoundingBox(path);
        assert(CGRectEqualToRect(bounds, CGRectMake(75 - amount, 0, 57 + amount, 260)));
        assert(inGlass(path, CGPointMake(76 - amount, 130)));
        assert(!inGlass(path, CGPointMake(74 - amount, 130)));
        assert(!inGlass(path, CGPointMake(122, 10)));
        assert(!inGlass(path, CGPointMake(122, 250)));
        assert(!inGlass(path, CGPointMake(133, 130)));
        assert(inGlass(path, CGPointMake(112, 69)));
        CGPathRef left = contour(amount, true, PerchLeft);
        assert(CGRectEqualToRect(CGPathGetPathBoundingBox(left), CGRectMake(0, 0, 57 + amount, 260)));
        assert(peak(amount, PerchLeft).x == 57 + amount);
        for (int y = 0; y < height; y += 3) {
            for (int x = 0; x < width; x += 3) {
                assert(inGlass(path, {x + .5, y + .5}) == inGlass(left, {width - x - .5, y + .5}));
            }
        }
        CGPathRelease(left);
        CGPathRelease(path);
    }
    CGRect visible = CGRectMake(-1600, -40, 1520, 850);
    assert(CGPointEqualToPoint(origin(visible, -500), CGPointMake(-212, -40)));
    assert(CGPointEqualToPoint(origin(visible, 385), CGPointMake(-212, 255)));
    assert(CGPointEqualToPoint(origin(visible, 900), CGPointMake(-212, 550)));
    assert(origin(CGRectMake(0, 20, 500, 240), 0).y == 20);
    CGRect safe = safeFrame(CGRectMake(-1600, -60, 1600, 900), visible, NSEdgeInsetsMake(50, 32, 0, 0));
    assert(CGRectEqualToRect(safe, CGRectMake(-1568, -40, 1488, 830)));
    assert(CGPointEqualToPoint(origin(safe, -900, PerchLeft), CGPointMake(-1568, -40)));
    assert(CGPointEqualToPoint(origin(safe, 9999, PerchLeft), CGPointMake(-1568, 530)));
    assert(CGPointEqualToPoint(origin(safe, 9999, PerchRight), CGPointMake(-212, 530)));
    assert(ratio(visible, centerY(visible, .75) - height / 2) == .75);
    assert(ratio(visible, -4000) == 0 && ratio(visible, 4000) == 1);
    assert(!crossedThreshold({0, 0}, {4.999, 0}));
    assert(crossedThreshold({0, 0}, {-3, 4}));
    assert(nearWindow(visible, {-1605, 5}) && !nearWindow(visible, {-1607, 5}));
}

// A padded 3x3 glyph with an asymmetric bottom row and transparent center.
void testAlpha() {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:5 pixelsHigh:5 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:20 bitsPerPixel:32];
    memset(rep.bitmapData, 0, 100);
    for (int i : {6, 7, 8, 11, 13, 18}) rep.bitmapData[i * 4 + 3] = 255;
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    assert([png writeToFile:path atomically:YES]);
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:path];
    PerchAvatarLayer *front = [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:YES];
    PerchAvatarLayer *back = [[PerchAvatarLayer alloc] initWithPNG:path preserveCanvas:YES];
    [NSFileManager.defaultManager removeItemAtPath:path error:nil];
    assert(![front coversPointInParent:NSMakePoint(31, 178)]); // registration padding
    PerchView *pair = [[PerchView alloc] initWithAvatar:front back:back];
    CALayer *root = pair.subviews.lastObject.layer;
    CALayer *inside = root.sublayers.firstObject;
    assert(inside.mask && [inside.name isEqual:@"interior"]);
    NSArray *names = [inside.sublayers valueForKey:@"name"];
    assert([names indexOfObject:@"back"] < [names indexOfObject:@"mist"]);
    assert([names indexOfObject:@"mist"] < [names indexOfObject:@"contact"]);
    assert([root.sublayers indexOfObject:inside] < [[root.sublayers valueForKey:@"name"] indexOfObject:@"rim"]);
    assert(root.sublayers.lastObject == front && !front.mask);
    pair.motionPaused = NO;
    assert(front.position.x == 67);
    [pair displayExtension:perch::lift];
    CALayer *plate = inside.sublayers.firstObject;
    assert(CGPointEqualToPoint(front.position, plate.position) && front.position.x == 59);
    assert(fabs(atan2(front.affineTransform.b, front.affineTransform.a) - M_PI / 60) < 1e-6);
    assert([front animationForKey:@"breath"] && [plate animationForKey:@"breath"]);
    assert(fabs(hypot(front.affineTransform.a, front.affineTransform.b) - 1.03) < 1e-6);
    assert(CGRectContainsRect(pair.bounds, front.frame));
    pair.dockSide = PerchLeft;
    assert(front.position.x == 73 && front.affineTransform.a < 0 && front.affineTransform.c > 0);
    assert(CGPointEqualToPoint(front.position, plate.position));
    assert(CGAffineTransformEqualToTransform(front.affineTransform, plate.affineTransform));
    assert(CGRectContainsRect(pair.bounds, front.frame));
    pair.motionPaused = YES;
    [pair displayExtension:perch::lift];
    assert(front.position.x == 65 && front.affineTransform.a == -1);
    CALayer *beacon = root.sublayers[root.sublayers.count - 2];
    assert([beacon.name isEqual:@"beacon"] && beacon.contents && ![beacon animationForKey:@"breath"]);
    assert(beacon.position.x == 20);
    [pair pulse];
    assert(![inside.sublayers.lastObject animationForKey:@"tap"]);
    assert(![front animationForKey:@"breath"] && ![plate animationForKey:@"breath"]);
    assert(avatar.position.x == 73);
    assert(avatar && avatar.bounds.size.width == 108 && avatar.bounds.size.height == 108);
    assert([avatar coversPointInParent:NSMakePoint(31, 178)]);
    assert(![avatar coversPointInParent:NSMakePoint(31, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(73, 142)]);
    assert([avatar coversPointInParent:NSMakePoint(103, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(5, 178)]);
    assert(![avatar breathingCrossesPoint:NSMakePoint(73, 142)]);
    assert(![avatar breathingCrossesPoint:NSMakePoint(31, 178)]);
    assert([avatar breathingCrossesPoint:NSMakePoint(73, 160.5)]);
    PerchView *single = [[PerchView alloc] initWithAvatar:avatar];
    single.motionPaused = NO;
    [single displayExtension:perch::lift + 1];
    assert(avatar.position.x == 65 && CGRectContainsRect(single.bounds, avatar.frame));
    single.dockSide = PerchLeft;
    assert(avatar.position.x == 67 && CGRectContainsRect(single.bounds, avatar.frame));
    assert([avatar coversPointInParent:NSMakePoint(103, 178)]);
    assert(![avatar coversPointInParent:NSMakePoint(103, 106)]);
}

void mouse(PerchPanel *p, NSEventType type, NSPoint point) {
    [p sendEvent:[NSEvent mouseEventWithType:type location:point modifierFlags:0 timestamp:0
        windowNumber:p.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1]];
}

// Query AppKit's actual mouse-down target without injecting a click into the desktop.
void expectTarget(PerchPanel *p, NSPoint local, NSWindow *target) {
    NSPoint point = [p convertPointToScreen:local];
    [p updatePointer:point];
    assert(p.ignoresMouseEvents == (target != p));
    [CATransaction flush];
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:0.5];
    while ([NSWindow windowNumberAtPoint:point belowWindowWithWindowNumber:0] != target.windowNumber) {
        assert(deadline.timeIntervalSinceNow > 0);
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
}

NSEvent *key(NSWindow *window, unsigned short code, NSEventModifierFlags flags = 0) {
    NSString *chars = code == 53 ? @"\033" : @"\r";
    return [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags
        timestamp:0 windowNumber:window.windowNumber context:nil characters:chars
        charactersIgnoringModifiers:chars isARepeat:NO keyCode:code];
}

NSView *findControl(NSView *view, NSString *text) {
    if ([view.toolTip isEqual:text] || ([view isKindOfClass:NSTextField.class] &&
        [[(NSTextField *)view stringValue] containsString:text])) return view;
    for (NSView *child in view.subviews) {
        NSView *match = findControl(child,text);
        if (match) return match;
    }
    return nil;
}

void press(NSView *view, NSString *hint) {
    NSButton *b = (NSButton *)findControl(view,hint);
    assert([b isKindOfClass:NSButton.class] && !b.hiddenOrHasHiddenAncestor);
    assert([b sendAction:b.action to:b.target]);
}

void testLiquid() {
    using namespace perch;
    for (CGFloat t : {.01,.2,.5,.99,1.}) {
        CGSize size = {mix(width,expandedWidth,t),mix(height,expandedHeight,t)};
        CGPathRef right = liquid(size, lift, t, true, PerchRight);
        CGPathRef left = liquid(size, lift, t, true, PerchLeft);
        for (int x = 0; x < size.width; x += 5)
            for (int y = 0; y < size.height; y += 5)
                assert(CGPathContainsPoint(left,nullptr,{x+.25,y+.25},false) ==
                       CGPathContainsPoint(right,nullptr,{size.width-x-.25,y+.25},false));
        if (t == 1) assert(CGRectGetWidth(CGPathGetPathBoundingBox(left)) == 376);
        CGPathRelease(right);
        CGPathRelease(left);
    }
    for (PerchDockSide side : {PerchLeft,PerchRight}) {
        for (CGFloat h : {400.,552.,864.}) {
            NSRect safe = NSMakeRect(-1380,58,1200,h);
            for (CGFloat y : {-300.,420.,1900.}) {
                NSRect frame = expandedFrame({side,safe,{0,y},PerchDark});
                assert(NSContainsRect(safe,frame));
                assert(side == PerchLeft ? NSMinX(frame)==NSMinX(safe) : NSMaxX(frame)==NSMaxX(safe));
                if (y < 0) assert(NSMinY(frame)==NSMinY(safe));
                if (y > 1000) assert(NSMaxY(frame)==NSMaxY(safe));
            }
        }
    }
}

void testExpandedTargets(PerchPanel *p, PerchView *view, PerchAvatarLayer *avatar) {
    DockChatView *chat = view.chat;
    NSPoint gap = {view.dockSide == PerchLeft ? NSWidth(p.frame)-1 : 1., 120};
    NSPanel *behind = [[NSPanel alloc] initWithContentRect:p.frame
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    behind.releasedWhenClosed = NO;
    behind.level = p.level;
    [behind orderFrontRegardless];
    [p orderWindow:NSWindowAbove relativeTo:behind.windowNumber];
    [behind display];
    [p display];
    spin(.1);
    expectTarget(p,gap,behind);
    expectTarget(p,{NSMidX(view.bounds),120},p);
    expectTarget(p,avatar.position,p);
    expectTarget(p,{NSMidX(view.bounds),NSHeight(view.bounds)-10},behind);
    [behind close];
    assert(p.keyWindow);

    NSButton *button = (NSButton *)findControl(chat,@"固定展开");
    NSPoint hit = [button convertPoint:NSMakePoint(15,15) toView:nil];
    assert([view hitTest:hit] == button);
    NSPoint spot = [chat.editor convertPoint:NSMakePoint(8,9) toView:nil];
    assert([view hitTest:spot] == chat.editor);
    // Let the field editor advertise its native pasteboard types. Never touch
    // the developer’s general pasteboard.
    NSTextField *answer = (NSTextField *)findControl(chat,@"你还在写吗");
    assert(answer.selectable && !answer.editable);
    [answer selectText:nil];
    NSTextView *selection = (NSTextView *)p.firstResponder;
    assert([selection isKindOfClass:NSTextView.class]);
    NSPasteboard *scratch = [NSPasteboard pasteboardWithUniqueName];
    assert([selection writeSelectionToPasteboard:scratch types:selection.writablePasteboardTypes]);
    assert([[scratch stringForType:NSPasteboardTypeString] containsString:@"你还在写吗"]);
    [scratch releaseGlobally];
    assert([p makeFirstResponder:chat.editor]);
}

void testWhisper() {
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:nil];
    PerchView *view = [[PerchView alloc] initWithAvatar:avatar];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs];
    [p connectChat:[DockMockChatService new]];
    [p present];
    for (PerchDockSide side : {PerchRight,PerchLeft}) {
        NSMenuItem *item = [NSMenuItem new];
        item.tag = side;
        [p selectSide:item];
        view.motionPaused = side == PerchLeft;
        NSRect rest = p.frame;
        NSPoint tap = {perch::dockX(112,side), 130};
        auto open = [&] {
            [p updatePointer:[p convertPointToScreen:tap]];
            mouse(p,NSEventTypeLeftMouseDown,tap);
            mouse(p,NSEventTypeLeftMouseUp,tap);
            assert(p.expanded && p.canBecomeKeyWindow);
            if (!view.motionPaused) {
                spin(.14);
                assert(p.expanded && view.expansion > 0 && view.expansion < 1);
                spin(.5);
            }
            assert(view.expansion == 1 && NSContainsRect(p.dockAnchor.safeFrame,p.frame));
            assert(p.isKeyWindow && p.firstResponder == view.chat.editor);
            assert(view.chat.mirrored == (side == PerchLeft));
        };
        open();
        testExpandedTargets(p,view,avatar);
        DockChatView *chat = view.chat;
        NSView *miss = findControl(chat,@"这个你还没告诉过我");
        assert(miss && !findControl(miss.superview, @"查看记忆"));
        press(chat,@"固定展开");
        [p lostFocus];
        assert(p.expanded && chat.pinned);
        press(chat,@"取消固定");
        if (side == PerchRight) {
            NSView *body = findControl(chat,@"故事里的小船");
            NSView *tech = findControl(chat,@"Perch Mock");
            assert(body && tech && body.hiddenOrHasHiddenAncestor && tech.hiddenOrHasHiddenAncestor);
            press(chat,@"查看记忆");
            spin(.25);
            assert(!body.hiddenOrHasHiddenAncestor && tech.hiddenOrHasHiddenAncestor);
            press(chat,@"技术详情");
            spin(.25);
            assert(!tech.hiddenOrHasHiddenAncestor);
            press(chat,@"查看记忆");
            spin(.25);
            assert(body.hiddenOrHasHiddenAncestor && tech.hiddenOrHasHiddenAncestor);
            NSTextView *editor = chat.editor;
            [editor setMarkedText:@"wan" selectedRange:NSMakeRange(3,0) replacementRange:NSMakeRange(NSNotFound,0)];
            assert(editor.hasMarkedText);
            [p sendEvent:key(p,36)];
            assert(!chat.streaming);
            [editor unmarkText];
            editor.string = @"继续";
            [p sendEvent:key(p,36,NSEventModifierFlagShift)];
            assert([editor.string containsString:@"\n"] && !chat.streaming);
            spin(.3);
            CGFloat two = NSHeight(editor.enclosingScrollView.frame);
            assert(two > 20 && two <= 44);
            [editor insertText:@"一\n二\n三\n四\n五" replacementRange:NSMakeRange(NSNotFound,0)];
            spin(.3);
            CGFloat four = NSHeight(editor.enclosingScrollView.frame);
            assert(four > two && four <= 84 && NSHeight(editor.frame) > four);
            [p sendEvent:key(p,36)];
            spin(.5);
            assert(chat.streaming && !editor.string.length && findControl(chat,@"风停"));
            press(chat,@"停止");
            assert(!chat.streaming);
            editor.string = @"晚舟";
            [p sendEvent:key(p,36)];
            assert(chat.streaming);
            [p sendEvent:key(p,53)];
        } else {
            [CATransaction flush];
            spin(.05);
            assert([view avatarAt:avatar.position]);
            mouse(p,NSEventTypeLeftMouseDown,avatar.position);
        }
        assert(!chat.streaming && !p.expanded && !p.canBecomeKeyWindow && !p.isKeyWindow);
        spin(.5);
        assert(NSEqualRects(p.frame,rest) && chat.hidden && view.expansion == 0);
        [p updatePointer:[p convertPointToScreen:{perch::dockX(1,side),5}]];
        assert(p.ignoresMouseEvents);
        open();
        [p lostFocus];
        assert(!p.expanded);
        spin(.5);
        assert(NSEqualRects(p.frame,rest));
    }
    [p close];
    [prefs removePersistentDomainForName:domain];
}

// Optional foreground-session soak. Exercise the production panel before
// sampling so text insertion, the animation timer and the stream all ran.
void residency(NSString *path) {
    NSString *domain = [@"org.uaetheria.side-dock.soak." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:path];
    assert(avatar);
    PerchView *view = [[PerchView alloc] initWithAvatar:avatar];
    PerchPanel *panel = [[PerchPanel alloc] initWithPerch:view preferences:prefs];
    [panel connectChat:[DockMockChatService new]];
    [panel present];
    @autoreleasepool {
        mouse(panel,NSEventTypeLeftMouseDown,{110,130});
        mouse(panel,NSEventTypeLeftMouseUp,{110,130});
        spin(.75);
        assert(panel.expanded && panel.firstResponder == view.chat.editor);
        view.chat.editor.string = @"继续";
        [view.chat.editor keyDown:key(panel,36)];
        spin(.45);
        assert(view.chat.streaming);
        [panel sendEvent:key(panel,53)];
        spin(1);
        assert(!panel.isKeyWindow && !panel.expanded && !view.chat.streaming && view.expansion == 0);
    }
    auto cpu = [] {
        struct rusage r{};
        assert(!getrusage(RUSAGE_SELF,&r));
        return r.ru_utime.tv_sec + r.ru_stime.tv_sec + (r.ru_utime.tv_usec + r.ru_stime.tv_usec)/1e6;
    };
    double start = CACurrentMediaTime(), baseline = cpu();
    NSTimer *sample = [NSTimer scheduledTimerWithTimeInterval:60 repeats:YES block:^(NSTimer *timer) {
        double elapsed = CACurrentMediaTime()-start, consumed = cpu()-baseline;
        mach_task_basic_info_data_t info{};
        mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
        assert(task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) == KERN_SUCCESS);
        NSLog(@"elapsed %.3f cpu %.4f (%.4f%%) resident %.2f MiB",elapsed,consumed,
              consumed*100/MAX(elapsed,1.),info.resident_size/1048576.);
        assert(!panel.expanded && !panel.canBecomeKeyWindow && !view.chat.streaming);
        if (elapsed >= 1800) {
            [timer invalidate];
            [NSApp stop:nil];
            [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined
                location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil
                subtype:0 data1:0 data2:0] atStart:NO];
        }
    }];
    [sample fire];
    [NSApp run];
    [panel close];
    [prefs removePersistentDomainForName:domain];
    assert(!panel.visible);
    NSLog(@"PASS closed");
}

void testPanel() {
    PerchAvatarLayer *badge = [[PerchAvatarLayer alloc] initWithPNG:nil];
    CountingView *view = [[CountingView alloc] initWithAvatar:badge];
    CALayer *root = view.subviews.lastObject.layer;
    CALayer *interior = root.sublayers.firstObject;
    assert(root.sublayers.lastObject == badge);
    assert([interior.sublayers.firstObject.name isEqual:@"mist"]);
    assert([view coversPoint:NSMakePoint(55, 142)]);
    assert(![view coversPoint:NSMakePoint(36, 108)]);
    assert(![view coversPoint:NSMakePoint(76, 97)]);
    assert(![view coversPoint:NSMakePoint(73, 109)]);
    [view displayExtension:perch::lift];
    assert([view coversPoint:NSMakePoint(73, 109)]);
    assert(![view coversPoint:NSMakePoint(62, 109)]);
    [view displayExtension:0];
    NSVisualEffectView *effect = (NSVisualEffectView *)view.subviews.firstObject;
    assert(effect.maskImage && effect.material == NSVisualEffectMaterialHUDWindow);
    assert(effect.blendingMode == NSVisualEffectBlendingModeBehindWindow);
    assert(effect.state == NSVisualEffectStateActive);
    NSBitmapImageRep *mask = [NSBitmapImageRep imageRepWithData:effect.maskImage.TIFFRepresentation];
    assert([mask colorAtX:mask.pixelsWide / 4 y:mask.pixelsHigh / 2].alphaComponent == 0);
    assert([mask colorAtX:mask.pixelsWide * 3 / 4 y:mask.pixelsHigh / 2].alphaComponent == 1);
    view.materialMode = PerchLight;
    assert(effect.material == NSVisualEffectMaterialPopover);
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchPanel *p = [[PerchPanel alloc] initWithPerch:view preferences:prefs];
    __block int taps = 0;
    __block PerchDockAnchor received;
    p.onExpandRequested = ^(PerchDockAnchor anchor) { received = anchor; ++taps; };
    [p present];
    assert(!p.canBecomeKeyWindow && !p.canBecomeMainWindow && !p.hasShadow && !p.opaque);
    assert(!p.keyWindow && p.level == NSFloatingWindowLevel);
    assert(p.styleMask & NSWindowStyleMaskNonactivatingPanel);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorCanJoinAllSpaces);
    assert(p.collectionBehavior & NSWindowCollectionBehaviorFullScreenAuxiliary);
    NSRect visible = p.dockAnchor.safeFrame;
    assert(p.dockAnchor.side == PerchRight && p.dockAnchor.appearance == PerchDark);
    assert(NSContainsRect(p.screen.visibleFrame, visible));
    NSRect start = p.frame;
    assert(NSMaxX(start) == NSMaxX(visible));
    [p updatePointer:NSMakePoint(-50000, -50000)];
    view.probes = 0;
    for (int i = 0; i < 10000; ++i) [p updatePointer:NSMakePoint(-50000 - i, -50000)];
    assert(view.probes == 0);
    NSPoint far = NSMakePoint(-50000, -50000);
    NSPoint glass = [p convertPointToScreen:NSMakePoint(110, 130)];
    [p observeMovement:far];
    [p observeMovement:far];
    [p sampleProximity:NSMakePoint(far.x + 1, far.y) at:CACurrentMediaTime()];
    assert(view.probes == 0);
    [p sampleProximity:glass at:CACurrentMediaTime()];
    assert(p.hovering && !p.ignoresMouseEvents);
    [p observeMovement:far];
    [p observeMovement:far];
    [p sampleProximity:far at:CACurrentMediaTime() + 1];
    [p sampleProximity:glass at:CACurrentMediaTime() + 2];
    assert(!p.hovering && p.ignoresMouseEvents); // settled far away, timer retired
    [p observeMovement:glass];
    assert(p.hovering && !p.ignoresMouseEvents);
    [p updatePointer:far];
    NSPanel *under = [[NSPanel alloc] initWithContentRect:start
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    under.releasedWhenClosed = NO;
    // Crop a full-sized synthetic editor to the panel's footprint. This exercises
    // native scrollbar geometry without bringing a real editor to the foreground.
    NSScrollView *editor = [NSScrollView new];
    editor.scrollerStyle = NSScrollerStyleLegacy;
    editor.hasVerticalScroller = YES;
    editor.documentView = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 100, 20000)];
    under.contentView.clipsToBounds = YES;
    [under.contentView addSubview:editor];
    under.level = p.level;
    [under orderFrontRegardless];
    [p orderWindow:NSWindowAbove relativeTo:under.windowNumber];
    [under display];
    [p display];
    [CATransaction flush];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.08]];
    expectTarget(p, NSMakePoint(10, 10), under);
    // The same scrollbar sits under the clear tips and under the solid waist.
    for (NSRect viewport : {visible, p.screen.frame}) {
        editor.frame = NSMakeRect(NSWidth(start) - NSWidth(viewport), NSMinY(viewport) - NSMinY(start),
                                  NSWidth(viewport), NSHeight(viewport));
        [editor tile];
        NSRect bar = [editor.verticalScroller convertRect:editor.verticalScroller.bounds toView:under.contentView];
        CGFloat trackX = NSMidX(bar);
        assert(trackX > 115 && trackX < 132);
        for (CGFloat y : {4., 8., 252., 256.}) {
            assert(NSPointInRect(NSMakePoint(trackX, y), bar));
            expectTarget(p, NSMakePoint(trackX, y), under);
        }
        expectTarget(p, NSMakePoint(trackX, 130), p);
    }
    expectTarget(p, NSMakePoint(112, 69), p);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert([view coversPoint:NSMakePoint(73, 109)]);
    assert(NSEqualPoints(p.dockAnchor.peakCenter, [p convertPointToScreen:NSMakePoint(63, 130)]));
    // A point beside the expanded arc stays visually active but lets clicks through.
    NSPoint outside = NSMakePoint(0, 69);
    for (int x = 112; x > 0; --x) {
        if (![view coversPoint:NSMakePoint(x, 69)]) { outside.x = x - 2; break; }
    }
    expectTarget(p, outside, under);
    assert(p.hovering);
    expectTarget(p, NSMakePoint(outside.x - 10, 69), under);
    assert(!p.hovering);
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    assert(![view coversPoint:NSMakePoint(73, 109)]);
    expectTarget(p, outside, under);
    assert(!p.hovering);
    expectTarget(p, NSMakePoint(55, 142), p);
    [under close];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidChangeScreenParametersNotification
                                                     object:NSApp];
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(114.5, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(114.5, 130));
    assert(taps == 1 && NSEqualRects(start, p.frame));
    assert(received.side == PerchRight && received.appearance == PerchDark);
    assert(NSEqualRects(received.safeFrame, visible) && NSEqualPoints(received.peakCenter, p.dockAnchor.peakCenter));
    if (!view.motionPaused) assert([interior.sublayers.lastObject animationForKey:@"tap"]);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(115, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(110, 130)); // A drag never becomes a tap again.
    assert(taps == 1 && NSEqualRects(start, p.frame));
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(110, 130));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(110, 135)); // no intervening drag event
    assert(taps == 1 && NSMinY(p.frame) == NSMinY(start) + 5);
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(55, 142));
    [p updatePointer:NSMakePoint(-900, -900)];
    assert(!p.ignoresMouseEvents);
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(-900, 9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMaxY(p.frame) == NSMaxY(visible));
    mouse(p, NSEventTypeLeftMouseDragged, NSMakePoint(300, -9999));
    assert(NSMaxX(p.frame) == NSMaxX(visible) && NSMinY(p.frame) == NSMinY(visible));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(300, -9999));
    assert(taps == 1 && [prefs doubleForKey:@"yRatio"] == 0);
    NSMenuItem *item = [NSMenuItem new];
    item.tag = PerchFollowSystem;
    [p selectAppearance:item];
    assert(view.materialMode == PerchFollowSystem && [prefs integerForKey:@"appearance"] == PerchFollowSystem);
    item.tag = PerchLight;
    [p selectAppearance:item];
    item.tag = PerchLeft;
    [p selectSide:item];
    assert(NSMinX(p.frame) == NSMinX(visible) && NSMinY(p.frame) == NSMinY(visible));
    assert([prefs integerForKey:@"dockSide"] == PerchLeft);
    assert([view coversPoint:NSMakePoint(20, 69)] && ![view coversPoint:NSMakePoint(112, 69)]);
    [p updatePointer:[p convertPointToScreen:NSMakePoint(20, 69)]];
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.50]];
    mouse(p, NSEventTypeLeftMouseDown, NSMakePoint(20, 69));
    mouse(p, NSEventTypeLeftMouseUp, NSMakePoint(20, 69));
    assert(taps == 2 && received.side == PerchLeft && received.appearance == PerchLight);
    assert(NSEqualPoints(received.peakCenter, NSMakePoint(NSMinX(visible) + 69, NSMinY(visible) + 130)));
    assert(NSEqualRects(received.safeFrame, visible));
    [p updatePointer:[p convertPointToScreen:NSMakePoint(112, 69)]];
    assert(p.ignoresMouseEvents);
    [p close];
    PerchView *restored = [[PerchView alloc] initWithAvatar:[[PerchAvatarLayer alloc] initWithPNG:nil]];
    p = [[PerchPanel alloc] initWithPerch:restored preferences:[[NSUserDefaults alloc] initWithSuiteName:domain]];
    [p present];
    assert(restored.materialMode == PerchLight && NSMinY(p.frame) == NSMinY(visible));
    assert(restored.dockSide == PerchLeft && NSMinX(p.frame) == NSMinX(visible));
    item.tag = PerchRight;
    [p selectSide:item];
    NSNotificationCenter *center = NSWorkspace.sharedWorkspace.notificationCenter;
    [center postNotificationName:NSWorkspaceScreensDidSleepNotification object:nil];
    assert(restored.motionPaused && p.ignoresMouseEvents);
    [center postNotificationName:NSWorkspaceScreensDidWakeNotification object:nil];
    assert(restored.motionPaused == NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion);
    [p resetPosition:nil];
    assert([prefs doubleForKey:@"yRatio"] == .5);
    assert(NSEqualRects(start, p.frame));
    [p setFrameOrigin:NSMakePoint(NSMinX(start) - 50, NSMinY(start))];
    [NSNotificationCenter.defaultCenter postNotificationName:NSApplicationDidChangeScreenParametersNotification
                                                     object:NSApp];
    assert(NSEqualRects(start, p.frame));
    [p close];
    [prefs removePersistentDomainForName:domain];
}
}

int main() {
    @autoreleasepool {
        testGeometry();
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSArray *args = NSProcessInfo.processInfo.arguments;
        if (args.count == 3 && [args[1] isEqual:@"--residency"]) {
            residency(args[2]);
            return 0;
        }
        testLiquid();
        testWhisper();
        puts("PASS liquid, expanded picking, private copy, key restoration, mirror, pin, blur, IME, Shift+Enter, stop, memory and disclosure");
        testService();
        testAlpha();
        testPanel();
        puts("PASS mirror, safe area, dock anchor, geometry, alpha, stack, motion, early return, scrollbar, hysteresis, tap/drag, restore, sleep/wake");
    }
}
