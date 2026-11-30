#import <QuartzCore/QuartzCore.h>
#import "AppearancePreview.h"
#import "OutfitImages.h"
#import "WorkshopPlayer.h"
#import "../apple/Spike.h"

// Serial across manager reopenings. A closing window can leave one GET winding down.
static NSOperationQueue *previewQueue(void) {
    static NSOperationQueue *queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        queue = [NSOperationQueue new];
        queue.name = @"Appearance preview";
        queue.qualityOfService = NSQualityOfServiceUtility;
        queue.maxConcurrentOperationCount = 1;
    });
    return queue;
}

#ifdef PET_INSTRUMENTATION
static NSHashTable *liveImages, *livePlayers, *liveCaches;
#endif
@implementation AppearancePreview {
    NSImageView *_view;
    NSImage *_neutral;
    NSDictionary *_resources, *_entries, *_clips;
    WorkshopImages *_workshopImages;
    NSString *_outfit, *_shown, *_intent, *_message;
    BOOL _allowed, _visible;
    NSUInteger _generation;
    double _requested;
    NSOperation *_load;
    WorkshopPlayer *_player;
}
- (instancetype)initWithView:(NSImageView *)view {
    if ((self = [super init])) {
        _view = view;
#ifdef PET_INSTRUMENTATION
        if (!liveImages) {
            liveImages = [NSHashTable weakObjectsHashTable];
            livePlayers = [NSHashTable weakObjectsHashTable];
            liveCaches = [NSHashTable weakObjectsHashTable];
        }
#endif

    }
    return self;
}
- (BOOL)isVisible {
    NSWindow *window = _view.window;
    return window.visible && !window.miniaturized && !NSApp.hidden;
}
- (NSString *)neutralCode { return [_outfit isEqual:@"default"] ? @"待机" : expressionDescriptor(_outfit)[@"neutral"]; }
- (NSString *)status {
    if ([_outfit isEqual:@"default"])
        return [NSString stringWithFormat:@"DeepSeek　%@　%@", _shown ?: @"", _message ?: @""];
    NSString *name = [_outfit isEqual:@"base"] ? @"基础装" : @"工作装";
    NSString *pose = _shown ? (_entries[_shown][@"name"] ?: @"空手") : @"";
    return [NSString stringWithFormat:@"%@　%@ %@　%@", name, _shown ?: @"", pose, _message ?: @""];
}
- (void)notify { if (_changed) _changed(); }
- (BOOL)motionActive { return [_intent isEqual:@"play"] || (_intent && [_clips[_intent][@"ms"][0] integerValue] > 0) || _player != nil; }
- (void)showNeutral {
    _view.image = _neutral;
    _shown = _neutral ? self.neutralCode : nil;
}
- (void)retire {
    ++_generation;
    _intent = nil;
    [_load cancel];
    [_player cancelMotion];
    _player = nil;
}
- (NSString *)resourceReason:(NSString *)key {
    NSString *state = _resources[key];
    if ([state isEqual:@"ready"]) return nil;
    if ([state isEqual:@"missing"]) return @"资源未安装，请安装整套资源";
    if ([state isEqual:@"damaged"]) return @"资源损坏，请修复整套资源";
    return @"正在检查资源";
}
- (NSString *)reasonFor:(NSString *)action {
    if ([action isEqual:@"stop"]) return self.motionActive ? nil : @"当前没有预览动作";
    if ([_outfit isEqual:@"default"]) {
        if ([action isEqual:@"待机"]) return [config[@"portrait_available"] boolValue] ? nil : @"全身待机原件缺失";
        if ([config[@"workshop"][@"expressions"] containsObject:action]) return nil;
        NSDictionary *clip = _clips[action];
        if (!clip) return @"此项本机素材缺失";
        if ([clip[@"ms"][0] integerValue] == 0) return nil;
        if (![config[@"portrait_available"] boolValue]) return @"动作结束所需的全身待机原件缺失";
        return _allowed ? nil : @"动作已暂停或已启用减少动态";
    }
    NSString *why = [self resourceReason:_outfit];
    if (why) return why;
    if ([action isEqual:@"play"]) {
        if (!_allowed) return @"动作已暂停或已启用减少动态";
        return [self resourceReason:[_outfit stringByAppendingString:@"-motion"]];
    }
    if ([action isEqual:self.neutralCode]) return nil;
    return _entries[action] ? [self resourceReason:expressionDescriptor(_outfit)[@"resource"]] : @"此衣装没有该表情";
}
- (void)loadNeutral {
    _message = [self reasonFor:self.neutralCode];
    if (!_message && [self isVisible]) [self perform:self.neutralCode];
    else [self notify];
}
- (void)selectOutfit:(NSString *)outfit {
    [self retire];
    if (![_outfit isEqual:outfit]) _neutral = nil;
    _outfit = [outfit copy];
    _workshopImages = nil;
    _clips = nil;
    if ([outfit isEqual:@"default"]) {
        NSDictionary *options = config[@"workshop"];
        _workshopImages = [[WorkshopImages alloc] initWithOptions:options];
#ifdef PET_INSTRUMENTATION
        [liveCaches addObject:_workshopImages];
#endif
        NSMutableDictionary *clips = [NSMutableDictionary dictionary];
        for (NSDictionary *clip in options[@"clips"]) clips[clip[@"name"]] = clip;
        _clips = clips;
    }
    NSMutableDictionary *entries = [NSMutableDictionary new];
    for (NSDictionary *e in expressionDescriptor(outfit)[@"entries"]) entries[e[@"id"]] = e;
    _entries = entries;
    [self showNeutral];
    [self loadNeutral];
}
- (void)updateResources:(NSDictionary *)resources motionAllowed:(BOOL)allowed {
    NSDictionary *old = _resources;
    if (resources.count) _resources = resources;
    _allowed = allowed;
    if (!_outfit) return;
    if (![_resources[_outfit] isEqual:old[_outfit]] && _resources[_outfit]) {
        [self selectOutfitAfterResourceChange];
    } else if (self.motionActive && !allowed) {
        [self perform:@"stop"];
    } else if (_intent && !_player && [self reasonFor:_intent]) {
        NSString *why = [self reasonFor:_intent];
        [self retire];
        _message = why;
        [self notify];
    }
}
- (void)installed {
    if (!_view.image && !_intent && !_player) [self loadNeutral];
}
- (void)selectOutfitAfterResourceChange {
    [self retire];
    _neutral = nil;
    [self showNeutral];
    [self loadNeutral];
}
- (void)visibilityChanged {
    BOOL visible = [self isVisible];
    if (visible == _visible) return;
    _visible = visible;
    if (!visible) {
        BOOL motion = self.motionActive;
        [self retire];
        if (motion) [self showNeutral];
        _message = _view.image ? @"静态预览" : nil;
        [self notify];
    } else if (_outfit && !_view.image && !_intent) [self loadNeutral];
}
- (void)close {
    self.changed = nil;
    [self retire];
    _neutral = nil;
    _view.image = nil;
    _view = nil;
    _workshopImages = nil;
}
- (void)perform:(NSString *)action {
    if (![self isVisible] || [self reasonFor:action]) return;
    BOOL wasMotion = self.motionActive;
    // A replacement can fail to load. Hold the last assigned frame until it succeeds.
    NSImage *previous = _workshopImages && wasMotion ? _view.image : nil;
    [self retire];
    if (previous) _view.image = previous;
    if (!_workshopImages && (wasMotion || [action isEqual:@"play"])) [self showNeutral];
    if ([action isEqual:@"stop"]) action = self.neutralCode;
    if ([action isEqual:self.neutralCode] && _neutral) {
        [self showNeutral];
        _message = @"静态预览";
    } else {
        _intent = [action copy];
        _requested = nowMs();
        _message = [action isEqual:@"play"] ? @"正在准备预览动作" : [@"正在加载 " stringByAppendingString:action];
        [self startLatest];
    }
    [self notify];
}
- (void)startLatest {
    if (_load || !_intent || ![self isVisible]) return;
    NSUInteger generation = _generation;
    NSString *outfit = _outfit, *action = _intent, *code = self.neutralCode;
    NSDictionary *motion = config[@"outfit_motions"][outfit], *entry = _entries[action];
    WorkshopImages *art = _workshopImages;
    NSDictionary *clip = _clips[action];
    if (clip) motion = @{@"title":action};
    NSImage *cached = _neutral;
    __block NSImage *neutral, *image;
    __block NSDictionary *snapshot;
    NSBlockOperation *op = [NSBlockOperation new];
    __weak NSOperation *operation = op;
    [op addExecutionBlock:^{
        if (art) {
            neutral = cached;
            if (!neutral && [config[@"portrait_available"] boolValue]) neutral = [art frame:@"portrait" mirror:NO];
            if (operation.cancelled) return;
            if (!clip) image = [action isEqual:code] ? neutral : [art expression:action];
            else {
                NSArray *frames = [art framesForClip:clip operation:operation];
                if ([clip[@"ms"][0] integerValue] == 0) image = frames.firstObject;
                else if (neutral && frames.count) {
                    NSMutableArray *phases = [NSMutableArray new];
                    for (NSUInteger i = 0; i < frames.count; ++i)
                        [phases addObject:@{@"route":clip[@"frames"][i], @"ms":clip[@"ms"][i]}];
                    snapshot = @{@"phases":phases, @"frames":frames};
                }
            }
            return;
        }
        neutral = cached ?: readOutfitImage([@"static/" stringByAppendingString:outfit], motion[@"dependency"][@"digest"]);
        if (!neutral || operation.cancelled) return;
        if ([action isEqual:@"play"]) snapshot = readOutfitMotion(outfit, motion, neutral, operation);
        else image = [action isEqual:code] ? neutral :
            readOutfitImage(expressionImagePath(outfit, action), entry[@"sha256"]);
    }];
    __weak AppearancePreview *weak = self;
    op.completionBlock = ^{
        dispatch_async(dispatch_get_main_queue(), ^{
            AppearancePreview *s = weak;
            if (!s) return;
            s->_load = nil;
            if (generation != s->_generation || ![s isVisible]) { [s startLatest]; return; }
#ifdef PET_INSTRUMENTATION
            if (neutral) [liveImages addObject:neutral];
            if (image) [liveImages addObject:image];
            for (NSImage *frame in snapshot[@"frames"]) [liveImages addObject:frame];
#endif
            s->_neutral = neutral;
            s->_intent = nil;
            if (snapshot) [s play:snapshot motion:motion generation:generation];
            else if (image) {
                s->_view.image = image;
                s->_shown = action;
                s->_message = @"静态预览";
            } else {
                if (!s->_view.image) [s showNeutral];
                s->_message = art ? @"此项本机素材加载失败" : @"加载失败，请检查或修复整套资源";
            }
            [s notify];
        });
    };
    _load = op;
    [previewQueue() addOperation:op];
}
- (void)play:(NSDictionary *)snapshot motion:(NSDictionary *)motion generation:(NSUInteger)generation {
    [self showNeutral];
    _shown = nil;
    _message = [@"正在预览 · " stringByAppendingString:motion[@"title"]];
    NSArray *phases = snapshot[@"phases"];
    _player = [[WorkshopPlayer alloc] initWithView:_view options:motion];
    __weak AppearancePreview *weak = self;
#ifdef PET_INSTRUMENTATION
    [livePlayers addObject:_player];
    NSMutableArray *events = [NSMutableArray new];
    double ready = nowMs(), request = _requested;
    NSString *outfit = _outfit;
#endif
    [_player playFrames:snapshot[@"frames"] routes:[phases valueForKey:@"route"] durations:[phases valueForKey:@"ms"]
        valid:^BOOL{
            AppearancePreview *s = weak;
            return s && generation == s->_generation && s->_allowed && [s isVisible];
        } assigned:^(NSUInteger i) {
            AppearancePreview *s = weak;
            if (s && s->_workshopImages) {
                [s->_view displayIfNeeded];
                [CATransaction flush];
            }
#ifdef PET_INSTRUMENTATION
            [events addObject:@{@"index":@(i), @"route":phases[i][@"route"], @"at_ms":@(nowMs())}];
#endif
        } ended:^(BOOL finished) {
#ifdef PET_INSTRUMENTATION
            evidence(@{@"kind":@"window_preview_end", @"outfit":outfit, @"generation":@(generation),
                       @"request_ms":@(request), @"ready_ms":@(ready), @"end_ms":@(nowMs()), @"frames":events,
                       @"completed":@(finished)});
#endif
            AppearancePreview *s = weak;
            if (!s || s->_generation != generation) return;
            s->_player = nil;
            [s showNeutral];
            s->_message = @"静态预览";
            [s notify];
        }];
}
#ifdef PET_INSTRUMENTATION
+ (NSDictionary *)liveResources {
    @autoreleasepool {
        return @{@"preview_images":@(liveImages.allObjects.count), @"preview_players":@(livePlayers.allObjects.count),
                 @"preview_caches":@(liveCaches.allObjects.count), @"preview_operations":@(previewQueue().operationCount)};
    }
}
- (NSDictionary *)metrics {
    NSRect rect = [_view convertRect:_view.bounds toView:nil];
    return @{@"stage":@[@(rect.origin.x), @(_view.window.frame.size.height - NSMaxY(rect)), @(rect.size.width), @(rect.size.height)],
             @"window":@(_view.window.windowNumber), @"generation":@(_generation), @"outfit":_outfit ?: @"", @"shown":_shown ?: @"",
             @"status":self.status, @"intent":_intent ?: @"", @"loading":@(_load != nil),
             @"cached_sources":_load ? NSNull.null : @(_workshopImages.sourceCount),
             @"cached_expressions":_load ? NSNull.null : @(_workshopImages.expressionCount),
             @"player":_player.state ?: @{}, @"visible":@([self isVisible]), @"scale":@(_view.window.backingScaleFactor)};
}
#endif
@end
