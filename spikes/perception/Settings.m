// Host opens this native window on request. Only a user's button action writes
// a grant.
#import <AppKit/AppKit.h>

static NSArray *categories, *names;
static NSDictionary *labels;
static void request(NSDictionary *value) {
  NSData *data = [NSJSONSerialization dataWithJSONObject:value
                                                 options:0
                                                   error:NULL];
  fwrite(data.bytes, 1, data.length, stdout);
  fputc('\n', stdout);
  fflush(stdout);
}
@interface Controls : NSObject <NSApplicationDelegate>
@end
@implementation Controls {
  NSWindow *_window;
  NSMutableArray<NSTextField *> *_statuses;
  NSMutableArray<NSButton *> *_toggles, *_revokes;
  NSDictionary *_snapshot;
  NSTextField *_recent, *_bundle, *_identifier, *_rules, *_feedback;
  BOOL _pending;
}
- (NSTextField *)label:(NSString *)text {
  return [NSTextField wrappingLabelWithString:text];
}
- (NSButton *)button:(NSString *)name action:(SEL)selector {
  return [NSButton buttonWithTitle:name target:self action:selector];
}
- (void)focus {
  [NSApp activateIgnoringOtherApps:YES];
  [_window makeKeyAndOrderFront:nil];
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
  _window = [[NSWindow alloc]
      initWithContentRect:NSMakeRect(0, 0, 670, 580)
                styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
                  backing:NSBackingStoreBuffered
                    defer:NO];
  _window.title = @"U-AETHERIA · 本机感知设置";
  NSStackView *stack = [NSStackView new];
  stack.orientation = NSUserInterfaceLayoutOrientationVertical;
  stack.alignment = NSLayoutAttributeLeading;
  stack.spacing = 10;
  stack.edgeInsets = NSEdgeInsetsMake(18, 22, 18, 22);
  [stack
      addArrangedSubview:
          [self label:@"各项授权独立生效 30 分钟，仅供本机 Core "
                      @"展示最近观察。观察短暂保留在内存中，到期自动清除。"]];
  [stack addArrangedSubview:[self label:@"用途为本机环境预览。观察不外发、不写"
                                        @"入聊天和记忆。可随时暂停或撤权。"]];
  _statuses = [NSMutableArray new];
  _toggles = [NSMutableArray new];
  _revokes = [NSMutableArray new];
  for (NSInteger i = 0; i < categories.count; i++) {
    NSTextField *name = [self label:names[i]], *status = [self label:@"读取中"];
    [name.widthAnchor constraintEqualToConstant:220].active = YES;
    [status.widthAnchor constraintEqualToConstant:160].active = YES;
    NSButton *toggle = [self button:@"授权" action:@selector(toggle:)],
             *revoke = [self button:@"撤权" action:@selector(revoke:)];
    toggle.tag = i;
    revoke.tag = i;
    toggle.enabled = NO;
    revoke.enabled = NO;
    [_statuses addObject:status];
    [_toggles addObject:toggle];
    [_revokes addObject:revoke];
    [stack addArrangedSubview:[NSStackView stackViewWithViews:@[
             name, status, toggle, revoke
           ]]];
  }
  [stack addArrangedSubview:[NSStackView stackViewWithViews:@[
           [self button:@"暂停全部" action:@selector(all:)],
           [self button:@"撤销全部授权" action:@selector(all:)]
         ]]];
  [stack addArrangedSubview:
             [self label:@"排除应用后立即清理受影响的观察。窗口预览另需明确允许"
                         @"的应用及窗口 AX 标识，身份不明时抑制。"]];
  _bundle = [NSTextField textFieldWithString:@""];
  _bundle.placeholderString = @"应用 Bundle ID";
  _identifier = [NSTextField textFieldWithString:@""];
  _identifier.placeholderString = @"窗口 AX 标识";
  [_bundle.widthAnchor constraintEqualToConstant:230].active = YES;
  [_identifier.widthAnchor constraintEqualToConstant:220].active = YES;
  [stack addArrangedSubview:[NSStackView
                                stackViewWithViews:@[ _bundle, _identifier ]]];
  NSMutableArray *buttons = [NSMutableArray new];
  for (NSString *title in
       @[ @"排除应用", @"移除排除", @"允许此窗口", @"移除窗口" ]) {
    NSButton *b = [self button:title action:@selector(rule:)];
    b.tag = buttons.count;
    [buttons addObject:b];
  }
  [stack addArrangedSubview:[NSStackView stackViewWithViews:buttons]];
  _rules = [self label:@""];
  [stack addArrangedSubview:_rules];
  _recent = [self label:@""];
  [_recent.widthAnchor constraintEqualToConstant:610].active = YES;
  [stack addArrangedSubview:_recent];
  _feedback = [self label:@""];
  [stack addArrangedSubview:_feedback];
  _window.contentView = stack;
  [_window center];
  [self focus];
  dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
    char line[131073];
    while (fgets(line, sizeof(line), stdin)) {
      @autoreleasepool {
        NSDictionary *message = [NSJSONSerialization
            JSONObjectWithData:[NSData dataWithBytes:line length:strlen(line)]
                       options:0
                         error:NULL];
        if (message)
          dispatch_async(dispatch_get_main_queue(), ^{
            [self receive:message];
          });
      }
    }
    dispatch_async(dispatch_get_main_queue(), ^{
      [NSApp terminate:nil];
    });
  });
  [self refresh];
  [NSTimer scheduledTimerWithTimeInterval:1.0
                                  repeats:YES
                                    block:^(NSTimer *t) {
                                      [self refresh];
                                    }];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {
  return YES;
}
- (void)refresh {
  if (!_pending) {
    _pending = YES;
    request(@{@"method" : @"status"});
  }
}
- (void)receive:(NSDictionary *)msg {
  if (msg[@"focus"]) {
    [self focus];
    return;
  }
  _pending = NO;
  _snapshot = msg[@"result"];
  if (msg[@"error"])
    _feedback.stringValue = @"操作未生效，请等当前状态刷新后重试。";
  else if (msg[@"receipt"])
    _feedback.stringValue = @"Core 已确认本次操作，相关采集进程已同步。";
  NSMutableArray *recent = [NSMutableArray new];
  for (NSDictionary *r in [_snapshot[@"recent"] reverseObjectEnumerator]) {
    NSDictionary *v = r[@"payload"];
    NSString *sample=v[@"title"] ?: v[@"display_name"] ?: v[@"state"] ?: v[@"window_id"];
    [recent
        addObject:[NSString
                      stringWithFormat:@"%@  ·  %@",
                                       names[[categories
                                           indexOfObject:r[@"data_category"]]],
                                       sample]];
    if (recent.count == 4)
      break;
  }
  _recent.stringValue =
      recent.count
          ? [NSString stringWithFormat:@"最近的临时观察\n%@",
                                       [recent componentsJoinedByString:@"\n"]]
          : @"最近的临时观察为空";
  NSMutableArray *rules = [NSMutableArray new];
  for (NSDictionary *r in _snapshot[@"rules"])
    [rules addObject:[NSString stringWithFormat:@"%@ %@", r[@"bundle_id"],
                                                r[@"window_identifier"]]];
  _rules.stringValue =
      [NSString stringWithFormat:@"规则（%lu） %@", (unsigned long)rules.count,
                                 [rules componentsJoinedByString:@"，"]];
  for (NSInteger i = 0; i < categories.count; i++) {
    NSString *cat = categories[i],
             *state = _snapshot[@"grants"][cat][@"status"];
    NSString *provider = [state isEqual:@"granted"]
                             ? _snapshot[@"providers"][cat] ?: @"starting"
                             : state;
    NSString *observed = labels[provider ?: @"degraded"] ?: @"状态未知";
    _statuses[i].stringValue =
        [state isEqual:@"granted"]
            ? [@"已授权 · " stringByAppendingString:observed]
            : observed;
    NSDictionary *grant = _snapshot[@"grants"][cat];
    _statuses[i].toolTip = [NSString
        stringWithFormat:@"本机采集 · 版本 %@ · 有效至 %@",
                         grant[@"version"] ?: @0,
                         grant[@"expires_at"]
                             ? [NSDate dateWithTimeIntervalSince1970:
                                           [grant[@"expires_at"] doubleValue] /
                                           1000]
                             : @"未授权"];
    _toggles[i].enabled = (state != nil);
    _toggles[i].title = [state isEqual:@"granted"]  ? @"暂停"
                        : [state isEqual:@"paused"] ? @"恢复"
                                                    : @"授权";
    _revokes[i].enabled =
        state && ![state isEqual:@"off"] && ![state isEqual:@"revoked"];
  }
}
- (void)change:(NSInteger)index action:(NSString *)action {
  NSString *cat = categories[index];
  NSNumber *v = _snapshot[@"grants"][cat][@"version"];
  if (!v)
    return;
  _pending = YES;
  request(@{
    @"method" : @"change",
    @"category" : cat,
    @"action" : action,
    @"expected_version" : v,
    @"request_id" : NSUUID.UUID.UUIDString,
    @"duration_ms" : @1800000
  });
}
- (void)toggle:(NSButton *)b {
  NSString *state = _snapshot[@"grants"][categories[b.tag]][@"status"];
  [self change:b.tag
        action:[state isEqual:@"granted"]  ? @"pause"
               : [state isEqual:@"paused"] ? @"resume"
                                           : @"grant"];
}
- (void)revoke:(NSButton *)b {
  [self change:b.tag action:@"revoke"];
}
- (void)all:(NSButton *)b {
  request(@{
    @"method" : @"all",
    @"action" : [b.title isEqual:@"暂停全部"] ? @"pause" : @"revoke"
  });
}
- (void)rule:(NSButton *)b {
  request(@{
    @"method" : @"rule",
    @"rule" : b.tag < 2 ? @"exclude" : @"window_allow",
    @"bundle_id" : _bundle.stringValue,
    @"window_identifier" : b.tag < 2 ? @"" : _identifier.stringValue,
    @"remove" : b.tag % 2 == 1 ? @YES : @NO
  });
}
@end
int main(void) {
  @autoreleasepool {
    categories = @[
      @"frontmost_app", @"idle_state", @"window_metadata", @"window_title"
    ];
    names = @[
      @"前台应用 · 名称和标识", @"空闲状态 · 粗粒度时间",
      @"窗口元数据 · 边界和标识", @"窗口标题 · 指定窗口"
    ];
    labels = @{
      @"off" : @"关闭",
      @"granted" : @"已授权",
      @"starting" : @"等待采集",
      @"active" : @"采集中",
      @"paused" : @"已暂停",
      @"revoked" : @"已撤权",
      @"expired" : @"授权已到期",
      @"permission_denied" : @"系统权限拒绝",
      @"provider_unavailable" : @"采集方不可用",
      @"degraded" : @"连接受限",
      @"suspended" : @"会话暂停",
      @"sensitive_context_suppressed" : @"敏感或未知 · 已抑制"
    };
    NSApplication *app = NSApplication.sharedApplication;
    [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
    Controls *controls = [Controls new];
    app.delegate = controls;
    [app run];
    (void)controls;
    return 0;
  }
}
