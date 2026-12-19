#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <sys/stat.h>

// Verify the exact snapshot that the renderer will consume. No public key
// supplied by the package itself, no writable path reopened after verification.
static NSFileHandle *verifiedStage(NSString *root, NSString *resources) {
    NSData *pub = [NSData dataWithContentsOfFile:[resources stringByAppendingPathComponent:@"Avatar.p256"]];
    if (pub.length != 65) return nil;
    NSDictionary *attrs = @{(__bridge id)kSecAttrKeyType:(__bridge id)kSecAttrKeyTypeECSECPrimeRandom,
                            (__bridge id)kSecAttrKeyClass:(__bridge id)kSecAttrKeyClassPublic};
    SecKeyRef key = SecKeyCreateWithData((__bridge CFDataRef)pub, (__bridge CFDictionaryRef)attrs, nil);
    if (!key) return nil;
    NSFileHandle *verified = nil;
    for (NSString *dir in @[root,resources]) {
        NSString *path = [dir stringByAppendingPathComponent:@"stage.avatar"];
        NSString *signature = [path stringByAppendingPathExtension:@"sig"];
        struct stat st;
        if (lstat(path.fileSystemRepresentation,&st) || !S_ISREG(st.st_mode) || st.st_size > 96<<20 ||
            lstat(signature.fileSystemRepresentation,&st) || !S_ISREG(st.st_mode) || st.st_size > 128) continue;
        NSData *data = [NSData dataWithContentsOfFile:path];
        NSData *sig = [NSData dataWithContentsOfFile:signature];
        if (data.length < 80 || memcmp(data.bytes,"C03METAL",8) || !sig ||
            !SecKeyVerifySignature(key,kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
                                  (__bridge CFDataRef)data,(__bridge CFDataRef)sig,nil)) continue;
        FILE *file = tmpfile();
        if (!file) break;
        if (fwrite(data.bytes,1,data.length,file) == data.length && !fseek(file,0,SEEK_SET)) {
            int fd = dup(fileno(file));
            if (fd >= 0) verified = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES];
        }
        fclose(file);
        break;
    }
    CFRelease(key);
    return verified;
}

static void startupError(NSString *message) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"无法启动本机服务";
    alert.informativeText = message;
    [alert runModal];
    exit(12);
}

static BOOL validDialogueKey(NSString *value) {
    return value && [value rangeOfString:@"^sk-[a-zA-Z0-9_-]{16,250}\\z"
                                  options:NSRegularExpressionSearch].length != 0;
}

// Each app profile has a separate local item for the fixed DeepSeek route.
// Do not inherit credentials from the legacy app or another profile.
static NSMutableDictionary *dialogueItem(NSString *root) {
    NSData *name = [root.stringByResolvingSymlinksInPath dataUsingEncoding:NSUTF8StringEncoding];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(name.bytes, (CC_LONG)name.length, digest);
    NSString *account = [[NSData dataWithBytes:digest length:sizeof digest] base64EncodedStringWithOptions:0];
#ifdef PET_INSTRUMENTATION
    NSString *service = @"org.uaetheria.native.probe.deepseek";
#else
    NSString *service = @"org.uaetheria.native.dialogue.deepseek";
#endif
    return [@{(__bridge id)kSecClass:(__bridge id)kSecClassGenericPassword,
              (__bridge id)kSecAttrService:service, (__bridge id)kSecAttrAccount:account,
              (__bridge id)kSecAttrSynchronizable:@NO} mutableCopy];
}

static NSString *loadDialogueKey(NSString *root, OSStatus *status) {
    NSMutableDictionary *query = dialogueItem(root);
    query[(__bridge id)kSecReturnData] = @YES;
    // The ad-hoc app uses the login keychain. Never prompt on unattended startup.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    Boolean allowed = false;
    *status = SecKeychainGetUserInteractionAllowed(&allowed);
    if (*status != errSecSuccess) return nil;
    *status = SecKeychainSetUserInteractionAllowed(false);
    if (*status != errSecSuccess) return nil;
    CFTypeRef raw = nullptr;
    *status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &raw);
    SecKeychainSetUserInteractionAllowed(allowed);
#pragma clang diagnostic pop
    NSData *data = CFBridgingRelease(raw);
    if (*status != errSecSuccess) return nil;
    NSString *value = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (validDialogueKey(value)) return value;
    *status = errSecDecode;
    return nil;
}

static BOOL saveDialogueKey(NSString *root, NSString *value) {
    if (!validDialogueKey(value)) return NO;
    NSMutableDictionary *item = dialogueItem(root);
    item[(__bridge id)kSecValueData] = [value dataUsingEncoding:NSUTF8StringEncoding];
    // An unreadable item or a concurrent save must never be overwritten.
    return SecItemAdd((__bridge CFDictionaryRef)item, nullptr) == errSecSuccess;
}

static BOOL clearDialogueKey(NSString *root) {
    OSStatus result = SecItemDelete((__bridge CFDictionaryRef)dialogueItem(root));
    return result == errSecSuccess || result == errSecItemNotFound;
}

static NSString *welcome(NSString *root, BOOL package, BOOL metal, BOOL offline) {
    if (offline) return nil;
    OSStatus status;
    if (NSString *value = loadDialogueKey(root, &status)) return value;
    NSAlert *alert = [NSAlert new];
    alert.messageText = status == errSecItemNotFound ? @"开始使用 U-AETHERIA" : @"未能读取钥匙串，请临时输入密钥或离线进入";
    alert.informativeText = [NSString stringWithFormat:
        @"资料仅保存在 %@。%@\n无需录屏、辅助功能、麦克风或通知权限。\n\n"
        @"首次使用可在快捷聊天中新建角色「栖光」和会话，也可绑定已有会话。\n\n"
        @"可选 · DeepSeek Flash（deepseek-flash）\nhttps://api.deepseek.com/anthropic/v1/messages\n"
        @"发送时会提供当前输入、角色身份和近期对话。新配置限 16 次调用，每次最多 4096 输出 token。已有配置保留，发送前请在「文字服务」核对。\n"
        @"默认仅本次有效。勾选保存并同意连接后，下次启动会自动读取。可在「状态与设置…」清除。",
        root, !metal ? @"Metal 不可用，保留聊天。" : package ? @"角色包签名已验证。" :
        @"未找到可信角色包，暂不显示桌宠。可在资料目录放入 stage.avatar 和对应的 .sig 后重开。"];
    NSSecureTextField *key = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0,0,360,26)];
    key.placeholderString = @"DeepSeek API Key（可稍后设置）";
    NSButton *save = [NSButton checkboxWithTitle:@"将密钥保存到本机钥匙串" target:nil action:nil];
    save.state = NSControlStateValueOff;
    save.enabled = status == errSecItemNotFound;
    NSView *options = [[NSView alloc] initWithFrame:NSMakeRect(0,0,360,58)];
    [key setFrameOrigin:NSMakePoint(0,32)];
    save.frame = NSMakeRect(0,0,360,24);
    [options addSubview:key];
    [options addSubview:save];
    alert.accessoryView = options;
    [alert addButtonWithTitle:@"离线进入"];
    [alert addButtonWithTitle:@"同意上述范围并连接"];
    [alert addButtonWithTitle:@"退出"];
    [NSApp activateIgnoringOtherApps:YES];
    while (true) {
        NSModalResponse result = [alert runModal];
        if (result == NSAlertThirdButtonReturn) exit(0);
        if (result == NSAlertFirstButtonReturn) return nil;
        NSString *value = key.stringValue;
        key.stringValue = @"";
        if (validDialogueKey(value)) {
            if (save.state == NSControlStateValueOn && !saveDialogueKey(root,value)) {
                alert.messageText = @"未能保存密钥。请重新输入，或取消勾选以仅在本次使用";
                save.state = NSControlStateValueOff;
                continue;
            }
            return value;
        }
        alert.messageText = @"请核对密钥格式，或选择离线进入";
    }
}
