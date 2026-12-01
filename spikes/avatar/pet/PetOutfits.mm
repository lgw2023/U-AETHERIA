#import "PetOutfits.h"
#import "WorkshopPlayer.h"
#import "OutfitImages.h"
#import "PortraitView.h"
#import <ImageIO/ImageIO.h>
#import "../apple/Spike.h"
#import <QuartzCore/QuartzCore.h>

static NSString *outfitName(NSString *outfit) {
    if ([outfit isEqual:@"default"]) return @"默认形象（DeepSeek）";
    return [outfit isEqual:@"base"] ? @"基础装 E02" : @"工作装 W01";
}
static NSImage *fullPortrait(NSData *data) {
    if (!data.length) return nil;
    NSBitmapImageRep *rep = [NSBitmapImageRep imageRepWithData:data];
    if (rep.pixelsWide != 1086 || rep.pixelsHigh != 1448) return nil;
    NSImage *image = [[NSImage alloc] initWithSize:NSMakeSize(1086,1448)];
    [image addRepresentation:rep];
    return image;
}

// Keep at most one read/decode operation. Its main-queue completion takes only the newest request.
@interface ExpressionLoad : NSOperation
@property(copy) NSDictionary *entry;
@property(copy) NSString *outfit;
@property(strong) NSImage *portrait;
@end
@implementation ExpressionLoad
- (void)main {
    if (self.cancelled) return;
    NSString *path = expressionImagePath(self.outfit, self.entry[@"id"]);
    NSURLRequest *request = [NSURLRequest requestWithURL:[baseURL URLByAppendingPathComponent:path]
        cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:4];
    NSData *data = [NSURLConnection sendSynchronousRequest:request returningResponse:nil error:nil];
    if (!self.cancelled && data && [outfitImageDigest(data) isEqual:self.entry[@"sha256"]])
        self.portrait = fullPortrait(data);
}
@end

@implementation PetOutfits {
    PortraitView *_view;
    PortraitView *_portrait;
    NSImage *_idle;
    NSString *_idleDigest;
    NSArray<NSView *> *_background;
    NSString *_character, *_preview, *_status;
    NSDictionary *_active, *_ticket, *_request, *_resources;
    NSString *_loadingOutfit;
    BOOL _confirming;
    NSImage *_saved, *_ambientFrame, *_ambientNeutral;
    NSDictionary *_ambientOwner;
    NSDictionary *_entriesByOutfit, *_expressionScope;
    NSString *_expressionID, *_candidateID, *_rendererLease;
    NSImage *_expressionImage;
    NSDictionary *_automaticRequest;
    BOOL (^_validIntent)(void);
    PetDrawValidation _validateDraw;
    void (^_receipt)(NSArray *);
    NSString *_automaticID;
    NSUInteger _expressionReads, _expressionDecodes;
    BOOL _leaseInvalid;
    ExpressionLoad *_expressionLoad;
    NSUInteger _expressionGeneration, _assignments;
    BOOL _staticLoading, _manualNeutral, _selectingNeutral;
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
    NSHashTable<NSImage *> *_expressionImages;
#endif
    NSTimer *_deadline;
    NSOperationQueue *_loader;
}
- (instancetype)initWithStage:(NSView *)stage background:(NSArray<NSView *> *)background
                 idle:(NSImage *)idle bytes:(NSData *)bytes {
    if ((self = [super init])) {
        _background = background;
        if ([background.lastObject isKindOfClass:PortraitView.class]) {
            _portrait = (PortraitView *)background.lastObject;
            _idle = idle;
            _idleDigest = bytes ? outfitImageDigest(bytes) : nil;
        }
#ifdef PET_INSTRUMENTATION
        _expressionImages = [NSHashTable weakObjectsHashTable];
#endif
        _motions = config[@"outfit_motions"];
        NSMutableDictionary *entries = [NSMutableDictionary new];
        for (NSString *key in _motions) {
            NSMutableDictionary *byCode = [NSMutableDictionary new];
            for (NSDictionary *entry in expressionDescriptor(key)[@"entries"]) byCode[entry[@"id"]] = entry;
            entries[key] = byCode;
        }
        _entriesByOutfit = entries;
        _installed = [NSMutableSet new];
        for (NSString *key in _motions)
            if ([_motions[key][@"installed"] boolValue]) [_installed addObject:key];
        _view = [[PortraitView alloc] initWithFrame:stage.bounds];
        _view.imageScaling = NSImageScaleProportionallyUpOrDown;
        _view.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        _view.hidden = YES;
        [stage addSubview:_view];
        _loader = [NSOperationQueue new];
        _loader.maxConcurrentOperationCount = 1;
    }
    return self;
}
- (void)notify {
    if (self.changed) self.changed();
}
- (void)setSessionGeneration:(NSUInteger)generation {
    if (_sessionGeneration == generation) return;
    [self cancel];
    _sessionGeneration = generation;
    _resources = nil;
    _status = nil;
}
- (NSDictionary *)observation {
    if (!_character) return nil;
    return @{@"character_id":_character, @"session":@(_sessionGeneration), @"revision":@(_revision),
             @"active":_active ?: @{}, @"ticket":_ticket ?: @{}};
}
- (void)observed:(NSDictionary *)result forScope:(NSDictionary *)scope {
    NSDictionary *current = [self observation];
    if (scope != current && ![scope isEqual:current]) return;
    if (result[@"resources"]) {
        _resources = result[@"resources"];
        for (NSString *key in _motions) {
            if ([_resources[[key stringByAppendingString:@"-motion"]] isEqual:@"ready"]) [_installed addObject:key];
            else [_installed removeObject:key];
        }
    }
    if (!scope || !result[@"owned"]) return;
    _reconciling = NO;
    BOOL owned = [result[@"owned"] boolValue];
    BOOL ownershipChanged = owned != !_leaseInvalid;
    if (!result[@"active"] && !ownershipChanged) return;
    NSDictionary *active = !result[@"active"] ? _active : (result[@"active"] == NSNull.null ? nil : result[@"active"]);
    BOOL different = _active != active && ![_active isEqual:active];
    if (_confirming && owned && [active[@"ticket"] isEqual:_ticket]) return;
    if (different && owned && _request) {
        // Another local request can start while the preceding frame response is in flight.
        // Retain its presentation. The next cancellation reloads the newly confirmed fallback.
        _active = active;
        _saved = nil;
        return;
    }
    if (different || ownershipChanged) {
        [self cancel];
        _leaseInvalid = !owned;
        _active = active;
        if (different) {
            _saved = nil;
            if ([active[@"ticket"][@"outfit_id"] isEqual:@"default"]) [self restoreDefault];
            else {
                [self show:nil];
                if (!active) { _restoreWhenVisible = NO; }
                else if (_view.window.visible && (_view.window.occlusionState & NSWindowOcclusionStateVisible))
                    [self load:active[@"ticket"][@"outfit_id"] mode:@"restore"];
                else _restoreWhenVisible = YES;
            }
        }
        if (!owned) _status = @"当前窗口的外观租期已失效，可重试恢复";
        else if (![self defaultActive]) _status = nil;
    }
}
- (NSDictionary *)appearanceState {
    NSString *active = _active[@"ticket"][@"outfit_id"];
    BOOL visible = _view.window.visible && (_view.window.occlusionState & NSWindowOcclusionStateVisible);
    NSString *manual = _manualNeutral ? self.neutralCode : _expressionID;
    NSString *picture = _saved ? [@"静态入口 · " stringByAppendingString:outfitName(active)] : @"默认形象";
    if (_automaticID || manual)
        picture = [NSString stringWithFormat:@"%@ · %@", _automaticID ? @"自动表情" : @"手选表情",
                   self.expressionEntries[_automaticID ?: manual][@"name"]];
    if (_motionRun) picture = [NSString stringWithFormat:@"%@ · %@", _motionLoad ? @"正在准备" : @"正在播放",
                               _motions[_motionRun[@"outfit"]][@"title"]];
    if (_preview) picture = [@"正在预览 · " stringByAppendingString:outfitName(_preview)];
    if (_candidateID) picture = [@"正在准备 · " stringByAppendingString:self.expressionEntries[_candidateID][@"name"]];
    if (_staticLoading || _confirming)
        picture = [NSString stringWithFormat:@"%@ · %@", _confirming ? @"等待应用确认" :
                   ((_portrait.didDraw || _view.didDraw) ? @"等待首帧" : @"正在加载"), outfitName(_loadingOutfit)];
    NSMutableDictionary *reasons = [NSMutableDictionary new];
    for (NSString *key in _motions) {
        NSString *staticState = _resources[key];
        NSString *packageReason = !staticState ? @"正在检查衣装" : ([staticState isEqual:@"missing"] ?
            @"需要安装衣装" : ([staticState isEqual:@"damaged"] ? @"需要修复衣装" : @""));
        NSString *scopeReason = _awaitingCore ? @"等待连接 Core" : (_leaseInvalid ? @"请先重试恢复" : @"");
        NSString *visibleReason = visible ? @"" : @"请先显示桌宠";
        NSString *displayReason = scopeReason.length ? scopeReason : (visibleReason.length ? visibleReason : packageReason);
        NSString *boundReason = displayReason;
        if (!boundReason.length && ![self boundFor:key])
            boundReason = [_preview length] ? @"请先取消预览或应用" : (_staticLoading || _confirming ? @"请等待衣装就绪" :
                [@"先应用" stringByAppendingString:outfitName(key)]);
        for (NSString *action in @[@"preview", @"apply"])
            reasons[[NSString stringWithFormat:@"outfit/%@/%@", action,key]] = displayReason;
        reasons[[@"outfit/motion-install/" stringByAppendingString:key]] = boundReason;
        NSString *motionState = _resources[[key stringByAppendingString:@"-motion"]];
        reasons[[@"outfit/play/" stringByAppendingString:key]] = boundReason.length ? boundReason :
            (!_allowsMotion ? @"动作已暂停或已启用减少动态" : ([motionState isEqual:@"ready"] ? @"" :
             ([motionState isEqual:@"damaged"] ? @"需要修复动作包" : @"需要安装动作包")));
        reasons[[@"outfit/stop/" stringByAppendingString:key]] = [self canStop:key] ? @"" : @"当前没有播放动作";
        NSDictionary *descriptor = expressionDescriptor(key);
        NSString *resource = _resources[descriptor[@"resource"]];
        reasons[[@"outfit/neutral/" stringByAppendingString:key]] = boundReason;
        reasons[[@"outfit/expression-install/" stringByAppendingString:key]] = boundReason;
        for (NSDictionary *entry in descriptor[@"entries"]) {
            NSString *code = entry[@"id"];
            reasons[[NSString stringWithFormat:@"outfit/expression/%@/%@", key, code]] = boundReason.length ? boundReason :
                ([resource isEqual:@"ready"] || [code isEqual:descriptor[@"neutral"]] ? @"" :
                 ([resource isEqual:@"damaged"] ? @"需要修复表情包" : @"需要安装表情包"));
        }
    }
    reasons[@"outfit/apply/default"] = _awaitingCore ? @"等待连接 Core" :
        (_leaseInvalid ? @"请先重试恢复" : (!visible ? @"请先显示桌宠" :
        ([_loadingOutfit isEqual:@"default"] ? @"正在返回默认形象" :
        ((!active || [active isEqual:@"default"]) && !_preview && !_ticket ? @"当前已是默认形象（DeepSeek）" : @""))));
    reasons[@"outfit/repair/base"] = reasons[@"outfit/repair/work"] = _leaseInvalid ? @"请先重试恢复" : @"";
    reasons[@"outfit/cancel"] = _ticket || _preview ? @"" : @"当前没有预览或待确认的应用";
    return @{@"active":active ?: @"", @"picture":picture, @"feedback":_status ?: @"",
             @"request":_request ?: @{}, @"resources":_resources ?: @{}, @"reasons":reasons,
             @"preview":_preview ?: @"", @"ticket":_ticket ?: @{}, @"loading":_loadingOutfit ?: @"",
             @"candidate":_candidateID ?: @"", @"manual":manual ?: @"", @"automatic":_automaticID ?: @"",
             @"motion":_motionRun[@"outfit"] ?: @"", @"playing":@(_motionPlayer != nil), @"visible":@(visible),
             @"owned":@(!_leaseInvalid), @"static_ready":@(_saved != nil)};
}
- (void)restoreMissingImage {
    if ([self defaultActive] && !_preview && !_ticket) [self restoreDefault];
    else if (_active && !_saved && !_preview && !_ticket && !_staticLoading) {
        if (_view.window.visible && (_view.window.occlusionState & NSWindowOcclusionStateVisible))
            [self load:_active[@"ticket"][@"outfit_id"] mode:@"restore"];
        else _restoreWhenVisible = YES;
    }
}
- (void)cancelRequest:(NSDictionary *)request {
    if (request && [request isEqual:_request] && [request[@"character"] isEqual:_character] &&
        [request[@"session"] unsignedIntegerValue] == _sessionGeneration &&
        [request[@"generation"] unsignedIntegerValue] == _revision && (_ticket || _preview)) {
        [self cancel];
        _reconciling = YES;
        [self restoreMissingImage];
    }
}
- (BOOL)displaying { return _view && !_view.hidden; }
#ifdef PET_INSTRUMENTATION
- (NSUInteger)liveExpressionImageCount {
    @autoreleasepool { return _expressionImages.allObjects.count; }
}
#endif
- (NSDictionary *)metrics {
    return @{@"client_build":[NSBundle.mainBundle objectForInfoDictionaryKey:@"AetheriaSourceCommit"] ?: @"",
             @"expression":@{@"selected":_expressionID ?: @"", @"candidate":_candidateID ?: @"",
                             @"automatic":_automaticID ?: @"", @"reads":@(_expressionReads), @"decodes":@(_expressionDecodes),
                             @"generation":@(_expressionGeneration), @"temporary_image":@(_expressionImage != nil),
#ifdef PET_INSTRUMENTATION
                             @"live_decoded_images":@([self liveExpressionImageCount]),
#endif
                             @"scope":_expressionScope ?: @{}, @"loading":@(_expressionLoad != nil),
                             @"assignments":@(_assignments), @"installed":@(self.expressionsInstalled)},
             @"motion":@{@"generation":@(_motionGeneration), @"loading":@(_motionLoad != nil),
                         @"timers":@([[_motionPlayer state][@"playing"] boolValue]), @"frames":@(_phaseCount),
                         @"unique_images":@(_imageCount), @"candidate":@(_prepared != nil),
                         @"callback":@(_motionPlayer != nil || _motionDelivery != nil), @"installed":@(_active && [_installed containsObject:_active[@"ticket"][@"outfit_id"]]),
                         @"installed_outfits":_installed.allObjects},
             @"active":_active ?: @{}, @"preview":_preview ?: @"", @"candidate":@(_ticket != nil),
             @"saved_image":@(_saved != nil), @"visible_image":@(_view.image != nil),
             @"draw_callback":@(_view.didDraw != nil || _portrait.didDraw != nil), @"deadline":@(_deadline.valid),
             @"loads":@(_loader.operationCount), @"status":_status ?: @""};
}
- (void)show:(NSImage *)image {
    if (_view.image != image) { _view.image = image; ++_assignments; }
    _view.hidden = image == nil;
    for (NSView *view in _background) view.alphaValue = image ? 0 : 1;
}
- (void)cancel {
    if (_willRetireStatic) _willRetireStatic();
    [self stopMotion];
    [self clearExpression];
    _staticLoading = NO;
    _loadingOutfit = nil;
    BOOL confirming = _confirming;
    if (confirming) _reconciling = YES;
    _confirming = NO;
    _request = nil;
    ++_revision;
    [_loader cancelAllOperations];
    [_deadline invalidate];
    _deadline = nil;
    _view.didDraw = nil;
    _portrait.didDraw = nil;
#ifdef PET_INSTRUMENTATION
    _portrait.preventDraw = _view.preventDraw = NO;
    _portrait.delayNextReceipt = _view.delayNextReceipt = NO;
#endif
    if (_ticket) {
        NSDictionary *fields = @{@"character_id":_character, @"ticket":_ticket};
        if (confirming) {
            // A committed ticket is immutable. Reconcile using a read after this exact cancellation settles.
            __weak PetOutfits *weak = self;
            dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
                post(@"outfit_cancel",fields);
                dispatch_async(dispatch_get_main_queue(), ^{
                    PetOutfits *s = weak;
                    if (s && [s->_character isEqual:fields[@"character_id"]]) s->_reconciling = YES;
                });
            });
        } else post(@"outfit_cancel",fields);
    }
    _ticket = nil;
    _preview = nil;
    [self show:_saved];
    [self notify];
}
- (void)bindCharacter:(NSString *)character {
    if ([_character isEqual:character]) {
        if ([self defaultActive]) [self restoreDefault];
        else if (_active && !_saved && !_staticLoading) [self load:_active[@"ticket"][@"outfit_id"] mode:@"restore"];
        return;
    }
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
    if (![config[@"outfit_core_configured"] boolValue] || !_character || [_character isEqual:@"local-avatar"]) return;
    [self cancel];
    NSDictionary *reply = post(@"outfit_restore", @{@"character_id":_character});
    _leaseInvalid = NO;
    _rendererLease = reply[@"renderer_lease"];
    _awaitingCore = !reply[@"active"];
    if (_awaitingCore) { _status = @"Core 未连接，可重试恢复"; return; }
    NSDictionary *active = reply[@"active"] == NSNull.null ? nil : reply[@"active"];
    if (![_active isEqual:active]) {
        _saved = nil;
        if (![active[@"ticket"][@"outfit_id"] isEqual:@"default"]) [self show:nil];
    }
    _active = active;
    _status = nil;
    NSString *outfit = _active[@"ticket"][@"outfit_id"];
    if ([self defaultActive]) [self restoreDefault];
    else if (outfit) {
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
        if (_active && ![self defaultActive] && !_saved) _restoreWhenVisible = YES;
        [self cancel];
    } else if (_restoreWhenVisible) {
        _restoreWhenVisible = NO;
        if (_active && ![self defaultActive]) [self load:_active[@"ticket"][@"outfit_id"] mode:@"restore"];
    }
}
- (void)fail:(NSString *)reason {
    NSDictionary *ticket = _ticket;
    BOOL temporary = ticket || _preview;
    [self cancel];
    if (temporary) [self restoreMissingImage];
    _status = reason;
    [self notify];
    evidence(@{@"kind":@"outfit_failed", @"reason":reason, @"ticket":ticket ?: @{}, @"state":[self metrics]});
}
- (BOOL)returningDefault { return [_ticket[@"outfit_id"] isEqual:@"default"]; }
- (BOOL)defaultActive { return [_active[@"ticket"][@"outfit_id"] isEqual:@"default"]; }
- (void)restoreDefault {
    if (self.selectDefault) self.selectDefault(_active[@"ticket"][@"selection_id"]);
    _restoreWhenVisible = NO;
    [self show:nil];
    _status = [_idleDigest isEqual:_active[@"ticket"][@"digest"]] ? nil : @"默认形象素材缺失";
}
- (void)drawn:(NSUInteger)revision image:(NSImage *)image digest:(NSString *)digest mode:(NSString *)mode {
    BOOL correctImage = self.returningDefault ? (_portrait.window == _view.window && _view.hidden && _portrait.alphaValue == 1 &&
                                      !_portrait.isHiddenOrHasHiddenAncestor && _portrait.image == image &&
                                      image == _idle && [digest isEqual:_ticket[@"digest"]]) :
                                     (_view.image == image && !_view.hidden);
    if (revision != _revision || !correctImage || !_view.window.visible ||
        !(_view.window.occlusionState & NSWindowOcclusionStateVisible)) return;
    [_deadline invalidate];
    _deadline = nil;
    [CATransaction flush];
    _staticLoading = NO;
    if ([mode isEqual:@"apply"]) {
        evidence(@{@"kind":@"outfit_first_frame", @"ticket":_ticket, @"sha256":digest,
                   @"window_number":@(_view.window.windowNumber), @"previous":_active ?: @{}});
        _confirming = YES;
        [self notify];
        NSDictionary *ticket = _ticket;
        NSDictionary *fields = @{@"character_id":_character, @"ticket":ticket, @"window_session":@(_sessionGeneration)};
        __weak PetOutfits *weak = self;
        [_loader addOperationWithBlock:^{
            NSDictionary *reply = post(@"outfit_frame", fields);
            // If the response disappeared after commit, read the authority before rolling back.
            if (!reply[@"active"]) reply = post(@"outfit_observe", @{
                @"character_id":fields[@"character_id"], @"window_session":fields[@"window_session"]
            });
            NSDictionary *confirmed = [reply[@"active"] isKindOfClass:NSDictionary.class] ? reply[@"active"] : nil;
            dispatch_async(dispatch_get_main_queue(), ^{
                PetOutfits *s = weak;
                if (!s || revision != s->_revision || ![ticket isEqual:s->_ticket]) return;
                if (![confirmed[@"ticket"] isEqual:ticket]) {
                    [s fail:@"提交未确认，请重试恢复"];
                    return;
                }
                s->_active = confirmed;
                s->_ticket = nil;
                s->_request = nil;
                s->_confirming = NO;
                [s displayed:image digest:digest mode:mode];
            });
        }];
        return;
    }
    [self displayed:image digest:digest mode:mode];
}
- (void)displayed:(NSImage *)image digest:(NSString *)digest mode:(NSString *)mode {
    _loadingOutfit = nil;
    if (![mode isEqual:@"preview"]) { _saved = [self defaultActive] ? nil : image; _preview = nil; }
    _status = [mode isEqual:@"apply"] ? @"应用成功" : nil;
    [self notify];
    evidence(@{@"kind":@"outfit_display", @"mode":mode, @"sha256":digest, @"state":[self metrics],
               @"window_number":@(_view.window.windowNumber), @"scale":@(_view.window.backingScaleFactor)});
}
- (void)load:(NSString *)outfit mode:(NSString *)mode {
    _loadingOutfit = outfit;
    _staticLoading = YES;
    NSUInteger revision = ++_revision;
    NSString *expected = [mode isEqual:@"apply"] ? _ticket[@"digest"] : _active[@"ticket"][@"digest"];
    __weak PetOutfits *weak = self;
    if ([outfit isEqual:@"default"]) {
        if (![_idleDigest isEqual:expected] || !_idle.isValid ||
            ![_idle CGImageForProposedRect:NULL context:nil hints:nil]) {
            [self fail:@"默认待机原件不可用"];
            return;
        }
        if (self.selectDefault) self.selectDefault(_ticket[@"selection_id"]);
        NSImage *image = _idle;
        NSString *digest = _idleDigest;
        [self show:nil];
        _portrait.didDraw = ^{
            [weak drawn:revision image:image digest:digest mode:mode];
        };
        [_portrait displayForReceipt];
        [self armDrawDeadline:revision];
        return;
    }
    [_loader addOperationWithBlock:^{
        NSData *data = loadAsset([@"static/" stringByAppendingString:outfit]);
        NSString *digest = data.length ? outfitImageDigest(data) : nil;
        NSImage *image = ([mode isEqual:@"preview"] || [digest isEqual:expected]) ? fullPortrait(data) : nil;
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
            [s notify];
            [s->_view displayForReceipt];
            [s armDrawDeadline:revision];
        });
    }];
}
- (void)armDrawDeadline:(NSUInteger)revision {
    __weak PetOutfits *weak = self;
    _deadline = [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(NSTimer *timer) {
        PetOutfits *owner = weak;
        if (owner && revision == owner->_revision) [owner fail:@"窗口首帧未完成，可重试"];
    }];
}
- (BOOL)boundFor:(NSString *)outfit {
    NSDictionary *dependency = _motions[outfit][@"dependency"], *ticket = _active[@"ticket"];
    if (!dependency || !_saved || _staticLoading || _awaitingCore || _ticket || _preview ||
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
- (NSString *)appearanceLabel {
    if (_loadingOutfit) return [@"准备中 · " stringByAppendingString:outfitName(_loadingOutfit)];
    if (_preview) return [@"预览 · " stringByAppendingString:outfitName(_preview)];
    return _view.hidden ? nil : outfitName(self.activeOutfit);
}
- (NSString *)activeOutfit { return _active[@"ticket"][@"outfit_id"]; }
- (NSString *)neutralCode { return expressionDescriptor(self.activeOutfit)[@"neutral"]; }
- (NSDictionary *)expressionEntries { return _entriesByOutfit[self.activeOutfit ?: @"base"]; }
- (BOOL)expressionsInstalled {
    NSDictionary *descriptor = expressionDescriptor(self.activeOutfit);
    if (!descriptor) return NO;
    return _resources ? [_resources[descriptor[@"resource"]] isEqual:@"ready"] : [descriptor[@"installed"] boolValue];
}
- (NSDictionary *)expressionBinding {
    if (!_rendererLease || !expressionDescriptor(self.activeOutfit) || ![self boundFor:self.activeOutfit] || _view.hidden || !_view.window.visible ||
        !(_view.window.occlusionState & NSWindowOcclusionStateVisible)) return nil;
    return @{@"character_id":_character, @"active":_active, @"renderer_lease":_rendererLease, @"target_revision":@(_revision),
             @"expression_ready":@(self.expressionsInstalled), @"digest":expressionDescriptor(self.activeOutfit)[@"digest"]};
}
- (BOOL)validExpressionScope:(NSDictionary *)scope {
    return scope && [scope isEqual:[self expressionBinding]] && [post(@"expression_check", scope)[@"valid"] boolValue];
}
- (BOOL)defaultPresented {
    return (!_active || [self defaultActive]) && !_leaseInvalid && !_ticket && !_request &&
        !_preview && !_staticLoading && !_confirming && !self.displaying;
}
- (BOOL)ownsPresentation { return (_active && ![self defaultActive]) || _preview || _ticket || _awaitingCore || _staticLoading; }
- (PortraitView *)touchPortrait {
    PortraitView *view = self.companionPortrait;
    return view == _view && !self.expressionsInstalled ? nil : view;
}
- (PortraitView *)companionPortrait {
    if (_leaseInvalid || _reconciling || _awaitingCore || _motionRun || _candidateID || _receipt ||
        _ticket || _request || _preview || _staticLoading || _confirming || _view.didDraw || _portrait.didDraw) return nil;
    if (self.defaultPresented) return _portrait;
    return [self automaticScope] ? _view : nil;
}
- (NSUInteger)portraitDraws { return _view.drawCount; }
- (BOOL)canStop:(NSString *)outfit {
    return [_motionRun[@"outfit"] isEqual:outfit] || ([outfit isEqual:@"base"] && self.ambientScheduled && self.ambientScheduled());
}
- (BOOL)ambientOwnsOrCanAcquire {
    return [self.activeOutfit isEqual:@"base"] && [self.staticSelection isEqual:@"E02"] &&
        [self companionPortrait] == _view && _saved && _view.alphaValue == 1 &&
        (_view.image == _saved || (_view.image == _ambientFrame && [_ambientOwner isEqual:self.staticOwnership]));
}
- (NSDictionary *)ambientWrite:(NSImage *)image code:(NSString *)code {
    [self show:image];
    double at = nowMs();
    [_view displayForReceipt];
    [CATransaction flush];
    return @{@"code":code, @"at_ms":@(at), @"draw_ms":@(_view.lastVisibleDrawMs)};
}
- (NSDictionary *)assignAmbientImage:(NSImage *)image code:(NSString *)code {
    if (!image || !self.ambientOwnsOrCanAcquire) return nil;
    _ambientOwner = self.staticOwnership; _ambientNeutral = _saved; _ambientFrame = image;
    return [self ambientWrite:image code:code];
}
- (NSDictionary *)releaseAmbientImage {
    BOOL restore = _ambientFrame && _view.image == _ambientFrame && _saved == _ambientNeutral &&
        [_ambientOwner isEqual:self.staticOwnership] && !_view.didDraw;
    _ambientFrame = nil; _ambientNeutral = nil; _ambientOwner = nil;
    return restore ? [self ambientWrite:_saved code:@"E02"] : nil;
}
- (NSDictionary *)staticOwnership {
    return @{@"active":_active ?: @{}, @"renderer_lease":_rendererLease ?: @"", @"revision":@(_revision)};
}
- (NSString *)staticSelection { return _expressionID ?: _automaticID ?: self.neutralCode; }
- (NSDictionary *)automaticScope { return _leaseInvalid ? nil : [self expressionBinding]; }
- (NSDictionary *)expressionWatch {
    NSDictionary *scope = _expressionScope ?: (_watchStaticBinding ? [self expressionBinding] : nil);
    if (!scope) return nil;
    NSMutableDictionary *watch = [scope mutableCopy];
    watch[@"expression_generation"] = @(_expressionGeneration);
    watch[@"automatic_mode"] = @(_watchStaticBinding);
    return watch;
}
- (void)checkedWatch:(NSDictionary *)watch reply:(NSDictionary *)reply {
    if (!watch || ![watch isEqual:[self expressionWatch]]) return;
    if ([reply[@"valid"] boolValue]) { _leaseInvalid = NO; return; }
    if (!_watchStaticBinding && [reply[@"bound"] boolValue]) return;
    if (_willRetireStatic) _willRetireStatic();
    _leaseInvalid = YES;
    [self retireAutomatic];
    [self clearExpression];
    // The health observation handles successful selection changes for every outfit.
}
- (void)discardExpressionCandidate {
    ++_expressionGeneration;
    [_expressionLoad cancel];
    _candidateID = nil;
    _view.didDraw = nil;
    [_deadline invalidate];
    _deadline = nil;
#ifdef PET_INSTRUMENTATION
    _view.preventDraw = NO;
#endif
    [self show:_expressionImage ?: _saved];
}
- (void)finishAutomatic:(BOOL)drawn {
    if (!_receipt) return;
    if (drawn) {
        _receipt(@[@"accepted", @"started", @"visual_committed"]);
        _receipt(@[@"accepted", @"started", @"visual_committed", @"completed"]);
    } else {
        _receipt(@[@"accepted", @"started", @"failed"]);
    }
    _receipt = nil;
    _validIntent = nil;
    _validateDraw = nil;
}
- (void)retireAutomatic {
    if (_automaticRequest) [self clearExpression];
}
- (void)prepareAutomatic {
    [self stopMotion];
    [self clearExpression];
}
- (void)clearExpression {
    [self finishAutomatic:NO];
    _automaticID = nil;
    _automaticRequest = nil;
    _manualNeutral = NO;
    if (!_candidateID && !_expressionScope) return;
    _expressionID = nil;
    _expressionImage = nil;
    _expressionScope = nil;
    [self discardExpressionCandidate];
}
- (void)expressionFailed {
    NSDictionary *request = _automaticRequest;
    if (request) {
        [self finishAutomatic:NO];
        _expressionImage = nil;
        _automaticID = nil;
        _automaticRequest = nil;
    }
    [self discardExpressionCandidate];
    if (!_expressionImage) _expressionScope = nil;
    _status = @"表情未显示，请检查表情包或重试";
    [self notify];
    evidence(@{@"kind":@"expression_failed", @"request":request ?: @{}, @"state":[self metrics]});
}
- (void)confirmExpression:(NSDictionary *)entry image:(NSImage *)displayed
                generation:(NSUInteger)generation validated:(BOOL)validated {
    if (generation != _expressionGeneration || !displayed || displayed != _view.image) return;
    BOOL current = _automaticRequest ? (validated && _validIntent() && [_expressionScope isEqual:[self expressionBinding]])
                                     : [self validExpressionScope:_expressionScope];
    if (!current) { [self expressionFailed]; return; }
    [_deadline invalidate];
    _deadline = nil;
    [CATransaction flush];
    _candidateID = nil;
    BOOL neutral = [entry[@"id"] isEqual:self.neutralCode];
    _manualNeutral = neutral && !_automaticRequest && _selectingNeutral;
    _automaticID = _automaticRequest ? entry[@"id"] : nil;
    _expressionID = neutral || _automaticRequest ? nil : entry[@"id"];
    _expressionImage = neutral ? nil : displayed;
    if (neutral && !_automaticRequest) _expressionScope = nil;
    _status = nil;
    [self notify];
    evidence(@{@"kind":@"expression_display", @"request":_automaticRequest ?: @{}, @"entry":entry, @"state":[self metrics],
               @"window_number":@(_view.window.windowNumber), @"scale":@(_view.window.backingScaleFactor)});
    [self finishAutomatic:YES];
}
- (void)presentExpression:(NSImage *)image entry:(NSDictionary *)entry generation:(NSUInteger)generation {
    if (generation != _expressionGeneration) return;
    if (!image || (_validIntent && !_validIntent()) || ![self validExpressionScope:_expressionScope]) { [self expressionFailed]; return; }
    __weak PetOutfits *weak = self;
#ifdef PET_INSTRUMENTATION
    if (image != _saved) [_expressionImages addObject:image];
#endif
    __weak NSImage *drawImage = image;
    _view.didDraw = ^{
        PetOutfits *s = weak;
        if (!s || generation != s->_expressionGeneration) return;
        if (s->_validateDraw) {
            s->_validateDraw(^(BOOL valid) {
                [weak confirmExpression:entry image:drawImage generation:generation validated:valid];
            });
        } else {
            [s confirmExpression:entry image:drawImage generation:generation validated:YES];
        }
    };
#ifdef PET_INSTRUMENTATION
    _view.preventDraw = [_testExpressionDraw isEqual:@"fail"];
    _view.delayNextReceipt = [_testExpressionDraw isEqual:@"late"];
    _testExpressionDraw = nil;
#endif
    _deadline = [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(NSTimer *timer) {
        PetOutfits *s = weak;
        if (s && generation == s->_expressionGeneration) [s expressionFailed];
    }];
    [self show:image];
    [_view displayForReceipt];
}
- (void)loadLatestExpression {
    if (_expressionLoad || !_candidateID || [_candidateID isEqual:self.neutralCode]) return;
    ExpressionLoad *load = [ExpressionLoad new];
    load.outfit = self.activeOutfit;
    load.entry = self.expressionEntries[_candidateID];
    NSUInteger generation = _expressionGeneration;
    __weak PetOutfits *weak = self;
    __weak ExpressionLoad *weakLoad = load;
    load.completionBlock = ^{
        dispatch_async(dispatch_get_main_queue(), ^{
            PetOutfits *s = weak;
            ExpressionLoad *finished = weakLoad;
            if (!s || !finished || s->_expressionLoad != finished) return;
            if (finished.portrait) ++s->_expressionDecodes;
            s->_expressionLoad = nil;
            if (generation == s->_expressionGeneration)
                [s presentExpression:finished.portrait entry:finished.entry generation:generation];
            else
                [s loadLatestExpression];
        });
    };
    ++_expressionReads;
    _expressionLoad = load;
    [_loader addOperation:load];
}
- (void)selectExpression:(NSString *)code neutralEntry:(BOOL)restore {
    if (!code) return;
    NSDictionary *entry = self.expressionEntries[code], *scope = [self expressionBinding];
    BOOL neutral = [code isEqual:self.neutralCode];
    if (!entry) return;
    if ((!neutral && !self.expressionsInstalled) || ![self validExpressionScope:scope]) {
        _status = @"请核对已应用的衣装和表情包";
        return;
    }
    // Transferring control retires the command. Retain its last committed image
    // as the manual fallback while the replacement is being read and drawn.
    NSImage *fallback = _automaticID ? _expressionImage : nil;
    NSString *previous = _automaticID;
    if (self.willChangePresentation) self.willChangePresentation(YES);
    if (fallback) {
        _expressionImage = fallback;
        _expressionID = previous;
    }
    _selectingNeutral = neutral && !restore;
    [self startExpression:code scope:scope];
}
- (void)presentAutomatic:(NSString *)code request:(NSDictionary *)request
                   valid:(BOOL (^)(void))valid validateDraw:(PetDrawValidation)validateDraw
                 receipt:(void (^)(NSArray *))receipt {
    _automaticRequest = request;
    _validIntent = [valid copy];
    _validateDraw = [validateDraw copy];
    _receipt = [receipt copy];
    receipt(@[@"accepted"]);
    receipt(@[@"accepted", @"started"]);
    [self startExpression:code scope:request[@"outfit_scope"]];
}
- (void)startExpression:(NSString *)code scope:(NSDictionary *)scope {
    [self stopMotion];
    [self discardExpressionCandidate];
    _expressionScope = scope;
    _candidateID = code;
    [self notify];
    if ([code isEqual:self.neutralCode]) [self presentExpression:_saved entry:self.expressionEntries[code] generation:_expressionGeneration];
    else [self loadLatestExpression];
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
    [self notify];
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
    if (!revision) { _status = @"动作包不可用，请安装或修复"; return; }
    if (self.willChangePresentation) self.willChangePresentation(YES);
    [self stopMotion];
    [self clearExpression];
    [self show:_saved]; // WorkshopPlayer captures this confirmed neutral as idle.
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
        NSDictionary *snapshot = readOutfitMotion(outfit, motion, idle, operation);
        if (snapshot) [prepared addEntriesFromDictionary:snapshot];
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
        [s notify];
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
                if (index == 0) [weak notify];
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
- (NSURL *)repairSample:(NSString *)message {
#ifdef PET_INSTRUMENTATION
    if (_testRepairSample && [config[@"probe"] boolValue]) {
        if (_testPickerReturn) { _testPickerReturn(); _testPickerReturn = nil; }
        NSURL *url = _testRepairSample.length ? [NSURL fileURLWithPath:_testRepairSample] : nil;
        _testRepairSample = nil;
        return url;
    }
#endif
    NSOpenPanel *picker = NSOpenPanel.openPanel;
    picker.message = message;
    return [picker runModal] == NSModalResponseOK ? picker.URL : nil;
}
- (void)action:(NSString *)name {
    [self performAction:name owner:nil];
}
- (NSDictionary *)performAction:(NSString *)name owner:(NSString *)owner {
    if (owner && ![owner isEqual:_managerOwner]) return nil;
    NSDictionary *accepted = [self dispatchAction:name owner:owner];
    [self notify];
    return accepted;
}
- (NSDictionary *)dispatchAction:(NSString *)name owner:(NSString *)owner {
    if (![config[@"outfit_core_configured"] boolValue] || !_character || [_character isEqual:@"local-avatar"]) return nil;
    NSUInteger session = _sessionGeneration, revision = _revision;
    NSArray *parts = [name componentsSeparatedByString:@"/"];
    if (parts.count < 2) return nil;
    NSString *mode = parts[1], *outfit = parts.lastObject;
    if ([mode isEqual:@"expression"]) {
        if (parts.count == 3 || (parts.count == 4 && [parts[2] isEqual:self.activeOutfit]))
            [self selectExpression:outfit neutralEntry:NO];
        return nil;
    }
    if ([mode isEqual:@"neutral"]) { if (parts.count == 2 || (parts.count == 3 && [outfit isEqual:self.activeOutfit])) [self selectExpression:self.neutralCode neutralEntry:YES]; return nil; }
    if ([mode isEqual:@"expression-install"]) {
        NSDictionary *scope = [self expressionBinding];
        if (!(parts.count == 2 || (parts.count == 3 && [outfit isEqual:self.activeOutfit])) || ![self validExpressionScope:scope]) return nil;
        NSURL *sample = [self repairSample:@"选择当前衣装完整原件样本的 sample.json"];
        if (sample && (!owner || [owner isEqual:_managerOwner]) && session == _sessionGeneration && [self validExpressionScope:scope]) {
            NSMutableDictionary *fields = [scope mutableCopy];
            fields[@"window_session"] = @(session);
            fields[@"sample"] = sample.path;
            if ([post(@"expression_install", fields)[@"installed"] boolValue]) {
                _status = @"表情包安装完成";
            } else _status = @"安装失败，请选择当前衣装的完整原件样本";
        }
        return nil;
    }
    if ([mode isEqual:@"play"]) { [self playMotion:outfit]; return nil; }
    if ([mode isEqual:@"stop"]) {
        if (self.stopAmbient && [self.activeOutfit isEqual:@"base"] && (parts.count == 2 || [outfit isEqual:@"base"])) self.stopAmbient();
        if (parts.count == 2 || [_motionRun[@"outfit"] isEqual:outfit]) [self stopMotion];
        return nil;
    }
    if ([mode isEqual:@"restore"]) { [self restore]; return nil; }
    if ([mode isEqual:@"cancel"]) {
        if (_preview || _ticket) {
            [self cancel];
            [self restoreMissingImage];
        }
        return nil;
    }
#ifdef PET_INSTRUMENTATION
    BOOL failDraw = [mode isEqual:@"faildraw"] && [config[@"probe"] boolValue];
    if (failDraw) mode = @"apply";
#endif
    BOOL returning = [outfit isEqual:@"default"] && [mode isEqual:@"apply"];
    if (returning && [[self appearanceState][@"reasons"][@"outfit/apply/default"] length]) return nil;
    if (parts.count != 3 || (!returning && !_motions[outfit]) ||
        ![@[@"preview", @"apply", @"repair", @"motion-install"] containsObject:mode]) return nil;
    BOOL motion = [mode isEqual:@"motion-install"];
    NSMutableDictionary *scope = nil;
    if (motion) {
        if (![self boundFor:outfit]) return nil;
        scope = [[self scopeFor:outfit] mutableCopy];
        scope[@"scope_only"] = @YES;
        if (![post(@"motion_check", scope)[@"valid"] boolValue]) return nil;
    }
    if ([mode isEqual:@"repair"] || [mode isEqual:@"motion-install"]) {
        id previous = _active ?: NSNull.null;
        NSURL *sample = [self repairSample:@"选择对应已验原件的 sample.json"];
        if (sample && (!owner || [owner isEqual:_managerOwner]) && session == _sessionGeneration && revision == _revision) {
            if (motion && ![post(@"motion_check", scope)[@"valid"] boolValue]) return nil;
            NSMutableDictionary *fields = motion ? [scope mutableCopy] :
                [@{@"character_id":_character, @"outfit_id":outfit, @"expected_active":previous} mutableCopy];
            fields[@"window_session"] = @(session);
            fields[@"sample"] = sample.path;
            NSDictionary *r = post(motion ? @"motion_install" : @"outfit_install", fields);
            if ([r[@"installed"] boolValue]) {
                _status = @"安装完成";
                if (motion) [_installed addObject:outfit];
                else if (!_saved && [outfit isEqual:self.activeOutfit]) [self restoreMissingImage];
            }
            else _status = [r[@"error"] isEqual:@"stale_binding"] ? @"绑定已改变，请刷新状态" :
                @"安装失败，请选择完整的已验原件样本";
        }
        return nil;
    }
    if (_leaseInvalid) { _status = @"另一桌宠正在控制外观，请重试恢复"; return nil; }
    if (!_view.window.visible || !(_view.window.occlusionState & NSWindowOcclusionStateVisible)) {
        _status = @"请先显示角色窗口"; return nil;
    }
    if ([mode isEqual:@"apply"]) {
        NSDictionary *r = post(@"outfit_begin", @{@"character_id":_character, @"outfit_id":outfit, @"window_session":@(session)});
        if (!r[@"ticket"]) { _status = @"应用请求失败，请重试恢复"; return nil; }
        if (self.willChangePresentation) self.willChangePresentation(YES);
        [self cancel];
        _ticket = r[@"ticket"];
        evidence(@{@"kind":@"outfit_pending", @"ticket":_ticket, @"previous":_active ?: @{}});
    } else {
        if (self.willChangePresentation) self.willChangePresentation(YES);
        [self cancel];
        _preview = outfit;
    }
#ifdef PET_INSTRUMENTATION
    PortraitView *target = returning ? _portrait : _view;
    target.preventDraw = failDraw;
    target.delayNextReceipt = _testLateDraw;
    _testLateDraw = NO;
#endif
    _status = nil;
    [self load:outfit mode:mode];
    if (!_ticket && !_preview) return nil;
    _request = @{@"owner":owner ?: @"menu", @"generation":@(_revision), @"character":_character,
                 @"session":@(_sessionGeneration), @"outfit":outfit, @"mode":mode};
    return _request;
}
- (void)manage:(id)sender { if (self.openManager) self.openManager(); }
- (void)choose:(NSMenuItem *)item { [self action:item.representedObject]; }
- (void)addMenu:(NSMenu *)menu {
    NSMenuItem *group = [menu addItemWithTitle:@"栖光外观" action:nil keyEquivalent:@""];
    NSMenu *sub = [NSMenu new];
    group.submenu = sub;
    [sub addItemWithTitle:@"外观管理…" action:@selector(manage:) keyEquivalent:@""].target = self;
    if (![config[@"outfit_core_configured"] boolValue] || !_character || [_character isEqual:@"local-avatar"]) return;
    [sub addItem:NSMenuItem.separatorItem];
    NSString *active = _active[@"ticket"][@"outfit_id"];
    [sub addItemWithTitle:[@"当前使用 · " stringByAppendingString:active ? outfitName(active) : @"默认形象"]
                   action:nil keyEquivalent:@""];
    NSMenuItem *back = [sub addItemWithTitle:@"返回默认形象（DeepSeek）" action:@selector(choose:) keyEquivalent:@""];
    back.target = self;
    back.representedObject = @"outfit/apply/default";
    back.enabled = ![[self appearanceState][@"reasons"][back.representedObject] length];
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
            else if ([row[1] isEqual:@"stop"]) item.enabled = [self canStop:outfit];
            else item.enabled = bound;
        }
    }
    BOOL expressionsAllowed = [self validExpressionScope:[self expressionBinding]];
    NSString *label = _expressionID ? self.expressionEntries[_expressionID][@"name"] : @"无";
    [sub addItemWithTitle:[@"手动表情 · " stringByAppendingString:label] action:nil keyEquivalent:@""].enabled = NO;
    NSMenuItem *install = [sub addItemWithTitle:([active isEqual:@"work"] ? @"安装或修复工作装三表情" : @"安装或修复全身八表情") action:@selector(choose:) keyEquivalent:@""];
    install.target = self;
    install.representedObject = [@"outfit/expression-install/" stringByAppendingString:active ?: @""];
    install.enabled = expressionsAllowed;
    for (NSString *code in [self.expressionEntries.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        NSMenuItem *item = [sub addItemWithTitle:self.expressionEntries[code][@"name"] action:@selector(choose:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = [NSString stringWithFormat:@"outfit/expression/%@/%@", active, code];
        item.enabled = expressionsAllowed && (self.expressionsInstalled || [code isEqual:self.neutralCode]);
        item.state = [_expressionID isEqual:code] ? NSControlStateValueOn : NSControlStateValueOff;
    }
    NSMenuItem *neutral = [sub addItemWithTitle:@"恢复平静" action:@selector(choose:) keyEquivalent:@""];
    neutral.target = self;
    neutral.representedObject = [@"outfit/neutral/" stringByAppendingString:active ?: @""];
    neutral.enabled = expressionsAllowed;
    for (NSArray *row in @[@[@"取消预览或应用",@"cancel"], @[@"重试恢复",@"restore"]]) {
        NSMenuItem *item = [sub addItemWithTitle:row[0] action:@selector(choose:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = [@"outfit/" stringByAppendingString:row[1]];
    }
}
- (void)finish {
    @autoreleasepool {
        [self cancel];
        _saved = nil;
        [self show:nil];
        [_loader waitUntilAllOperationsAreFinished];
        _expressionLoad = nil;
        [_view removeFromSuperview];
        _view = nil;
        [CATransaction flush];
    }
}
@end
