// Included by the native starter to share its exact-account Keychain operations.
static NSString *discoveryText(id value) {
    return [value isKindOfClass:NSString.class] ? value : nil;
}

static NSString *discoveryProviderName(NSString *provider) {
    return [provider isEqual:@"openai"] ? @"OpenAI" : @"阿里云百炼";
}

@interface DiscoveryPanel : NSObject <NSWindowDelegate, NSTextFieldDelegate>
@property(copy) void (^send)(NSDictionary *);
@property(copy) void (^reserve)(BOOL);
@property(copy) void (^relaunch)(void);
@property(readonly) BOOL reserved;
- (void)open;
- (void)receive:(NSDictionary *)message;
@end

@implementation DiscoveryPanel {
    NSWindow *_window;
    NSTextField *_status, *_model, *_target;
    NSPopUpButton *_provider;
    NSSecureTextField *_secret;
    NSButton *_stop, *_review, *_configure, *_write, *_remove, *_authorize, *_connect;
    NSString *_core, *_token, *_request, *_reviewToken, *_previous;
    NSDictionary *_selection;
    BOOL _reserved, _editing, _changing, _cancelled, _interactive;
    int _lease;
}

- (instancetype)init {
    if ((self = [super init])) _lease = -1;
    return self;
}

- (BOOL)reserved { return _reserved; }

- (void)reserve:(BOOL)value {
    if (_reserved == value) return;
    _reserved = value;
    if (self.reserve) self.reserve(value);
}

- (void)clearSecret {
    NSText *editor = _secret.currentEditor;
    if (editor) {
        editor.string = @"";
        [_secret abortEditing];
    }
    _secret.stringValue = @"";
}

- (void)resetReview {
    [self clearSecret];
    _selection = nil;
    _request = _reviewToken = _previous = nil;
    _interactive = NO;
    _configure.enabled = _write.enabled = _remove.enabled = _authorize.enabled = _secret.enabled = NO;
}

- (void)releaseLease {
    if (_lease >= 0) { close(_lease); _lease = -1; }
}

- (void)reset {
    [self releaseLease];
    [self resetReview];
    _token = nil;
    _editing = _changing = _cancelled = NO;
    _review.enabled = _model.enabled = _provider.enabled = _stop.enabled = NO;
    [self reserve:NO];
}

- (NSButton *)button:(NSString *)title action:(SEL)action {
    return [NSButton buttonWithTitle:title target:self action:action];
}

- (void)build {
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,624,580)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable backing:NSBackingStoreBuffered defer:NO];
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    _window.title = @"记忆发现服务";
    [_window center];

    NSStackView *stack = [NSStackView new];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 12;
    stack.edgeInsets = NSEdgeInsetsMake(18,20,18,20);
    _window.contentView = stack;
    _status = [NSTextField wrappingLabelWithString:@""];
    _status.selectable = YES;
    [stack addArrangedSubview:_status];
    [_status.widthAnchor constraintEqualToAnchor:stack.widthAnchor constant:-40].active = YES;
    _stop = [self button:@"停止本机连接并管理发现服务" action:@selector(stop:)];
    [stack addArrangedSubview:_stop];

    _provider = [NSPopUpButton new];
    [_provider addItemsWithTitles:@[@"阿里云百炼", @"OpenAI"]];
    _provider.accessibilityLabel = @"发现服务提供方";
    _provider.target = self;
    _provider.action = @selector(providerChanged:);
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"提供方"], _provider]]];
    _model = [NSTextField textFieldWithString:@""];
    _model.placeholderString = @"留空使用服务默认模型";
    _model.accessibilityLabel = @"发现服务模型";
    _model.delegate = self;
    [stack addArrangedSubview:_model];
    [_model.widthAnchor constraintEqualToAnchor:stack.widthAnchor constant:-40].active = YES;
    _review = [self button:@"核对发现服务目标" action:@selector(review:)];
    [stack addArrangedSubview:_review];
    _target = [NSTextField wrappingLabelWithString:@""];
    _target.selectable = YES;
    [stack addArrangedSubview:_target];
    [_target.widthAnchor constraintEqualToAnchor:_status.widthAnchor].active = YES;

    _secret = [NSSecureTextField new];
    _secret.accessibilityLabel = @"记忆发现专用凭据";
    _secret.placeholderString = @"输入记忆发现专用凭据";
    [stack addArrangedSubview:_secret];
    [_secret.widthAnchor constraintEqualToAnchor:_status.widthAnchor].active = YES;
    _configure = [self button:@"仅保存发现服务设置" action:@selector(change:)];
    _write = [self button:@"保存或替换发现凭据" action:@selector(change:)];
    _remove = [self button:@"移除发现凭据" action:@selector(change:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_configure, _write, _remove]]];
    _authorize = [self button:@"系统授权并重新读取发现凭据" action:@selector(authorize:)];
    _connect = [self button:@"重新连接" action:@selector(reconnect:)];
    NSButton *close = [self button:@"关闭" action:@selector(close:)];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[_authorize, _connect, close]]];
}

- (void)open {
    if (!_window) [self build];
    if (_window.visible) { focus(_window); return; }
    [self reset];
    _target.stringValue = @"";
    _status.stringValue = @"正在读取当前连接的记忆发现设置…";
    _connect.enabled = NO;
    focus(_window);
    self.send(@{@"action":@"discovery_preview"});
}

- (void)close:(id)sender { [_window performClose:nil]; }

- (void)windowWillClose:(NSNotification *)notice {
    [self clearSecret];
    if (_changing) {
        _cancelled = YES;
        return;
    }
    [self reset];
    self.send(@{@"action":@"discovery_cancel"});
}

- (void)reconnect:(id)sender {
    if (_changing) return;
    [self close:nil];
    self.relaunch();
}

- (void)stop:(id)sender {
    if (!_token || !_stop.enabled) return;
    _stop.enabled = NO;
    [self reserve:YES];
    _status.stringValue = @"正在停止本应用的连接…";
    self.send(@{@"action":@"discovery_stop", @"token":_token});
}

- (void)providerChanged:(id)sender {
    _model.stringValue = @"";
    [self invalidateReview];
}

- (void)controlTextDidChange:(NSNotification *)notice {
    if (notice.object == _model) [self invalidateReview];
}

- (void)invalidateReview {
    [self resetReview];
    _review.enabled = _provider.enabled = _model.enabled = _editing && !_changing;
    _target.stringValue = @"提供方或模型已调整，请重新核对目标。";
}

- (void)review:(id)sender {
    if (!_editing || _changing || !_token) return;
    [self resetReview];
    _review.enabled = _provider.enabled = _model.enabled = NO;
    _request = NSUUID.UUID.UUIDString;
    NSString *provider = _provider.indexOfSelectedItem == 1 ? @"openai" : @"dashscope";
    NSString *model = _model.stringValue;
    self.send(@{@"action":@"discovery_target", @"token":_token, @"provider":provider, @"request":_request,
                @"model":model.length ? model : NSNull.null});
}

- (NSString *)describe:(NSDictionary *)target model:(NSString *)model {
    return [NSString stringWithFormat:@"资料 %@\nOwner %@\n用途 云端完整消息发现\n%@ / %@\n%@\n凭据引用 %@",
        _core ?: @"—", target[@"owner_id"] ?: @"—", discoveryProviderName(target[@"provider"]),
        model, target[@"messages_url"], target[@"credential_ref"]];
}

- (void)readItem {
    NSDictionary *item = readItemInDomain(_selection[@"account"],_interactive,YES);
    NSString *state = item[@"state"];
    _previous = item[@"generation"] ?: @"";
    _secret.enabled = _write.enabled = _configure.enabled = [@[@"ok",@"missing"] containsObject:state];
    _remove.enabled = [state isEqual:@"ok"];
    _authorize.enabled = [@[@"ok",@"denied",@"interaction_required",@"owner_edit",@"cancelled"] containsObject:state];
    _target.stringValue = [NSString stringWithFormat:@"%@\n凭据来源 · 钥匙串 · %@",
                          [self describe:_selection[@"target"] model:_selection[@"model"]],itemMessage(state)];
}

- (void)authorize:(id)sender {
    if (!_reviewToken || _changing) return;
    _interactive = YES;
    [self readItem];
}

- (void)change:(id)sender {
    if (!_reviewToken || _changing || ![sender isEnabled]) return;
    NSString *operation = sender == _configure ? @"configure" : sender == _remove ? @"remove" : @"save";
    if ([operation isEqual:@"save"]) {
        NSString *key = _secret.stringValue;
        NSCharacterSet *invalid = [[NSCharacterSet characterSetWithRange:NSMakeRange(33,94)] invertedSet];
        if (!key.length || key.length > 2048 || [key rangeOfCharacterFromSet:invalid].location != NSNotFound) {
            [self clearSecret];
            _status.stringValue = @"请输入有效的发现专用凭据（最多 2048 个可见 ASCII 字符）。";
            return;
        }
    }
    NSString *path = [_core stringByAppendingPathComponent:@"host.lock"];
    _lease = open(path.fileSystemRepresentation,O_RDWR|O_CLOEXEC|O_NOFOLLOW);
    if (_lease < 0 || flock(_lease,LOCK_EX|LOCK_NB) != 0) {
        [self releaseLease];
        [self resetReview];
        _status.stringValue = @"此资料已有运行中的 Host，请核对连接后重试。";
        return;
    }
    _changing = YES;
    _review.enabled = _provider.enabled = _model.enabled = _configure.enabled = _write.enabled = _remove.enabled =
        _authorize.enabled = _secret.enabled = _connect.enabled = NO;
    self.send(@{@"action":@"discovery_begin", @"token":_token, @"review":_reviewToken,
                @"previous":_previous, @"operation":operation});
}

- (void)receive:(NSDictionary *)message {
    NSString *kind = message[@"kind"];
    if (!_window.visible && !_changing) return;
    if ([kind isEqual:@"discovery_preview"]) {
        _token = discoveryText(message[@"token"]);
        _core = discoveryText(message[@"core"]);
        NSDictionary *service = [message[@"service"] isKindOfClass:NSDictionary.class] ? message[@"service"] : nil;
        NSDictionary *recipient = [service[@"recipient"] isKindOfClass:NSDictionary.class] ? service[@"recipient"] : nil;
        BOOL external = [message[@"external"] boolValue];
        _status.stringValue = external ? @"当前连接由外部 Host 管理，仅显示其实际状态。" :
            _token ? @"停止本应用的连接后可管理发现服务。完整消息出站须在「角色记忆」另行核对授权。" :
            @"请先在「本机连接…」连接资料。旧 Core 请核对 Host 的发现配置。";
        if (service) {
            NSDictionary *states = @{@"ready":@"当前 Host 可读取", @"missing":@"当前 Host 缺少可读取的凭据",
                @"unconfigured":@"尚未配置", @"pending":@"上次修改待核对，当前不可用", @"invalid":@"配置不一致，当前不可用"};
            NSString *state = states[service[@"credential_state"]] ?: @"状态未知";
            NSString *source = [service[@"source"] isEqual:@"keychain"] ? @"钥匙串" : @"Host 启动环境";
            NSString *identity = [NSString stringWithFormat:@"资料 %@ · Owner %@",_core,service[@"owner_id"]];
            if (recipient) {
                identity = [self describe:@{@"owner_id":service[@"owner_id"], @"provider":recipient[@"provider"],
                    @"messages_url":recipient[@"messages_url"], @"credential_ref":recipient[@"credential_ref"]} model:recipient[@"model"]];
                [_provider selectItemAtIndex:[recipient[@"provider"] isEqual:@"openai"] ? 1 : 0];
                _model.stringValue = recipient[@"model"];
            } else {
                [_provider selectItemAtIndex:0];
                _model.stringValue = @"";
            }
            _target.stringValue = [NSString stringWithFormat:@"%@\n凭据来源 · %@ · %@",identity,source,state];
        }
        _stop.enabled = _token != nil;
    } else if ([kind isEqual:@"discovery_edit"]) {
        _token = message[@"token"];
        _core = message[@"core"];
        _editing = YES;
        _review.enabled = _provider.enabled = _model.enabled = _connect.enabled = YES;
        _status.stringValue = @"自有连接已停止。选择提供方并核对完整接收地址后，可保存设置或管理专用凭据。";
    } else if ([kind isEqual:@"discovery_target_error"] && [_token isEqual:message[@"token"]] && [_request isEqual:message[@"request"]]) {
        _review.enabled = _provider.enabled = _model.enabled = YES;
        _target.stringValue = message[@"message"];
    } else if ([kind isEqual:@"discovery_target"] && [_token isEqual:message[@"token"]] && [_request isEqual:message[@"request"]]) {
        _selection = message[@"selected"];
        _reviewToken = message[@"review"];
        _review.enabled = _provider.enabled = _model.enabled = YES;
        [self readItem];
    } else if ([kind isEqual:@"discovery_commit"] && _changing && [_token isEqual:message[@"token"]] &&
               [_selection[@"account"] isEqual:message[@"account"]]) {
        NSString *result = _cancelled ? @"cancelled" :
            changeItemInDomain(message[@"account"],message[@"previous"],message[@"operation"],
                               message[@"id"],_secret.stringValue,_interactive,YES);
        [self clearSecret];
        self.send(@{@"action":@"discovery_finish", @"token":_token, @"result":result});
    } else if ([kind isEqual:@"discovery_done"] && [_token isEqual:message[@"token"]]) {
        BOOL ok = [message[@"result"] isEqual:@"ok"];
        NSString *outcome = [message[@"operation"] isEqual:@"remove"] ? @"发现凭据已移除" :
            [message[@"operation"] isEqual:@"save"] ? @"发现凭据已保存" : @"发现配置已保存";
        NSString *phase = [message[@"phase"] isEqual:@"present"] ? @"已核对钥匙串代次" : @"缺少匹配凭据";
        [self reset];
        _connect.enabled = YES;
        _status.stringValue = ok ? [NSString stringWithFormat:@"%@ · %@，尚未连接。完整消息出站须另行核对授权。",outcome,phase] :
            [NSString stringWithFormat:@"%@。发现配置待核对，当前不可用。",itemMessage(message[@"result"])];
    } else if ([kind isEqual:@"discovery_error"]) {
        BOOL stopped = _editing;
        [self reset];
        _connect.enabled = stopped;
        _status.stringValue = message[@"message"];
    }
}
@end
