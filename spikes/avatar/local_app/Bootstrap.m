#import <AppKit/AppKit.h>
#import <Security/Security.h>
#import <sys/file.h>
#import <sys/stat.h>
#import <unistd.h>

static NSString *const repair = @"请在准备环境中核对 Python、Node、DSH 路径，再运行 local_app/prepare.py 生成新的应用。";
static void focus(NSWindow *window) {
    [NSApp unhide:nil];
    [window deminiaturize:nil];
    [window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
}
static NSDictionary *readJSON(NSData *data) {
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}
#import "Keychain.h"
#import "DiscoveryPanel.h"

static BOOL validSignature(void) {
    SecStaticCodeRef code = NULL;
    if (SecStaticCodeCreateWithPath((__bridge CFURLRef)NSBundle.mainBundle.bundleURL, 0, &code) != errSecSuccess)
        return NO;
    OSStatus status = SecStaticCodeCheckValidity(code, kSecCSStrictValidate | kSecCSCheckNestedCode, NULL);
    CFRelease(code);
    return status == errSecSuccess;
}

@interface Starter : NSObject <NSApplicationDelegate>
@end
@implementation Starter {
    NSWindow *_window;
    DiscoveryPanel *_discovery;
    NSTextField *_path, *_status;
    NSPopUpButton *_mode;
    NSButton *_start, *_chat, *_disconnect;
    NSString *_root, *_token, *_previous;
    NSDictionary *_selected;
    NSTextField *_credentialInfo;
    NSSecureTextField *_secret;
    NSButton *_manage, *_stopOwned, *_write, *_remove, *_authorize;
    BOOL _interactive, _changing, _cancelChange;
    int _credentialLock;
    NSString *_reviewedCore;
    NSUInteger _queries;
    NSTask *_worker;
    dispatch_group_t _workerExit;
    NSFileHandle *_input;
    BOOL _quitting, _running, _broken;
    int _lock;
    dispatch_source_t _wake;
#ifdef PET_INSTRUMENTATION
    NSFileHandle *_fixture, *_visibility;
    NSString *_fixtureInterruption;
#endif
}

- (NSButton *)button:(NSString *)title action:(SEL)action {
    return [NSButton buttonWithTitle:title target:self action:action];
}
- (void)build {
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,700,420)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"开始使用 · 本机连接";
    _window.releasedWhenClosed = NO;
    [_window center];
    NSStackView *stack = [NSStackView new];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 10;
    stack.edgeInsets = NSEdgeInsetsMake(16,18,16,18);
    _window.contentView = stack;
    [stack addArrangedSubview:[NSTextField labelWithString:@"Core 资料目录"]];
    _path = [NSTextField textFieldWithString:[_root stringByAppendingPathComponent:@"Core"]];
    _path.accessibilityLabel = @"Core 资料目录";
    [stack addArrangedSubview:_path];
    [_path.widthAnchor constraintEqualToAnchor:stack.widthAnchor constant:-36].active = YES;
    _mode = [NSPopUpButton new];
    [_mode addItemsWithTitles:@[@"启动本机 Host（新建或恢复资料）", @"连接已有 Host"]];
    _mode.accessibilityLabel = @"连接方式";
    [stack addArrangedSubview:_mode];
    _status = [NSTextField wrappingLabelWithString:@"正在校验应用和本机运行时…"];
    _status.selectable = YES;
    [stack addArrangedSubview:_status];
    [_status.widthAnchor constraintEqualToAnchor:_path.widthAnchor].active = YES;
    _start = [self button:@"保存并连接" action:@selector(start:)];
    _chat = [self button:@"角色、文字服务与会话…" action:@selector(chat:)];
    _disconnect = [self button:@"更换资料并退出" action:@selector(disconnect:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_start, _chat, _disconnect,
        [self button:@"退出应用" action:@selector(quit:)]]]];
    _start.enabled = _chat.enabled = _disconnect.enabled = NO;
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[
        [self button:@"记忆发现服务…" action:@selector(discovery:)],
        [self button:@"准备与依赖修复…" action:@selector(preparation:)]]]];
    _discovery = [DiscoveryPanel new];
    __weak Starter *weak = self;
    _discovery.send = ^(NSDictionary *message) { [weak send:message]; };
    _discovery.reserve = ^(BOOL reserved) { [weak reserveConnection:reserved]; };
    _discovery.relaunch = ^{ [weak start:nil]; };
    _credentialInfo = [NSTextField wrappingLabelWithString:@"自有连接的凭据来源 · 启动环境"];
    [stack addArrangedSubview:_credentialInfo];
    [_credentialInfo.widthAnchor constraintEqualToAnchor:_path.widthAnchor].active = YES;
    _manage = [self button:@"管理已核对目标的凭据…" action:@selector(manage:)];
    _stopOwned = [self button:@"停止本应用的连接并管理" action:@selector(stopOwned:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_manage,_stopOwned]]];
    _secret = [NSSecureTextField new];
    _secret.placeholderString = @"输入新的项目专用凭据";
    _secret.accessibilityLabel = @"项目专用凭据";
    [stack addArrangedSubview:_secret];
    [_secret.widthAnchor constraintEqualToAnchor:_path.widthAnchor].active = YES;
    _write = [self button:@"保存或替换凭据" action:@selector(change:)];
    _remove = [self button:@"移除凭据" action:@selector(change:)];
    _authorize = [self button:@"系统授权并重新读取" action:@selector(authorize:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_write,_remove,_authorize]]];
    [self resetEditor];
    NSMenu *menu = [NSMenu new];
    NSMenuItem *app = [NSMenuItem new];
    [menu addItem:app];
    app.submenu = [NSMenu new];
    NSMenuItem *show = [app.submenu addItemWithTitle:@"本机连接…" action:@selector(show:) keyEquivalent:@"0"];
    show.target = self;
    [app.submenu addItemWithTitle:@"退出应用" action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *edit = [NSMenuItem new];
    [menu addItem:edit];
    edit.submenu = [[NSMenu alloc] initWithTitle:@"编辑"];
    for (NSArray *item in @[@[@"全选",@"selectAll:",@"a"],@[@"复制",@"copy:",@"c"],
                            @[@"剪切",@"cut:",@"x"],@[@"粘贴",@"paste:",@"v"]])
        [edit.submenu addItemWithTitle:item[0] action:NSSelectorFromString(item[1]) keyEquivalent:item[2]];
    NSApp.mainMenu = menu;
    [self show:nil];
}
- (void)discovery:(id)sender { if (!_broken && !_changing && _input) [_discovery open]; }
- (void)reserveConnection:(BOOL)reserved {
    if (reserved) [self resetEditor];
    _path.editable = _mode.enabled = _start.enabled = !(_running || _broken || reserved);
}
- (void)preparation:(id)sender {
    NSURL *url = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"build.json"];
    NSDictionary *manifest = readJSON([NSData dataWithContentsOfURL:url]);
    NSMutableArray *lines = [NSMutableArray arrayWithObject:repair];
    for (NSString *name in @[@"python", @"node", @"dsh"]) {
        NSDictionary *item = manifest[@"dependencies"][name];
        if ([item[@"path"] isKindOfClass:NSString.class])
            [lines addObject:[NSString stringWithFormat:@"%@ · %@\n%@",name,item[@"version"],item[@"path"]]];
    }
    [lines addObject:@"使用仓库中的 macOS 本机运行说明。重建时选择新 .app 路径，重开后沿用原资料目录。"];
    NSAlert *sheet = [NSAlert new];
    sheet.messageText = @"本机准备与修复";
    sheet.informativeText = [lines componentsJoinedByString:@"\n\n"];
    [sheet beginSheetModalForWindow:_window completionHandler:nil];
}
- (void)show:(id)sender { focus(_window); }
- (void)quit:(id)sender { [NSApp terminate:nil]; }
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [self show:nil]; return YES;
}
- (void)failed:(NSString *)reason {
    [self resetEditor];
    _broken = YES;
    _status.stringValue = reason;
    _start.enabled = _chat.enabled = _disconnect.enabled = NO;
    [self show:nil];
}

// Receive complete JSON lines, on the main queue, from this specific child/fixture only.
- (void)read:(NSFileHandle *)handle handler:(void (^)(NSDictionary *))handler {
    NSMutableData *pending = [NSMutableData data];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        for (;;) {
            NSData *chunk = handle.availableData;
            if (!chunk.length) break;
            [pending appendData:chunk];
            NSRange nl;
            while ((nl = [pending rangeOfData:[NSData dataWithBytes:"\n" length:1]
                                      options:0 range:NSMakeRange(0,pending.length)]).location != NSNotFound) {
                NSDictionary *message = readJSON([pending subdataWithRange:NSMakeRange(0,nl.location)]);
                [pending replaceBytesInRange:NSMakeRange(0,NSMaxRange(nl)) withBytes:NULL length:0];
                if (message) dispatch_async(dispatch_get_main_queue(), ^{ handler(message); });
            }
            if (pending.length > 1024*1024) break;
        }
        dispatch_async(dispatch_get_main_queue(), ^{ handler(nil); });
    });
}
- (BOOL)coordinate {
    NSError *error = nil;
    if (![NSFileManager.defaultManager createDirectoryAtPath:_root withIntermediateDirectories:YES
            attributes:@{NSFilePosixPermissions:@0700} error:&error]) {
        [self failed:@"无法打开启动配置目录，请核对路径及权限"]; return NO;
    }
    struct stat st;
    if (lstat(_root.fileSystemRepresentation, &st) || !S_ISDIR(st.st_mode) ||
        st.st_uid != getuid() || (st.st_mode & 077)) {
        [self failed:@"启动配置目录须归当前用户所有，权限为 0700"]; return NO;
    }
    NSString *name = [_root stringByAppendingPathComponent:@"instance.lock"];
    _lock = open(name.fileSystemRepresentation, O_RDWR|O_CREAT|O_NOFOLLOW|O_CLOEXEC, 0600);
    if (_lock < 0 || fstat(_lock,&st) || !S_ISREG(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 077)) {
        [self failed:@"无法打开私有实例锁"]; return NO;
    }
    if (flock(_lock, LOCK_EX|LOCK_NB) != 0) {
        if (errno == EWOULDBLOCK && pwrite(_lock, "w", 1, 0) == 1) {
            [NSApp terminate:nil];
        } else [self failed:@"无法唤回当前实例"];
        return NO;
    }
    _wake = dispatch_source_create(DISPATCH_SOURCE_TYPE_VNODE, _lock, DISPATCH_VNODE_WRITE, dispatch_get_main_queue());
    dispatch_source_set_event_handler(_wake, ^{ [self show:nil]; });
    dispatch_resume(_wake);
    return YES;
}
- (void)send:(NSDictionary *)msg {
    if (!_input) return;
    NSMutableData *bytes = [[NSJSONSerialization dataWithJSONObject:msg options:0 error:nil] mutableCopy];
    [bytes appendBytes:"\n" length:1];
    NSError *error;
    if (![_input writeData:bytes error:&error] && !_quitting) [self failed:@"启动进程已断开，请退出并重新打开应用"];
}
- (void)clearSecret {
    NSText *fieldEditor = _secret.currentEditor;
    if (fieldEditor) {
        fieldEditor.string = @"";
        [_secret abortEditing];
    }
    _secret.stringValue = @"";
}
- (void)resetEditor {
    if (_credentialLock >= 0) { close(_credentialLock); _credentialLock = -1; }
    _token = _previous = _reviewedCore = nil;
    _interactive = _changing = _cancelChange = NO;
    [self clearSecret];
    _secret.enabled = _manage.enabled = _stopOwned.enabled = _write.enabled = _remove.enabled = _authorize.enabled = NO;
}
- (void)windowClosed:(NSNotification *)note {
    [self clearSecret];
    if (_changing) _cancelChange = YES;  // Keep the lease until the worker finishes preparing.
}
- (void)manage:(id)sender {
    [self resetEditor];
    [self send:@{@"action":@"credential_preview"}];
}
- (void)stopOwned:(id)sender {
    if (!_stopOwned.enabled || !_token) return;
    _stopOwned.enabled = _manage.enabled = NO;
    [self send:@{@"action":@"credential_stop",@"token":_token}];
}
- (NSString *)describeTarget:(NSDictionary *)s {
    NSDictionary *t = s[@"target"];
    return [NSString stringWithFormat:@"%@ · %@\n资料 %@ · Owner %@\n%@ · %@",
           s[@"service"],t[@"provider"],_path.stringValue,t[@"owner_id"],t[@"messages_url"],t[@"credential_ref"]];
}
- (void)readEditor {
    _queries++;
    NSDictionary *item = readItem(_selected[@"account"],_interactive);
    NSString *state = item[@"state"];
    _previous = item[@"generation"] ?: @"";
    _write.enabled = _secret.enabled = [@[@"ok",@"missing"] containsObject:state];
    _remove.enabled = [state isEqual:@"ok"];
    _authorize.enabled = [@[@"ok",@"denied",@"interaction_required",@"owner_edit",@"cancelled"] containsObject:state];
    _credentialInfo.stringValue = [NSString stringWithFormat:@"下次连接 · 钥匙串 · %@，尚未连接\n%@",
                                  itemMessage(state),[self describeTarget:_selected]];
}
- (void)authorize:(id)sender {
    if (!_token || _running) return;
    _interactive = YES;
    [self readEditor];
}
- (void)change:(id)sender {
    if (_changing || !_token || _running || ![sender isEnabled]) return;
    BOOL remove = sender == _remove;
    if (!remove && (!_secret.stringValue.length || _secret.stringValue.length > 4096 ||
            [_secret.stringValue rangeOfCharacterFromSet:NSCharacterSet.whitespaceAndNewlineCharacterSet].location != NSNotFound)) {
        _secret.stringValue = @"";
        _status.stringValue = @"请输入有效的项目凭据（最多 4096 字符，无空白）";
        return;
    }
    NSString *lockPath = [_reviewedCore stringByAppendingPathComponent:@"host.lock"];
    if (![_path.stringValue isEqual:_reviewedCore] || _mode.indexOfSelectedItem != 0) {
        [self resetEditor]; _credentialInfo.stringValue = @"资料或模式已变化，请重新连接核对"; return;
    }
    _credentialLock = open(lockPath.fileSystemRepresentation,O_RDWR|O_CLOEXEC|O_NOFOLLOW);
    if (_credentialLock < 0 || flock(_credentialLock,LOCK_EX|LOCK_NB) != 0) {
        [self resetEditor]; _credentialInfo.stringValue = @"Host 正在运行或目录不可用，请重新连接核对"; return;
    }
    _changing = YES;
    _write.enabled = _remove.enabled = _secret.enabled = _authorize.enabled = _start.enabled = NO;
    [self send:@{@"action":@"credential_begin", @"token":_token, @"previous":_previous,
                 @"operation":remove ? @"remove" : @"save"}];
}
- (void)start:(id)sender {
    if (!_start.enabled || _discovery.reserved) return;
    [self resetEditor];
    _selected = nil;
    _credentialInfo.stringValue = @"正在读取当前资料的凭据来源…";
    _running = YES;
    _start.enabled = _path.editable = _mode.enabled = NO;
    _disconnect.enabled = YES;
    _status.stringValue = @"正在核对资料并连接 Host…";
    [self send:@{@"action":@"launch", @"core":_path.stringValue,
                 @"mode":_mode.indexOfSelectedItem == 0 ? @"owned" : @"attach"}];
}
- (void)disconnect:(id)sender {
    [NSApp terminate:nil];
}
- (void)chat:(id)sender { if (_chat.enabled) [self send:@{@"action":@"chat"}]; }
- (void)receive:(NSDictionary *)m {
    if (_quitting || !m) return;
    NSString *kind = m[@"kind"];
    if ([kind isEqual:@"load_item"]) {
        _queries++;
        NSDictionary *item = readItemInDomain(m[@"account"],NO,[m[@"domain"] isEqual:@"discovery"]);
        NSMutableDictionary *reply = [item mutableCopy];
        reply[@"action"] = @"loaded"; reply[@"ticket"] = m[@"ticket"];
        [self send:reply];
    } else if ([kind hasPrefix:@"discovery_"]) {
        [_discovery receive:m];
    } else if ([kind isEqual:@"selection"]) {
        _selected = m[@"selected"];
        _credentialInfo.stringValue = [NSString stringWithFormat:@"下次连接 · 钥匙串 · %@ · %@\n%@",
            itemMessage(m[@"state"]),m[@"recovery"],[self describeTarget:_selected]];
    } else if ([kind isEqual:@"credential_preview"]) {
        _token = m[@"token"];
        _selected = m[@"selected"];
        _stopOwned.enabled = YES;
        _credentialInfo.stringValue = [NSString stringWithFormat:@"本次核对 · %@ · %@。确认停止当前自有连接后管理钥匙串。\n%@",
            [_selected[@"reviewed_source"] isEqual:@"keychain"] ? @"钥匙串" : @"启动环境",
            [_selected[@"reviewed_available"] boolValue] ? @"当前 Host 已加载" : @"当前 Host 缺少匹配凭据",
            [self describeTarget:_selected]];
    } else if ([kind isEqual:@"credential_edit"]) {
        _selected = m[@"selected"]; _token = m[@"token"]; _reviewedCore = m[@"core"];
        [self readEditor];
    } else if ([kind isEqual:@"credential_commit"]) {
        if (!_changing || ![_token isEqual:m[@"token"]] || ![_selected[@"account"] isEqual:m[@"account"]]) return;
        if (_cancelChange) {
            [self resetEditor]; _start.enabled = YES;
            _credentialInfo.stringValue = @"已取消凭据修改。可重新连接并核对。"; return;
        }
#ifdef PET_INSTRUMENTATION
        if ([_fixtureInterruption isEqual:@"before"]) { [self clearSecret]; [NSApp terminate:nil]; return; }
#endif
        NSString *result = changeItem(m[@"account"],m[@"previous"],m[@"operation"],m[@"id"],_secret.stringValue,_interactive);

#ifdef PET_INSTRUMENTATION
        if ([_fixtureInterruption isEqual:@"after"]) { [self clearSecret]; [NSApp terminate:nil]; return; }
#endif
        [self resetEditor];
        _start.enabled = YES;
        NSString *message = [result isEqual:@"ok"] ? ([m[@"operation"] isEqual:@"remove"] ?
            @"凭据已移除，尚未连接。核对后点击「保存并连接」。" : @"已保存，尚未连接。核对后点击「保存并连接」。") : itemMessage(result);
        _credentialInfo.stringValue = [NSString stringWithFormat:@"%@\n下次连接 · 钥匙串 · %@",message,[self describeTarget:_selected]];
    } else if ([kind isEqual:@"credential_error"] || [kind isEqual:@"credential_notice"]) {
        [self resetEditor];
        _manage.enabled = _running && _mode.indexOfSelectedItem == 0;
        _start.enabled = !_running;
        _credentialInfo.stringValue = m[@"message"];
    } else if ([kind isEqual:@"repair"]) {
        [self failed:[NSString stringWithFormat:@"%@\n%@", m[@"error"], repair]];
    } else if ([kind isEqual:@"profile"] || [kind isEqual:@"saved"]) {
        NSDictionary *p = m[@"profile"];
        if ([p isKindOfClass:NSDictionary.class]) {
            _path.stringValue = p[@"core"];
            [_mode selectItemAtIndex:[p[@"mode"] isEqual:@"owned"] ? 0 : 1];
        }
        if ([kind isEqual:@"profile"]) {
            _start.enabled = YES;
            if (m[@"error"] && ![p isKindOfClass:NSDictionary.class]) _path.stringValue = @"";
            _status.stringValue = m[@"error"] ?: ([p isKindOfClass:NSDictionary.class] ?
                @"已读取保存的配置。核对目录后连接，继续上次使用。" : @"已填入默认本机资料目录。核对目录和连接方式后，点击「保存并连接」。");
        } else _status.stringValue = @"配置已保存，Host 与桌宠正在启动…";
    } else if ([kind isEqual:@"health"] && _running) {
        BOOL online = [m[@"core"] isEqual:@"online"];
        _chat.enabled = online;
        _manage.enabled = online && _mode.indexOfSelectedItem == 0 && !_stopOwned.enabled && !_discovery.reserved;
        if (!_selected && !_token && [_credentialInfo.stringValue hasPrefix:@"正在读取"])
            _credentialInfo.stringValue = _mode.indexOfSelectedItem == 0 ? @"凭据来源 · Host 启动环境" : @"外部 Host · 从「文字服务…」查看实际来源";
        if (online && _selected && !_token && [_credentialInfo.stringValue hasPrefix:@"下次连接 · 钥匙串"] &&
            [m[@"credential_loaded"] isKindOfClass:NSNumber.class]) {
            NSString *hostState = [m[@"credential_loaded"] boolValue] ? @"当前 Host 已加载" : @"当前 Host 缺少凭据";
            if (![_credentialInfo.stringValue containsString:hostState])
                _credentialInfo.stringValue = [_credentialInfo.stringValue stringByAppendingFormat:@" · %@",hostState];
        }
        NSString *state = [m[@"runtime"] isKindOfClass:NSString.class] ? m[@"runtime"] : @"";
        NSDictionary *names = @{@"unconfigured":@"文字服务未配置（停用）", @"disabled":@"文字服务已停用",
            @"credential_missing":@"当前 Host 缺少凭据", @"ready":@"文字服务已就绪",
            @"credential_source_mismatch":@"DSH 凭据来源不匹配", @"starting":@"DSH 启动中"};
        NSString *service = names[state] ?: [@"DSH 未就绪 · " stringByAppendingString:state];
        if ([state isEqual:@"ready"] && [m[@"grant"] boolValue] && [m[@"remaining_calls"] isEqual:@0])
            service = @"文字服务额度已耗尽";
        _status.stringValue = online ? [NSString stringWithFormat:@"已连接 · %@ Host · %@\n打开角色、文字服务与会话，可稍后配置服务。", m[@"adapter"],service]
                                     : @"Core 不可用。请核对 Host，或退出应用后重连。";
    } else if ([kind isEqual:@"stopped"]) {
        [self resetEditor];
        _running = NO;
        _chat.enabled = _disconnect.enabled = NO;
        _path.editable = _mode.enabled = _start.enabled = !_discovery.reserved;
        _status.stringValue = m[@"error"] ?: @"本次连接已退出，请重新连接。";
        if ([m[@"quit"] boolValue]) [NSApp terminate:nil];
    }
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _root = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/U-AETHERIA/Local"];
#ifdef PET_INSTRUMENTATION
    _root = [NSUserDefaults.standardUserDefaults stringForKey:@"fixtureRoot"] ?: [_root stringByAppendingString:@"-Probe"];
#endif
    _credentialLock = -1;
    [self build];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(windowClosed:) name:NSWindowWillCloseNotification object:_window];
    if (![self coordinate]) return;
#ifdef PET_INSTRUMENTATION
    [self installFixture];
#endif
    if (!validSignature()) { [self failed:[@"应用签名或资源校验失败。\n" stringByAppendingString:repair]]; return; }
    NSURL *res = NSBundle.mainBundle.resourceURL;
    NSDictionary *manifest = readJSON([NSData dataWithContentsOfURL:[res URLByAppendingPathComponent:@"build.json"]]);
    NSString *python = manifest[@"dependencies"][@"python"][@"path"];
    if (!python.isAbsolutePath || ![NSFileManager.defaultManager isExecutableFileAtPath:python]) {
        [self failed:[NSString stringWithFormat:@"Python 运行时不可用：%@\n%@", python ?: @"路径缺失", repair]]; return;
    }
    _worker = [NSTask new];
    _worker.executableURL = [NSURL fileURLWithPath:python];
    _worker.currentDirectoryURL = res;
    _worker.arguments = @[@"-I", @"-S", @"-B", @"-u", [res.path stringByAppendingPathComponent:@"runtime/spikes/avatar/local_app/session.py"], _root];
    NSPipe *input = [NSPipe pipe], *output = [NSPipe pipe];
    _input = input.fileHandleForWriting;
    _worker.standardInput = input; _worker.standardOutput = output;
    _worker.standardError = NSFileHandle.fileHandleWithNullDevice;
    NSError *error = nil;
    if (![_worker launchAndReturnError:&error]) { [self failed:repair]; _worker = nil; return; }
    // The task has a single waiter, independent of AppKit's nested Apple-event run loops.
    NSTask *task = _worker;
    _workerExit = dispatch_group_create();
    dispatch_group_async(_workerExit, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        [task waitUntilExit];
    });
    [self read:output.fileHandleForReading handler:^(NSDictionary *m) {
        if (m) { [self receive:m]; return; }
        dispatch_group_notify(self->_workerExit, dispatch_get_main_queue(), ^{
            if (self->_quitting || self->_worker != task) return;
            [self recordWorkerExit:task];
            self->_worker = nil;
            self->_input = nil;
            if (!self->_broken) [self failed:@"启动进程已退出，请核对依赖后重新打开应用"];
        });
    }];
}
- (void)recordWorkerExit:(NSTask *)task {
    if (!task || task.running) return;
    NSDictionary *result = @{@"bootstrap_pid":@(getpid()), @"launcher_pid":@(task.processIdentifier),
                             @"reason":@(task.terminationReason), @"status":@(task.terminationStatus)};
    [[NSJSONSerialization dataWithJSONObject:result options:0 error:nil]
        writeToFile:[_root stringByAppendingPathComponent:@"launcher-exit.json"] atomically:YES];
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (!_worker) return NSTerminateNow;
    _quitting = YES;
    [_input closeFile];
    _input = nil;
    _status.stringValue = @"正在等待自有进程退出…";
    dispatch_group_wait(_workerExit, DISPATCH_TIME_FOREVER);
    [self recordWorkerExit:_worker];
    return NSTerminateNow;
}
#ifdef PET_INSTRUMENTATION
// Test builds only. Private FIFO drives these same native controls; no production listener.
- (void)recordVisibility:(NSNotification *)notice {
    if (!_visibility) return;
    NSDictionary *row = @{@"wall_ms":@(NSDate.date.timeIntervalSince1970*1000), @"window":@(_window.windowNumber),
                          @"visible":@(_window.visible && (_window.occlusionState & NSWindowOcclusionStateVisible)),
                          @"space":@(_window.onActiveSpace)};
    NSMutableData *line = [[NSJSONSerialization dataWithJSONObject:row options:0 error:nil] mutableCopy];
    [line appendBytes:"\n" length:1];
    [_visibility writeData:line];
}
- (void)measureConnectionOnScreen:(NSUInteger)index {
    // Keep the two measured windows in separate parts of the work area.
    NSArray<NSScreen *> *screens = NSScreen.screens;
    NSRect screen = screens[MIN(index,screens.count-1)].visibleFrame;
    _window.level = NSFloatingWindowLevel;
    [_window setFrameTopLeftPoint:NSMakePoint(NSMaxX(screen)-_window.frame.size.width-24,NSMaxY(screen)-24)];
    [self show:nil];
    if (!_visibility) {
        NSString *file = [_root stringByAppendingPathComponent:@"connection-visibility.jsonl"];
        [NSFileManager.defaultManager createFileAtPath:file contents:nil attributes:@{NSFilePosixPermissions:@0600}];
        _visibility = [NSFileHandle fileHandleForWritingAtPath:file];
        [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(recordVisibility:)
            name:NSWindowDidChangeOcclusionStateNotification object:_window];
        [NSWorkspace.sharedWorkspace.notificationCenter addObserver:self selector:@selector(recordVisibility:)
            name:NSWorkspaceActiveSpaceDidChangeNotification object:nil];
    }
    [self recordVisibility:nil];
}
- (void)installFixture {
    NSString *path = [_root stringByAppendingPathComponent:@"fixture.fifo"];
    unlink(path.fileSystemRepresentation);
    if (mkfifo(path.fileSystemRepresentation,0600)) return;
    int fd = open(path.fileSystemRepresentation,O_RDWR|O_CLOEXEC|O_NOFOLLOW);
    if (fd < 0) return;
    _fixture = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES];
    [self read:_fixture handler:^(NSDictionary *m) {
        NSString *op = m[@"action"];
        if ([op isEqual:@"launch"] && self->_start.enabled) {
            self->_path.stringValue = m[@"core"];
            [self->_mode selectItemAtIndex:[m[@"mode"] isEqual:@"attach"] ? 1 : 0];
            [self->_start performClick:nil];
        } else if ([op isEqual:@"chat"]) [self->_chat performClick:nil];
        else if ([op isEqual:@"disconnect"]) [self->_disconnect performClick:nil];
        else if ([op isEqual:@"show"]) [self show:nil];
        else if ([op isEqual:@"credential_interrupt"]) self->_fixtureInterruption = m[@"stage"];
        else if ([op isEqual:@"credential_preview"]) [self->_manage performClick:nil];
        else if ([op isEqual:@"credential_stop"]) [self->_stopOwned performClick:nil];
        else if ([op isEqual:@"credential_save"] && self->_secret.enabled) {
            self->_secret.stringValue = m[@"value"];
            [self->_write performClick:nil];
        } else if ([op isEqual:@"credential_remove"]) [self->_remove performClick:nil];
        else if ([op isEqual:@"measure"]) [self measureConnectionOnScreen:[m[@"screen"] unsignedIntegerValue]];
        else if ([op isEqual:@"close"]) [self->_window close];
        else if ([op isEqual:@"quit"]) [NSApp terminate:nil];
        else if ([op isEqual:@"probe"]) [self send:m];
        else if ([op isEqual:@"inspect"]) {
            NSDictionary *row = @{@"status":self->_status.stringValue, @"core":self->_path.stringValue,
                @"credential":self->_credentialInfo.stringValue, @"can_stop":@(self->_stopOwned.enabled),
                @"can_edit":@(self->_secret.enabled), @"secret_empty":@(!self->_secret.stringValue.length),
                @"credential_reads":@(self->_queries), @"ready":@(self->_start.enabled), @"chat":@(self->_chat.enabled), @"pid":@(getpid()),
                @"launcher":@(self->_worker.processIdentifier), @"window":@(self->_window.windowNumber),
                @"space":@(self->_window.onActiveSpace), @"visible":@(self->_window.visible &&
                    (self->_window.occlusionState & NSWindowOcclusionStateVisible)), @"nonce":m[@"nonce"] ?: @""};
            [[NSJSONSerialization dataWithJSONObject:row options:0 error:nil]
                writeToFile:[self->_root stringByAppendingPathComponent:@"fixture-state.json"] atomically:YES];
        }
    }];
}
#endif
@end

int main(void) {
    @autoreleasepool {
        umask(0077);
        signal(SIGPIPE,SIG_IGN);
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) Starter *starter = [Starter new];
        app.delegate = starter;
        [app run];
    }
    return 0;
}
