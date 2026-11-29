#import "PetOutfits.h"
#import "../apple/Spike.h"
#import <CommonCrypto/CommonDigest.h>
#import <QuartzCore/QuartzCore.h>

// Only the mounted PetWindow view produces this callback. Snapshot/export views never own a ticket.
@interface OutfitPortrait : NSImageView
@property(copy) void (^didDraw)(void);
#ifdef PET_INSTRUMENTATION
@property BOOL preventDraw;
#endif
@end
@implementation OutfitPortrait
- (void)drawRect:(NSRect)dirty {
#ifdef PET_INSTRUMENTATION
    if (self.preventDraw) return;
#endif
    [super drawRect:dirty];
    if (self.didDraw && self.window.visible && !self.hidden &&
        (self.window.occlusionState & NSWindowOcclusionStateVisible) && !NSIsEmptyRect(dirty)) {
        void (^drawn)(void) = self.didDraw;
        self.didDraw = nil;
        dispatch_async(dispatch_get_main_queue(), drawn);
    }
}
@end

static NSString *outfitName(NSString *outfit) {
    return [outfit isEqual:@"base"] ? @"基础装 E02" : @"工作装 W01";
}
static NSString *digestOf(NSData *bytes) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes.bytes, (CC_LONG)bytes.length, digest);
    NSMutableString *text = [NSMutableString string];
    for (unsigned char byte : digest) [text appendFormat:@"%02x", byte];
    return text;
}

@implementation PetOutfits {
    OutfitPortrait *_view;
    NSArray<NSView *> *_background;
    NSString *_character, *_preview, *_status;
    NSDictionary *_active, *_ticket;
    NSImage *_saved;
    NSUInteger _revision;
    BOOL _restoreWhenVisible;
#ifdef PET_INSTRUMENTATION
    BOOL _reportedVisible;
#endif
    NSTimer *_deadline;
    NSOperationQueue *_loader;
}
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background {
    if ((self = [super init])) {
        _background = background;
        _view = [[OutfitPortrait alloc] initWithFrame:stage.bounds];
        _view.imageScaling = NSImageScaleProportionallyUpOrDown;
        _view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        _view.hidden = YES;
        [stage addSubview:_view];
        _loader = [NSOperationQueue new];
        _loader.maxConcurrentOperationCount = 1;
    }
    return self;
}
- (BOOL)displaying { return !_view.hidden; }
- (NSDictionary *)metrics {
    return @{@"client_build":[NSBundle.mainBundle objectForInfoDictionaryKey:@"AetheriaSourceCommit"] ?: @"",
             @"active":_active ?: @{}, @"preview":_preview ?: @"", @"candidate":@(_ticket != nil),
             @"saved_image":@(_saved != nil), @"visible_image":@(_view.image != nil),
             @"draw_callback":@(_view.didDraw != nil), @"deadline":@(_deadline.valid),
             @"loads":@(_loader.operationCount), @"status":_status ?: @""};
}
- (void)show:(NSImage *)image {
    _view.image = image;
    _view.hidden = image == nil;
    for (NSView *view in _background) view.alphaValue = image ? 0 : 1;
}
- (void)cancel {
    ++_revision;
    [_loader cancelAllOperations];
    [_deadline invalidate];
    _deadline = nil;
    _view.didDraw = nil;
#ifdef PET_INSTRUMENTATION
    _view.preventDraw = NO;
#endif
    if (_ticket) post(@"outfit_cancel", @{@"character_id":_character, @"ticket":_ticket});
    _ticket = nil;
    _preview = nil;
    [self show:_saved];
}
- (void)bindCharacter:(NSString *)character {
    if ([_character isEqual:character]) return;
    [self cancel];
    _character = [character copy];
    _restoreWhenVisible = NO;
    _awaitingCore = NO;
    _active = nil;
    _saved = nil;
    [self show:nil];
    [self restore];
}
- (void)restore {
    if (!_character || [_character isEqual:@"local-avatar"]) return;
    [self cancel];
    NSDictionary *reply = post(@"outfit_restore", @{@"character_id":_character});
    _awaitingCore = !reply[@"active"];
    if (_awaitingCore) { _status = @"Core 未连接，可重试恢复"; return; }
    NSDictionary *active = reply[@"active"] == NSNull.null ? nil : reply[@"active"];
    if (![_active isEqual:active]) { _saved = nil; [self show:nil]; }
    _active = active;
    _status = nil;
    NSString *outfit = _active[@"ticket"][@"outfit_id"];
    if (outfit) {
        _restoreWhenVisible = !_view.window.visible || !(_view.window.occlusionState & NSWindowOcclusionStateVisible);
        if (!_restoreWhenVisible) [self load:outfit mode:@"restore"];
    }
}
- (void)visibilityChanged:(BOOL)visible {
#ifdef PET_INSTRUMENTATION
    if ([config[@"probe"] boolValue] && _reportedVisible != visible) {
        _reportedVisible = visible;
        evidence(@{@"kind":@"outfit_visibility", @"visible":@(visible)});
    }
#endif
    if (!visible) {
        if (_active && !_saved) _restoreWhenVisible = YES;
        [self cancel];
    } else if (_restoreWhenVisible) {
        _restoreWhenVisible = NO;
        [self restore];
    }
}
- (void)fail:(NSString *)reason {
    NSDictionary *ticket = _ticket;
    [self cancel];
    _status = reason;
    evidence(@{@"kind":@"outfit_failed", @"reason":reason, @"ticket":ticket ?: @{}, @"state":[self metrics]});
}
- (void)drawn:(NSUInteger)revision image:(NSImage *)image digest:(NSString *)digest mode:(NSString *)mode {
    if (revision != _revision || _view.image != image || _view.hidden || !_view.window.visible ||
        !(_view.window.occlusionState & NSWindowOcclusionStateVisible)) return;
    [_deadline invalidate];
    _deadline = nil;
    [CATransaction flush];
    if ([mode isEqual:@"apply"]) {
        evidence(@{@"kind":@"outfit_first_frame", @"ticket":_ticket, @"sha256":digest,
                   @"window_number":@(_view.window.windowNumber), @"previous":_active ?: @{}});
        NSDictionary *reply = post(@"outfit_frame", @{@"character_id":_character, @"ticket":_ticket});
        if (![reply[@"active"][@"ticket"] isEqual:_ticket]) {
            [self fail:@"提交未确认，请重试恢复"];
            [self restore]; // Reconcile a lost response after a successful Core transaction.
            return;
        }
        _active = reply[@"active"];
        _ticket = nil;
    }
    if (![mode isEqual:@"preview"]) { _saved = image; _preview = nil; }
    _status = nil;
    evidence(@{@"kind":@"outfit_display", @"mode":mode, @"sha256":digest, @"state":[self metrics],
               @"window_number":@(_view.window.windowNumber), @"scale":@(_view.window.backingScaleFactor)});
}
- (void)load:(NSString *)outfit mode:(NSString *)mode {
    NSUInteger revision = ++_revision;
    NSString *expected = [mode isEqual:@"apply"] ? _ticket[@"digest"] : _active[@"ticket"][@"digest"];
    __weak PetOutfits *weak = self;
    [_loader addOperationWithBlock:^{
        NSData *data = loadAsset([@"static/" stringByAppendingString:outfit]);
        NSString *digest = data.length ? digestOf(data) : nil;
        NSBitmapImageRep *rep = data ? [NSBitmapImageRep imageRepWithData:data] : nil;
        NSImage *image = nil;
        if (rep.pixelsWide == 1086 && rep.pixelsHigh == 1448 &&
            ([mode isEqual:@"preview"] || [digest isEqual:expected])) {
            image = [[NSImage alloc] initWithSize:NSMakeSize(1086,1448)];
            [image addRepresentation:rep];
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            PetOutfits *s = weak;
            if (!s || revision != s->_revision) return;
            if (!image) { [s fail:@"原件不可用，请从已验样本修复"]; return; }
            if (!s->_view.window.visible || !(s->_view.window.occlusionState & NSWindowOcclusionStateVisible)) {
                [s fail:@"请显示角色窗口后重试"]; return;
            }
            s->_view.didDraw = ^{
                [weak drawn:revision image:image digest:digest mode:mode];
            };
            [s show:image];
            s->_view.needsDisplay = YES;
            [s->_view displayIfNeeded];
            s->_deadline = [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(NSTimer *t) {
                PetOutfits *owner = weak;
                if (owner && revision == owner->_revision) [owner fail:@"窗口首帧未完成，可重试"];
            }];
        });
    }];
}
- (void)action:(NSString *)name {
    NSArray *parts = [name componentsSeparatedByString:@"/"];
    NSString *mode = parts[1], *outfit = parts.lastObject;
    if ([mode isEqual:@"restore"]) { [self restore]; return; }
    [self cancel];
    _status = nil;
#ifdef PET_INSTRUMENTATION
    if ([mode isEqual:@"faildraw"] && [config[@"probe"] boolValue]) {
        _view.preventDraw = YES;
        mode = @"apply";
    }
#endif
    if ([mode isEqual:@"cancel"]) return;
    if ([mode isEqual:@"repair"]) {
        NSOpenPanel *picker = NSOpenPanel.openPanel;
        picker.message = @"选择对应已验原件的 sample.json";
        if ([picker runModal] == NSModalResponseOK) {
            NSDictionary *r = post(@"outfit_install", @{@"character_id":_character, @"outfit_id":outfit,
                                                         @"sample":picker.URL.path});
            if ([r[@"installed"] boolValue]) [self restore];
            else _status = @"安装失败，请选择完整的已验原件样本";
        }
        return;
    }
    if (!_view.window.visible || !(_view.window.occlusionState & NSWindowOcclusionStateVisible)) {
        _status = @"请先显示角色窗口"; return;
    }
    if ([mode isEqual:@"apply"]) {
        NSDictionary *r = post(@"outfit_begin", @{@"character_id":_character, @"outfit_id":outfit});
        if (!r[@"ticket"]) { _status = @"应用请求失败，请重试恢复"; return; }
        _ticket = r[@"ticket"];
        evidence(@{@"kind":@"outfit_pending", @"ticket":_ticket, @"previous":_active ?: @{}});
    } else _preview = outfit;
    [self load:outfit mode:mode];
}
- (void)choose:(NSMenuItem *)item { [self action:item.representedObject]; }
- (void)addMenu:(NSMenu *)menu {
    if (!_character || [_character isEqual:@"local-avatar"]) return;
    NSMenuItem *group = [menu addItemWithTitle:@"栖光外观" action:nil keyEquivalent:@""];
    NSMenu *sub = [NSMenu new];
    group.submenu = sub;
    NSString *active = _active[@"ticket"][@"outfit_id"];
    [sub addItemWithTitle:[@"当前使用 · " stringByAppendingString:active ? outfitName(active) : @"默认形象"]
                   action:nil keyEquivalent:@""];
    if (_preview) [sub addItemWithTitle:[@"正在预览 · " stringByAppendingString:outfitName(_preview)] action:nil keyEquivalent:@""];
    if (_status) [sub addItemWithTitle:_status action:nil keyEquivalent:@""];
    for (NSString *outfit in @[@"base", @"work"]) {
        for (NSArray *row in @[@[@"预览",@"preview"], @[@"应用",@"apply"], @[@"安装或修复",@"repair"]]) {
            NSMenuItem *item = [sub addItemWithTitle:[NSString stringWithFormat:@"%@ %@",row[0],outfitName(outfit)]
                                              action:@selector(choose:) keyEquivalent:@""];
            item.target = self;
            item.representedObject = [NSString stringWithFormat:@"outfit/%@/%@",row[1],outfit];
        }
    }
    for (NSArray *row in @[@[@"取消预览或应用",@"cancel"], @[@"重试恢复",@"restore"]]) {
        NSMenuItem *item = [sub addItemWithTitle:row[0] action:@selector(choose:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = [@"outfit/" stringByAppendingString:row[1]];
    }
}
- (void)finish {
    [self cancel];
    _saved = nil;
    [self show:nil];
    [_view removeFromSuperview];
}
@end
