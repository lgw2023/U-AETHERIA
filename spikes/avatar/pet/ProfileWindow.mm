#import "ProfileWindow.h"
#import "../apple/Spike.h"

@implementation ProfileWindow {
    NSWindow *_window;
    NSTextField *_name, *_language, *_notice;
    NSScrollView *_authorityBox;
    NSTextView *_authority;
    NSTextView *_description;
    NSButton *_save, *_useCurrent, *_useDraft;
    NSString *_owner, *_target;
    NSNumber *_version;
    NSDictionary *_baseline, *_pending, *_conflict;
    NSURL *_file;
    NSUInteger _revision;
    BOOL _busy, _finished, _archived, _needsRead;
    dispatch_queue_t _io;
}

- (void)build {
    _io = dispatch_queue_create("org.uaetheria.pet.profile", DISPATCH_QUEUE_SERIAL);
    _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,440,420)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    _window.delegate = self;
    _window.releasedWhenClosed = NO;
    _window.minSize = NSMakeSize(420,430);
    [_window center];
    _name = [NSTextField textFieldWithString:@""];
    _language = [NSTextField textFieldWithString:@""];
    NSScrollView *scroll = [NSScrollView new];
    scroll.hasVerticalScroller = YES;
    _description = [[NSTextView alloc] initWithFrame:NSMakeRect(0,0,400,100)];
    _description.richText = NO;
    _description.autoresizingMask = NSViewWidthSizable;
    _description.textContainer.widthTracksTextView = YES;
    scroll.documentView = _description;
    [_name setAccessibilityLabel:@"名称"];
    [_description setAccessibilityLabel:@"简介"];
    [_language setAccessibilityLabel:@"语言"];
    _save = [NSButton buttonWithTitle:@"保存" target:self action:@selector(save:)];
    _save.keyEquivalent = @"s";
    _save.keyEquivalentModifierMask = NSEventModifierFlagCommand;
    _useCurrent = [NSButton buttonWithTitle:@"采用当前资料" target:self action:@selector(resolve:)];
    _useDraft = [NSButton buttonWithTitle:@"基于当前版本继续编辑" target:self action:@selector(resolve:)];
    _notice = [NSTextField wrappingLabelWithString:@""];
    _authorityBox = [NSScrollView new];
    _authorityBox.hasVerticalScroller = YES;
    _authority = [[NSTextView alloc] initWithFrame:NSMakeRect(0,0,400,65)];
    _authority.editable = NO;
    _authority.richText = NO;
    _authority.autoresizingMask = NSViewWidthSizable;
    _authority.textContainer.widthTracksTextView = YES;
    [_authority setAccessibilityLabel:@"当前权威资料"];
    _authorityBox.documentView = _authority;
    NSStackView *buttons = [NSStackView stackViewWithViews:@[_save,_useCurrent,_useDraft]];
    NSStackView *stack = [NSStackView stackViewWithViews:@[[NSTextField labelWithString:@"名称"],_name,
        [NSTextField labelWithString:@"简介"],scroll,[NSTextField labelWithString:@"语言"],_language,
        _authorityBox,_notice,buttons]];
    stack.orientation = NSUserInterfaceLayoutOrientationVertical;
    stack.alignment = NSLayoutAttributeLeading;
    stack.spacing = 6;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    NSView *root = _window.contentView;
    [root addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.leadingAnchor constraintEqualToAnchor:root.leadingAnchor constant:16],
        [stack.trailingAnchor constraintEqualToAnchor:root.trailingAnchor constant:-16],
        [stack.topAnchor constraintEqualToAnchor:root.topAnchor constant:14],
        [stack.bottomAnchor constraintEqualToAnchor:root.bottomAnchor constant:-14],
        [scroll.heightAnchor constraintGreaterThanOrEqualToConstant:70],
        [scroll.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_name.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_language.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_authorityBox.heightAnchor constraintEqualToConstant:74],
        [_authorityBox.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [_notice.widthAnchor constraintEqualToAnchor:stack.widthAnchor]]];
    _name.nextKeyView = _description;
    _description.nextKeyView = _language;
    _language.nextKeyView = _save;
}

- (NSDictionary *)fields {
    return @{@"display_name":_name.stringValue, @"description":[_description.string copy],
             @"language":_language.stringValue};
}

- (void)fill:(NSDictionary *)fields {
    _name.stringValue = fields[@"display_name"] ?: @"";
    _description.string = fields[@"description"] ?: @"";
    _language.stringValue = fields[@"language"] ?: @"zh";
}

- (void)controls {
    BOOL editable = !_needsRead && !_archived && !_busy && !_pending && (!_target || _version);
    _name.editable = _description.editable = _language.editable = editable;
    _save.enabled = !_busy && !_conflict && (!_archived || _pending || _needsRead);
    _save.title = _pending ? @"恢复保存结果" : _target && (_needsRead || !_version) ? @"重新读取" : @"保存";
    _useDraft.hidden = _useCurrent.hidden = !_conflict;
    _authorityBox.hidden = !_conflict;
    if (_conflict)
        _authority.string = [NSString stringWithFormat:@"当前资料 v%@\n%@ · %@\n%@",
            _conflict[@"version"], _conflict[@"display_name"], _conflict[@"language"], _conflict[@"description"]];
}

- (BOOL)persist {
    NSMutableDictionary *record = [@{@"fields":[self fields]} mutableCopy];
    if (_pending) record[@"pending"] = _pending;
    if (_baseline) record[@"baseline"] = _baseline;
    NSError *error = nil;
    if (![[NSFileManager defaultManager] createDirectoryAtURL:[_file URLByDeletingLastPathComponent]
                                  withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:&error]
        || ![record writeToURL:_file error:&error]) {
        _notice.stringValue = @"本机草稿写入失败，请检查状态目录后重试";
        return NO;
    }
    return YES;
}

- (void)openForOwner:(NSString *)owner character:(NSString *)character {
    if (!owner.length) return;
    if (!_window) [self build];
    if (_window.visible && [_owner isEqual:owner] && (_target == character || [_target isEqual:character])) {
        [_window makeKeyAndOrderFront:nil];
        return;
    }
    [self close];
    ++_revision;
    _finished = _archived = _needsRead = NO;
    _owner = [owner copy];
    _target = [character copy];
    NSString *root = [[NSUserDefaults.standardUserDefaults stringForKey:@"petPreferences"] stringByDeletingLastPathComponent];
    _file = [[[[NSURL fileURLWithPath:root] URLByAppendingPathComponent:@"profile-drafts"]
              URLByAppendingPathComponent:_owner] URLByAppendingPathComponent:_target ?: @"create"];
    NSError *readError = nil;
    NSDictionary *record = [NSDictionary dictionaryWithContentsOfURL:_file error:&readError];
    if (!record && !(readError.code == NSFileReadNoSuchFileError && [readError.domain isEqual:NSCocoaErrorDomain])) {
        _finished = YES;
        _busy = YES;
        _pending = _baseline = _conflict = nil;
        _version = nil;
        [self fill:nil];
        _notice.stringValue = @"无法读取本机草稿，请检查状态目录后重新打开";
        [_window makeKeyAndOrderFront:nil];
        [self controls];
        return;
    }
    _pending = record[@"pending"];
    _baseline = record[@"baseline"];
    _version = _baseline[@"version"];
    _conflict = nil;
    _busy = NO;
    [self fill:record[@"fields"]];
    _window.title = character ? @"编辑资料" : @"新建角色";
    _notice.stringValue = @"";
    [_window makeKeyAndOrderFront:nil];
    [self controls];
    if (_pending) [self dispatchSave];
    else if (_target) [self read];
    else [_window makeFirstResponder:_name];
}

- (void)rpc:(NSString *)method body:(NSDictionary *)body done:(void (^)(NSDictionary *))done {
    _busy = YES;
    [self controls];
    NSUInteger revision = _revision;
    NSString *target = _target;
    dispatch_async(_io, ^{
        NSDictionary *reply = post(method, body) ?: @{};
        dispatch_async(dispatch_get_main_queue(), ^{
            if (revision != self->_revision || !self->_window.visible ||
                !(target == self->_target || [target isEqual:self->_target])) return;
            self->_busy = NO;
            done(reply);
            [self controls];
        });
    });
}

- (BOOL)hasDraft {
    NSDictionary *fields = [self fields];
    NSDictionary *base = _baseline ?: @{@"display_name":@"", @"description":@"", @"language":@"zh"};
    for (NSString *key in fields)
        if (![fields[key] isEqual:base[key]]) return YES;
    return NO;
}

- (void)read {
    _needsRead = YES;
    _notice.stringValue = @"正在读取资料…";
    [self rpc:@"profile_get" body:@{@"owner_id":_owner, @"character_id":_target} done:^(NSDictionary *r) {
        NSDictionary *current = r[@"current"];
        if (![current[@"character_id"] isEqual:self->_target]) {
            self->_notice.stringValue = @"无法读取角色资料，请确认 Core 连接后重试";
            return;
        }
        self->_needsRead = NO;
        self->_archived = [current[@"state"] isEqual:@"archived"];
        if (self->_archived) {
            if (!self->_baseline) [self fill:current];
            self->_notice.stringValue = @"角色已归档。草稿与待确认请求已保留";
            return;
        }
        if (self->_pending) {
            self->_notice.stringValue = @"草稿已保留，可用原请求核对保存结果";
            return;
        }
        BOOL dirty = self->_baseline && [self hasDraft];
        if (dirty && ![self->_version isEqual:current[@"version"]]) {
            self->_conflict = current;
            self->_notice.stringValue = @"资料已更新。上方保留了你的草稿，请核对当前资料";
        } else {
            self->_baseline = current;
            self->_version = current[@"version"];
            if (!dirty) [self fill:current];
            self->_notice.stringValue = dirty ? @"已恢复草稿" : @"";
        }
    }];
}

- (void)resolve:(id)sender {
    if (!_conflict) return;
    _baseline = _conflict;
    _version = _baseline[@"version"];
    if (sender == _useCurrent) [self fill:_baseline];
    _conflict = nil;
    _notice.stringValue = @"";
    [self persist];
    [self controls];
}

- (void)save:(id)sender {
    if (_busy || _conflict) return;
    id responder = _window.firstResponder;
    if ([responder respondsToSelector:@selector(hasMarkedText)] && [responder hasMarkedText]) return;
    if (_pending) { [self dispatchSave]; return; }
    if (_target && (_needsRead || !_version)) { [self read]; return; }
    if (_archived) return;
    NSMutableDictionary *body = [@{@"owner_id":_owner, @"request_key":NSUUID.UUID.UUIDString,
                                   @"profile":[self fields]} mutableCopy];
    if (_target) {
        body[@"character_id"] = _target;
        body[@"expected_version"] = _version;
    }
    _pending = body;
    if (![self persist]) { _pending = nil; return; }
    [self dispatchSave];
}

- (void)dispatchSave {
    _notice.stringValue = @"正在向 Core 核对保存结果…";
    [self rpc:_target ? @"profile_edit" : @"profile_create" body:_pending done:^(NSDictionary *r){
        NSString *character = r[@"receipt"][@"character_id"];
        if (character && [character isEqual:r[@"current"][@"character_id"]] &&
            (!self->_target || [character isEqual:self->_target])) {
            BOOL created = !self->_target;
            NSError *error = nil;
            if (![[NSFileManager defaultManager] removeItemAtURL:self->_file error:&error]) {
                self->_notice.stringValue = @"Core 已确认，本机回执清理失败。可用原请求重试";
                return;
            }
            self->_pending = nil;
            self->_finished = YES;
            [self close];
            if (self.saved) self.saved(character, created);
        } else if ([r[@"current"][@"state"] isEqual:@"archived"]) {
            self->_archived = YES;
            self->_notice.stringValue = @"角色已归档。已保留草稿和原请求，可核对原回执";
        } else if ([r[@"error"] isEqual:@"version_conflict"] && [r[@"current"][@"character_id"] isEqual:self->_target]) {
            self->_pending = nil;
            self->_conflict = r[@"current"];
            self->_notice.stringValue = @"资料已更新。上方保留了你的草稿，请核对当前资料";
            [self persist];
        } else if ([r[@"error"] isEqual:@"lifecycle_unavailable"]) {
            self->_notice.stringValue = @"本机 Core 不支持在用状态校验，已保留草稿和原请求";
        } else if ([r[@"error"] isEqual:@"invalid_request"]) {
            self->_pending = nil;
            NSDictionary *hints = @{@"display_name":@"名称不能为空，JSON 转义后最多 80 个 ASCII 字节",
                @"description":@"简介过长，JSON 转义后最多 1200 个 ASCII 字节",
                @"language":@"语言不能为空，JSON 转义后最多 24 个 ASCII 字节"};
            self->_notice.stringValue = hints[r[@"field"] ?: @""] ?: @"资料未获接受，请检查名称、简介和语言";
            [self persist];
        } else {
            self->_notice.stringValue = [r[@"error"] isEqual:@"id_conflict"] ? @"请求键与原操作不一致，请核对本机草稿" :
                @"保存结果待确认。恢复时将核对同一份资料";
        }
    }];
}

- (void)invalidateCharacter:(NSString *)character {
    if (!_window.visible || ![_target isEqual:character]) return;
    ++_revision;
    _busy = NO;
    _conflict = nil;
    [self read];
}
- (void)close { if (_window.visible) [_window close]; }
- (void)windowWillClose:(NSNotification *)notification {
    ++_revision;
    if (_finished) return;
    if (_pending || [self hasDraft]) [self persist];
    else [[NSFileManager defaultManager] removeItemAtURL:_file error:nil];
}
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)c {
    NSString *action = c[@"profile"];
    if ([action isEqual:@"fill"] && _name.editable) [self fill:c[@"fields"]];
    if ([action isEqual:@"compose"]) {
        [_window makeFirstResponder:_description];
        [_description setMarkedText:@"ni" selectedRange:NSMakeRange(2,0) replacementRange:NSMakeRange(NSNotFound,0)];
        [self save:nil];
        [_description insertText:@"你" replacementRange:NSMakeRange(NSNotFound,0)];
        [_description insertNewline:nil];
    }
    if ([action isEqual:@"save"] || [action isEqual:@"double"]) {
        [_save performClick:nil];
        if ([action isEqual:@"double"]) [self save:nil];
    }
    if ([action isEqual:@"draft"]) [_useDraft performClick:nil];
    if ([action isEqual:@"current"]) [_useCurrent performClick:nil];
    if ([action isEqual:@"close"]) [self close];
    return @{@"visible":@(_window.visible), @"window":@(_window.windowNumber), @"busy":@(_busy),
             @"target":_target ?: @"", @"fields":_window ? [self fields] : @{}, @"pending":@(_pending != nil),
             @"editable":@(_name.editable), @"archived":@(_archived), @"current":_conflict ?: @{}, @"version":_version ?: @0, @"notice":_notice.stringValue ?: @""};
}
#endif
@end
