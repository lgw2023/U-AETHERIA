#pragma once
#import "HNative.h"
#import "../../avatar/native/Audio.h"
#import <sys/stat.h>

// The ordinary signed package and its active pointer always belong to Desktop.
// This slot only owns the optional overlay. One process, one panel, one publisher.
@interface OptionalSkin : NSObject
@property(nonatomic,readonly) HNativeStage *stage;
@property(nonatomic,readonly) AudioEngine *audio;
@property(nonatomic,copy) void (^reload)(void);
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
    NSURL *_url;
    NSArray *_stamp;
    NSMenuItem *_toggle;
    NSUInteger _revision;
    BOOL _enabled;
    NSTimer *_watch;
    dispatch_queue_t _loader;
}
- (void)detach {
    ++_revision;
    _enabled = NO;
    _toggle.state = NSControlStateValueOff;
    _toggle.title = @"H 外观";
    _audio.onPose = nil;
    _stage = nil;
    _stamp = nil;
    [_watch invalidate];
    _watch = nil;
}
- (void)fallback {
    BOOL active = _stage != nil;
    [self detach];
    if (active) self.reload();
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
        _audio.onPose = nil;
        self.reload();
    }
    _toggle.title = @"H 外观 · 等待有效签名包";
    if (!stamp.count) return;
    dispatch_async(_loader, ^{
        HNativeStage *loaded = [[HNativeStage alloc] initWithFile:url device:MTLCreateSystemDefaultDevice()];
        dispatch_async(dispatch_get_main_queue(), ^{
            if (revision != self->_revision || ![stamp isEqual:skinStamp(url)]) return;
            if (!loaded) {
                self->_toggle.title = @"H 外观 · 验签或试绘失败";
                return;
            }
            self->_stage = loaded;
            self->_toggle.title = @"H 外观 · 已启用";
            __weak HNativeStage *weak = loaded;
            self->_audio.onPose = ^(double seconds, float value) {
                [weak playback:value at:mono()];
            };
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
    _toggle.state = NSControlStateValueOn;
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
- (void)install:(NSMenu *)menu {
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    if (![env[@"AETHERIA_ENABLE_H_STAGE"] isEqual:@"1"]) return;
    _loader = dispatch_queue_create("org.uaetheria.skin",DISPATCH_QUEUE_SERIAL);
    _audio = [AudioEngine new];
    _toggle = [menu insertItemWithTitle:@"H 外观" action:@selector(toggle:) keyEquivalent:@"" atIndex:1];
    _toggle.target = self;
    [menu insertItemWithTitle:@"选择 H 签名包…" action:@selector(choose:) keyEquivalent:@"" atIndex:2].target = self;
    NSString *path = env[@"AETHERIA_H_AVATAR"];
    if (path.isAbsolutePath) {
        _url = [NSURL fileURLWithPath:path];
        [self toggle:nil];
    }
}
@end

static void prepareSkin(HNativeStage *skin, Renderer &r) {
    r.queue = skin.queue;
    r.dev = r.queue.device;
    r.w = 600;
    r.h = 800;
    r.full = r.texture(r.w,r.h,true);
    r.caps = {{-1,1},{-1,1},{-1,1}};
    r.pool.peak = skin.footprint;
}

static Command encodeSkin(HNativeStage *skin, Renderer &r, Motion &motion, Event e, double now) {
    bool tap = e.type == Input::touch || (e.type == Input::release &&
        e.action >= Event::tapHead && e.action <= Event::tapBody);
    NSValue *point = e.type == Input::move ? [NSValue valueWithPoint:NSMakePoint(e.x,e.y)] : nil;
    Command cmd = [skin encode:r.full at:now packet:motion.active ? motion.packet : nil
                         invite:motion.invite >= 0 tap:tap pointer:point cancel:e.type == Input::cancel
                         reduce:NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion];
    // Receipt strength comes from the actual H smile, never the C03 pose.
    motion.contribution = motion.invite >= 0 ? skin.pulse : 0;
    return cmd;
}
