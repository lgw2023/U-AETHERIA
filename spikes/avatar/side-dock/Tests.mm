#import "DockScaleFixture.h"
#import "DockConstellation.h"
#import "DockSound.h"
#import "DockDSP.h"
#import "DockFeed.h"
#import "DockMarkdown.h"
#import "DockHaptics.h"
#import "ExpressionAudit.h"
#import <Carbon/Carbon.h>
#include <mach/mach.h>
#include <sys/resource.h>
#import "DockHotKey.h"
@interface DockHotKey (Tests)
+ (OSStatus)chooseIn:(NSUserDefaults *)prefs attempt:(OSStatus (^)(BOOL))attempt;
@end

#import "DockChatView.h"
#import "DockWhisperPanel.h"
#import "DockMockProactiveService.h"
#import "DockMockChatService.h"
#import "PerchGeometry.h"
#import "PerchAvatarLayer.h"
#import "PerchView.h"
#import "PerchPanel.h"
#include <cassert>

@interface DockChatView (RevocationTests)
- (void)sendOrStop:(id)sender;
@end

@interface ReceiptCounter : DockMockProactiveService
@property(nonatomic) NSUInteger receipts;
@end
@implementation ReceiptCounter
- (void)acknowledge:(DockWhisperItem *)item receipt:(DockWhisperReceipt)receipt {
    ++_receipts;
    [super acknowledge:item receipt:receipt];
}
@end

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

@interface FeedFixture : NSObject
@property(nonatomic) NSPasteboard *draggingPasteboard;
@property(nonatomic) NSPoint draggingLocation;
@end
@implementation FeedFixture
- (instancetype)init {
    if ((self = [super init])) _draggingPasteboard = [NSPasteboard pasteboardWithUniqueName];
    return self;
}
- (NSDragOperation)draggingSourceOperationMask { return NSDragOperationCopy; }
- (void)setString:(NSString *)value type:(NSPasteboardType)type {
    [_draggingPasteboard clearContents];
    assert([_draggingPasteboard setString:value forType:type]);
}
- (void)dealloc { [_draggingPasteboard releaseGlobally]; }
@end

@interface PerchPanel (Tests)
- (instancetype)initWithPerch:(PerchView *)view preferences:(NSUserDefaults *)preferences;
- (void)connectProactive:(id<DockProactiveService>)proactive;
- (BOOL)handlePanelKey:(NSEvent *)event;
- (void)observeDrag:(NSPoint)point;
- (NSMenu *)perchMenu;
- (void)motionChanged:(NSNotification *)note;
- (void)toggleHotKey:(id)sender;
- (void)toggleShift:(id)sender;
- (void)toggleChat:(id)sender;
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

// Use the real window notification path. Never change display preferences.
@interface ScalePanel : PerchPanel
@property(nonatomic) CGFloat simulatedScale;
@property(nonatomic) BOOL stationary;
@end
@implementation ScalePanel
// Keep the monitors installed. During the idle interval only, hold the
// synthetic pointer still regardless of unrelated desktop movement.
- (void)observeMovement:(NSPoint)point {
    if (!_stationary) [super observeMovement:point];
}
- (CGFloat)backingScaleFactor { return _simulatedScale ?: super.backingScaleFactor; }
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
        for (bool reduced : {true,false}) {
            CGPoint star = glintPoint(amount,PerchRight,reduced);
            CGPoint mirrored = glintPoint(amount,PerchLeft,reduced);
            assert(fabs(star.x+mirrored.x-width)<.001 && star.y == mirrored.y);
            assert(inGlass(path,{star.x+.4,star.y}) && !inGlass(path,{star.x-.4,star.y}));
        }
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
    CGRect compact = expandedFrame({PerchRight,safe,{0,300},PerchDark},true);
    CGRect blade = bladeFrame(safe,PerchRight);
    assert(morphDuration(compact,blade,1,1,compact,blade)==.36);
    assert(morphDuration(CGRectOffset(compact,0,10),compact,1,1,compact,blade)<.21);
    assert(morphDuration(compact,blade,.94,1,compact,blade)<.25);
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
    assert(front.position.x == 73 && front.affineTransform.a > 0 && front.affineTransform.c > 0);
    assert(CGPointEqualToPoint(front.position, plate.position));
    assert(CGAffineTransformEqualToTransform(front.affineTransform, plate.affineTransform));
    assert(CGRectContainsRect(pair.bounds, front.frame));
    pair.motionPaused = YES;
    [pair displayExtension:perch::lift];
    assert(front.position.x == 65 && front.affineTransform.a == 1);
    CALayer *beacon = root.sublayers[root.sublayers.count - 2];
    assert([beacon.name isEqual:@"beacon"] && beacon.contents && ![beacon animationForKey:@"breath"]);
    assert(beacon.position.x == 20 && !beacon.hidden);
    pair.frame = NSMakeRect(0,0,448,552);
    pair.expansion = 1;
    assert(beacon.hidden && front.position.x == 448-89 && CGPointEqualToPoint(front.position,plate.position));
    pair.expansion = 0;
    assert(!beacon.hidden);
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
    assert([avatar coversPointInParent:NSMakePoint(103, 106)]);
    assert(![avatar coversPointInParent:NSMakePoint(31, 106)]);
    single.frame = NSMakeRect(0,0,448,552);
    single.expansion = 1;
    assert(avatar.position.x == 448-101 && avatar.affineTransform.a > 0);
    single.dockSide = PerchRight;
    assert(avatar.position.x == 99);
}

void mouse(NSWindow *p, NSEventType type, NSPoint point) {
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
    NSString *chars = code == 53 ? @"\033" : code == 14 ? @"E" : @"\r";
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
    if (![b isKindOfClass:NSButton.class] || b.hiddenOrHasHiddenAncestor) NSLog(@"Cannot press %@, found %@",hint,b);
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
            NSRect blade = bladeFrame(safe,side);
            assert(NSContainsRect(safe,blade) && NSWidth(blade)-margin == 412);
            assert(NSMinY(blade)==NSMinY(safe)+14 && NSMaxY(blade)==NSMaxY(safe)-14);
            assert(side == PerchLeft ? NSMinX(blade)==NSMinX(safe) : NSMaxX(blade)==NSMaxX(safe));
            assert(NSWidth(bladeFrame(NSMakeRect(-250,0,240,h),side))==240);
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

void testWhisperRevocation() {
    NSString *domain = [@"org.uaetheria.side-dock.revoke." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    [prefs setBool:YES forKey:@"constellation"];
    DockMockChatService *chat = [DockMockChatService new];
    ReceiptCounter *first = [[ReceiptCounter alloc] initWithChat:chat];
    ReceiptCounter *second = [[ReceiptCounter alloc] initWithChat:chat];
    PerchView *view = [[PerchView alloc] initWithImages:@{}];
    PerchPanel *panel = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:[[DockRuntimeServices alloc] initWithChat:chat proactive:first voice:[DockMockVoiceInputService new]]];
    [panel present];
    auto replay = first.deliver;
    [first preview];
    DockWhisperPanel *pill = [panel valueForKey:@"pill"];
    assert(pill.visible);
    pill.choose(YES);
    BOOL fading = [panel valueForKey:@"fading"] != nil;
    [panel connectProactive:second];
    assert(!pill.visible && ![panel valueForKey:@"fading"] && first.receipts == 1);
    if (fading) assert(first.lastReceipt == DockWhisperSuppressed);
    DockWhisperItem *late = [[DockWhisperItem alloc] initWithText:@"已退役" memory:nil];
    replay(late);
    replay(late);
    assert(first.receipts == 2 && first.lastReceipt == DockWhisperSuppressed);
    assert(!second.receipts && ![panel valueForKey:@"item"]);
    [second preview];
    assert([panel valueForKey:@"pill"]);
    [second invalidate];
    assert(![panel valueForKey:@"pill"] && second.receipts == 1 && second.lastReceipt == DockWhisperSuppressed);
    ReceiptCounter *third = [[ReceiptCounter alloc] initWithChat:chat];
    [panel connectProactive:third];
    [panel openChat];
    spin(.6);
    view.chat.editor.string = @"撤权测试";
    [view.chat sendOrStop:nil];
    [view.chat handleShortcut:@"2" repeated:NO];
    assert(view.chat.streaming && [view.chat valueForKey:@"sky"]);
    [third invalidate];
    assert(!view.chat.streaming && ![view.chat valueForKey:@"sky"] && !view.chat.browsing);
    assert(![[[view.chat valueForKey:@"timeline"] subviews] count]);
    [panel close];
    assert(second.receipts == 1 && !third.deliver && !third.revoked);
    [prefs removePersistentDomainForName:domain];
}

void testWhisper() {
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:nil];
    PerchView *view = [[PerchView alloc] initWithAvatar:avatar];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:fixtureServices([DockMockChatService new])];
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
            assert(!findControl(chat,@"故事里的小船") && !findControl(chat,@"Perch Mock"));
            press(chat,@"查看记忆");
            spin(.25);
            NSView *body = findControl(chat,@"故事里的小船");
            NSView *tech = findControl(chat,@"Perch Mock");
            assert(body && tech);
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

void testShortcutSelection() {
    NSString *domain = [@"org.uaetheria.side-dock.keys." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    NSMutableArray *calls = [NSMutableArray array];
    OSStatus (^occupied)(BOOL) = ^OSStatus(BOOL shift) {
        [calls addObject:@(shift)];
        return shift ? noErr : eventHotKeyExistsErr;
    };
    assert([DockHotKey chooseIn:prefs attempt:^OSStatus(BOOL shift) {
        assert(!shift); return paramErr;
    }] == paramErr);
    assert(![prefs objectForKey:@"hotKeyShift"]);
    assert([DockHotKey chooseIn:prefs attempt:occupied] == noErr);
    assert(([calls isEqual:@[@NO,@YES]]) && [prefs boolForKey:@"hotKeyShift"]);
    assert([DockHotKey chooseIn:prefs attempt:^OSStatus(BOOL shift) {
        assert(!shift); return noErr;
    }] == noErr && ![prefs boolForKey:@"hotKeyShift"]);
    [prefs removeObjectForKey:@"hotKeyAutomatic"];
    [calls removeAllObjects];
    assert([DockHotKey chooseIn:prefs attempt:occupied] == eventHotKeyExistsErr);
    assert([calls isEqual:@[@NO]]);
    [prefs setBool:YES forKey:@"hotKeyShift"];
    [calls removeAllObjects];
    assert([DockHotKey chooseIn:prefs attempt:occupied] == noErr && [calls isEqual:@[@YES]]);
    [prefs removePersistentDomainForName:domain];
}

void testEditingFocus() {
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    PerchView *view = [[PerchView alloc] initWithAvatar:[[PerchAvatarLayer alloc] initWithPNG:nil]];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:fixtureServices([DockMockChatService new])];
    view.motionPaused = YES;
    [p present];
    [p toggleChat:nil];
    DockChatView *chat = view.chat;
    [chat.editor insertText:@"晚舟" replacementRange:NSMakeRange(NSNotFound,0)];
    view.motionPaused = NO;
    [p toggleBlade];
    assert([p valueForKey:@"transition"]);
    [p sendEvent:key(p,36,NSEventModifierFlagShift)];
    assert([chat.editor.string isEqual:@"晚舟\n"]);
    spin(.45);
    press(chat,@"记忆星匣");
    NSTextField *search = [chat valueForKey:@"search"];
    NSTextView *field = (NSTextView *)search.currentEditor;
    [field insertText:@"银杏" replacementRange:NSMakeRange(NSNotFound,0)];
    field.selectedRange = NSMakeRange(1,0);
    [p resetPosition:nil];
    assert(field && search.currentEditor == field && p.firstResponder == field);
    assert(NSEqualRanges(field.selectedRange,NSMakeRange(1,0)) && [field.string isEqual:@"银杏"]);
    [p toggleBlade];
    [p sendEvent:key(p,36,NSEventModifierFlagShift)];
    assert([chat.editor.string isEqual:@"晚舟\n\n"] && p.firstResponder == chat.editor);
    spin(.45);
    press(chat,@"固定展开");
    [p orderOut:nil];
    [p orderFrontRegardless];
    assert(p.expanded && !p.isKeyWindow);
    [p resetPosition:nil];
    assert(p.expanded && !p.isKeyWindow);

    // A click elsewhere during a pinned reopen also cancels delayed activation.
    view.motionPaused = YES;
    [p collapse];
    view.motionPaused = NO;
    [p toggleChat:nil];
    [p lostFocus];
    spin(.55);
    assert(p.expanded && !p.isKeyWindow);
    assert([chat.editor.string isEqual:@"晚舟\n\n"]);
    [p close];
    [prefs removePersistentDomainForName:domain];
}

void testBlade() {
    NSString *domain = [@"org.uaetheria.side-dock.tests." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchAvatarLayer *avatar = [[PerchAvatarLayer alloc] initWithPNG:nil];
    PerchView *view = [[PerchView alloc] initWithAvatar:avatar];
    DockMockChatService *service = [DockMockChatService new];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:fixtureServices(service)];
    [p present];
    NSMenu *menu = p.perchMenu;
    assert([menu.itemArray.firstObject.title containsString:@"展开对话"]);
    BOOL shift = [prefs boolForKey:@"hotKeyShift"];
    assert([menu.itemArray.firstObject.title containsString:shift ? @"⌃⌥⇧Space" : @"⌃⌥Space"]);
    // Pin this key for the exclusive-registration conflict fixture below.
    [p toggleShift:nil];
    [p toggleShift:nil];
    assert([prefs boolForKey:@"hotKeyShift"] == shift && ![prefs boolForKey:@"hotKeyAutomatic"]);
    UInt32 modifiers = controlKey | optionKey | (shift ? shiftKey : 0);
    BOOL available = [p.perchMenu.itemArray[1].title containsString:@"已启用"];
    NSLog(@"%@ %@",p.perchMenu.itemArray.firstObject.title,p.perchMenu.itemArray[1].title);
    if (available) {
        // Send a Carbon command to our own handler, never synthesize a global keystroke.
        EventHotKeyID identifier = {'UaSD',1};
        EventRef event = nullptr;
        assert(CreateEvent(nullptr,kEventClassKeyboard,kEventHotKeyPressed,0,0,&event) == noErr);
        assert(SetEventParameter(event,kEventParamDirectObject,typeEventHotKeyID,
            sizeof(identifier),&identifier) == noErr);
        assert(SendEventToEventTarget(event,GetApplicationEventTarget()) == noErr);
        assert(p.expanded);
        spin(.1);
        assert(SendEventToEventTarget(event,GetApplicationEventTarget()) == noErr);
        assert(!p.expanded);
        ReleaseEvent(event);
        spin(.5);
    }
    [p toggleHotKey:nil];
    assert(![prefs boolForKey:@"hotKeyEnabled"] && [p.perchMenu.itemArray[1].title containsString:@"已关闭"]);
    EventHotKeyRef blocker = nullptr;
    OSStatus occupied = RegisterEventHotKey(kVK_Space,modifiers,{'UaTS',2},
        GetApplicationEventTarget(),kEventHotKeyExclusive,&blocker);
    NSLog(@"conflict fixture registration %d",(int)occupied);
    if (available) assert(occupied == noErr);
    [p toggleHotKey:nil];
    assert([prefs boolForKey:@"hotKeyEnabled"] && [p.perchMenu.itemArray[1].title containsString:@"不可用"]);
    if (blocker) assert(UnregisterEventHotKey(blocker) == noErr);
    [p toggleHotKey:nil];
    [p toggleHotKey:nil];
    if (available) assert([p.perchMenu.itemArray[1].title containsString:@"已启用"]);
    NSLog(@"Carbon registration %@, fallback and preference OK",available ? @"active" : @"occupied");

    for (PerchDockSide side : {PerchRight,PerchLeft}) {
        view.motionPaused = side == PerchLeft;
        NSMenuItem *item = [NSMenuItem new];
        item.tag = side;
        [p selectSide:item];
        NSRect rest = p.frame;
        [p toggleChat:nil];
        spin(.55);
        NSRect whisper = p.frame;
        DockChatView *chat = view.chat;
        assert(!p.blade && p.expanded && chat.editor == p.firstResponder);
        for (NSString *hint in @[@"固定展开",@"展开侧刃",@"收起  Esc"]) {
            NSButton *b = (NSButton *)findControl(chat,hint);
            assert(b.image && NSWidth(b.frame)==24 && NSHeight(b.frame)==24);
        }
        press(chat,@"展开侧刃");
        assert(p.blade);
        if (!view.motionPaused) {
            spin(.1);
            assert(!NSEqualRects(whisper,p.frame) && NSContainsRect(p.dockAnchor.safeFrame,p.frame));
            spin(.4);
        }
        [view layoutSubtreeIfNeeded];
        assert(NSEqualRects(p.frame,perch::bladeFrame(p.dockAnchor.safeFrame,side)));
        assert(p.expanded && chat.blade && chat.window == p && p.isKeyWindow);
        assert(((NSButton *)findControl(chat,@"收窄侧刃")).image);
        if (side == PerchRight) {
            chat.editor.string = @"晚舟草稿";
            press(chat,@"切换会话");
            press(chat,@"日常碎片");
            assert(!chat.editor.string.length && [service.currentConversation.title isEqual:@"日常碎片"]);
            chat.editor.string = @"碎片草稿";
            press(chat,@"切换会话");
            press(chat,@"新建会话");
            assert(service.conversations.count == 4 && !chat.editor.string.length);
            press(chat,@"切换会话");
            press([chat valueForKey:@"threads"],@"晚舟的故事");
            assert([chat.editor.string isEqual:@"晚舟草稿"]);
            press(chat,@"记忆星匣");
            NSTextField *filter = (NSTextField *)[chat valueForKey:@"search"];
            assert(filter.currentEditor && chat.editor.hiddenOrHasHiddenAncestor);
            [(NSTextView *)filter.currentEditor insertText:@"银杏" replacementRange:NSMakeRange(NSNotFound,0)];
            spin(.12);
            NSView *timeline = [chat valueForKey:@"timeline"];
            assert(timeline.subviews.count == 1 && findControl(timeline,@"秋天的书签"));
            press(timeline,@"技术详情");
            assert(!findControl(timeline,@"Perch Mock").hiddenOrHasHiddenAncestor);
            press(timeline,@"回到对应对话");
            spin(.36);
            assert([service.currentConversation.title isEqual:@"日常碎片"]);
            assert([chat.editor.string isEqual:@"碎片草稿"] && chat.editor == p.firstResponder);
            NSView *body = findControl(chat,@"那本旧诗集");
            assert(body && !body.hiddenOrHasHiddenAncestor && !NSIsEmptyRect(body.visibleRect));
        }
        press(chat,@"收窄侧刃");
        spin(.44);
        assert(!p.blade && p.expanded && NSEqualRects(whisper,p.frame));
        [p sendEvent:key(p,14,NSEventModifierFlagCommand|NSEventModifierFlagShift)];
        spin(.45);
        assert(p.blade);
        if (side == PerchRight) {
            press(chat,@"记忆星匣");
            [p sendEvent:key(p,53)];
        } else {
            [CATransaction flush];
            spin(.08);
            mouse(p,NSEventTypeLeftMouseDown,avatar.position);
        }
        assert(!p.expanded && !p.blade && !p.canBecomeKeyWindow && !p.keyWindow);
        spin(.5);
        assert(NSEqualRects(p.frame,rest) && !chat.blade && chat.hidden);
        [p updatePointer:[p convertPointToScreen:{perch::dockX(1,side),5}]];
        assert(p.ignoresMouseEvents && p.firstResponder != chat.editor);
        NSPanel *under = [[NSPanel alloc] initWithContentRect:rest
            styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
            backing:NSBackingStoreBuffered defer:NO];
        under.releasedWhenClosed = NO;
        under.level = p.level;
        [under orderFrontRegardless];
        [p orderWindow:NSWindowAbove relativeTo:under.windowNumber];
        expectTarget(p,{perch::dockX(1,side),5},under);
        expectTarget(p,{perch::dockX(112,side),130},p);
        [under close];
    }
    [p close];
    if (available) {
        EventHotKeyRef check = nullptr;
        assert(RegisterEventHotKey(kVK_Space,modifiers,{'UaTS',3},
            GetApplicationEventTarget(),kEventHotKeyExclusive,&check) == noErr);
        assert(UnregisterEventHotKey(check) == noErr);
    }
    [prefs removePersistentDomainForName:domain];
}

void checkQuiet(PerchPanel *p, PerchView *v) {
    assert(!p.expanded && !p.blade && !p.isKeyWindow && !p.canBecomeKeyWindow);
    assert(!v.chat.streaming && v.expansion == 0 && v.chat.hidden);
    assert(![v.chat valueForKey:@"animation"] && ![p valueForKey:@"transition"]);
    CALayer *rest = [v valueForKey:@"rest"];
    assert(rest.opacity == 0 && !rest.animationKeys.count);
    assert(!v.hoveringRest && ![(CALayer *)[v valueForKey:@"palmLight"] opacity]);
    for (NSString *key in @[@"restContact",@"glint",@"bloom",@"ripple",@"gripLight",@"palmLight",@"catchLight"])
        assert(![(CALayer *)[v valueForKey:key] animationKeys].count);
    for (NSString *key in @[@"star",@"spark",@"send"])
        assert(![(NSView *)[v.chat valueForKey:key] layer].animationKeys.count);
}

void testExpressions(NSBitmapImageRep *rep, NSString *base) {
    NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSFileManager *files = NSFileManager.defaultManager;
    assert([files createDirectoryAtPath:dir withIntermediateDirectories:NO attributes:nil error:nil]);
    auto save = ^(NSString *name) {
        NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        assert([png writeToFile:[dir stringByAppendingPathComponent:name] atomically:YES]);
    };
    for (NSInteger i = 0; i <= DockExpressionBlink; ++i) {
        NSString *name = DockExpressionName((DockExpressionState)i);
        for (int y = 10; y < 60; ++y) for (int x = 20; x < 80; ++x)
            rep.bitmapData[(100*y+x)*4] = 35*(i+1);
        save([NSString stringWithFormat:@"perch-%@.png",name]);
        if (i != DockExpressionThinking) save([NSString stringWithFormat:@"rest-%@.png",name]);
    }
    save(@"rest-happy-back.png");
    save(@"perch-curious-back.png");
    // An otherwise decodable image with a displaced finger must be rejected.
    for (int y = 156; y < 160; ++y) for (int x = 41; x < 60; ++x) rep.bitmapData[(100*y+x)*4+3] = 0;
    save(@"rest-thinking.png");
    PerchView *v = [[PerchView alloc] initWithImages:@{@"avatarImage":base,@"expandedAvatarImage":base,
        @"expressionDir":dir}];
    PerchView *plain = [[PerchView alloc] initWithImages:@{@"avatarImage":base,@"expandedAvatarImage":base}];
    assert([files removeItemAtPath:dir error:nil]);
    v.motionPaused = plain.motionPaused = NO;
    v.chat = [[DockChatView alloc] initWithServices:fixtureServices([DockMockChatService new])];
    PerchAvatarLayer *peek = [v valueForKey:@"avatar"], *rest = [v valueForKey:@"rest"];
    CALayer *palm = [v valueForKey:@"palmLight"], *grip = [v valueForKey:@"gripLight"];
    assert(peek.hasBlink && rest.hasBlink && palm && grip && ![v valueForKey:@"blink"]);
    v.whispering = YES;
    assert(v.expression == DockExpressionCurious && [(CALayer *)[v valueForKey:@"back"] contents]);
    assert(fabs([peek animationForKey:kCATransition].duration-.16)<1e-6);
    v.hoveringPerch = YES;
    NSTimer *timer = [v valueForKey:@"blink"];
    assert(timer.fireDate.timeIntervalSinceNow > 4.1 && timer.fireDate.timeIntervalSinceNow <= 7.8);
    [timer fire];
    assert(v.expression == DockExpressionBlink);
    spin(.18);
    assert(v.expression == DockExpressionCurious);
    v.hoveringPerch = NO;
    v.whispering = NO;
    assert(![v valueForKey:@"blink"] && v.expression == DockExpressionNeutral);
    v.frame = plain.frame = NSMakeRect(0,0,448,586);
    v.expansion = plain.expansion = 1;
    assert([v valueForKey:@"blink"] && ![plain valueForKey:@"blink"]);
    for (PerchDockSide side : {PerchLeft,PerchRight}) {
        v.dockSide = plain.dockSide = side;
        for (NSInteger i = 0; i <= DockExpressionBlink; ++i) {
            [v showExpression:(DockExpressionState)i];
            for (NSString *key in @[@"avatar",@"rest",@"palmLight",@"gripLight",@"restContact",@"contact"]) {
                CALayer *a = [v valueForKey:key], *b = [plain valueForKey:key];
                assert(CGPointEqualToPoint(a.position,b.position) && CGPointEqualToPoint(a.anchorPoint,b.anchorPoint));
                assert(CGRectEqualToRect(a.bounds,b.bounds) && CATransform3DEqualToTransform(a.transform,b.transform));
            }
            assert(rest.contents == [(CALayer *)[v valueForKey:@"restContact"] contents]);
            assert(peek.contents == [(CALayer *)[v valueForKey:@"contact"] contents]);
            assert(([(CALayer *)[v valueForKey:@"restBack"] contents] != nil) == (i==DockExpressionHappy));
            assert((!rest.usingSlot) == (i==DockExpressionThinking));
        }
    }
    timer = [v valueForKey:@"blink"];
    v.motionPaused = YES;
    assert(!timer.valid && ![v valueForKey:@"blink"] && ![rest animationForKey:kCATransition]);
    v.motionPaused = NO;
    v.chat.feedback(DockTyping);
    assert(v.expression == DockExpressionListening);
    v.chat.feedback(DockThinking);
    assert(v.expression == DockExpressionThinking && ![v valueForKey:@"releaseMood"]);
    v.chat.feedback(DockRemembered);
    assert(v.expression == DockExpressionHappy);
    spin(1.9);
    assert(v.expression == DockExpressionNeutral);
    v.expansion = 0;
    assert(![v valueForKey:@"blink"] && ![v valueForKey:@"releaseMood"]);
}

void testDiscovery(NSString *dir) {
    NSFileManager *files = NSFileManager.defaultManager;
    // Exercise both real entry points without starting an app or inspecting local art.
    for (NSString *script in @[@"launch.sh",@"栖光三态.command"])
        assert([files copyItemAtPath:script toPath:[dir stringByAppendingPathComponent:script] error:nil]);
    NSString *stub = [dir stringByAppendingPathComponent:@"open"];
    assert([@"#!/bin/bash\nprintf '%s\\n' \"$@\"\n" writeToFile:stub atomically:YES encoding:NSUTF8StringEncoding error:nil]);
    assert([files setAttributes:@{NSFilePosixPermissions:@0700} ofItemAtPath:stub error:nil]);
    auto run = ^(NSString *script) {
        NSTask *task = [NSTask new];
        task.executableURL = [NSURL fileURLWithPath:[dir stringByAppendingPathComponent:script]];
        task.environment = @{@"PATH":[dir stringByAppendingString:@":/bin:/usr/bin"],
                             @"PERCH_APP":@"fixture.app",@"PERCH_ART_DIR":dir};
        NSPipe *out = [NSPipe pipe];
        task.standardOutput = out;
        task.standardError = NSFileHandle.fileHandleWithNullDevice;
        assert([task launchAndReturnError:nil]);
        [task waitUntilExit];
        assert(task.terminationStatus==0);
        return [[NSString alloc] initWithData:out.fileHandleForReading.readDataToEndOfFile encoding:NSUTF8StringEncoding];
    };
    NSString *slots = [dir stringByAppendingPathComponent:@"expressions"];
    assert(![run(@"launch.sh") containsString:@"-expressionDir"]);
    assert([files createDirectoryAtPath:slots withIntermediateDirectories:NO attributes:nil error:nil]);
    assert(![run(@"栖光三态.command") containsString:@"-expressionDir"]);
    NSString *base = [dir stringByAppendingPathComponent:@"qiguang-dock-rest.png"];
    assert([files copyItemAtPath:base toPath:[slots stringByAppendingPathComponent:@"rest-unknown.png"] error:nil]);
    assert(![run(@"launch.sh") containsString:@"-expressionDir"]);
    assert([files copyItemAtPath:base toPath:[slots stringByAppendingPathComponent:@"rest-blink.png"] error:nil]);
    for (NSString *script in @[@"launch.sh",@"栖光三态.command"])
        assert([run(script) containsString:[@"-expressionDir\n" stringByAppendingString:slots]]);
}

void testLargePack() {
    NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSFileManager *files = NSFileManager.defaultManager;
    assert([files createDirectoryAtPath:dir withIntermediateDirectories:NO attributes:nil error:nil]);
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:2048 pixelsHigh:2048 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:8192 bitsPerPixel:32];
    auto pixel = ^(int x,int y) { return rep.bitmapData + y*8192 + x*4; };
    memset(rep.bitmapData,0,2048*8192);
    for (int y=0;y<2048;++y) for (int x=0;x<2048;++x)
        if ((x<1984 && y<1984) || (x>=800 && x<1120) || (y>=800 && y<1120))
            pixel(x,y)[3] = 255;
    auto write = ^(NSString *name) {
        NSString *file = [dir stringByAppendingPathComponent:name];
        assert([[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:file atomically:YES]);
        return file;
    };
    NSString *base = write(@"qiguang-dock-rest.png");
    NSString *peek = write(@"qiguang-perch-peek.png");
    testDiscovery(dir);
    NSString *slots = [dir stringByAppendingPathComponent:@"expressions"];
    pixel(1000,1100)[0] = 175;
    NSString *good = write(@"expressions/rest-happy.png");
    assert(auditExpression(base,good,NO));
    fprintf(stderr,"Expect three rejections: ornament, palm, shifted canvas\n");
    pixel(1430,300)[0] = 180;
    assert(!auditExpression(base,write(@"hair-shift.png"),NO));
    pixel(1430,300)[0] = 0;
    pixel(920,2012)[0] = 155;
    assert(!auditExpression(base,write(@"hand-shift.png"),NO));
    pixel(920,2012)[0] = 0;
    for (int y=0;y<2048;++y) {
        memmove(pixel(12,y),pixel(0,y),2036*4);
        memset(pixel(0,y),0,12*4);
    }
    assert(!auditExpression(base,write(@"expressions/rest-thinking.png"),NO));
    PerchView *v = [[PerchView alloc] initWithImages:@{@"avatarImage":peek,@"expandedAvatarImage":base,
                                                       @"expressionDir":slots}];
    assert(v.slotCount == 2 && [v hasSlot:DockExpressionHappy resting:YES]);
    PerchAvatarLayer *rest = [v valueForKey:@"rest"];
    for (BOOL vertical : {YES,NO}) {
        CGFloat scale = NSWidth(rest.bounds);
        CGFloat edge = [rest registrationEdgeVertical:vertical];
        assert(fabs(edge-(vertical ? 1984./2048 : 64./2048))*scale < .5);
        NSArray *spans = [rest contactSpansVertical:vertical];
        assert(spans.count==1);
        NSPoint span = [spans[0] pointValue];
        assert(fabs(span.x-(vertical ? 928. : 800.)/2048)*scale < .5);
        assert(fabs(span.y-(vertical ? 1248. : 1120.)/2048)*scale < .5);
    }
    // Switch with no files left on disk. All copies must already be decoded.
    assert([files removeItemAtPath:dir error:nil]);
    for (DockExpressionState state : {DockExpressionHappy,DockExpressionBlink,DockExpressionThinking}) {
        [v showExpression:state];
        assert(rest.usingSlot == (state!=DockExpressionThinking));
        CGImageRef image = (__bridge CGImageRef)rest.contents;
        assert(CGImageGetWidth(image)==324 && CGImageGetHeight(image)==324);
        assert(CGImageGetBytesPerRow(image)*CGImageGetHeight(image)<512*1024);
    }
}

void testPoses() {
    @autoreleasepool { testLargePack(); }
    puts("PASS 2K cache, subpoint registration, audit, launch discovery and fallback");
    using namespace perch;
    // Long straight edges with deliberate finger overhang on both axes.
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:100 pixelsHigh:160 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:400 bitsPerPixel:32];
    memset(rep.bitmapData,0,64000);
    for (int y = 0; y < 160; ++y) for (int x = 0; x < 100; ++x) {
        if ((x < 96 && y < 156) || (x > 40 && x < 60) || (y > 60 && y < 79))
            rep.bitmapData[(100*y+x)*4+3] = 255;
    }
    NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    assert([[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES]);
    testExpressions(rep,path);
    NSDictionary *options = @{@"avatarImage":path,@"expandedAvatarImage":path};
    PerchView *v = [[PerchView alloc] initWithImages:options];
    assert(v.dualPose);
    PerchAvatarLayer *raw = [[PerchAvatarLayer alloc] initWithPNG:path];
    NSArray *grips = [raw contactSpansVertical:YES], *palms = [raw contactSpansVertical:NO];
    assert(grips.count==1 && palms.count==1);
    assert(NSEqualPoints([grips[0] pointValue],NSMakePoint(81./160,99./160)));
    assert(NSEqualPoints([palms[0] pointValue],NSMakePoint(.41,.60)));
    assert(![[[PerchAvatarLayer alloc] initWithPNG:nil] contactSpansVertical:NO].count);
    CALayer *grip = [v valueForKey:@"gripLight"], *palm = [v valueForKey:@"palmLight"];
    CALayer *reflection = [v valueForKey:@"catchLight"];
    assert(grip.contents && palm.contents && reflection.mask);
    PerchView *layered = [[PerchView alloc] initWithImages:@{@"avatarImage":path,@"avatarBackImage":path,
        @"expandedAvatarImage":path,@"expandedAvatarBackImage":path}];
    assert([layered valueForKey:@"back"] && [layered valueForKey:@"restBack"]);
    layered.frame = NSMakeRect(0,0,290,423);
    layered.expansion = .5;
    for (NSString *name in @[@"restBack",@"back"]) {
        CALayer *plate = [layered valueForKey:name];
        CALayer *front = [layered valueForKey:[name isEqual:@"back"] ? @"avatar" : @"rest"];
        assert(CGPointEqualToPoint(plate.position,front.position));
        assert(CGPointEqualToPoint(plate.anchorPoint,front.anchorPoint));
        assert(CGAffineTransformEqualToTransform(plate.affineTransform,front.affineTransform));
        assert(fabs(plate.opacity-.56*front.opacity)<1e-5);
    }
    assert((![[[PerchView alloc] initWithImages:@{@"avatarImage":path,@"expandedAvatarImage":@"missing"}] dualPose]));
    [NSFileManager.defaultManager removeItemAtPath:path error:nil];
    CALayer *peek = [v valueForKey:@"avatar"], *rest = [v valueForKey:@"rest"];
    assert(fabs(peek.anchorPoint.x-.96)<.001 && fabs(rest.anchorPoint.y-.025)<.001);
    v.motionPaused = NO;
    for (PerchDockSide side : {PerchRight,PerchLeft}) {
        v.dockSide = side;
        for (CGFloat amount : {0.,lift}) {
            [v displayExtension:amount];
            assert(fabs(peek.position.x-dockX(width,side))<.001 && peek.affineTransform.a*direction(side)>0);
            assert(NSMinY(peek.frame)>0 && NSMaxY(peek.frame)<height);
            assert(grip.superlayer==peek && !grip.animationKeys.count);
            assert(fabs(grip.position.x-peek.anchorPoint.x*NSWidth(peek.bounds))<.001);
            assert(grip.opacity > 0 && !palm.opacity && (reflection.opacity > 0)==(amount > 0));
            CGPoint star = [(CALayer *)[v valueForKey:@"beacon"] position];
            assert(CGPointEqualToPoint(star,glintPoint(amount,side,false)));
            assert(![v coversPoint:CGPointMake(star.x-5*direction(side),star.y)]);
        }
        for (CGFloat t : {0.,.52,1.,.52,0.}) {
            v.frame = NSMakeRect(0,0,mix(width,expandedWidth,t),mix(height,expandedHeight+restInset,t));
            v.expansion = t;
            assert(fabs(rest.opacity+peek.opacity-1)<1e-5);
            if (!t) assert(!rest.opacity && peek.opacity==1);
            else if (t < 1) {
                assert(fabs(rest.opacity-.5)<1e-5);
                assert(!palm.opacity && !grip.opacity && !reflection.opacity);
            }
            else {
                assert(rest.opacity==1 && !peek.opacity && rest.affineTransform.a>0);
                assert(CGPointEqualToPoint(palm.position,rest.position) && palm.opacity && !grip.opacity);
                assert(CGRectGetMaxY(palm.frame) == rest.position.y);
                // Fade the reflection before its sampling strip ends on the curved shoulder.
                CGFloat inward = side==PerchRight ? NSMinX(reflection.frame) : NSWidth(v.frame)-NSMaxX(reflection.frame);
                assert(inward >= margin+14 && NSMinY(reflection.frame) <= rest.position.y-14);
                CGFloat y = NSHeight(v.bounds)-ledge;
                assert(fabs(rest.position.y-y)<.001 && NSMinY(rest.frame)<y && NSMaxY(rest.frame)<NSHeight(v.bounds));
                CGPathRef path = liquid(v.frame.size,lift,t,true,side,true);
                for (CGFloat dx : {-22.,0.,22.}) {
                    assert(CGPathContainsPoint(path,nullptr,{rest.position.x+dx,y-.1},false));
                    assert(!CGPathContainsPoint(path,nullptr,{rest.position.x+dx,y+.1},false));
                }
                CGPathRelease(path);
            }
        }
    }
    NSString *domain = [@"org.uaetheria.side-dock.poses." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:v preferences:prefs
        services:fixtureServices([DockMockChatService new])];
    [p present];
    NSRect home = p.frame;
    NSPoint glass = [p convertPointToScreen:{110,130}];
    for (int i=0;i<3;++i) {
        [p updatePointer:glass];
        spin(.04);
        [p updatePointer:{-50000,-50000}];
        assert(!p.hovering && p.ignoresMouseEvents);
    }
    [p updatePointer:glass];
    spin(.11);
    [p toggleChat:nil];
    spin(.09);
    NSRect interrupted = p.frame;
    assert(v.expansion>0 && v.expansion<1);
    [p toggleChat:nil];
    assert(NSEqualRects(interrupted,p.frame));
    spin(.44);
    checkQuiet(p,v);
    assert(NSEqualRects(home,p.frame));
    [p toggleChat:nil];
    spin(.56);
    [p toggleBlade];
    spin(.075);
    interrupted = p.frame;
    [p toggleBlade];
    assert(NSEqualRects(interrupted,p.frame));
    spin(.4);
    assert(!p.blade && p.isKeyWindow && p.firstResponder==v.chat.editor);
    NSPoint face = [p convertPointToScreen:{rest.position.x,rest.position.y+38}];
    NSPoint away = {-50000,-50000};
    [p updatePointer:away];
    float quiet = palm.opacity;
    [p updatePointer:face];
    assert(v.hoveringRest && palm.opacity > quiet && [palm animationForKey:@"touch"]);
    [p updatePointer:away];
    assert(!v.hoveringRest && palm.opacity==quiet && p.ignoresMouseEvents);
    [p updatePointer:face];
    v.motionPaused = YES;
    assert(!palm.animationKeys.count && !reflection.animationKeys.count && !grip.animationKeys.count);
    [p updatePointer:away];
    [p updatePointer:face];
    assert(v.hoveringRest && !palm.animationKeys.count && !reflection.animationKeys.count);
    [p updatePointer:away];
    v.motionPaused = NO;
    DockChatView *chat = v.chat;
    NSView *star = [chat valueForKey:@"star"];
    CALayer *glint = [v valueForKey:@"glint"];
    [chat.editor insertText:@"晚舟" replacementRange:NSMakeRange(NSNotFound,0)];
    CAKeyframeAnimation *tilt = (CAKeyframeAnimation *)[rest animationForKey:@"listen"];
    assert(v.expression == DockExpressionListening);
    assert(tilt && fabs([tilt.values[1] doubleValue]+M_PI/120)<1e-5);
    assert(fabs(tilt.duration*[tilt.keyTimes[2] doubleValue]-1.5)<1e-5);
    [CATransaction flush];
    spin(.42);
    // Reading the presentation tree also lets CA retire completed keys
    // when this test drives NSRunLoop outside the normal NSApplication pump.
    assert(rest.presentationLayer.affineTransform.b < -.01);
    spin(1.65);
    assert(fabs(rest.presentationLayer.affineTransform.b)<.001);
    [CATransaction flush];
    assert(![rest animationForKey:@"listen"]);
    [p sendEvent:key(p,36)];
    assert(v.expression == DockExpressionThinking);
    assert(chat.streaming && [rest animationForKey:@"thinking"] && [star.layer animationForKey:@"pulse"]);
    for (int i=0; i<100 && chat.streaming; ++i) spin(.025);
    assert(!chat.streaming && ![rest animationForKey:@"thinking"] && ![star.layer animationForKey:@"pulse"]);
    assert(v.expression == DockExpressionHappy);
    assert([rest animationForKey:@"nod"] && [glint animationForKey:@"memory"].duration==.6);
    [CATransaction flush];
    spin(.75);
    assert(glint.presentationLayer.opacity==0);
    [CATransaction flush];
    assert(![glint animationForKey:@"memory"] && ![rest animationForKey:@"nod"]);
    v.motionPaused = YES;
    [chat.editor insertText:@"继续" replacementRange:NSMakeRange(NSNotFound,0)];
    [p sendEvent:key(p,36)];
    assert(chat.streaming && !rest.animationKeys.count && !star.layer.animationKeys.count);
    v.motionPaused = NO;
    assert([rest animationForKey:@"thinking"]);
    [p toggleBlade];
    spin(.42);
    [chat.editor insertText:@"草稿\n第二行" replacementRange:NSMakeRange(NSNotFound,0)];
    [p sendEvent:key(p,53)];
    spin(.53);
    checkQuiet(p,v);
    [p close];
    [prefs removePersistentDomainForName:domain];
}

void clickPill(PerchPanel *panel, NSPoint point) {
    DockWhisperPanel *pill = [panel valueForKey:@"pill"];
    assert(pill && !pill.canBecomeKeyWindow && !panel.canBecomeKeyWindow);
    [panel updatePointer:[pill convertPointToScreen:point]];
    mouse(pill,NSEventTypeLeftMouseDown,point);
    mouse(pill,NSEventTypeLeftMouseUp,point);
}

void testProactive() {
    for (CGFloat w : {340.,1200.}) for (CGFloat y : {-500.,150.,1000.}) {
        NSRect safe = NSMakeRect(-1200,50,w,400);
        NSRect l = perch::pillFrame(safe,NSMakeRect(-1200,y,132,260),PerchLeft);
        NSRect r = perch::pillFrame(safe,NSMakeRect(-1200+w-132,y,132,260),PerchRight);
        assert(NSContainsRect(safe,l) && NSContainsRect(safe,r));
        assert(NSWidth(l)==NSWidth(r) && NSMinY(l)==NSMinY(r));
        assert(NSMinX(l)-NSMinX(safe)==NSMaxX(safe)-NSMaxX(r));
    }
    NSRect safe = NSMakeRect(0,0,900,600), panel = NSMakeRect(0,0,132,260);
    NSRect one = [DockWhisperPanel frameForText:@"刚才想到「晚舟」的新段落了。" safe:safe perch:panel side:PerchLeft];
    NSRect two = [DockWhisperPanel frameForText:@"要不要一起歇一会儿，听听窗外的声音？" safe:safe perch:panel side:PerchLeft];
    assert(NSHeight(one)==56 && NSHeight(two)==76 && NSMidY(one)==NSMidY(two));
    assert(NSMinX(one)==124);
    NSString *domain = [@"org.uaetheria.side-dock.pill." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    [prefs setDouble:.24 forKey:@"yRatio"];
    DockMockChatService *chat = [DockMockChatService new];
    [chat saveDraft:@"先留着"];
    DockMockProactiveService *mock = [[DockMockProactiveService alloc] initWithChat:chat];
    PerchView *v = [[PerchView alloc] initWithImages:@{}];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:v preferences:prefs
        services:[[DockRuntimeServices alloc] initWithChat:chat proactive:mock voice:[DockMockVoiceInputService new]]];
    [p present];
    assert(!mock.demoEnabled && ![mock valueForKey:@"demo"]);
    NSMenu *actions = [p.perchMenu itemWithTitle:@"主动搭话"].submenu;
    assert(actions.numberOfItems == 3);
    [actions performActionForItemAtIndex:0];
    DockWhisperPanel *pill = [p valueForKey:@"pill"];
    assert(v.expression == DockExpressionCurious);
    assert(pill && !p.keyWindow && !pill.keyWindow && !pill.canBecomeKeyWindow && !p.canBecomeKeyWindow);
    assert((pill.styleMask & p.styleMask & NSWindowStyleMaskNonactivatingPanel) != 0);
    NSPanel *under = [[NSPanel alloc] initWithContentRect:NSUnionRect(p.frame,pill.frame)
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    under.releasedWhenClosed = NO;
    under.level = p.level;
    [under orderFrontRegardless];
    [p orderWindow:NSWindowAbove relativeTo:under.windowNumber];
    [pill orderWindow:NSWindowAbove relativeTo:under.windowNumber];
    [under display];
    [p display];
    [pill display];
    spin(.5);
    expectTarget(p,{5,5},under);
    for (NSPoint point : {NSMakePoint(3,3),NSMakePoint(108,38)}) {
        NSPoint screen = [pill convertPointToScreen:point];
        expectTarget(p,[p convertPointFromScreen:screen],point.x==3 ? under : pill);
        assert(pill.ignoresMouseEvents == (point.x==3));
    }
    assert(![p valueForKey:@"expiry"] && pill.hovered);
    expectTarget(p,{73,142},p);
    assert(![p valueForKey:@"expiry"] && !pill.hovered);
    [under close];
    clickPill(p,{115,40});
    spin(.58);
    assert(p.expanded && !p.blade && p.firstResponder == v.chat.editor);
    assert(!pill.visible && mock.lastReceipt == DockWhisperAccepted && mock.lastItem);
    assert(chat.initialMessages.count == 5 && chat.initialMessages.lastObject == mock.lastItem.opening);
    assert([chat.initialMessages.lastObject.memory.title isEqual:@"晚舟"]);
    assert([v.chat.editor.string isEqual:@"先留着"]);
    NSView *stack = [v.chat valueForKey:@"stack"], *flow = [v.chat valueForKey:@"flow"];
    assert([[stack.subviews.lastObject valueForKey:@"divider"] isKindOfClass:NSTextField.class]);
    assert(![stack.subviews.firstObject valueForKey:@"divider"]);
    CAGradientLayer *edges = (CAGradientLayer *)flow.layer.mask;
    assert(edges.locations.count == 4 && fabs(edges.locations[1].doubleValue*NSHeight(flow.bounds)-14)<.01);
    assert([[[[v.chat valueForKey:@"stack"] subviews].lastObject valueForKey:@"opened"] boolValue]);
    [mock preview];
    assert(mock.suppressed && ![p valueForKey:@"pill"]);
    [p toggleBlade];
    [mock preview];
    assert(![p valueForKey:@"pill"]);
    [p collapse];
    spin(.58);
    [mock preview];
    clickPill(p,{244,NSHeight([[p valueForKey:@"pill"] frame])-21});
    spin(.46);
    assert(![p valueForKey:@"fading"]);
    assert(!p.expanded && mock.lastReceipt == DockWhisperClosed && chat.initialMessages.count == 5);
    [[p.perchMenu itemWithTitle:@"主动搭话"].submenu performActionForItemAtIndex:2];
    assert([prefs boolForKey:@"demoEnabled"] && [mock valueForKey:@"demo"]);
    [[p.perchMenu itemWithTitle:@"主动搭话"].submenu performActionForItemAtIndex:1];
    assert(fabs(mock.mutedUntil.timeIntervalSinceNow-3600)<2);
    mock = [[DockMockProactiveService alloc] initWithChat:chat];
    [p connectProactive:mock];
    [mock preview];
    assert(mock.demoEnabled && mock.mutedUntil.timeIntervalSinceNow > 3597 && ![p valueForKey:@"pill"]);
    [[p.perchMenu itemWithTitle:@"主动搭话"].submenu performActionForItemAtIndex:1];
    [mock preview];
    assert([p valueForKey:@"pill"]);
    auto notify = ^(NSString *name) {
        [p motionChanged:[NSNotification notificationWithName:name object:nil]];
    };
    notify(@"com.apple.screenIsLocked");
    notify(NSWorkspaceScreensDidSleepNotification);
    notify(NSWorkspaceScreensDidWakeNotification);
    [mock preview];
    assert(mock.suppressed && ![p valueForKey:@"pill"] && ![mock valueForKey:@"demo"]);
    notify(@"com.apple.screenIsUnlocked");
    [mock preview];
    mouse(p,NSEventTypeLeftMouseDown,{73,142});
    mouse(p,NSEventTypeLeftMouseUp,{73,142});
    assert(p.expanded && chat.initialMessages.count == 6);
    [p collapse];
    spin(.53);
    [mock preview];
    pill = [p valueForKey:@"pill"];
    [p updatePointer:{-50000,-50000}];
    NSTimer *expiry = [p valueForKey:@"expiry"];
    assert(expiry.valid && fabs(expiry.fireDate.timeIntervalSinceNow-7.5)<.2);
    spin(5.35);
    [p updatePointer:[pill convertPointToScreen:{95,38}]];
    spin(2.4);
    assert(!expiry.valid && pill.visible && !p.canBecomeKeyWindow);
    [p updatePointer:{-50000,-50000}];
    expiry = [p valueForKey:@"expiry"];
    assert(fabs(expiry.fireDate.timeIntervalSinceNow-2.5)<.15);
    spin(3.1);
    assert(v.expression == DockExpressionNeutral && p.dockAnchor.peakCenter.x == [p convertPointToScreen:NSMakePoint(75,130)].x);
    assert(!pill.visible && ![p valueForKey:@"pill"] && !p.expanded && mock.lastReceipt==DockWhisperTimedOut);
    [p close];
    assert(![mock valueForKey:@"demo"] && !mock.deliver);
    [prefs removePersistentDomainForName:domain];
}

// Optional foreground-session soak. Exercise the production panel before
// sampling so text insertion, the animation timer and the stream all ran.
void testAura() {
    PerchView *v = [[PerchView alloc] initWithImages:@{}];
    v.motionPaused = NO;
    CAGradientLayer *rim = [v valueForKey:@"rim"], *aura = [v valueForKey:@"aura"];
    CAGradientLayer *edge = [v valueForKey:@"reflection"];
    for (PerchAppearance mode : {PerchLight,PerchDark}) {
        v.materialMode = mode;
        NSMutableSet *tones = [NSMutableSet set];
        NSArray *classic = rim.colors;
        for (NSInteger i = 0; i < DockExpressionBlink; ++i) {
            [v showExpression:(DockExpressionState)i];
            [tones addObject:rim.colors];
            if (i) assert(fabs([aura animationForKey:@"colors"].duration-.29)<.001);
            assert(([edge animationForKey:@"flow"] != nil) == (i == DockExpressionThinking));
            assert(![v valueForKey:@"releaseMood"] && ![v valueForKey:@"blink"]);
        }
        assert(tones.count == 5);
        NSArray *before = rim.colors;
        [v showExpression:DockExpressionBlink];
        assert([rim.colors isEqual:before]);
        v.auraEnabled = NO;
        assert([rim.colors isEqual:classic]);
        v.auraEnabled = YES;
        [v showExpression:DockExpressionNeutral];
    }
    v.motionPaused = YES;
    [v showExpression:DockExpressionThinking];
    assert(!rim.animationKeys.count && !edge.animationKeys.count && !aura.animationKeys.count);
    NSArray *thinking = rim.colors;
    v.feeding = YES;
    assert(![rim.colors isEqual:thinking] && ![(CALayer *)[v valueForKey:@"reception"] animationKeys].count);
    v.feeding = NO;
}

void enter(PerchPanel *panel, NSString *text, unsigned short code=36) {
    NSTextView *editor = ((PerchView *)panel.contentView).chat.editor;
    [editor insertText:text replacementRange:NSMakeRange(0,editor.string.length)];
    [panel sendEvent:key(panel,code)];
}

void exerciseCode(PerchPanel *panel, DockChatView *chat) {
    NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];
    chat.pasteboard = board;
    enter(panel,@"/代码");
    assert(chat.streaming);
    for (int i=0;i<300 && chat.streaming;++i) spin(.025);
    assert(!chat.streaming);
    press(chat,@"复制代码");
    NSString *code = [board stringForType:NSPasteboardTypeString];
    assert([code hasPrefix:@"let stars"] && [code hasSuffix:@"print(\"星光\", lights)"]);
    NSButton *copy = (NSButton *)findControl(chat,@"复制代码");
    assert([copy.title containsString:@"已复制"]);
    spin(1.6);
    assert(!copy.title.length);
    chat.pasteboard = nil;
    [board releaseGlobally];
}

void testCommands() {
    for (NSString *partial in @[@"**还没结束",@"`片段",@"*半句"]) assert([DockProse(partial,NO).string isEqual:partial]);
    NSAttributedString *styled = DockProse(@"**Bold** *soft* `var`\n> quote\n- first\n1. next",YES);
    assert([styled.string isEqual:@"Bold soft var\nquote\n•  first\n1. next"]);
    auto attr = [=](NSString *key, NSString *token) {
        return [styled attribute:key atIndex:[styled.string rangeOfString:token].location effectiveRange:nil];
    };
    assert([NSFontManager.sharedFontManager traitsOfFont:attr(NSFontAttributeName,@"Bold")] & NSBoldFontMask);
    assert(attr(NSObliquenessAttributeName,@"soft") && attr(@"DockInline",@"var") && [attr(@"DockQuote",@"quote") boolValue]);
    for (NSString *token in @[@"next",@"first"]) {
        NSParagraphStyle *s = attr(NSParagraphStyleAttributeName,token);
        assert(s.headIndent > s.firstLineHeadIndent);
    }
    DockMarkdown *md = [DockMarkdown new];
    NSString *source = @"```swift\nlet value = \"a somewhat longer line of text\"";
    [md arrange:source width:140 light:NO];
    NSView *card = md.subviews.firstObject;
    NSTextView *body = [card valueForKey:@"body"];
    assert([body.string isEqual:[source substringFromIndex:9]] && body.selectable && !body.editable);
    assert(NSWidth(body.frame)>140 && NSWidth(body.enclosingScrollView.frame)<140);
    [md arrange:[source stringByAppendingString:@"\n```"] width:140 light:YES];
    assert(md.subviews.firstObject==card && [body.string isEqual:[source substringFromIndex:9]]);

    NSString *domain = [@"org.uaetheria.side-dock.commands." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    PerchView *v = [[PerchView alloc] initWithImages:@{}];
    DockMockChatService *main = [DockMockChatService new];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:v preferences:prefs
        services:fixtureServices(main)];
    [p present];
    v.motionPaused = YES;
    [p toggleChat:nil];
    DockChatView *chat = v.chat;
    NSTextView *editor = chat.editor;
    NSView *commands = [chat valueForKey:@"commands"];
    [editor setMarkedText:@"/" selectedRange:NSMakeRange(1,0) replacementRange:NSMakeRange(NSNotFound,0)];
    assert(editor.hasMarkedText && commands.hidden);
    [editor unmarkText];
    [editor insertText:@"/" replacementRange:NSMakeRange(0,editor.string.length)];
    assert(!commands.hidden && [(NSView *)[commands valueForKey:@"rows"] subviews].count==14);
    [editor setMarkedText:@"lin" selectedRange:NSMakeRange(3,0) replacementRange:NSMakeRange(1,0)];
    assert(editor.hasMarkedText && commands.hidden && ![chat handleCommandKey:36]);
    [editor unmarkText];
    [editor insertText:@"/" replacementRange:NSMakeRange(0,editor.string.length)];
    [p sendEvent:key(p,125)];
    assert([[commands valueForKey:@"selection"] integerValue]==1);
    [p sendEvent:key(p,126)];
    assert(![[commands valueForKey:@"selection"] integerValue]);
    [p sendEvent:key(p,53)];
    assert(commands.hidden && p.expanded && p.firstResponder==editor && [editor.string isEqual:@"/"]);
    [p sendEvent:key(p,53)];
    assert(!p.expanded);
    [p toggleChat:nil];
    [editor insertText:@"/45" replacementRange:NSMakeRange(0,editor.string.length)];
    assert([(NSView *)[commands valueForKey:@"rows"] subviews].count==1);
    [p sendEvent:key(p,48)];
    assert(chat.focusSeconds==2700);
    enter(p,@"/结束专注");
    assert(!chat.focusSeconds);
    enter(p,@"/换边");
    enter(p,@"/深浅");
    assert(v.dockSide==PerchLeft && chat.light);
    enter(p,@"/清空");
    __block NSInteger copied = 0;
    p.haptics.recorder = ^(NSHapticFeedbackPattern pattern) { if (pattern==NSHapticFeedbackPatternGeneric) ++copied; };
    exerciseCode(p,chat);
    assert(copied==1 && [main.initialMessages.lastObject.text isEqual:DockCodeDemo()]);
    [editor insertText:@"保留草稿" replacementRange:NSMakeRange(0,editor.string.length)];
    FeedFixture *drag = [FeedFixture new];
    [drag setString:@"主附件" type:NSPasteboardTypeString];
    NSArray *items = DockReadFeed(drag.draggingPasteboard,1);
    assert([chat attach:items]);
    NSArray *history = main.initialMessages, *archive = [main memoriesMatching:@""];
    enter(p,@"/临时");
    assert(chat.ephemeral && !editor.string.length && !chat.draftAttachments.count);
    assert([(CAShapeLayer *)[v valueForKey:@"line"] lineDashPattern].count);
    enter(p,@"晚舟");
    spin(2.3);
    id<DockChatService> temp = [chat valueForKey:@"service"];
    assert(!chat.streaming && temp.initialMessages.count==2 && !temp.initialMessages.lastObject.memory);
    assert(![temp memoriesMatching:@""].count && [main.initialMessages isEqual:history]);
    enter(p,@"/记忆");
    assert(chat.ephemeral && !p.blade && [editor.string containsString:@"刚才"]);
    assert([chat attach:items]);
    press(chat,@"切换临时轻语");
    assert(!chat.ephemeral && [editor.string isEqual:@"保留草稿"] && [chat.draftAttachments isEqual:items]);
    assert([[main memoriesMatching:@""] isEqual:archive] && [main.initialMessages isEqual:history]);
    press(chat,@"切换临时轻语");
    assert(chat.ephemeral && !chat.draftAttachments.count);
    enter(p,@"/临时");
    assert(!chat.ephemeral && [editor.string isEqual:@"保留草稿"]);
    enter(p,@"/清空");
    assert(!chat.draftAttachments.count && !editor.string.length);
    enter(p,@"/记忆");
    assert(p.blade && [[chat valueForKey:@"browsing"] boolValue]);
    [p close];
    [prefs removePersistentDomainForName:domain];
}

void testFocus() {
    NSString *domain = [@"org.uaetheria.side-dock.focus." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    PerchView *view = [[PerchView alloc] initWithImages:@{}];
    DockMockChatService *service = [DockMockChatService new];
    DockMockProactiveService *mock = [[DockMockProactiveService alloc] initWithChat:service];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:[[DockRuntimeServices alloc] initWithChat:service proactive:mock voice:[DockMockVoiceInputService new]]];
    NSMutableArray *events = [NSMutableArray array];
    p.haptics.recorder = ^(NSHapticFeedbackPattern pattern) { [events addObject:@(pattern)]; };
    NSNumber *level = @(NSHapticFeedbackPatternLevelChange), *align = @(NSHapticFeedbackPatternAlignment);
    NSNumber *click = @(NSHapticFeedbackPatternGeneric);
    [p present];
    view.motionPaused = YES;
    [p updatePointer:{-50000,-50000}];
    [[p.perchMenu itemWithTitle:@"专注陪伴"].submenu performActionForItemAtIndex:0];
    auto delay = [=] { return [[(NSTimer *)[p valueForKey:@"focusTimer"] fireDate] timeIntervalSinceNow]; };
    CAShapeLayer *arc = [view valueForKey:@"arc"];
    CATextLayer *clock = [view valueForKey:@"clock"];
    assert(arc.strokeEnd==1 && arc.lineWidth==1.4 && !clock.opacity && delay()>24 && delay()<=25);
    [mock preview];
    assert(mock.suppressed && ![p valueForKey:@"pill"]);
    [p updatePointer:[p convertPointToScreen:{110,130}]];
    assert(clock.opacity && delay()<=1 && delay()>0);
    [p updatePointer:{-50000,-50000}];
    assert(!clock.opacity && delay()>24);
    [p motionChanged:[NSNotification notificationWithName:NSWorkspaceWillSleepNotification object:nil]];
    assert(![p valueForKey:@"focusTimer"]);
    [p motionChanged:[NSNotification notificationWithName:NSWorkspaceDidWakeNotification object:nil]];
    assert([p valueForKey:@"focusTimer"]);
    CAShapeLayer *gold = [view focusFlare];
    assert(CGPathEqualToPath(gold.path,arc.path) && gold.shadowOpacity==1 && gold.lineWidth==2);
    [p setValue:NSDate.distantPast forKey:@"focusDeadline"];
    [[p valueForKey:@"focusTimer"] fire];
    DockWhisperPanel *pill = [p valueForKey:@"pill"];
    assert(view.expression==DockExpressionHappy && !arc.opacity && ![p valueForKey:@"focusTimer"]);
    assert([pill.text containsString:@"25 分钟专注完成"] && !pill.canBecomeKeyWindow);
    assert(([events isEqual:@[level,level]]));
    view.motionPaused = YES;
    clickPill(p,{110,40});
    assert(p.expanded && ![p valueForKey:@"pill"]);
    [p toggleBlade];
    [p toggleBlade];
    press(view.chat,@"查看记忆");
    press(view.chat,@"查看记忆");
    [p startFocus:15];
    assert(view.chat.focusSeconds==15 && delay()<=1);
    press(view.chat,@"提前结束专注");
    assert(![p valueForKey:@"focusTimer"] && !view.chat.focusSeconds);
    [p collapse];
    assert(([events isEqual:@[level,level,level,level,level,click,click,level,level]]));
    [events removeAllObjects];
    mouse(p,NSEventTypeLeftMouseDown,{110,130});
    for (CGFloat y : {9999.,9999.,-9999.,-9999.}) mouse(p,NSEventTypeLeftMouseDragged,{110,y});
    mouse(p,NSEventTypeLeftMouseUp,{110,-9999});
    assert(([events isEqual:@[align,align]]));
    FeedFixture *drag = [FeedFixture new];
    [drag setString:@"fixture" type:NSPasteboardTypeString];
    drag.draggingLocation = {110,130};
    assert([view draggingEntered:(id)drag] && [view performDragOperation:(id)drag]);
    assert(([events isEqual:@[align,align,align,level,click]]));
    NSMenu *menu = p.perchMenu;
    [menu performActionForItemAtIndex:[menu indexOfItemWithTitle:@"触感反馈"]];
    [p collapse];
    [p startFocus:15];
    assert(![prefs boolForKey:@"haptics"] && events.count==5 && delay()<=1);
    [p endFocus];
    assert(!mock.suppressed && ![p valueForKey:@"focusTimer"]);
    [p close];
    [prefs removePersistentDomainForName:domain];
}

void testFeed() {
    NSString *domain = [@"org.uaetheria.side-dock.feed." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    DockMockChatService *service = [DockMockChatService new];
    DockMockProactiveService *mock = [[DockMockProactiveService alloc] initWithChat:service];
    CountingView *v = [[CountingView alloc] initWithImages:@{}];
    PerchPanel *p = [[WhisperTestPanel alloc] initWithPerch:v preferences:prefs
        services:[[DockRuntimeServices alloc] initWithChat:service proactive:mock voice:[DockMockVoiceInputService new]]];
    [p present];
    v.motionPaused = YES;
    [p updatePointer:{-50000,-50000}];
    v.probes = 0;
    for (int i=0;i<10000;++i) [p observeDrag:{-50000.-i,0}];
    assert(!v.probes && p.ignoresMouseEvents);
    assert(v.auraEnabled && [v.registeredDraggedTypes containsObject:NSPasteboardTypeFileURL]);
    NSMenu *appearance = [p.perchMenu itemWithTitle:@"外观"].submenu;
    [appearance performActionForItemAtIndex:[appearance indexOfItemWithTitle:@"情绪氛围光影"]];
    assert(!v.auraEnabled && ![prefs boolForKey:@"moodAura"]);
    [appearance performActionForItemAtIndex:[appearance indexOfItemWithTitle:@"情绪氛围光影"]];
    assert(v.auraEnabled && [prefs boolForKey:@"moodAura"]);

    FeedFixture *drag = [FeedFixture new];
    NSPasteboard *board = drag.draggingPasteboard;
    drag.draggingLocation = NSMakePoint(103,130);
    id<NSDraggingInfo> info = (id)drag;
    [board setString:@"rejected" forType:@"org.uaetheria.side-dock.tests.unsupported"];
    assert(![v draggingEntered:info] && !v.feeding);
    [drag setString:@"javascript:alert(1)" type:NSPasteboardTypeURL];
    assert(!DockReadFeed(board,3).count);
    [drag setString:@"https://example.org/path?secret=hidden" type:NSPasteboardTypeURL];
    DockAttachment *url = DockReadFeed(board,3).firstObject;
    assert(url.kind == DockLink && [url.displayName isEqual:@"example.org"] && [url.previewText isEqual:@"https://example.org/path"]);
    [drag setString:@"https://EXAMPLE.Org./path" type:NSPasteboardTypeURL];
    assert([DockReadFeed(board,1).firstObject.displayName isEqual:@"example.org"]);
    for (int width=36;width<120;++width) {
        NSString *label = DockFitHost(@"exa.longname.org",[NSFont systemFontOfSize:12],width);
        assert(![label containsString:@".…"] && ![label containsString:@"…."]);
    }
    [drag setString:@"fixture" type:NSPasteboardTypePNG];
    assert(DockReadFeed(board,3).firstObject.kind == DockImage);
    NSString *longText = [@"晚舟" stringByPaddingToLength:239 withString:@"月" startingAtIndex:0];
    [drag setString:[longText stringByAppendingString:@"🌙尾"] type:NSPasteboardTypeString];
    DockAttachment *text = DockReadFeed(board,3).firstObject;
    assert(text.kind == DockText && [text.previewText hasSuffix:@"🌙"] && text.previewText.length==241);
    for (PerchDockSide side : {PerchRight,PerchLeft}) {
        NSMenuItem *item = [NSMenuItem new];
        item.tag = side;
        [p selectSide:item];
        drag.draggingLocation = NSMakePoint(perch::dockX(103,side),130);
        [mock preview];
        assert([p valueForKey:@"pill"]);
        assert([v draggingEntered:info] == NSDragOperationCopy && v.feeding && !p.ignoresMouseEvents);
        assert(mock.lastReceipt == DockWhisperSuppressed && ![p valueForKey:@"pill"]);
        assert(v.expression == DockExpressionCurious && [[v valueForKey:@"amount"] doubleValue] == 24);
        CGRect hint = [(CALayer *)[v valueForKey:@"hint"] frame];
        assert((side==PerchLeft ? CGRectGetMinX(hint) : perch::width-CGRectGetMaxX(hint))==9);
        [v draggingExited:info];
        assert(!v.feeding && p.ignoresMouseEvents && ![p valueForKey:@"motion"]);
        assert([v draggingEntered:info]);
        [v draggingEnded:info];
        assert(!v.feeding && p.ignoresMouseEvents && v.expression==DockExpressionNeutral);
    }
    for (NSString *suffix in @[@"pdf",@"png",@"swift",@"url",@"text"]) {
        NSString *file = [NSTemporaryDirectory() stringByAppendingPathComponent:
            [NSUUID.UUID.UUIDString stringByAppendingPathExtension:suffix]];
        DockAttachmentKind expected;
        if ([suffix isEqual:@"url"]) {
            [drag setString:@"https://example.org/" type:NSPasteboardTypeURL];
            expected = DockLink;
        } else if ([suffix isEqual:@"text"]) {
            [drag setString:@"晚舟泊在这里" type:NSPasteboardTypeString];
            expected = DockText;
        } else {
            assert([@"metadata only" writeToFile:file atomically:YES encoding:NSUTF8StringEncoding error:nil]);
            [drag setString:[NSURL fileURLWithPath:file].absoluteString type:NSPasteboardTypeFileURL];
            expected = [suffix isEqual:@"pdf"] ? DockFile : [suffix isEqual:@"png"] ? DockImage : DockCode;
        }
        assert([v draggingEntered:info] && [v prepareForDragOperation:info] && [v performDragOperation:info]);
        assert(p.expanded && !p.blade && !v.feeding && p.firstResponder == v.chat.editor);
        assert(v.expression == DockExpressionHappy && v.chat.draftAttachments.count == 1);
        DockAttachment *tag = v.chat.draftAttachments.firstObject;
        assert(tag.kind == expected && !tag.thumbnailImage && tag.detail.length);
        if (expected != DockText && expected != DockLink) {
            assert(!tag.previewText.length && [tag.displayName isEqual:file.lastPathComponent]);
            assert([NSFileManager.defaultManager removeItemAtPath:file error:nil]);
        }
        if (expected == DockText) break;
        press(v.chat,@"移除附件");
        assert(!v.chat.draftAttachments.count);
        [p collapse];
    }
    drag.draggingLocation = [v.chat.editor convertPoint:NSMakePoint(10,10) toView:nil];
    [drag setString:@"https://example.org" type:NSPasteboardTypeURL];
    assert([v draggingEntered:info] && [v hitTest:drag.draggingLocation] == v);
    assert([v performDragOperation:info] && v.chat.draftAttachments.count==2 && !v.chat.editor.string.length);
    [p toggleBlade];
    drag.draggingLocation = NSMakePoint(150,NSMidY(v.bounds));
    [drag setString:@"第三件" type:NSPasteboardTypeString];
    assert([v draggingEntered:info] && [v performDragOperation:info] && p.blade);
    assert(![v performDragOperation:info] && v.chat.draftAttachments.count==3);
    press(v.chat,@"切换会话");
    press(v.chat,@"日常碎片");
    assert(!v.chat.draftAttachments.count);
    assert([v.chat attach:@[url]]);
    press(v.chat,@"切换会话");
    press([v.chat valueForKey:@"threads"],@"晚舟的故事");
    assert(v.chat.draftAttachments.count==3 && v.chat.draftAttachments.firstObject.kind == DockText);
    press(v.chat,@"移除附件");
    assert(v.chat.draftAttachments.count==2 && v.chat.draftAttachments.firstObject.kind == DockLink);
    [v.chat.editor keyDown:key(p,36)];
    DockMessage *sent = service.initialMessages.lastObject;
    assert(sent.fromUser && !sent.text.length && sent.attachments.count==2 && !v.chat.draftAttachments.count);
    assert(v.chat.streaming && !findControl(v.chat,@"移除附件"));
    spin(3.6);
    assert(!v.chat.streaming && [service.initialMessages.lastObject.text containsString:@"example.org"]);
    assert([v.chat attach:@[text]]);
    v.chat.editor.string = @"想起来了吗";
    [v.chat.editor keyDown:key(p,36)];
    assert(service.initialMessages.lastObject.attachments.count==1 && service.initialMessages.lastObject.text.length);
    spin(4.1);
    assert(!v.chat.streaming && [service.initialMessages.lastObject.memory.title isEqual:@"晚舟"]);
    assert(![[prefs persistentDomainForName:domain].description containsString:@"example.org"]);
    [p close];
    assert(!v.feedTarget && !v.chat && !v.registeredDraggedTypes.count);
    [prefs removePersistentDomainForName:domain];
}

NSEvent *tracking(NSView *row, BOOL enter) {
    return [NSEvent enterExitEventWithType:enter ? NSEventTypeMouseEntered : NSEventTypeMouseExited
        location:[row convertPoint:NSZeroPoint toView:nil] modifierFlags:0 timestamp:0
        windowNumber:row.window.windowNumber context:nil eventNumber:1 trackingNumber:1 userData:nullptr];
}

void exercisePerch(PerchPanel *panel, PerchView *view, BOOL live) {
    [panel toggleChat:nil];
    spin(.61);
    [panel toggleBlade];
    spin(.5);
    DockChatView *chat = view.chat;
    press(chat,@"记忆星匣");
    NSSegmentedControl *mode = [chat valueForKey:@"mode"];
    mode.selectedSegment = 1;
    [mode sendAction:mode.action to:mode.target];
    DockConstellation *sky = [chat valueForKey:@"sky"];
    [sky highlight:0];
    press([chat valueForKey:@"preview"],@"回到对应对话");
    spin(.4);
    NSView *stack = [chat valueForKey:@"stack"];
    assert([[stack.subviews[1] valueForKey:@"opened"] boolValue]);
    if (!live) [panel setValue:[[DockSound alloc] initOffline] forKey:@"audio"];
    enter(panel,@"/白噪 雨");
    DockSound *audio = [panel valueForKey:@"audio"];
    assert(audio.running && [chat.soundName isEqual:@"静夜细雨"]);
    if (live) {
        [panel collapse];
        spin(1.3);
        auto cpu = [] {
            struct rusage r{};
            assert(!getrusage(RUSAGE_SELF,&r));
            return r.ru_utime.tv_sec+r.ru_stime.tv_sec+(r.ru_utime.tv_usec+r.ru_stime.tv_usec)/1e6;
        };
        double start = CACurrentMediaTime(), baseline = cpu();
        for (int i=0;i<=6;++i) {
            if (i) spin(5);
            task_vm_info_data_t vm{};
            mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
            assert(task_info(mach_task_self(),TASK_VM_INFO,(task_info_t)&vm,&count)==KERN_SUCCESS);
            double elapsed = CACurrentMediaTime()-start;
            assert(audio.running && !panel.expanded);
            NSLog(@"rain %.3f s cpu %.4f%% RSS %.2f MiB physical footprint %.2f MiB",elapsed,
                (cpu()-baseline)*100/MAX(1.,elapsed),vm.resident_size/1048576.,vm.phys_footprint/1048576.);
        }
        [panel toggleChat:nil];
        spin(.65);
    }
    enter(panel,@"/白噪");
    spin(.96);
    assert(!audio.running && ![audio valueForKey:@"engine"]);
    NSView *row = stack.subviews[1];
    [row mouseEntered:tracking(row,YES)];
    press(row,@"钉为便签");
    assert(chat.noteCount>=1);
    enter(panel,@"/语音");
    spin(.64);
    assert(chat.listening && view.expression==DockExpressionListening);
    [panel sendEvent:key(panel,53)];
    assert(panel.expanded && !chat.listening);
    [panel sendEvent:key(panel,53)];
    spin(1);
    checkQuiet(panel,view);
    assert(![(CALayer *)[chat valueForKey:@"ribbon"] animationKeys].count);
    NSLog(@"PASS constellation → audio on/off → pin → mock voice → Esc → perch");
}


void changeScale(ScalePanel *panel, PerchView *v, CGFloat scale) {
    CALayer *star = [v valueForKey:@"beacon"];
    NSVisualEffectView *glass = [v valueForKey:@"glass"];
    NSImage *oldMask = glass.maskImage;
    CALayer *bloom = [v valueForKey:@"bloom"];
    id oldGlow = star.contents, oldBloom = bloom.contents;
    NSRect frame = panel.frame, bounds = star.frame;
    CGFloat old = star.contentsScale;
    panel.simulatedScale = scale;
    [NSNotificationCenter.defaultCenter postNotificationName:NSWindowDidChangeBackingPropertiesNotification object:panel];
    CGFloat actual = panel.backingScaleFactor;
    assert(NSEqualRects(panel.frame,frame) && NSEqualRects(star.frame,bounds));
    assert(star.contentsScale==actual && CGImageGetWidth((__bridge CGImageRef)star.contents)==28*actual);
    assert(bloom.contentsScale==actual && CGImageGetWidth((__bridge CGImageRef)bloom.contents)==144*actual);
    if (old!=actual) assert(glass.maskImage && glass.maskImage!=oldMask &&
                            oldGlow!=star.contents && oldBloom!=bloom.contents);
    for (NSString *name in @[@"fill",@"arc",@"line",@"glintMask",@"gripLight",@"palmLight"]) {
        CALayer *layer = [v valueForKey:name];
        if (!layer) { assert(!v.dualPose); continue; }
        assert(layer.contentsScale==actual);
        if (layer.contents) {
            assert(CGImageGetWidth((__bridge CGImageRef)layer.contents)==ceil(actual*NSWidth(layer.bounds)));
            assert(layer.sublayers.firstObject.mask.contents==layer.contents);
        }
    }
}

NSEvent *shortcut(NSWindow *panel, NSString *chars, BOOL option=NO) {
    return [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint
        modifierFlags:option ? NSEventModifierFlagOption : NSEventModifierFlagCommand
        timestamp:0 windowNumber:panel.windowNumber context:nil characters:chars
        charactersIgnoringModifiers:chars isARepeat:NO keyCode:option ? 46 : 0];
}

void assertButton(id element, NSString *name) {
    assert([element isAccessibilityElement] && [[element accessibilityRole] isEqual:NSAccessibilityButtonRole]);
    assert([[element accessibilityLabel] containsString:name]);
}

void verifyIdle(PerchPanel *panel, PerchView *v, DockSound *audio) {
    checkQuiet(panel,v);
    assert(!v.chat.listening && !v.feeding && !v.soundName && !v.chat.ephemeral);
    assert(!audio.running && ![audio valueForKey:@"engine"] && ![audio valueForKey:@"node"]);
    assert(![(id)v.chat.voiceService valueForKey:@"timer"]);
    assert(![audio valueForKey:@"release"]);
    for (NSString *key in @[@"transition",@"motion",@"tracking",@"proximity",@"expiry",@"focusTimer"])
        assert(![panel valueForKey:key]);
    assert(![v valueForKey:@"blink"] && ![v valueForKey:@"releaseMood"]);
    assert(![[panel valueForKey:@"proactive"] valueForKey:@"demo"]);
}

void chaos(ScalePanel *p, PerchView *v, DockRuntimeServices *services) {
    DockSound *audio = [[DockSound alloc] initOffline];
    [p setValue:audio forKey:@"audio"];
    id<DockChatService> service = services.chat;
    NSUInteger originalThreads = service.conversations.count;
    assert([service memoriesMatching:@""].count==36 && [p valueForKey:@"proactive"]==services.proactive);
    DockChatView *chat;
    @autoreleasepool {
        [services.proactive preview];
        DockWhisperPanel *pill = [p valueForKey:@"pill"];
        assertButton([pill valueForKey:@"ink"],@"轻语");
        [p toggleChat:nil];
        [p resetPosition:nil];
        chat = v.chat;
        assert(chat.voiceService==services.voice && [chat valueForKey:@"service"]==service);
        [v layoutSubtreeIfNeeded];
        for (NSString *label in @[@"固定展开",@"展开侧刃",@"收起  Esc",@"语音预览  ⌥V"])
            assertButton(findControl(chat,label),label);
        assertButton(findControl(chat,@"查看记忆"),@"记忆");
        DockMarkdown *md = [DockMarkdown new];
        [md arrange:DockCodeDemo() width:300 light:NO];
        assertButton(findControl(md,@"复制代码"),@"复制代码");
        [chat.editor setMarkedText:@"wan" selectedRange:NSMakeRange(3,0) replacementRange:NSMakeRange(NSNotFound,0)];
        assert(chat.editor.hasMarkedText);
        for (NSString *k in @[@"1",@"2",@"f",@"n",@".",@"m"])
            assert(![p handlePanelKey:shortcut(p,k,[k isEqual:@"m"])]);
        [chat.editor unmarkText];
        [p collapse];
        [p resetPosition:nil];
        assert(![p handlePanelKey:shortcut(p,@"2")]);
    }
    uint32_t seed = 0x59a19;
    auto roll = [&] (int n) { seed = 1664525*seed+1013904223; return (seed>>8)%n; };
    auto cmd = ^(NSString *key) {
        @autoreleasepool { assert([p performKeyEquivalent:shortcut(p,key)]); }
    };
    auto mute = ^{ [p sendEvent:shortcut(p,@"m",YES)]; };
    NSLog(@"BEGIN 50 rounds, seed 0x59a19, local voice, offline AVAudioEngine");
    for (int round=0;round<50;round++) @autoreleasepool {
        v.motionPaused = NO;
        [p toggleChat:nil];
        assert(![p valueForKey:@"discard"]);
        // Like the blade below, sample the production spring before a queued
        // backing-scale notification can finish the transition in the run loop.
        NSTimer *opening = [p valueForKey:@"transition"];
        assert(opening.valid);
        [NSThread sleepForTimeInterval:.025+roll(20)/1000.];
        [opening fire];
        assert(v.expansion>0 && v.expansion<1);
        [p collapse];
        CGFloat first = v.expansion;
        NSTimer *closing = [p valueForKey:@"transition"];
        assert(closing.valid && !opening.valid);
        [NSThread sleepForTimeInterval:.025];
        [closing fire];
        assert(v.expansion<first && v.expansion>0);
        [p toggleChat:nil];
        [p resetPosition:nil];
        assert(p.expanded && p.isKeyWindow && !p.blade);
        @autoreleasepool {
            [p toggleBlade];
            // Sample the actual spring before a queued screen reflow can
            // finish the animation. Screen-change handling is tested separately.
            NSTimer *bladeTimer = [p valueForKey:@"transition"];
            assert(bladeTimer.valid);
            [NSThread sleepForTimeInterval:.03];
            [bladeTimer fire];
            assert(NSWidth(p.frame)>perch::expandedWidth && NSWidth(p.frame)<NSWidth(perch::bladeFrame(p.dockAnchor.safeFrame,v.dockSide)) && bladeTimer.valid);
            [p toggleBlade];
            NSMenuItem *item = [NSMenuItem new];
            item.tag = v.dockSide==PerchLeft ? PerchRight : PerchLeft;
            [p selectSide:item];
            item.tag = v.materialMode==PerchDark ? PerchLight : PerchDark;
            [p selectAppearance:item];
            assert(!p.blade && ![p valueForKey:@"transition"]);
            assert(v.materialMode==item.tag && v.dockSide==(round%2 ? PerchRight : PerchLeft));
            @autoreleasepool { changeScale(p,v,1); }
            @autoreleasepool { changeScale(p,v,2); }
        }
        BOOL soundFirst = roll(2);
        if (soundFirst) mute();
        [p startFocus:600+roll(1200)];
        if (!soundFirst) mute();
        assert(chat.focusSeconds && audio.running && [audio renderOffline]);
        mute();
        mute();
        assert(audio.running && [audio renderOffline]);
        cmd(@"n");
        @autoreleasepool { spin(.002); }
        assert(p.firstResponder==chat.editor && !service.initialMessages.count);
        NSString *created = service.currentConversation.identifier;
        @autoreleasepool {
            FeedFixture *drag = [FeedFixture new];
            drag.draggingLocation = NSMakePoint(NSMidX(v.bounds),NSMidY(v.bounds));
            NSMutableArray *payload = [NSMutableArray array];
            for (NSString *text in @[@"笔记",@"https://example.org/",@"草稿"]) {
                NSPasteboardItem *part = [NSPasteboardItem new];
                assert([part setString:text forType:NSPasteboardTypeString]);
                [payload addObject:part];
            }
            assert([drag.draggingPasteboard writeObjects:payload]);
            id<NSDraggingInfo> info = (id)drag;
            assert([v draggingEntered:info] && [v prepareForDragOperation:info] && [v performDragOperation:info]);
            assert(chat.draftAttachments.count==3 && !v.feeding);
            enter(p,@"继续");
            assert(chat.streaming && !chat.draftAttachments.count);
            id stream = [chat valueForKey:@"stream"];
            NSTimer *streamTimer = [stream valueForKey:@"timer"];
            [streamTimer fire];
            cmd(@".");
            assert(!streamTimer.valid && !chat.streaming);
            [chat.editor insertText:@"/" replacementRange:NSMakeRange(0,chat.editor.string.length)];
            NSView *commands = [chat valueForKey:@"commands"];
            assert(!commands.hidden);
            [p sendEvent:key(p,9,NSEventModifierFlagOption)];
            assert(chat.listening && commands.hidden);
            assertButton([chat valueForKey:@"mic"],@"完成口述");
            [p sendEvent:key(p,53)];
            assert(!chat.listening && !commands.hidden);
            [p sendEvent:key(p,53)];
            assert(p.expanded && commands.hidden);
            enter(p,@"/临时");
            assert(chat.ephemeral);
            cmd(@"2");
            assert(!p.blade && chat.ephemeral);
            enter(p,@"/临时");
            assert(!chat.ephemeral && [created isEqual:service.currentConversation.identifier]);
        }
        @autoreleasepool {
            cmd(@"2");
            assert(p.blade && [[chat valueForKey:@"browsing"] boolValue]);
            [p resetPosition:nil];
            cmd(@"1");
            assert(![[chat valueForKey:@"browsing"] boolValue] && p.firstResponder==chat.editor);
            cmd(@"f");
            NSTextField *search = [chat valueForKey:@"search"];
            assert(search.currentEditor && search.currentEditor==p.firstResponder);
            NSString *term = @[@"薄荷",@"海岸",@"晚舟"][roll(3)];
            [(NSTextView *)search.currentEditor insertText:term replacementRange:NSMakeRange(0,search.stringValue.length)];
            DockConstellation *sky = [chat valueForKey:@"sky"];
            assert(sky.targets.count==36 && sky.matches.count==12);
            NSUInteger index = sky.matches.firstIndex+roll(12);
            [sky highlight:index];
            assert(!NSIsEmptyRect(sky.labelRects[index].rectValue));
            id star = sky.accessibilityChildren[sky.subviews.count+index];
            assertButton(star,term);
            assert([star accessibilityPerformPress]);
            assert(![created isEqual:service.currentConversation.identifier]);
            NSView *stack = [chat valueForKey:@"stack"];
            NSUInteger message = 23-2*(index%12);
            assert([[stack.subviews[message] valueForKey:@"opened"] boolValue]);
        }
        if (soundFirst) [p endFocus];
        mute();
        if (!soundFirst) [p endFocus];
        // Advance offline sample time through the fade, then dispatch the pending one-shot.
        for (int i=0;i<36;++i) assert([audio renderOffline]);
        NSTimer *releaseTimer = [audio valueForKey:@"release"];
        assert(releaseTimer.valid);
        [releaseTimer fire];
        assert(!releaseTimer.valid);
        [p sendEvent:key(p,53)];
        [p resetPosition:nil];
        [p updatePointer:[p convertPointToScreen:NSMakePoint(v.dockSide==PerchLeft ? 130 : 2,2)]];
        assert(p.ignoresMouseEvents);
        verifyIdle(p,v,audio);
        if (round%10==9) NSLog(@"PASS %d/50, transparent corner, non-key, only deferred view cleanup pending",round+1);
    }
    p.stationary = YES;
    changeScale(p,v,0);
    @autoreleasepool { spin(1); }
    verifyIdle(p,v,audio);
    assert(![p valueForKey:@"discard"] && ![chat valueForKey:@"sky"] && ![chat valueForKey:@"preview"]);
    for (NSString *key in @[@"stack",@"timeline",@"threads"])
        assert(![(NSView *)[chat valueForKey:key] subviews].count);
    assert(service.conversations.count==originalThreads+50 && service.currentConversation.messages.count==24);
    if (v.dualPose) assert(v.slotCount==7);
    NSLog(@"PASS released expanded views and timers, retained 50 new conversations");
}

void measureIdle(PerchPanel *panel, PerchView *view, id<DockProactiveService> mock,
                 NSUserDefaults *prefs, NSString *domain, double duration, BOOL focused) {
    auto cpu = [] {
        struct rusage r{};
        assert(!getrusage(RUSAGE_SELF,&r));
        return r.ru_utime.tv_sec + r.ru_stime.tv_sec + (r.ru_utime.tv_usec + r.ru_stime.tv_usec)/1e6;
    };
    NSLog(@"%@, start %.0f s",focused ? @"focus running" : @"silent after chaos",duration);
    double start = CACurrentMediaTime(), baseline = cpu();
    NSMutableArray<NSNumber *> *samples = [NSMutableArray array];
    NSTimer *sample = [NSTimer scheduledTimerWithTimeInterval:15 repeats:YES block:^(NSTimer *timer) {
        double elapsed = CACurrentMediaTime()-start, consumed = cpu()-baseline;
        mach_task_basic_info_data_t info{};
        mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
        assert(task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) == KERN_SUCCESS);
        task_vm_info_data_t vm{};
        count = TASK_VM_INFO_COUNT;
        assert(task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) == KERN_SUCCESS);
        assert(![(DockSound *)[panel valueForKey:@"audio"] running]);
        if (focused) {
            assert([panel valueForKey:@"focusTimer"] && mock.suppressed);
            assert([[panel valueForKey:@"focusDeadline"] timeIntervalSinceNow]>0);
        } else verifyIdle(panel,view,[panel valueForKey:@"audio"]);
        [samples addObject:@(vm.phys_footprint/1048576.)];
        NSLog(@"elapsed %.3f cpu %.4f (%.4f%%) RSS %.2f MiB physical footprint %.2f MiB",elapsed,consumed,
              consumed*100/MAX(elapsed,1.),info.resident_size/1048576.,samples.lastObject.doubleValue);
        checkQuiet(panel,view);
        assert(view.expression == DockExpressionNeutral && ![view valueForKey:@"blink"]);
        assert(![panel valueForKey:@"expiry"] && ![(id)mock valueForKey:@"demo"]);
        if (elapsed >= duration) {
            [samples sortUsingSelector:@selector(compare:)];
            NSUInteger n = samples.count;
            NSLog(@"median footprint %.2f MiB (%lu samples)",
                  (samples[n/2].doubleValue+samples[(n-1)/2].doubleValue)/2,n);
            [timer invalidate];
            [NSApp stop:nil];
            [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined
                location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil
                subtype:0 data1:0 data2:0] atStart:NO];
        }
    }];
    [sample fire];
    [NSApp run];
    assert(!sample.valid);
    [panel endFocus];
    spin(.5);
    assert(![panel valueForKey:@"focusTimer"] && ![panel valueForKey:@"focusDeadline"] && !mock.suppressed);
    checkQuiet(panel,view);
    NSLog(@"PASS focus stopped, no residual focus timer");
    [panel close];
    [prefs removePersistentDomainForName:domain];
    assert(!panel.visible && !panel.isKeyWindow && !panel.canBecomeKeyWindow);
    assert(!view.feedTarget && !view.feeding && !view.chat && !view.registeredDraggedTypes.count);
    for (NSString *key in @[@"motion",@"tracking",@"proximity",@"transition",@"globalMonitor",@"buttonMonitor",@"localMonitor",@"hotKey",@"discard"])
        assert(![panel valueForKey:key]);
    assert(![view valueForKey:@"releaseMood"] && ![view valueForKey:@"blink"]);
    assert(![panel valueForKey:@"pill"] && ![panel valueForKey:@"expiry"] && !mock.deliver);
    NSLog(@"PASS closed, timers, monitors and shortcut released");
}

void testChaos(NSDictionary *images, BOOL measure) {
    NSString *domain = [@"org.uaetheria.side-dock.chaos." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    [prefs setBool:NO forKey:@"haptics"];
    [prefs setBool:YES forKey:@"constellation"];
    PerchView *v;
    @autoreleasepool { v = [[PerchView alloc] initWithImages:images]; }
    if (images.count) {
        assert(v.dualPose && v.slotCount==7);
        NSLog(@"PASS loaded 9/9 poses and expression slots");
    }
    DockRuntimeServices *services = fixtureServices(scaleArchive(NO));
    ScalePanel *panel;
    @autoreleasepool {
        panel = [[ScalePanel alloc] initWithPerch:v preferences:prefs services:services];
        [panel present];
    }
    @autoreleasepool { chaos(panel,v,services); }
    if (measure) measureIdle(panel,v,services.proactive,prefs,domain,180,NO);
    else {
        [panel close];
        [prefs removePersistentDomainForName:domain];
        assert(!panel.visible && !services.proactive.deliver && !v.chat);
    }
}

void residency(NSString *path, NSString *expanded, NSString *slots, double duration, BOOL live) {
    NSString *domain = [@"org.uaetheria.side-dock.soak." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    // Keep the long-running fixture clear of the usual mid-edge prototype.
    [prefs setDouble:.22 forKey:@"yRatio"];
    NSMutableDictionary *images = [@{@"avatarImage":path} mutableCopy];
    images[@"expandedAvatarImage"] = expanded;
    images[@"expressionDir"] = slots;
    PerchView *view = [[PerchView alloc] initWithImages:images];
    assert(view.dualPose == (expanded != nil));
    NSLog(@"dual pose %d, loaded %lu expression slots",view.dualPose,(unsigned long)view.slotCount);
    if (slots) {
        assert(view.slotCount);
        if (view.slotCount == 7 && expanded) {
            for (DockExpressionState state : {DockExpressionHappy,DockExpressionBlink})
                assert([view hasSlot:state resting:NO] && [view hasSlot:state resting:YES]);
            assert([view hasSlot:DockExpressionCurious resting:NO] &&
                   [view hasSlot:DockExpressionListening resting:YES] &&
                   [view hasSlot:DockExpressionThinking resting:YES]);
            NSLog(@"PASS two base poses + seven expression slots");
        }
        double longest = 0;
        for (int i=0;i<60;++i) {
            auto state = (DockExpressionState)(i%6);
            double start = CACurrentMediaTime();
            [view showExpression:state];
            [CATransaction flush];
            longest = MAX(longest,CACurrentMediaTime()-start);
        }
        [view showExpression:DockExpressionNeutral];
        NSLog(@"60 cached switches including blink, max main-thread submission %.3f ms",longest*1000);
    }
    DockMockChatService *chat = [DockMockChatService new];
    DockMockProactiveService *mock = [[DockMockProactiveService alloc] initWithChat:chat];
    PerchPanel *panel = [[PerchPanel alloc] initWithPerch:view preferences:prefs
        services:[[DockRuntimeServices alloc] initWithChat:chat proactive:mock voice:[DockMockVoiceInputService new]]];
    [panel present];
    if ([panel.perchMenu.itemArray[1].title containsString:@"不可用"]) [panel toggleShift:nil];
    @autoreleasepool {
        if (expanded) {
            [panel updatePointer:[panel convertPointToScreen:{110,130}]];
            spin(.46);
        }
        [mock preview];
        spin(.35);
        assert(view.expression == DockExpressionCurious);
        clickPill(panel,{110,40});
        assert(mock.lastReceipt == DockWhisperAccepted && chat.initialMessages.lastObject == mock.lastItem.opening);
        NSLog(@"curious → pill accepted, memory %@", mock.lastItem.opening.memory.title);
        spin(.75);
        assert(panel.expanded && panel.firstResponder == view.chat.editor);
        if (expanded) {
            CALayer *rest = [view valueForKey:@"rest"];
            [panel updatePointer:[panel convertPointToScreen:{rest.position.x,rest.position.y+42}]];
            NSLog(@"grip %d, palm %d, portrait hover %d, reduce motion %d",
                  [view valueForKey:@"gripLight"] != nil,[view valueForKey:@"palmLight"] != nil,
                  view.hoveringRest,view.motionPaused);
            spin(.2);
            [panel updatePointer:{-50000,-50000}];
            [panel toggleBlade];
            spin(.09);
            [panel toggleBlade];
            spin(.4);
        }
        [panel toggleBlade];
        spin(.5);
        assert(panel.blade && panel.isKeyWindow);
        press(view.chat,@"切换会话");
        press(view.chat,@"日常碎片");
        press(view.chat,@"记忆星匣");
        press(view.chat,@"对话");
        if (expanded) {
            [view.chat.editor insertText:@"晚舟" replacementRange:NSMakeRange(NSNotFound,0)];
            assert(view.expression == DockExpressionListening);
            [view.chat.editor keyDown:key(panel,36)];
            assert(view.expression == DockExpressionThinking);
            spin(2.1);
            assert(!view.chat.streaming && view.expression == DockExpressionHappy);
            NSLog(@"listening → thinking → happy");
        }
        view.chat.editor.string = @"继续";
        [view.chat.editor keyDown:key(panel,36)];
        spin(.45);
        assert(view.chat.streaming);
        [panel sendEvent:key(panel,53)];
        spin(1);
        checkQuiet(panel,view);
    }
    @autoreleasepool {
        FeedFixture *drag = [FeedFixture new];
        [drag setString:@"晚舟的灯" type:NSPasteboardTypeString];
        drag.draggingLocation = NSMakePoint(110,130);
        id<NSDraggingInfo> info = (id)drag;
        assert([view draggingEntered:info]);
        spin(.45);
        assert(view.feeding && view.expression==DockExpressionCurious && !panel.ignoresMouseEvents);
        assert([view performDragOperation:info]);
        spin(.65);
        assert(view.expression==DockExpressionHappy && view.chat.draftAttachments.count==1);
        assert(!view.feeding && panel.expanded && panel.firstResponder == view.chat.editor);
        [view.chat.editor insertText:@"还记得吗" replacementRange:NSMakeRange(NSNotFound,0)];
        assert(view.expression==DockExpressionListening);
        [view.chat.editor keyDown:key(panel,36)];
        assert(view.expression==DockExpressionThinking && !view.chat.draftAttachments.count);
        for (int i=0;i<200 && view.chat.streaming;++i) spin(.025);
        assert(!view.chat.streaming && view.expression==DockExpressionHappy && chat.initialMessages.lastObject.memory);
        spin(2);
        if (view.expression==DockExpressionBlink) spin(.2);
        assert(view.expression==DockExpressionNeutral);
        [panel sendEvent:key(panel,53)];
        spin(1);
        checkQuiet(panel,view);
        NSLog(@"PASS feed → happy → listening → thinking → memory → neutral → Esc");
    }
    @autoreleasepool {
        [panel toggleChat:nil];
        spin(.65);
        exerciseCode(panel,view.chat);
        enter(panel,@"/临时");
        assert(view.chat.ephemeral);
        enter(panel,@"/临时");
        assert(!view.chat.ephemeral);
        enter(panel,duration >= 1500 ? @"/专注 45" : @"/专注 25");
        assert(view.chat.focusSeconds==(duration >= 1500 ? 2700 : 1500));
        [panel sendEvent:key(panel,53)];
        spin(1);
        checkQuiet(panel,view);
        NSLog(@"PASS /代码 → private copy → /临时 on/off → 专注 %ld 分钟 → Esc",view.chat.focusSeconds/60);
    }
    @autoreleasepool { exercisePerch(panel,view,live); }
    measureIdle(panel,view,mock,prefs,domain,duration,YES);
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
    id buttons = [p valueForKey:@"buttonMonitor"];
    [p observeMovement:far];
    [p observeMovement:far];
    NSPoint shifted = NSMakePoint(far.x + 1, far.y);
    CFTimeInterval now = CACurrentMediaTime();
    [p sampleProximity:shifted at:now];
    [p sampleProximity:shifted at:now + .5];
    assert([p valueForKey:@"proximity"] && ![p valueForKey:@"globalMonitor"]);
    assert(buttons && [p valueForKey:@"buttonMonitor"] == buttons);
    assert(view.probes == 0);
    [p sampleProximity:glass at:now+.55];
    assert(![p valueForKey:@"proximity"] && [p valueForKey:@"globalMonitor"]);
    assert([p valueForKey:@"buttonMonitor"] == buttons);
    assert(p.hovering && !p.ignoresMouseEvents);
    [p observeMovement:far];
    [p observeMovement:far];
    [p sampleProximity:far at:CACurrentMediaTime() + 1];
    [p sampleProximity:glass at:CACurrentMediaTime() + 2];
    assert(!p.hovering && p.ignoresMouseEvents && ![p valueForKey:@"proximity"]); // settled far away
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

@interface DictationFixture : NSObject <DockVoiceInputService>
@property(nonatomic,copy) void (^update)(NSString *);
@property(nonatomic) BOOL released, denied;
@end
@implementation DictationFixture
@synthesize completion = _completion;
- (void)start:(void (^)(NSString *))update {
    if (_denied) { self.completion(@"麦克风未获授权"); return; }
    self.update = update;
    update(@"中间结果");
}
- (void)finish { _released = YES; }
- (void)stop { self.update = nil; self.completion = nil; }
@end

static void testDictation() {
    DockMockChatService *service = [DockMockChatService new];
    DictationFixture *voice = [DictationFixture new];
    DockRuntimeServices *services = [[DockRuntimeServices alloc] initWithChat:service
        proactive:[[ReceiptCounter alloc] initWithChat:service] voice:voice];
    DockChatView *chat = [[DockChatView alloc] initWithServices:services];
    chat.editor.string = @"原稿";
    voice.denied = YES;
    [chat toggleVoice:nil];
    NSTextField *status = [chat valueForKey:@"status"];
    assert([status.stringValue isEqual:@"麦克风未获授权"] && !chat.listening);
    assert([chat.editor.string isEqual:@"原稿"] && !voice.completion);
    voice.denied = NO;
    [chat toggleVoice:nil];
    [chat handleCommandKey:36];
    assert(voice.released && chat.listening && [chat.editor.string isEqual:@"原稿"]);
    voice.update(@"终稿");
    voice.completion(nil);
    assert(!chat.listening && [chat.editor.string isEqual:@"原稿终稿"]);
    assert([service.currentConversation.draft isEqual:chat.editor.string] && !chat.streaming);
    [chat toggleVoice:nil];
    auto stale = voice.completion;
    [chat revokeAccess];
    stale(nil);
    assert(!chat.listening && !chat.editor.string.length && !voice.update);
    puts("PASS dictation denial, release, final-only draft and revoke");
}

static void testVoiceAndNotes() {
    NSString *domain = [@"org.uaetheria.side-dock.notes." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    [prefs setBool:NO forKey:@"hotKeyEnabled"];
    PerchView *view = [[PerchView alloc] initWithImages:@{}];
    DockMockChatService *service = [DockMockChatService new];
    PerchPanel *panel = [[WhisperTestPanel alloc] initWithPerch:view preferences:prefs
        services:fixtureServices(service)];
    [panel present];
    view.motionPaused = YES;
    [panel toggleChat:nil];
    DockChatView *chat = view.chat;
    NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];
    chat.pasteboard = board;
    NSView *stack = [chat valueForKey:@"stack"];
    NSString *origin = service.currentConversation.identifier;
    NSString *first = service.initialMessages[1].text;
    for (int i=0;i<4;++i) {
        if (i>=2) [chat receiveOpening:[[DockMessage alloc] initWithText:@"测试便签" fromUser:NO memory:nil]];
        NSView *row = i==0 ? stack.subviews[1] : stack.subviews.lastObject;
        [row mouseEntered:tracking(row,YES)];
        press(row,@"钉为便签");
        if (!i) {
            press(row,@"复制回复");
            assert([[board stringForType:NSPasteboardTypeString] isEqual:first]);
        }
        [row mouseExited:tracking(row,NO)];
        assert(chat.noteCount==NSUInteger(MIN(i+1,3)));
    }
    [panel toggleBlade];
    press(chat,@"切换会话");
    press(chat,@"新建会话");
    assert(![service.currentConversation.identifier isEqual:origin]);
    press(chat,@"展开便签");
    [board clearContents];
    press(chat,@"复制便签");
    assert([[board stringForType:NSPasteboardTypeString] isEqual:first]);
    press(chat,@"跳回原消息");
    assert([service.currentConversation.identifier isEqual:origin]);
    press(chat,@"展开便签");
    press(chat,@"取消钉选");
    assert(chat.noteCount==2);
    [panel toggleBlade];
    [chat.editor insertText:@"/" replacementRange:NSMakeRange(0,0)];
    NSView *commands = [chat valueForKey:@"commands"];
    NSView *rows = [commands valueForKey:@"rows"];
    assert(NSHeight(rows.visibleRect)==5*NSHeight(rows.subviews[0].frame));
    for (int i=0;i<10;++i) [panel sendEvent:key(panel,125)];
    assert(NSContainsRect(rows.visibleRect,rows.subviews[10].frame));
    for (int i=0;i<10;++i) [panel sendEvent:key(panel,126)];
    assert(NSContainsRect(rows.visibleRect,rows.subviews[0].frame));
    [panel sendEvent:key(panel,9,NSEventModifierFlagOption)];
    assert(chat.listening && commands.hidden && view.expression==DockExpressionListening);
    NSTextField *echo = [chat valueForKey:@"transcript"];
    NSUInteger length = echo.stringValue.length;
    spin(.56);
    assert(length && echo.stringValue.length>length);
    [panel sendEvent:key(panel,53)];
    assert(!chat.listening && !commands.hidden && [chat.editor.string isEqual:@"/"]);
    [panel sendEvent:key(panel,53)];
    assert(commands.hidden && panel.expanded);
    enter(panel,@"/语音");
    assert(chat.listening);
    spin(.5);
    [panel sendEvent:key(panel,36)];
    assert(!chat.listening && [chat.editor.string containsString:@"今晚的雨"]);
    assert([service.currentConversation.draft isEqual:chat.editor.string]);
    press(chat,@"语音预览  ⌥V");
    press(chat,@"完成口述  ↩");
    assert(!chat.listening && [chat.editor.string hasSuffix:@"今晚"]);
    [panel sendEvent:key(panel,53)];
    assert(!panel.expanded);
    exercisePerch(panel,view,NO);
    [panel close];
    [board releaseGlobally];
    [prefs removePersistentDomainForName:domain];
}

static void testHUD(NSDictionary *images) {
    PerchView *v = [[PerchView alloc] initWithImages:images];
    v.chat = [[DockChatView alloc] initWithServices:fixtureServices(scaleArchive(NO))];
    pinThree(v.chat);
    assert(v.chat.noteCount==3);
    v.soundName = @"静夜细雨";
    for (auto side : {PerchLeft,PerchRight}) for (BOOL paused : {YES,NO}) {
        v.dockSide = side;
        v.motionPaused = paused;
        v.hoveringPerch = YES;
        [v focusRemaining:1070 total:1500 hover:YES];
        CALayer *hud = [v valueForKey:@"hud"], *avatar = [v valueForKey:@"avatar"];
        CALayer *star = [v valueForKey:@"beacon"];
        for (CGFloat amount : {0.,6.,12.}) {
            [v displayExtension:amount];
            assert(!hud.hidden && hud.sublayers.count==3 && !star.hidden);
            assert(NSContainsRect(v.bounds,star.frame));
            for (CALayer *pill in hud.sublayers) {
                NSRect box = pill.frame;
                assert(!pill.hidden && pill.opacity && NSContainsRect(NSInsetRect(v.bounds,3,3),box));
                assert(side==PerchLeft ? NSMinX(box)==6 : NSMaxX(box)==126);
                assert(!NSIntersectsRect(box,avatar.frame) && !NSIntersectsRect(box,star.frame));
                for (CALayer *other in hud.sublayers) if (other!=pill)
                    assert(!NSIntersectsRect(box,other.frame));
            }
        }
        v.hoveringPerch = NO;
        [v focusRemaining:1070 total:1500 hover:NO];
        assert(hud.hidden && star.position.y<100);
    }
}

static void testAcoustics() {
    using namespace dock;
    for (int scene : {1,2,3}) {
        double previous = 0;
        for (int volume : {2,0,1}) { // 柔 / 轻 / 中, same seed and steady-state interval
            DSP dsp;
            dsp.select(scene,volume);
            double sum = 0, squares = 0, peak = 0, delta = 0, last = 0;
            constexpr int count = rate*10;
            for (int i=-2*rate;i<count;++i) {
                double x = dsp.next();
                assert(std::isfinite(x));
                peak = std::max(peak,fabs(x));
                delta = std::max(delta,fabs(x-last));
                last = x;
                if (i>=0) { sum += x; squares += x*x; }
            }
            double rms = sqrt(squares/count), dc = sum/count;
            NSLog(@"DSP %d/%d rms %.6f peak %.6f dc %.6f delta %.6f",scene,volume,rms,peak,dc,delta);
            assert(rms>.003 && rms<.035 && peak<.90 && fabs(dc)<.0015 && delta<.05);
            if (previous) {
                double db = 20*log10(rms/previous);
                assert(db>3 && db<4.5);
            }
            previous = rms;
        }
        for (int other : {1,2,3}) if (other!=scene) {
            DSP dsp;
            double last = 0;
            for (int step : {scene,other,0}) {
                if (step) dsp.select(step,1); else dsp.stop();
                for (int i=0;i<2*rate;++i) {
                    double x = dsp.next();
                    assert(std::isfinite(x) && fabs(x)<.90 && fabs(x-last)<.05);
                    if (step==other && i==rate/3) assert(dsp.gains[scene-1].value>0 && dsp.gains[other-1].value>0);
                    last = x;
                }
            }
            assert(last==0);
        }
    }
    DSP bell;
    bell.select(0,1);
    bell.ring();
    double last = 0;
    for (int i=0;i<2*rate;i++) {
        double x = bell.next();
        assert(fabs(x-last)<.01);
        if (i>=56640) assert(fabs(x)<.000001);
        if (i>=57600) assert(!x);
        last = x;
    }
}

static void checkSky(DockConstellation *sky) {
    NSRect safe = NSInsetRect(sky.bounds,5,5);
    NSUInteger visible = 0, angled = 0, forks = 0;
    for (NSUInteger i=0;i<sky.targets.count;i++) {
        NSRect box = sky.targets[i].rectValue, label = sky.labelRects[i].rectValue;
        assert(NSContainsRect(safe,box));
        NSInteger parent = [sky parentOfStar:i];
        if (i%12==0) assert(parent==-1);
        else {
            assert(parent>=0 && (NSUInteger)parent<i && (NSUInteger)parent/12==i/12);
            NSRect other = sky.targets[parent].rectValue;
            if (fabs(NSMidX(box)-NSMidX(other))>6 && fabs(NSMidY(box)-NSMidY(other))>6) ++angled;
        }
        NSUInteger children = 0;
        for (NSUInteger j=0;j<sky.targets.count;++j) {
            if ([sky parentOfStar:j]==(NSInteger)i) ++children;
            if (j!=i) assert(!NSIntersectsRect(box,sky.targets[j].rectValue));
        }
        if (children>=2) ++forks;
        assert([sky indexAt:NSMakePoint(NSMidX(box),NSMinY(box)+14)]==(NSInteger)i);
        if (NSIsEmptyRect(label)) continue;
        visible++;
        assert(NSContainsRect(safe,label));
        for (NSUInteger j=0;j<sky.targets.count;j++) {
            assert(!NSIntersectsRect(label,sky.labelRects[j].rectValue) || i==j);
            assert(!NSIntersectsRect(label,NSInsetRect(sky.targets[j].rectValue,1,1)));
        }
    }
    assert(visible>=3 && visible<sky.targets.count);
    assert(forks>=sky.targets.count/12 && angled>=sky.targets.count/2);
}

static void testDiscard() {
    DockMockChatService *service = scaleArchive(NO);
    [service appendOpening:[[DockMessage alloc] initWithText:DockCodeDemo() fromUser:NO memory:nil]];
    [service saveDraft:@"继续写"];
    DockChatView *chat = [[DockChatView alloc] initWithServices:fixtureServices(service)];
    chat.reducedMotion = YES;
    NSView *stack = [chat valueForKey:@"stack"];
    DockAttachment *attachment = [[DockAttachment alloc] initWithKind:DockText name:@"手记" detail:@"文本"
        preview:@"草稿" thumbnail:nil];
    assert([chat attach:@[attachment]]);
    pinThree(chat);
    press(chat,@"查看记忆");
    press(chat,@"技术详情");
    chat.blade = YES;
    press(chat,@"切换会话");
    press(chat,@"记忆星匣");
    NSSegmentedControl *mode = [chat valueForKey:@"mode"];
    mode.selectedSegment = 1;
    [mode sendAction:mode.action to:mode.target];
    press([chat valueForKey:@"sky"],@"旅行手帐");
    chat.blade = NO;
    chat.hidden = YES;
    assert(stack.subviews.count==25 && findControl(stack,@"复制代码"));
    [chat discardExpandedViews];
    [chat discardExpandedViews];
    assert(!stack.subviews.count && ![chat valueForKey:@"sky"] && ![chat valueForKey:@"preview"]);
    assert(![(NSView *)[chat valueForKey:@"threads"] subviews].count);
    CFTimeInterval start = CACurrentMediaTime();
    [chat restoreExpandedViews];
    NSLog(@"restore 25 rows including code %.2f ms",1000*(CACurrentMediaTime()-start));
    [chat restoreExpandedViews];
    chat.hidden = NO;
    assert(stack.subviews.count==25 && findControl(stack,@"复制代码"));
    NSView *details = findControl(stack,@"Perch Mock");
    assert(details && !details.hiddenOrHasHiddenAncestor);
    assert([chat.editor.string isEqual:@"继续写"] && chat.draftAttachments.firstObject==attachment && chat.noteCount==3);
    chat.blade = YES;
    press(chat,@"记忆星匣");
    assert([(DockConstellation *)[chat valueForKey:@"sky"] targets].count==12);
}

static void testScaleArchive() {
    DockChatView *chat = [[DockChatView alloc] initWithServices:fixtureServices(scaleArchive(NO))];
    chat.blade = YES;
    chat.reducedMotion = YES;
    press(chat,@"记忆星匣");
    NSSegmentedControl *mode = [chat valueForKey:@"mode"];
    mode.selectedSegment = 1;
    [mode sendAction:mode.action to:mode.target];
    DockConstellation *sky = [chat valueForKey:@"sky"];
    NSArray *layout = sky.targets;
    assert(layout.count==36);
    checkSky(sky);
    for (int i=0;i<36;++i) {
        [sky highlight:i];
        assert(!NSIsEmptyRect(sky.labelRects[i].rectValue) && [layout isEqual:sky.targets]);
        checkSky(sky);
    }
    press(sky,@"窗台花园");
    sky = [chat valueForKey:@"sky"];
    assert(sky.targets.count==12 && [sky.firstMatch.card.title containsString:@"薄荷"]);
    checkSky(sky);
    NSTextField *search = [chat valueForKey:@"search"];
    search.stringValue = @"晚舟";
    [search.delegate controlTextDidChange:[NSNotification notificationWithName:NSControlTextDidChangeNotification object:search]];
    sky = [chat valueForKey:@"sky"];
    assert(!sky.targets.count && ![chat valueForKey:@"preview"]);
    press(sky,@"清除筛选");
    sky = [chat valueForKey:@"sky"];
    assert(!search.stringValue.length && [layout isEqual:sky.targets]);
    sky.preview = nil; // Test arbitrary dimensions independently of the surrounding archive.
    for (CGFloat width : {240.,280.,320.,336.,364.,412.}) for (CGFloat height : {280.,520.,810.})
        for (NSString *topic in @[@"",sky.firstMatch.conversationID]) @autoreleasepool {
            sky.topic = topic.length ? topic : nil;
            [sky load:[chat valueForKey:@"service"] query:@""];
            CGFloat h = [sky arrange:width height:height];
            sky.frame = NSMakeRect(0,0,width,h);
            NSArray *fixed = sky.targets;
            assert(fixed.count==(topic.length ? 12 : 36));
            checkSky(sky);
            for (NSUInteger i=0;i<fixed.count;++i) {
                [sky highlight:i];
                assert(!NSIsEmptyRect(sky.labelRects[i].rectValue) && [fixed isEqual:sky.targets]);
                checkSky(sky);
            }
            [sky highlight:-1];
            NSArray *labels = sky.labelRects;
            sky.light = !sky.light;
            assert([sky arrange:width height:height]==h && [fixed isEqual:sky.targets] && [labels isEqual:sky.labelRects]);
        }
    [sky load:scaleArchive(YES) query:@""];
    assert([sky arrange:336 height:330]>=160 && !sky.targets.count && !sky.firstMatch);
}

static void testSound() {
    for (int scene=0;scene<=3;++scene) {
        dock::DSP dsp;
        dsp.select(scene,1);
        if (!scene) dsp.ring();
        float peak = 0, last = 0;
        for (int i=0;i<2*dock::rate;++i) {
            float sample = dsp.next();
            assert(std::isfinite(sample) && fabs(sample)<.23);
            peak = std::max(peak,std::abs(sample));
            if (scene) {
                float gain = dsp.gains[scene-1].value;
                assert(gain>=last-.000001 && gain-last<.00004);
                last = gain;
            } else if (i>=57600) assert(!sample);
        }
        assert(peak>.001 && (!scene || last==1));
        dsp.stop();
        for (int i=0;i<dock::rate;++i) {
            float sample = dsp.next();
            if (scene) {
                float gain = dsp.gains[scene-1].value;
                assert(gain<=last+.000001 && last-gain<.00005);
                last = gain;
            }
            if (i>=33600) assert(!sample);
        }
    }
    DockSound *output = [[DockSound alloc] initOffline];
    assert(!output.running && [output play:1 volume:0 chime:NO] && [output renderOffline]);
    [output fadeOut];
    for (int i=0;i<36;++i) assert([output renderOffline]);
    spin(.86);
    assert(!output.running && ![output valueForKey:@"engine"] && ![output valueForKey:@"node"]);
    NSString *domain = [@"org.uaetheria.side-dock.sound." stringByAppendingString:NSUUID.UUID.UUIDString];
    NSUserDefaults *prefs = [[NSUserDefaults alloc] initWithSuiteName:domain];
    PerchView *view = [[PerchView alloc] initWithImages:@{}];
    PerchPanel *panel = [[PerchPanel alloc] initWithPerch:view preferences:prefs];
    [panel setValue:output forKey:@"audio"];
    NSMenu *menu = [panel.perchMenu itemWithTitle:@"伴随白噪"].submenu;
    auto choose = ^(NSString *title) {
        NSInteger index = [menu indexOfItemWithTitle:title];
        assert(index>=0);
        [menu performActionForItemAtIndex:index];
    };
    [panel startFocus:60];
    assert(!output.running);
    [panel endFocus];
    choose(@"专注时自动伴随");
    choose(@"中");
    [panel startFocus:60];
    assert(output.running && [view.soundName isEqual:@"静夜细雨"]);
    [panel endFocus];
    assert(!view.soundName);
    choose(@"轻风拂林");
    view.hoveringPerch = YES;
    assert([view muteAt:NSMakePoint(70,55)] && [prefs integerForKey:@"scene"]==2);
    [panel sendEvent:[NSEvent mouseEventWithType:NSEventTypeLeftMouseDown location:NSMakePoint(70,55)
        modifierFlags:0 timestamp:0 windowNumber:panel.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1]];
    assert(!view.soundName && !panel.expanded);
    [panel close];
    assert(!output.running);
    [prefs removePersistentDomainForName:domain];
}

static void testStars() {
    DockMockChatService *service = [DockMockChatService new];
    DockChatView *chat = [[DockChatView alloc] initWithServices:fixtureServices(service)];
    chat.reducedMotion = YES;
    chat.blade = YES;
    NSButton *tab = [chat valueForKey:@"memories"];
    [tab sendAction:tab.action to:tab.target];
    NSSegmentedControl *mode = [chat valueForKey:@"mode"];
    assert(!mode.selectedSegment);
    mode.selectedSegment = 1;
    [mode sendAction:mode.action to:mode.target];
    DockConstellation *sky = [chat valueForKey:@"sky"];
    NSArray *layout = sky.targets;
    assert(layout.count==9 && sky.matches.count==9);
    for (NSUInteger i=0;i<layout.count;++i) {
        NSRect box = sky.targets[i].rectValue;
        assert(NSContainsRect(sky.bounds,box));
        NSRect label = sky.labelRects[i].rectValue;
        assert(!NSIsEmptyRect(label) && NSContainsRect(sky.bounds,label));
        assert([sky indexAt:NSMakePoint(NSMidX(label),NSMidY(label))]==(NSInteger)i);
        for (NSUInteger j=0;j<layout.count;++j) {
            assert(!NSIntersectsRect(label,sky.targets[j].rectValue));
            if (i!=j) assert(!NSIntersectsRect(label,sky.labelRects[j].rectValue));
        }
        assert([sky indexAt:NSMakePoint(NSMidX(box),NSMinY(box)+14)]==(NSInteger)i);
        for (NSUInteger j=0;j<i;++j) assert(!NSIntersectsRect(box,sky.targets[j].rectValue));
    }
    assert([sky indexAt:NSZeroPoint]<0);
    NSTextField *search = [chat valueForKey:@"search"];
    search.stringValue = @"薄荷";
    [search.delegate controlTextDidChange:[NSNotification notificationWithName:NSControlTextDidChangeNotification object:search]];
    sky = [chat valueForKey:@"sky"];
    assert([layout isEqual:sky.targets] && sky.matches.count==2 && [sky.matches containsIndex:8]);
    [sky highlight:8];
    assert([[[[chat valueForKey:@"preview"] valueForKey:@"title"] stringValue] containsString:@"薄荷"]);
    NSRect box = sky.targets[8].rectValue;
    NSPoint click = [sky convertPoint:NSMakePoint(NSMidX(box),NSMinY(box)+14) toView:nil];
    [sky mouseDown:[NSEvent mouseEventWithType:NSEventTypeLeftMouseDown location:click modifierFlags:0
        timestamp:0 windowNumber:0 context:nil eventNumber:1 clickCount:1 pressure:1]];
    NSView *stack = [chat valueForKey:@"stack"];
    assert([service.currentConversation.title isEqual:@"清晨备忘"] && ![[chat valueForKey:@"browsing"] boolValue]);
    assert([[stack.subviews[1] valueForKey:@"opened"] boolValue]);
}

int main() {
    @autoreleasepool {
        testGeometry();
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSArray *args = NSProcessInfo.processInfo.arguments;
        if (args.count==5 && ([args[1] isEqual:@"--m9-idle"] || [args[1] isEqual:@"--m9-chaos"])) {
            NSDictionary *images = @{@"avatarImage":args[2],@"expandedAvatarImage":args[3],@"expressionDir":args[4]};
            @autoreleasepool { testHUD(images); [CATransaction flush]; }
            testChaos(images,[args[1] isEqual:@"--m9-idle"]);
            return 0;
        }
        if ((args.count >= 3 && args.count <= 5) && ([args[1] isEqual:@"--residency"] || [args[1] isEqual:@"--idle-180"] || [args[1] isEqual:@"--m8-live"])) {
            residency(args[2],args.count>=4 ? args[3] : nil,args.count==5 ? args[4] : nil,
                      [args[1] isEqual:@"--residency"] ? 1800 : 180,[args[1] isEqual:@"--m8-live"]);
            return 0;
        }
        if ([args.lastObject isEqual:@"--chaos"]) { testChaos(@{},NO); return 0; }
        testHUD(@{});
        if (args.count==5 && [args[1] isEqual:@"--m91"])
            testHUD(@{@"avatarImage":args[2],@"expandedAvatarImage":args[3],@"expressionDir":args[4]});
        testAcoustics();
        @autoreleasepool { testDiscard(); }
        testScaleArchive();
        puts("PASS mirrored HUD bounds, organic branches, 36/12-star bounds and labels, topic reset, RMS/DC/dB, crossfades and chime tail");
        if (args.count>1 && [args[1] isEqual:@"--m91"]) return 0;
        testDictation();
        testVoiceAndNotes();
        puts("PASS note cap, copy, unpin, jump, slash viewport, voice stream, draft and Esc priority");
        testSound();
        puts("PASS offline noise, chime, limits, ramps and engine teardown");
        testStars();
        puts("PASS star geometry, hits, filtering, hover and source");
        if ([args.lastObject isEqual:@"--m8"]) return 0;
        testChaos(@{},NO);
        testCommands();
        puts("PASS Markdown streaming, private copy, commands, IME, two Esc levels and temporary isolation");
        testAura();
        testFocus();
        puts("PASS focus cadence, suppression, sleep, completion, cancel and haptics");
        testFeed();
        puts("PASS five tones, static fallback, drag gates, four payloads, cap, isolated drafts, attachment-only and memory");
        testProactive();
        puts("PASS proactive non-key, mirror, pass-through, pause, timeout, mute, lock, opening and draft");
        testEditingFocus();
        puts("PASS edit during resize, archive caret, passive reflow and pinned reopen");
        testPoses();
        puts("PASS six expression slots, registered contacts, missing/shifted fallback, blink and reduced motion");
        puts("PASS grip, palm light, rim tracking, reversals, crossfade, feedback and cancellation");
        testLiquid();
        testShortcutSelection();
        testBlade();
        puts("PASS three states, safe frame, hotkey lifecycle, drafts, archive, deep link, Esc and click-through");
        testWhisperRevocation();
        testWhisper();
        puts("PASS liquid, expanded picking, private copy, key restoration, mirror, pin, blur, IME, Shift+Enter, stop, memory and disclosure");
        testService();
        testAlpha();
        testPanel();
        puts("PASS mirror, safe area, dock anchor, geometry, alpha, stack, motion, early return, scrollbar, hysteresis, tap/drag, restore, sleep/wake");
    }
}
