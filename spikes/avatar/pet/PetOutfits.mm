#import "PetOutfits.h"
#import "WorkshopPlayer.h"
#import <ImageIO/ImageIO.h>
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
    BOOL _restoreWhenVisible, _allowsMotion;
    NSDictionary *_motions;
    NSMutableSet *_installed;
    NSUInteger _motionGeneration, _phaseCount, _imageCount;
    WorkshopPlayer *_motionPlayer;
    NSMutableDictionary *_motionRun;
    NSBlockOperation *_motionLoad, *_motionDelivery;
    NSMutableDictionary *_prepared;
#ifdef PET_INSTRUMENTATION
    BOOL _reportedVisible;
#endif
    NSTimer *_deadline;
    NSOperationQueue *_loader;
}
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background {
    if ((self = [super init])) {
        _background = background;
        _motions = config[@"outfit_motions"];
        _installed = [NSMutableSet new];
        for (NSString *key in _motions)
            if ([_motions[key][@"installed"] boolValue]) [_installed addObject:key];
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
             @"motion":@{@"generation":@(_motionGeneration), @"loading":@(_motionLoad != nil),
                         @"timers":@([[_motionPlayer state][@"playing"] boolValue]), @"frames":@(_phaseCount),
                         @"unique_images":@(_imageCount), @"candidate":@(_prepared != nil),
                         @"callback":@(_motionPlayer != nil || _motionDelivery != nil), @"installed":@(_active && [_installed containsObject:_active[@"ticket"][@"outfit_id"]]),
                         @"installed_outfits":_installed.allObjects},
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
    [self stopMotion];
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
- (BOOL)boundFor:(NSString *)outfit {
    NSDictionary *dependency = _motions[outfit][@"dependency"], *ticket = _active[@"ticket"];
    if (!dependency || !_saved || _awaitingCore || _ticket || _preview ||
        ![ticket[@"character_id"] isEqual:_character]) return NO;
    for (NSString *key in dependency)
        if (![ticket[key] isEqual:dependency[key]]) return NO;
    return YES;
}
- (BOOL)canPlayMotion:(NSString *)outfit {
    return [self boundFor:outfit] && [_installed containsObject:outfit] && _allowsMotion &&
           !_view.hidden && _view.window.visible && (_view.window.occlusionState & NSWindowOcclusionStateVisible);
}
- (NSDictionary *)scopeFor:(NSString *)outfit {
    return @{@"character_id":_character, @"outfit_id":outfit, @"active":_active,
             @"digest":_motions[outfit][@"digest"]};
}
- (NSString *)resourceRevision:(NSString *)outfit verify:(BOOL)verify {
    NSMutableDictionary *fields = [[self scopeFor:outfit] mutableCopy];
    fields[@"verify"] = @(verify);
    return post(@"motion_check", fields)[@"revision"];
}
- (void)setAllowsMotion:(BOOL)allowed {
    _allowsMotion = allowed;
    if (!allowed) [self stopMotion];
}
- (void)endMotion:(NSString *)reason {
    if (!_motionRun) return;
    _motionRun[@"end_ms"] = @(nowMs());
    _motionRun[@"result"] = reason;
    NSDictionary *run = _motionRun;
    _motionRun = nil;
    _motionPlayer = nil;
    _motionLoad = nil;
    _phaseCount = _imageCount = 0;
    evidence(@{@"kind":[run[@"outfit"] stringByAppendingString:@"_motion_end"], @"run":run, @"state":[self metrics]});
}
- (void)stopMotion {
    if (!_motionRun) return;
    [_motionDelivery cancel];
    [_motionLoad cancel];
    [_motionLoad waitUntilFinished];
    [_prepared removeAllObjects];
    _prepared = nil;
    _motionDelivery = nil;
    [_motionPlayer cancelMotion]; // Synchronously restores this player's captured static entry and detaches its timer.
    [self endMotion:@"interrupted"];
}
- (void)playMotion:(NSString *)outfit {
    double requested = nowMs();
    if (![self canPlayMotion:outfit]) return;
    NSString *revision = [self resourceRevision:outfit verify:NO];
    if (!revision) return;
    [self stopMotion];
    NSDictionary *motion = _motions[outfit];
    NSDictionary *active = _active;
    NSUInteger generation = ++_motionGeneration;
    NSMutableArray *events = [NSMutableArray new];
    _motionRun = [@{@"generation":@(generation), @"request_ms":@(requested), @"outfit":outfit, @"active":active,
                    @"frames":events, @"window_number":@(_view.window.windowNumber)} mutableCopy];
    NSImage *idle = _saved;
    __weak PetOutfits *weak = self;
    NSBlockOperation *op = [NSBlockOperation new];
    NSMutableDictionary *prepared = [NSMutableDictionary new];
    _prepared = prepared;
    __weak NSBlockOperation *operation = op;
    [op addExecutionBlock:^{
        if (operation.cancelled) return;
        NSURLRequest *request = [NSURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:[@"motion/" stringByAppendingString:outfit]]
                                                 cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:4];
        NSData *bytes = [NSURLConnection sendSynchronousRequest:request returningResponse:nil error:nil];
        NSDictionary *pack = bytes ? [NSPropertyListSerialization propertyListWithData:bytes options:0 format:nil error:nil] : nil;
        NSDictionary *spec = pack[@"spec"];
        NSArray *phases = spec[@"phases"], *sources = pack[@"images"];
        if (![pack[@"digest"] isEqual:motion[@"digest"]] || ![spec[@"package_id"] isEqual:motion[@"id"]] ||
            ![spec[@"dependency"] isEqual:motion[@"dependency"]] || phases.count != [motion[@"phases"] unsignedIntegerValue] ||
            sources.count != [motion[@"images"] unsignedIntegerValue]) return;
        NSMutableArray *frames = [NSMutableArray new];
        NSMutableDictionary *decoded = [NSMutableDictionary new];
        for (NSDictionary *phase in phases) {
            if (operation.cancelled) return;
            NSString *key = phase[@"sha256"];
            NSImage *image = decoded[key];
            if (!image) {
                if (decoded.count >= sources.count) return;
                NSData *data = sources[decoded.count];
                if (![digestOf(data) isEqual:key]) return;
                if ([key isEqual:motion[@"dependency"][@"digest"]]) image = idle;
                else {
                    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)data, NULL);
                    CGImageRef cg = source ? CGImageSourceCreateImageAtIndex(source, 0,
                        (__bridge CFDictionaryRef)@{(__bridge NSString *)kCGImageSourceShouldCacheImmediately:@YES}) : NULL;
                    if (source) CFRelease(source);
                    if (!cg) return;
                    if (CGImageGetWidth(cg) == 1086 && CGImageGetHeight(cg) == 1448)
                        image = [[NSImage alloc] initWithCGImage:cg size:idle.size];
                    CGImageRelease(cg);
                    if (!image) return;
                }
                decoded[key] = image;
            }
            [frames addObject:image];
        }
        if (operation.cancelled || decoded.count != sources.count) return;
        prepared[@"unique"] = @(decoded.count);
        prepared[@"frames"] = frames;
        prepared[@"phases"] = phases;
    }];
    NSBlockOperation *delivery = [NSBlockOperation blockOperationWithBlock:^{
        PetOutfits *s = weak;
        if (!s || !s->_motionRun || s->_motionGeneration != generation) return;
        NSArray *frames = prepared[@"frames"], *phases = prepared[@"phases"];
        s->_motionLoad = nil;
        s->_motionDelivery = nil;
        s->_prepared = nil;
        if (!frames || ![s canPlayMotion:outfit] || active != s->_active ||
            ![revision isEqual:[s resourceRevision:outfit verify:NO]]) {
            s->_status = @"动作不可用，请检查已应用衣装或修复动作包";
            [s endMotion:@"unavailable"];
            return;
        }
        s->_status = nil;
        s->_phaseCount = frames.count;
        s->_imageCount = [prepared[@"unique"] unsignedIntegerValue];
        s->_motionRun[@"package_digest"] = motion[@"digest"];
        NSMutableArray *firstReference = [NSMutableArray new];
        for (NSImage *frame in frames) [firstReference addObject:@([frames indexOfObjectIdenticalTo:frame])];
        s->_motionRun[@"ready_ms"] = @(nowMs());
        evidence(@{@"kind":[outfit stringByAppendingString:@"_motion_ready"], @"generation":@(generation),
                   @"window_number":@(s->_view.window.windowNumber), @"unique_images":@(s->_imageCount), @"phase_refs":@(frames.count),
                   @"first_reference":firstReference, @"newly_decoded":@(s->_imageCount - 1), @"reused_static":@1});
        s->_motionPlayer = [[WorkshopPlayer alloc] initWithView:s->_view options:motion];
        [s->_motionPlayer playFrames:frames routes:[phases valueForKey:@"route"]
            durations:[phases valueForKey:@"ms"] valid:^BOOL{
                PetOutfits *owner = weak;
                return owner && owner->_motionRun && owner->_motionGeneration == generation &&
                    active == owner->_active && [owner canPlayMotion:outfit] &&
                    [revision isEqual:[owner resourceRevision:outfit verify:NO]];
            } assigned:^(NSUInteger index) {
                NSString *route = phases[index][@"route"];
                [events addObject:@{@"route":route, @"index":@(index), @"at_ms":@(nowMs())}];
#ifdef PET_INSTRUMENTATION
                if ([weak.testStopRoute isEqual:route] || [weak.testStopIndex isEqual:@(index)]) {
                    weak.testStopRoute = nil;
                    weak.testStopIndex = nil;
                    dispatch_async(dispatch_get_main_queue(), ^{
                        PetOutfits *owner = weak;
                        if (owner && owner->_motionGeneration == generation && owner->_motionRun)
                            [owner action:@"outfit/stop"];
                    });
                }
#endif
            } ended:^(BOOL finished) {
                PetOutfits *owner = weak;
                if (owner && owner->_motionGeneration == generation)
                    [owner endMotion:finished ? @"completed" : @"interrupted"];
            }];
    }];
    [delivery addDependency:op];
    _motionDelivery = delivery;
    [NSOperationQueue.mainQueue addOperation:delivery];
    _motionLoad = op;
    [_loader addOperation:op];
}
- (void)action:(NSString *)name {
    NSArray *parts = [name componentsSeparatedByString:@"/"];
    NSString *mode = parts[1], *outfit = parts.lastObject;
    if ([mode isEqual:@"play"]) { [self playMotion:outfit]; return; }
    if ([mode isEqual:@"stop"]) {
        if (parts.count == 2 || [_motionRun[@"outfit"] isEqual:outfit]) [self stopMotion];
        return;
    }
    if ([mode isEqual:@"restore"]) { [self restore]; return; }
    BOOL motion = [mode isEqual:@"motion-install"];
    NSMutableDictionary *scope = nil;
    if (motion) {
        if (![self boundFor:outfit]) return;
        scope = [[self scopeFor:outfit] mutableCopy];
        scope[@"scope_only"] = @YES;
        if (![post(@"motion_check", scope)[@"valid"] boolValue]) return;
    }
    [self cancel];
    _status = nil;
#ifdef PET_INSTRUMENTATION
    if ([mode isEqual:@"faildraw"] && [config[@"probe"] boolValue]) {
        _view.preventDraw = YES;
        mode = @"apply";
    }
#endif
    if ([mode isEqual:@"cancel"]) return;
    if ([mode isEqual:@"repair"] || [mode isEqual:@"motion-install"]) {
        NSOpenPanel *picker = NSOpenPanel.openPanel;
        picker.message = @"选择对应已验原件的 sample.json";
        if ([picker runModal] == NSModalResponseOK) {
            NSMutableDictionary *fields = motion ? [scope mutableCopy] :
                [@{@"character_id":_character, @"outfit_id":outfit} mutableCopy];
            fields[@"sample"] = picker.URL.path;
            NSDictionary *r = post(motion ? @"motion_install" : @"outfit_install", fields);
            if ([r[@"installed"] boolValue]) {
                if (motion) [_installed addObject:outfit];
                else [self restore];
            }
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
    sub.autoenablesItems = NO;
    for (NSMenuItem *item in sub.itemArray) if (!item.action) item.enabled = NO;
    for (NSString *outfit in @[@"base", @"work"]) {
        BOOL bound = [self boundFor:outfit];
        if (bound) {
            NSMutableDictionary *scope = [[self scopeFor:outfit] mutableCopy];
            scope[@"scope_only"] = @YES;
            bound = [post(@"motion_check", scope)[@"valid"] boolValue];
        }
        for (NSArray *row in @[@[@"安装或修复",@"motion-install"], @[@"播放",@"play"], @[@"停止",@"stop"]]) {
            NSString *title = [NSString stringWithFormat:@"%@「%@」",row[0],_motions[outfit][@"title"]];
            NSMenuItem *item = [sub addItemWithTitle:title action:@selector(choose:) keyEquivalent:@""];
            item.target = self;
            item.representedObject = [NSString stringWithFormat:@"outfit/%@/%@",row[1],outfit];
            if ([row[1] isEqual:@"play"])
                item.enabled = [self canPlayMotion:outfit] && [self resourceRevision:outfit verify:YES] != nil;
            else if ([row[1] isEqual:@"stop"]) item.enabled = [_motionRun[@"outfit"] isEqual:outfit];
            else item.enabled = bound;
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
