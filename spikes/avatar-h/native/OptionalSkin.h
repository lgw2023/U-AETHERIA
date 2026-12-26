#pragma once
#import "HNative.h"
#import <malloc/malloc.h>
#import <sys/stat.h>
#if defined(AETHERIA_H_CANDIDATE) && defined(PET_INSTRUMENTATION)
#include "CandidateExercise.h"
#endif

// The ordinary signed package and its active pointer always belong to Desktop.
// This slot only owns the optional overlay. One process, one panel, one publisher.
@interface OptionalSkin : NSObject
@property(nonatomic,readonly) HNativeStage *stage;
@property(nonatomic,copy) void (^reload)(void);
#ifdef AETHERIA_H_CANDIDATE
@property(nonatomic,copy) NSString *basePath;
@property(nonatomic,readonly) BOOL chatOnly;
@property(nonatomic,readonly) BOOL deferredBase;
- (void)updateSelection;
#endif
- (void)install:(NSMenu *)menu;
- (void)detach;
- (void)fallback;
@end

static NSArray *skinStamp(NSURL *url) {
    NSMutableArray *result = [NSMutableArray array];
    for (NSURL *part in @[url,[url URLByAppendingPathExtension:@"sig"]]) {
        struct stat s;
        if (lstat(part.fileSystemRepresentation,&s) || !S_ISREG(s.st_mode)) return @[];
        [result addObjectsFromArray:@[@(s.st_dev),@(s.st_ino),@(s.st_size),
            @(s.st_ctimespec.tv_sec),@(s.st_ctimespec.tv_nsec)]];
    }
    return result;
}

@implementation OptionalSkin {
#ifdef AETHERIA_H_CANDIDATE
    NSMenuItem *_q, *_chat, *_status;
#endif
    NSURL *_url;
    NSArray *_stamp;
    NSMenuItem *_toggle;
    NSUInteger _revision;
    BOOL _enabled;
    NSTimer *_watch;
    dispatch_queue_t _loader;
}
#ifdef AETHERIA_H_SCENES
- (void)chooseScene:(NSMenuItem *)item {
    _stage.autoPausedReading = NO;
    [_stage selectScene:item.tag];
}
- (void)installScenes:(NSMenu *)menu {
    NSMenu *scenes = [NSMenu new];
    [menu addItemWithTitle:@"栖光场景" action:nil keyEquivalent:@""].submenu = scenes;
    for (NSArray *row in @[@[@"站立",@10], @[@"坐下",@12], @[@"阅读",@13], @[@"翻页",@15],
                           @[@"撤回翻页",@16], @[@"合书倾听",@17], @[@"读完本页合书",@21],
                           @[@"打开书接读",@18], @[@"休息",@14], @[@"伸展",@70],
                           @[@"向左走",@71], @[@"向右走",@72], @[@"停步",@74],
                           @[@"换工作装",@77], @[@"回日常装",@78], @[@"整理领口",@79]]) {
        NSMenuItem *item = [scenes addItemWithTitle:row[0] action:@selector(chooseScene:) keyEquivalent:@""];
        item.target = self;
        item.tag = [row[1] integerValue];
    }
}
- (BOOL)validateMenuItem:(NSMenuItem *)item {
    if (item.action != @selector(chooseScene:)) return YES;
    if (!_stage.fullScene) return NO;
    item.state = item.tag == 21 && _stage.closingAfterPage ? NSControlStateValueOn : NSControlStateValueOff;
    if (item.tag == 17) return _stage.canCloseBook;
    if (item.tag == 18) return _stage.canReopenBook;
    if (item.tag == 21) return _stage.canCloseAfterPage;
    return item.tag < 77 || _stage.hasWork;
}
#endif
- (void)detach {
    ++_revision;
    _enabled = NO;
    _toggle.state = NSControlStateValueOff;
#ifdef AETHERIA_H_CANDIDATE
    _chatOnly = NO;
    _status.hidden = YES;
#else
    _toggle.title = @"H 外观";
#endif
    _stage = nil;
    _stamp = nil;
#ifdef AETHERIA_H_CANDIDATE
    _deferredBase = NO;
#endif
    [_watch invalidate];
    _watch = nil;
}
- (void)fallback {
    BOOL active = _stage != nil;
    [self detach];
#ifdef AETHERIA_H_CANDIDATE
    active = YES;
#endif
    if (active) self.reload();
}
- (void)report:(NSString *)message {
#ifdef AETHERIA_H_CANDIDATE
    _status.title = message;
    _status.hidden = _stage != nil;
    [self updateSelection];
#else
    _toggle.title = message;
#endif
}
- (void)refresh {
    if (!_enabled || !_url) return;
    NSURL *url = _url;
    NSArray *stamp = skinStamp(url);
    if ([stamp isEqual:_stamp]) return;
    _stamp = stamp;
    NSUInteger revision = ++_revision;
    if (_stage) {
        _stage = nil;
        self.reload();
    }
    [self report:@"H 外观 · 等待有效签名包"];
#ifdef AETHERIA_H_CANDIDATE
    if (!stamp.count && _deferredBase) [self showDeferredBase];
#endif
    if (!stamp.count) return;
    dispatch_async(_loader, ^{
        HNativeStage *loaded;
        @autoreleasepool {
            loaded = [[HNativeStage alloc] initWithFile:url device:MTLCreateSystemDefaultDevice()];
        }
        // Return unused snapshot/decode pages once, off the presentation path.
        malloc_zone_pressure_relief(nullptr, 0);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (revision != self->_revision || ![stamp isEqual:skinStamp(url)]) return;
            if (!loaded) {
                [self report:@"H 外观 · 验签或试绘失败"];
#ifdef AETHERIA_H_CANDIDATE
                [self showDeferredBase];
#endif
                return;
            }
#ifdef AETHERIA_H_CANDIDATE
            self->_deferredBase = NO;
            self->_chatOnly = NO;
#endif
            self->_stage = loaded;
            [self report:@"H 外观 · 已启用"];
            self.reload();
        });
    });
}
- (void)toggle:(id)sender {
    if (_enabled) {
        [self fallback];
        return;
    }
    if (!_url) { [self choose:nil]; return; }
    _enabled = YES;
#ifndef AETHERIA_H_CANDIDATE
    _toggle.state = NSControlStateValueOn;
#endif
    __weak OptionalSkin *weak = self;
    _watch = [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *timer) {
        [weak refresh];
    }];
    [self refresh];
}
- (void)choose:(id)sender {
    NSOpenPanel *picker = NSOpenPanel.openPanel;
    picker.allowsMultipleSelection = NO;
    if ([picker runModal] != NSModalResponseOK || ![picker.URL.pathExtension isEqual:@"avatar"]) return;
    [self fallback];
    _url = picker.URL;
    [self toggle:nil];
}
#ifdef AETHERIA_H_CANDIDATE
- (void)showDeferredBase {
    if (!_deferredBase) return;
    _deferredBase = NO;
    self.reload();
}
- (void)updateSelection {
    _toggle.state = _stage ? NSControlStateValueOn : NSControlStateValueOff;
    _q.state = !_stage && !_chatOnly && _basePath ? NSControlStateValueOn : NSControlStateValueOff;
    _chat.state = !_stage && (_chatOnly || !_basePath) ? NSControlStateValueOn : NSControlStateValueOff;
}
- (void)selectH:(id)sender {
    if (_stage) return;
    BOOL fromChat = _chatOnly;
    [self detach];
    _chatOnly = fromChat;
    if (!skinStamp(_url).count)
        _url = [NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent
                URLByAppendingPathComponent:@"qiguang-h01.avatar"];
    [self toggle:nil];
}
- (void)selectBase:(NSMenuItem *)sender {
    if (sender == _q && !_basePath) {
        [NSApp sendAction:NSSelectorFromString(@"importAvatar:") to:desktop from:sender];
        return;
    }
    [self detach];
    _chatOnly = sender == _chat;
    self.reload();
}
- (void)install:(NSMenu *)menu {
#ifdef AETHERIA_H_SCENES
    [self installScenes:menu];
#endif
    _loader = dispatch_queue_create("org.uaetheria.skin",DISPATCH_QUEUE_SERIAL);
    NSMenu *looks = [NSMenu new];
    [menu insertItemWithTitle:@"外观" action:nil keyEquivalent:@"" atIndex:1].submenu = looks;
    _toggle = [looks addItemWithTitle:@"栖光·旗舰半身（H01）" action:@selector(selectH:) keyEquivalent:@""];
    _q = [looks addItemWithTitle:@"栖光·Q版（C03）" action:@selector(selectBase:) keyEquivalent:@""];
    _chat = [looks addItemWithTitle:@"纯聊天" action:@selector(selectBase:) keyEquivalent:@""];
    for (NSMenuItem *item in looks.itemArray) item.target = self;
    [looks addItem:NSMenuItem.separatorItem];
    [looks addItemWithTitle:@"导入 H01 签名包…" action:@selector(choose:) keyEquivalent:@""].target = self;
    _status = [looks addItemWithTitle:@"" action:nil keyEquivalent:@""];
    NSString *override = [NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain][@"hAvatar"]
        ?: NSProcessInfo.processInfo.environment[@"AETHERIA_H_AVATAR"];
    _url = override ? [NSURL fileURLWithPath:override] :
        [NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"qiguang-h01.avatar"];
    if (![NSProcessInfo.processInfo.environment[@"AETHERIA_ENABLE_H_STAGE"] isEqual:@"0"]) {
        [self toggle:nil];
        // Keep the verified descriptor, but avoid warming two GPU renderers
        // together. A missing, failed or slow H candidate still gets C03.
        _deferredBase = _stamp.count && _basePath;
        if (_deferredBase) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                [self showDeferredBase];
            });
        }
    }
#ifdef PET_INSTRUMENTATION
    exerciseLooks(looks);
#endif
}
#else
- (void)install:(NSMenu *)menu {
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    if (![env[@"AETHERIA_ENABLE_H_STAGE"] isEqual:@"1"]) return;
#ifdef AETHERIA_H_SCENES
    [self installScenes:menu];
#endif
    _loader = dispatch_queue_create("org.uaetheria.skin",DISPATCH_QUEUE_SERIAL);
    _toggle = [menu insertItemWithTitle:@"H 外观" action:@selector(toggle:) keyEquivalent:@"" atIndex:1];
    _toggle.target = self;
    [menu insertItemWithTitle:@"选择 H 签名包…" action:@selector(choose:) keyEquivalent:@"" atIndex:2].target = self;
    NSString *path = env[@"AETHERIA_H_AVATAR"];
    if (path.isAbsolutePath) {
        _url = [NSURL fileURLWithPath:path];
        [self toggle:nil];
    }
}
#endif
@end

static void prepareSkin(HNativeStage *skin, Renderer &r) {
    r.queue = skin.queue;
    r.dev = r.queue.device;
    r.w = 600;
    r.h = 800;
#ifdef AETHERIA_H_SCENES
    if (skin.fullScene) { r.w = 448; r.h = 776; }
#endif
    r.full = r.texture(r.w,r.h,true);
    r.caps = {{-1,1},{-1,1},{-1,1}};
    r.pool.peak = skin.footprint;
}

static Command encodeSkin(HNativeStage *skin, Renderer &r, Motion &motion, Event e, double now,
                          optional<double> mouthOpen, unsigned viseme) {
    // Mirror Motion's lease fence. Stopping the player must not resurrect
    // procedural syllables while its original speaking command is still live.
    if (!mouthOpen && motion.candidateVoice && [motion.packet[@"phase"] isEqual:@"speaking"])
        mouthOpen = 0.;
    bool tap = e.type == Input::touch || (e.type == Input::release &&
        e.action >= Event::tapHead && e.action <= Event::tapBody);
    NSValue *point = e.type == Input::move ? [NSValue valueWithPoint:NSMakePoint(e.x,e.y)] : nil;
    Command cmd = [skin encode:r.full at:now packet:motion.active ? motion.packet : nil
                         invite:motion.invite >= 0 tap:tap pointer:point cancel:e.type == Input::cancel
                          energy:mouthOpen ? @(*mouthOpen) : nil viseme:viseme <= 6 ? viseme : 0
                         reduce:NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion];
    // Receipt strength comes from the actual H smile, never the C03 pose.
    motion.contribution = motion.invite >= 0 ? skin.pulse : 0;
    return cmd;
}
