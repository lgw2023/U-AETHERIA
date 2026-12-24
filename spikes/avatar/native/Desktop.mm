#import "Desktop.h"
#ifdef AETHERIA_SIDE_DOCK
#ifdef PET_INSTRUMENTATION
#import "../side-dock/PerchPanel.h"
#import "../side-dock/PerchView.h"
#import "../side-dock/DockChatView.h"
#import "../side-dock/DockWhisperPanel.h"
#import "../side-dock/DockConstellation.h"
#import <QuartzCore/QuartzCore.h>
@interface DockChatView (Exercise)
- (void)submit;
- (void)selectTab:(NSButton *)sender;
@end
#endif
#endif
#import "DesktopGeometry.h"
#import "DesktopAppearance.h"
#import "Welcome.h"
#import "Crash.h"
#import "../pet/QuickChat.h"
#import "../pet/ProactiveCompanion.h"
#import "../apple/Spike.h"
#import <sys/socket.h>
#import <sys/un.h>
#import <sys/stat.h>
#import <signal.h>

NSFileHandle *checkedStageInput(void) {
    NSBundle *app = NSBundle.mainBundle;
    NSData *pub = stageRoot(app.resourcePath,[app objectForInfoDictionaryKey:@"AetheriaAvatarTrust"]);
    if (!pub) return nil;
    NSFileHandle *input = NSFileHandle.fileHandleWithStandardInput;
    NSData *pair = [input readDataOfLength:stageLimit+130];
    return stageHandle(stagePayload(pub,pair));
}

NSDictionary *config;
double nowMs() { return NSProcessInfo.processInfo.systemUptime * 1000; }
static NSString *socketPath;
static pid_t ownedHost;
// Only ProactiveCompanion's serial _io queue uses this slot. Its finish
// drains the queue before Desktop closes it. Never replay a failed RPC.
static int presenceFD = -1;
static BOOL writeLine(int fd, NSDictionary *body) {
    NSMutableData *line = [[NSJSONSerialization dataWithJSONObject:body options:0 error:nil] mutableCopy];
    if (!line || line.length >= 131072) return NO;
    [line appendBytes:"\n" length:1];
    for (NSUInteger i=0; i<line.length;) {
        ssize_t n = write(fd, (const char *)line.bytes+i, line.length-i);
        if (n <= 0) return NO;
        i += n;
    }
    return YES;
}
static NSDictionary *readLine(int fd) {
    NSMutableData *line = [NSMutableData data];
    char buf[8192];
    do {
        ssize_t n = read(fd, buf, sizeof buf);
        if (n <= 0 || line.length+n > 131072) return nil;
        [line appendBytes:buf length:n];
        if (buf[n-1]=='\n') break;
    } while (true);
    id value = [NSJSONSerialization JSONObjectWithData:line options:0 error:nil];
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}
static void boundIO(int fd) {
    timeval timeout = {8,0};
    for (int opt : {SO_RCVTIMEO, SO_SNDTIMEO})
        setsockopt(fd,SOL_SOCKET,opt,&timeout,sizeof timeout);
}
id post(NSString *path, NSDictionary *body) {
#ifdef PET_INSTRUMENTATION
    if ([path isEqual:@"proactive_settle"] && [body[@"action"] isEqual:@"closed"])
        usleep(300000); // At least one normal projection poll races the close.
#endif
    sockaddr_un addr = {};
    addr.sun_family = AF_UNIX;
    if (strlcpy(addr.sun_path,socketPath.fileSystemRepresentation,sizeof addr.sun_path)>=sizeof addr.sun_path)
        return nil;
    BOOL presence = [path isEqual:@"proactive_presence"];
    int fd = presence ? presenceFD : -1;
    if (fd < 0) {
        fd = socket(AF_UNIX,SOCK_STREAM,0);
        if (fd < 0) return nil;
        fcntl(fd, F_SETFD, FD_CLOEXEC);
        boundIO(fd);
        pid_t pid = 0;
        socklen_t size = sizeof pid;
        if (connect(fd,(sockaddr *)&addr,sizeof addr) || getsockopt(fd,0,LOCAL_PEERPID,&pid,&size) ||
            pid != ownedHost) {
            close(fd);
            return nil;
        }
    }
    id result = nil;
    if (writeLine(fd,@{@"method":@"desktop",@"action":path,@"body":body}))
        result = readLine(fd)[@"result"];
    if (presence) presenceFD = result ? fd : -1;
#ifdef PET_INSTRUMENTATION
    if ([path hasPrefix:@"chat"]) fprintf(stderr,"%s reply=%d error=%d\n",path.UTF8String,!!result,!!result[@"error"]);
#endif
    if (!presence || !result) close(fd);
    return result;
}

#ifdef PET_INSTRUMENTATION
#import "DropSmoke.h"
static BOOL chatReady;
void evidence(NSDictionary *body) {
    chatReady = [body[@"send_enabled"] boolValue];
    // Deliberately discard chat content, drafts, identifiers and service configuration.
    if ([body[@"kind"] isEqual:@"chat_probe"])
        fprintf(stderr, "chat visible=%d send=%d history=%lu\n", [body[@"visible"] boolValue],
                [body[@"send_enabled"] boolValue], (unsigned long)[body[@"history"] length]);
    else if ([body[@"kind"] isEqual:@"proactive_native"])
        fprintf(stderr, "bubble draw %s\n", [body[@"visual"][@"resource"] UTF8String]);
    else if ([body[@"kind"] isEqual:@"proactive_native_failed"])
        fprintf(stderr, "failed %s\n", [body[@"reason"] UTF8String]);
}
#endif

@interface Desktop ()
// Diagnostic counters only. A heartbeat cannot attest to an anchor or draw.
@property(atomic,copy) NSDictionary *heartbeat;
@end

@implementation Desktop {
    NSStatusItem *_item;
    QuickChat *_chat;
#ifdef AETHERIA_SIDE_DOCK
    DesktopDockBridge *_dock;
    BOOL _quickOnly;
#ifdef AETHERIA_COMPANION
    BOOL _freshProfile;
    NSDictionary *_dockArt, *_lastCapabilities;
    NSMenuItem *_quickMenu, *_dockMenu;
#endif
#endif
    ProactiveCompanion *_companion;
    NSString *_root, *_epoch, *_nonce, *_python, *_node, *_dsh, *_runtime, *_key;
    NSFileHandle *_package;
    BOOL _bundled, _offline, _hasKey;
    NSData *_stageRoot;
    NSString *_stageStatus, *_activeStage;
    NSMenu *_stages;
    BOOL _switching;
    NSTask *_host;
    NSPipe *_lease;
    int _frames;
    BOOL _finished;
    NSTimer *_tick;
    NSURL *_preferences, *_soundPreferences;
    NSMenu *_sounds;
    NSAlert *_profileResult;
    BOOL _profileBusy;
    NSMenu *_sizes, *_opacities;
    NSMenuItem *_lockPosition;
    DesktopAppearance _appearance;
    __weak NSPanel *_panel;
    NSPanel *_badges;
    NSArray<NSMenuItem *> *_commands;
    BOOL _quiet, _readingStatus;
    NSUInteger _statusRevision;
    double _pausedUntil, _nextStatus;
    NSDictionary *_currentStatus;
}
- (NSString *)prepare {
    umask(0077);
    signal(SIGPIPE,SIG_IGN);
    _token = [[NSUUID.UUID.UUIDString lowercaseString] stringByReplacingOccurrencesOfString:@"-" withString:@""];
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    _root = env[@"AETHERIA_STATE"] ?: [NSHomeDirectory() stringByAppendingPathComponent:
                                       @"Library/Application Support/U-AETHERIA/Native/Core"];
#ifdef AETHERIA_COMPANION
    if (!env[@"AETHERIA_STATE"])
        _root = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/U-AETHERIA/Companion/Core"];
#elif defined(AETHERIA_H_CANDIDATE)
    if (!env[@"AETHERIA_STATE"])
        _root = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/U-AETHERIA/H01/Core"];
#endif
    _bundled = [NSBundle.mainBundle.bundlePath.pathExtension isEqual:@"app"];
    if (!_bundled) {
        _python = env[@"AETHERIA_PYTHON"];
        _node = env[@"AETHERIA_NODE"];
        _dsh = env[@"AETHERIA_DSH"];
        return env[@"AETHERIA_PACKAGE"];
    }
    NSString *resources = NSBundle.mainBundle.resourcePath;
    _runtime = [resources stringByAppendingPathComponent:@"Runtime"];
    _python = [_runtime stringByAppendingPathComponent:@"python/bin/python3.12"];
    _node = [_runtime stringByAppendingPathComponent:@"node"];
    _dsh = [_runtime stringByAppendingPathComponent:@"node_modules/@deepseek-ai/dsh/lib/bin.js"];
    NSFileManager *fs = NSFileManager.defaultManager;
    if (![fs isExecutableFileAtPath:_python] || ![fs isExecutableFileAtPath:_node] || ![fs isReadableFileAtPath:_dsh])
        startupError(@"随附运行时不完整，请重新复制完整的应用程序。");
    struct stat st;
    if (!_root.isAbsolutePath || strlen(_root.fileSystemRepresentation)+10 > 103 ||
        ![fs createDirectoryAtPath:_root withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:nil] ||
        lstat(_root.fileSystemRepresentation,&st) || !S_ISDIR(st.st_mode) || st.st_uid != getuid() ||
        (st.st_mode & 077) || ![fs isWritableFileAtPath:_root])
        startupError(@"请使用当前账户的可写私有目录，资料路径过长时请缩短路径。");
#ifdef AETHERIA_COMPANION
    _freshProfile = ![fs fileExistsAtPath:[_root stringByAppendingPathComponent:@"core.sqlite"]];
#endif
    installCrashLog(_root);
    BOOL metal = MTLCreateSystemDefaultDevice() != nil;
    NSDictionary *trust = [NSBundle.mainBundle objectForInfoDictionaryKey:@"AetheriaAvatarTrust"];
    _stageRoot = stageRoot(resources,trust);
    NSString *message = @"当前设备不支持 Metal，仍可聊天。";
    NSString *active = nil;
#ifdef AETHERIA_COMPANION
    NSString *custom = [NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain][@"c03Avatar"]
        ?: env[@"AETHERIA_PACKAGE"];
    if (custom && metal && _stageRoot) @autoreleasepool {
        NSData *pair = stagePair(stageBytes(custom,stageLimit),
                                 stageBytes([custom stringByAppendingPathExtension:@"sig"],128));
        NSData *payload = stagePayload(_stageRoot,pair);
        if (payload && [self preflight:pair]) {
            _package = stageHandle(payload);
            active = stageID(payload);
            message = @"指定的角色包已验签。";
        } else message = @"指定的角色包未通过验证。";
    }
    if (!custom && metal)
#else
    if (metal)
#endif
        _package = verifiedStage(_root,_stageRoot,&message,&active,
        ^BOOL(NSData *pair){ return [self preflight:pair]; });
#ifdef AETHERIA_H_CANDIDATE
#ifdef AETHERIA_COMPANION
    if (!custom && !_package && metal && _stageRoot) @autoreleasepool {
#else
    if (!_package && metal && _stageRoot) {
#endif
        NSString *folder = [NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent
                            URLByAppendingPathComponent:@"C03"].path;
        _package = verifiedStage(folder,_stageRoot,&message,&active);
    }
    message = [@"启动时自动验证同目录的栖光 H01。可从菜单栏小鱼切换外观或纯聊天。\nQ 版备用包 · "
               stringByAppendingString:message];
#endif
    _activeStage = active;
    _stageStatus = message;
    _offline = [env[@"AETHERIA_OFFLINE"] isEqual:@"1"];
    NSString *(^importPackage)(void) = nil;
    if (!_package && metal && _stageRoot) {
        _stageStatus = [NSString stringWithFormat:@"%@\n%@",_stageStatus,stageHelp];
        importPackage = ^NSString *{
            NSString *path = chooseStage();
            if (!path) return nil;
            NSDictionary *result = [self loadStage:path key:nil];
            if (result[@"error"]) return result[@"error"];
            [self takeStage:result];
            return self->_stageStatus;
        };
    }
    if ([trust[@"channel"] isEqual:@"acceptance"])
        _stageStatus = [@"本机验收版 · " stringByAppendingString:_stageStatus];
#ifdef AETHERIA_COMPANION
    // Finder starts locally without a modal key prompt. Explicit setup and
    // the text service menu retain the existing consent flow.
    if (!env[@"AETHERIA_OFFLINE"] &&
        ![[NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain][@"configureDialogue"] boolValue]) {
        OSStatus status;
        _key = loadDialogueKey(_root,&status);
    } else
#endif
    _key = welcome(_root,_stageStatus,_offline,importPackage);
    return _package ? [NSString stringWithFormat:@"/dev/fd/%d",_package.fileDescriptor] : nil;
}
- (BOOL)acceptDrop:(NSPasteboard *)board perform:(BOOL)perform {
    if (board.pasteboardItems.count != 1) return NO;
    NSArray *files = [board readObjectsForClasses:@[NSURL.class]
        options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}];
    NSURL *file = files.firstObject;
    if (!file.isFileURL || file.host.length) return NO;
    NSString *ext = file.pathExtension.lowercaseString;
    BOOL image = [@[@"jpg",@"jpeg",@"png",@"heic",@"gif",@"webp",@"tiff"] containsObject:ext];
    if (!image && ![@[@"txt",@"md",@"csv",@"py",@"js",@"ts",@"jsx",@"tsx",@"swift",@"m",@"mm",@"h",
        @"hpp",@"c",@"cpp",@"json",@"xml",@"html",@"css",@"rs",@"go",@"java",@"sh",@"yaml",@"yml",
        @"toml",@"sql",@"rb"] containsObject:ext]) return NO;
    NSUInteger limit = image ? 12u<<20 : 256u<<10;
    struct stat st;
    if (lstat(file.fileSystemRepresentation,&st) || !S_ISREG(st.st_mode) ||
        st.st_size <= 0 || (uint64_t)st.st_size > limit) return NO;
    if (!perform) return YES;
    NSData *bytes = stageBytes(file.path,limit);
    if (!bytes) return NO;
    [_companion interrupt];
    return [_chat previewFile:file.lastPathComponent bytes:bytes image:image];
}
- (void)chat:(id)sender {
    [_companion interrupt];
#ifdef AETHERIA_SIDE_DOCK
    if (_dock.ready) { [_dock open]; return; }
    if (_dock) { [self quickChat:nil]; return; }
#endif
    [_chat open];
}
#ifdef AETHERIA_SIDE_DOCK
#ifdef AETHERIA_COMPANION
#include "Companion.inc"
#endif
- (void)projectDock:(NSDictionary *)packet binding:(NSDictionary *)binding {
    if (packet) [_dock project:packet binding:binding];
    else [_dock resetProjection];
}
- (void)quickChat:(id)sender {
    [_companion interrupt];
    _quickOnly = YES;
    [_dock invalidate];
    _dock = nil;
    [_chat open];
}
- (void)textService:(id)sender { [_chat openService:nil]; }
- (void)installDock:(NSDictionary *)scope {
#ifdef AETHERIA_COMPANION
    if (_quickOnly || !_dockArt || !scope.count) return;
#else
    if (_quickOnly || ![NSProcessInfo.processInfo.environment[@"AETHERIA_ENABLE_SIDE_DOCK"] isEqual:@"1"]) return;
#endif
    if (_dock) return;
#ifdef AETHERIA_COMPANION
    _dock = [[DesktopDockBridge alloc] initWithCompanion:_companion audio:_audio images:_dockArt];
    if (!_dock) { _quickOnly = YES; return; }
#else
    _dock = [[DesktopDockBridge alloc] initWithCompanion:_companion audio:_audio
        images:[NSUserDefaults.standardUserDefaults volatileDomainForName:NSArgumentDomain]];
#endif
    __weak Desktop *weak = self;
    _dock.stage = ^(DockStageAction action) { if (weak.dockStage) weak.dockStage(action); };
    _dock.openTextService = ^{ [weak textService:nil]; };
    _dock.fallback = ^{ [weak quickChat:nil]; };
    [_dock start:scope];
}
#endif
- (void)settings:(id)sender {
    if (_companion.binding.count) [_companion openSettings];
    else [self chat:nil];
}
#include "StageMenu.inc"
#include "SoundMenu.inc"
- (void)status:(id)sender {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"本机连接与权限";
    alert.informativeText = [NSString stringWithFormat:
        @"%@ · %@\n%@\n%@\n聊天和浮窗无需录屏、辅助功能或麦克风。清除将停止当前连接并重新打开引导，保留角色、会话和文字服务设置。",
        _epoch && _host.running ? @"本机服务已连接" : @"等待本机服务", _hasKey ? @"已提供密钥，请在文字服务核对" : @"未加载本次密钥",
        _stageStatus, _root];
    [alert addButtonWithTitle:@"完成"];
    if (_bundled) [alert addButtonWithTitle:@"清除已保存密钥"];
    if ([alert runModal] != NSAlertSecondButtonReturn) return;
    if (!clearDialogueKey(_root)) {
        NSAlert *error = [NSAlert new];
        error.messageText = @"未能清除钥匙串密钥，当前连接未改变";
        [error runModal];
        return;
    }
    // Host and Core inherited the credential at launch. Join the whole tree
    // and replace the UI process so no old worker or NSTask retains it.
    [self finish];
    const char *exe = NSBundle.mainBundle.executablePath.fileSystemRepresentation;
#ifdef AETHERIA_COMPANION
    execl(exe,exe,"-configureDialogue","YES",(char *)nullptr);
#else
    execl(exe,exe,(char *)nullptr);
#endif
    startupError(@"密钥已清除。请重新打开应用。");
}
- (void)quit:(id)sender { [NSApp terminate:nil]; }
#include "Badges.inc"
#include "Appearance.inc"
#include "ProfileMenu.inc"
- (void)start:(NSPanel *)panel {
    NSString *ui = [_root stringByAppendingPathComponent:@"Desktop"];
    socketPath = [_root stringByAppendingPathComponent:@"host.sock"];
    [NSUserDefaults.standardUserDefaults registerDefaults:@{@"petPreferences":[ui stringByAppendingPathComponent:@"prefs"]}];
    [panel.contentView registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
    _menu = [NSMenu new];
    for (NSArray *row in @[@[@"快捷聊天…",@"chat:"], @[@"主动陪伴设置…",@"settings:"], @[@"状态与设置…",@"status:"], @[@"退出应用",@"quit:"]]) {
        NSMenuItem *entry = [_menu addItemWithTitle:row[0] action:NSSelectorFromString(row[1]) keyEquivalent:@""];
        entry.target = self;
    }
    [NSFileManager.defaultManager createDirectoryAtPath:ui withIntermediateDirectories:YES attributes:nil error:nil];
    _preferences = [NSURL fileURLWithPath:[ui stringByAppendingPathComponent:@"appearance.plist"]];
    if (_bundled && _stageRoot && MTLCreateSystemDefaultDevice()) {
        _stages = [NSMenu new];
        [_menu insertItemWithTitle:@"更换外观（聊天对象不变）" action:nil keyEquivalent:@"" atIndex:1].submenu = _stages;
        [self refreshStages];
    }
    [self installSoundMenu:ui];
    [self installProfileMenu];
    [self installBadges:panel];
    [self installAppearance];
    _item = [NSStatusBar.systemStatusBar statusItemWithLength:NSSquareStatusItemLength];
    _item.button.image = [NSImage imageWithSystemSymbolName:@"fish.fill" accessibilityDescription:@"U-AETHERIA"];
    if (!_item.button.image) _item.button.title = @"U";
    _item.menu = _menu;
    __weak Desktop *weak = self;
    _companion = [[ProactiveCompanion alloc] initWithPet:panel journalDirectory:[NSURL fileURLWithPath:ui]];
    _companion.desktop = YES;
    _companion.statusChanged = ^(NSDictionary *state) {
        Desktop *s = weak;
        if (!s) return;
        ++s->_statusRevision;
        s->_currentStatus = state;
        s->_nextStatus = 0;
        [s refreshBadges];
    };
    _companion.desktopToken = _token;
    _companion.invitationDisplayed = ^{ [weak.audio playCue:AudioCueInvitation]; };
    _companion.cancelPulse = ^{ if (weak.cancel) weak.cancel(); };
    _companion.presentationScope = ^NSDictionary *{
        Desktop *s = weak;
#ifdef AETHERIA_SIDE_DOCK
        if (s && s->_dock && !s->_dock.available) return nil;
#endif
        return s && !s->_quiet && s.idle() && !s->_chat.occupiesPresentation ? s->_companion.binding : nil;
    };
    _companion.cognitionIdle = ^NSNumber *{ Desktop *s = weak; return s ? s->_chat.cognitionIdle : nil; };
    _companion.openChat = ^{ [weak chat:nil]; };
    _chat = [[QuickChat alloc] initWithBind:^(NSDictionary *body, ChatBindingCompletion done) {
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
            NSDictionary *result = post(@"chat_bind", body);
            dispatch_async(dispatch_get_main_queue(), ^{
                if (result[@"binding"]) self->_companion.binding = result[@"binding"];
                done(result ?: @{@"error":@"unavailable"});
            });
        });
    }];
    _chat.stopAudio = ^{ [weak.audio stop]; };
    _chat.readReply = ^(NSString *text){ [weak.audio readReply:text]; };
    _chat.openCompanionSettings = ^{ [weak settings:nil]; };
    _chat.validatedBinding = ^(NSDictionary *scope){
        Desktop *s = weak;
        if (!s) return;
#ifdef AETHERIA_SIDE_DOCK
        if (s->_dock && ![s->_companion.binding isEqual:scope]) {
            [s->_dock invalidate];
            s->_dock = nil;
        }
        if (!s->_dock && scope.count) [s installDock:scope];
#endif
        s->_companion.binding = scope;
    };
    _chat.bindingArchived = ^(NSDictionary *scope, BOOL archived){
        Desktop *s = weak;
        if (s && archived && [s->_companion.binding isEqual:scope]) {
#ifdef AETHERIA_SIDE_DOCK
            [s->_dock invalidate];
            s->_dock = nil;
#endif
            s->_companion.binding = nil;
        }
    };
#ifdef AETHERIA_SIDE_DOCK
#ifdef AETHERIA_COMPANION
    _dockArt = companionArt();
    if (![NSProcessInfo.processInfo.environment[@"AETHERIA_OFFLINE"] boolValue] && !_key)
        [_menu addItemWithTitle:@"重新启动并设置聊天密钥…"
        action:@selector(configureDialogue:) keyEquivalent:@""].target = self;
    _quickOnly = !_dockArt || (![NSProcessInfo.processInfo.environment[@"AETHERIA_ENABLE_SIDE_DOCK"] isEqual:@"1"] &&
                              [NSUserDefaults.standardUserDefaults boolForKey:@"companionQuickChat"]);
    [_menu addItemWithTitle:@"文字服务设置…" action:@selector(textService:) keyEquivalent:@""].target = self;
    if (_dockArt) {
        _dockMenu = [_menu addItemWithTitle:@"使用栖光侧栏" action:@selector(chooseDock:) keyEquivalent:@""];
        _quickMenu = [_menu addItemWithTitle:@"切回快捷聊天" action:@selector(chooseQuick:) keyEquivalent:@""];
        _dockMenu.target = _quickMenu.target = self;
        [_menu itemAtIndex:0].title = @"打开聊天…";
    }
#else
    if ([NSProcessInfo.processInfo.environment[@"AETHERIA_ENABLE_SIDE_DOCK"] isEqual:@"1"]) {
        [_menu addItemWithTitle:@"文字服务设置…" action:@selector(textService:) keyEquivalent:@""].target = self;
        [_menu addItemWithTitle:@"本次切回快捷聊天" action:@selector(quickChat:) keyEquivalent:@""].target = self;
    }
#endif
#endif
    [self launch];
#ifdef PET_INSTRUMENTATION
    [self exercise:panel];
#endif
}
#ifdef PET_INSTRUMENTATION
#ifdef AETHERIA_SIDE_DOCK
#include "DockExercise.inc"
#include "DockLiveExercise.inc"
#endif
#include "Exercise.inc"
#endif
- (void)launch {
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    _host = [NSTask new];
    _host.executableURL = [NSURL fileURLWithPath:_python];
    if (_runtime) _host.currentDirectoryURL = [NSURL fileURLWithPath:_runtime];
    _host.arguments = @[@"-B",@"-S",@"-E",@"-m",@"aetheria_m0",@"--state",_root,@"start",@"--adapter",@"live",
                        @"--node",_node,@"--dsh",_dsh];
#ifdef PET_INSTRUMENTATION
    if (
#ifdef AETHERIA_SIDE_DOCK
        [env[@"NATIVE_EXERCISE"] isEqual:@"dock"] ||
#endif
        [@[@"invite", @"undrawn", @"desktop", @"audio", @"appearance"] containsObject:env[@"NATIVE_EXERCISE"] ?: @""])
        _host.arguments = @[@"-B",@"-S",@"-E",@"-m",@"aetheria_m0",@"--state",_root,@"start",
                            @"--adapter",@"mock",@"--fixture-faults",@"--proactive-test-interval",@"10"];
#endif
    NSFileManager *fs = NSFileManager.defaultManager;
    NSString *helper = [NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Contents/Helpers/IdleState"];
    if (!_bundled) {
        helper = env[@"AETHERIA_IDLE_HELPER"];
        if (!helper.length || ![fs isExecutableFileAtPath:helper])
            helper = [NSBundle.mainBundle.executablePath.stringByDeletingLastPathComponent
                      stringByAppendingPathComponent:@"IdleState"];
    }
    BOOL directory = NO;
    if ([fs fileExistsAtPath:helper isDirectory:&directory] && !directory && [fs isExecutableFileAtPath:helper]) {
        _host.arguments = [_host.arguments arrayByAddingObjectsFromArray:@[@"--idle-helper",helper]];
#ifdef PET_INSTRUMENTATION
        if (!_bundled && [env[@"NATIVE_EXERCISE"] isEqual:@"appearance"])
            _host.arguments = [_host.arguments arrayByAddingObject:@"--synthetic-idle"];
#endif
    }
    NSMutableDictionary *child = [NSMutableDictionary new];
    for (NSString *key in @[@"HOME",@"TMPDIR",@"USER",@"LANG",@"AETHERIA_UNIFIED_GATEWAY",
            @"AETHERIA_SCHEMA_PIPELINE",@"AETHERIA_SCHEMA_V2",@"AETHERIA_EMOTION_PROJECTION",@"AETHERIA_PROACTIVE_HINTS"])
        child[key] = env[key];
    child[@"PATH"] = @"/usr/bin:/bin";
    if (!_bundled) {
        child[@"AETHERIA_DIALOGUE_KEY"] = env[@"AETHERIA_DIALOGUE_KEY"];
        if (child[@"AETHERIA_DIALOGUE_KEY"]) child[@"AETHERIA_SESSION_BYOK"] = @"1";
    }
    if (_key) {
        _hasKey = YES;
        child[@"AETHERIA_DIALOGUE_KEY"] = _key;
        child[@"AETHERIA_SESSION_BYOK"] = @"1";
        _key = nil;
    }
#if defined(PET_INSTRUMENTATION) && defined(AETHERIA_SIDE_DOCK)
    if (!_bundled && [env[@"NATIVE_EXERCISE"] isEqual:@"dock-live"])
        child[@"AETHERIA_DOCK_FIXTURE_KEY"] = @"synthetic-m0";
#endif
    child[@"AETHERIA_DESKTOP_PID"] = @(getpid()).stringValue;
    child[@"AETHERIA_HOST_PARENT_PIPE"] = @"1";
    child[@"AETHERIA_DEV_METAL_DESKTOP"] = _token;
    child[@"AETHERIA_TEXT_RUNTIME_ONLY"] = @"1";
    if (_bundled) {
        NSString *encoder = [NSBundle.mainBundle.bundlePath.stringByDeletingLastPathComponent
                             stringByAppendingPathComponent:@"MemoryEncoder"];
        if ([NSFileManager.defaultManager fileExistsAtPath:[encoder stringByAppendingPathComponent:@"arm64.zip"]])
            child[@"AETHERIA_MEMORY_ONNX_DIR"] = encoder;
    }
    _host.environment = child;
    _lease = [NSPipe pipe];
    _host.standardInput = _lease;
    int pair[2];
    if (socketpair(AF_UNIX,SOCK_STREAM,0,pair)) exit(10);
    _frames = pair[0];
    fcntl(_frames,F_SETFD,FD_CLOEXEC);
    boundIO(_frames);
    NSFileHandle *stream = [[NSFileHandle alloc] initWithFileDescriptor:pair[1] closeOnDealloc:YES];
    _host.standardOutput = stream;
    if (![_host launchAndReturnError:nil]) startupError(@"无法启动内置运行时，请检查应用完整性。");
    ownedHost = _host.processIdentifier;
    [stream closeFile];
    _tick = [NSTimer timerWithTimeInterval:1 repeats:YES block:^(NSTimer *t){
        self.heartbeat = self.health();
#ifdef AETHERIA_SIDE_DOCK
        if (self->_dock.retired) {
            self->_dock = nil;
            self->_quickOnly = YES;
            self->_companion.binding = nil;
        }
        [self->_dock poll];
#ifdef AETHERIA_COMPANION
        [self updateCompanionStatus];
#endif
#endif
        [self->_companion poll];
        [self syncStatus];
    }];
    [NSRunLoop.mainRunLoop addTimer:_tick forMode:NSRunLoopCommonModes];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        for (;;) @autoreleasepool {
            NSDictionary *frame = readLine(self->_frames);
            if (!frame) break;
            if ([frame[@"heartbeat"] boolValue]) {
                NSMutableDictionary *status = [self.heartbeat mutableCopy];
                if (status && nowMs() - [status[@"updated"] doubleValue] < 3000) {
                    status[@"nonce"] = frame[@"nonce"];
                    if (!writeLine(self->_frames,status)) break;
                    continue;
                }
                // A slow main loop gets the same bounded timeout as a full
                // challenge, but this path cannot generate a presentation proof.
                CFRunLoopPerformBlock(CFRunLoopGetMain(), kCFRunLoopCommonModes, ^{
                    if (self->_finished) return;
                    NSMutableDictionary *fresh = [self.health() mutableCopy];
                    self.heartbeat = fresh;
                    fresh[@"nonce"] = frame[@"nonce"];
                    if (!writeLine(self->_frames,fresh)) shutdown(self->_frames,SHUT_RDWR);
                });
                CFRunLoopWakeUp(CFRunLoopGetMain());
                continue;
            }
            // Keep the projection responsive in menu tracking and modal loops.
            CFRunLoopPerformBlock(CFRunLoopGetMain(), kCFRunLoopCommonModes, ^{
                if (self->_finished) return;
                NSString *epoch = frame[@"epoch"];
                if (![epoch isEqual:self->_epoch]) {
                    if (self->_epoch) {
                        [self->_companion interrupt];
#ifdef AETHERIA_SIDE_DOCK
                        [self->_dock invalidate];
                        self->_dock = nil;
#endif
                        [self->_chat coreRestarted];
                    }
                    BOOL initial = self->_epoch == nil;
                    self->_epoch = epoch;
                    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
                        NSDictionary *scope = nil;
                        // The first frame can precede the Host hello response.
                        for (int attempt = 0; attempt < 4 && !scope; ++attempt) {
                            if (attempt) usleep(200000);
#ifdef AETHERIA_COMPANION
                            NSDictionary *choices = post(@"chat_choices", @{});
                            scope = choices[@"binding"];
                            if (initial && self->_freshProfile && !scope.count && choices[@"owner_id"]) {
                                scope = firstConversation(choices);
                                break;
                            }
#else
                            scope = post(@"chat_choices", @{})[@"binding"];
#endif
                        }
                        dispatch_async(dispatch_get_main_queue(), ^{
                            if (!self->_companion.binding && [self->_epoch isEqual:epoch])
                                self->_companion.binding = scope;
#ifdef AETHERIA_SIDE_DOCK
                            if (!self->_finished && [self->_epoch isEqual:epoch] && scope.count)
                                [self installDock:scope];
#endif
#ifdef AETHERIA_COMPANION
                            if (initial && !self->_finished && [self->_epoch isEqual:epoch] && !scope.count)
#else
                            if (initial && self->_bundled && !self->_offline && (!scope.count || !self->_package))
#endif
                                [self chat:nil];
                        });
                    });
                }
                self->_nonce = frame[@"nonce"];
                self.apply(frame[@"binding"] == NSNull.null ? nil : frame[@"binding"],frame[@"packet"]);
            });
            CFRunLoopWakeUp(CFRunLoopGetMain());
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!self->_finished) [NSApp terminate:nil];
        });
    });
}
- (void)reply:(NSDictionary *)state {
    NSMutableDictionary *reply = [state mutableCopy];
    reply[@"wall"] = @(NSDate.date.timeIntervalSince1970 * 1000);
    reply[@"pid"] = @(getpid());
    reply[@"nonce"] = _nonce;
    reply[@"reading"] = @(_audio.reading);
    if (!writeLine(_frames,reply)) shutdown(_frames,SHUT_RDWR);
}
- (void)lost { [_audio stop]; [_companion desktopLost]; }
- (void)finish {
    if (_finished) return;
    _finished = YES;
#ifdef AETHERIA_COMPANION
    if (self.retireCompanion) self.retireCompanion();
#endif
    [_audio stop];
    [_tick invalidate];
    if (_badges.parentWindow) [_panel removeChildWindow:_badges];
    [_badges orderOut:nil];
#ifdef AETHERIA_SIDE_DOCK
    [_dock shutdown];
#endif
    [_companion finish];
    if (presenceFD >= 0) { close(presenceFD); presenceFD = -1; }
    [_chat stop];
    [NSStatusBar.systemStatusBar removeStatusItem:_item];
    [_lease.fileHandleForWriting closeFile];
    shutdown(_frames,SHUT_RDWR);
    [_host waitUntilExit];
}
@end
