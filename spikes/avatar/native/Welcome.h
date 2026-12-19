#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <Security/Security.h>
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

static NSString *welcome(NSString *root, BOOL package, BOOL metal, BOOL offline) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"开始使用 U-AETHERIA";
    alert.informativeText = [NSString stringWithFormat:
        @"资料仅保存在 %@。%@\n无需录屏、辅助功能、麦克风或通知权限。\n\n"
        @"进入快捷聊天后，新建角色和会话，或选择已有会话并绑定。\n\n"
        @"可选 · DeepSeek Flash（deepseek-flash）\nhttps://api.deepseek.com/anthropic/v1/messages\n"
        @"发送时会提供当前输入、角色身份和近期对话。新配置限 16 次调用，每次最多 4096 输出 token。已有配置保留，发送前请在「文字服务」核对。\n"
        @"密钥仅本次运行有效，首次发送时验证服务。跳过后仍可管理角色，重开应用可再次输入。",
        root, !metal ? @"Metal 不可用，保留聊天。" : package ? @"角色包签名已验证。" :
        @"未找到可信角色包，暂不显示桌宠。可在资料目录放入 stage.avatar 和对应的 .sig 后重开。"];
    NSSecureTextField *key = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0,0,360,26)];
    key.placeholderString = @"DeepSeek API Key（可稍后设置）";
    alert.accessoryView = key;
    [alert addButtonWithTitle:@"离线进入"];
    [alert addButtonWithTitle:@"同意上述范围并连接"];
    [alert addButtonWithTitle:@"退出"];
    if (offline) return nil;
    [NSApp activateIgnoringOtherApps:YES];
    while (true) {
        NSModalResponse result = [alert runModal];
        if (result == NSAlertThirdButtonReturn) exit(0);
        if (result == NSAlertFirstButtonReturn) return nil;
        NSString *value = key.stringValue;
        key.stringValue = @"";
        if ([value rangeOfString:@"^sk-[a-zA-Z0-9_-]{16,250}\\z" options:NSRegularExpressionSearch].length)
            return value;
        alert.messageText = @"请核对密钥格式，或选择离线进入";
    }
}
