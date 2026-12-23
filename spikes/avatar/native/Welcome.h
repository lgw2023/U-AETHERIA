#import <Cocoa/Cocoa.h>
#import <Metal/Metal.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <sys/stat.h>

#import "AvatarPackage.h"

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

static NSString *welcome(NSString *root, NSString *packageStatus, BOOL offline, NSString *(^importPackage)(void)) {
    if (offline) return nil;
    OSStatus status;
    if (NSString *value = loadDialogueKey(root, &status)) return value;
    NSAlert *alert = [NSAlert new];
    alert.messageText = status == errSecItemNotFound ? @"开始使用 U-AETHERIA" : @"未能读取钥匙串，请临时输入密钥或离线进入";
    NSString *instructions =
        @"首次聊天要先新建聊天角色，再点「新建会话」。桌宠外观可以单独更换。\n\n"
        @"想先看看桌宠？选「离线进入」。聊天和桌宠无需录屏、辅助功能或麦克风权限。\n\n"
        @"在线聊天 · DeepSeek Flash（可选）\nhttps://api.deepseek.com/anthropic/v1/messages\n"
        @"发送时，当前输入、角色身份和近期对话会交给 DeepSeek。新配置限 16 次，每次最多输出 4096 个词元。已有配置保留，发送前请在「文字服务」核对。\n"
        @"密钥默认仅本次使用。勾选后下次自动读取，可在「状态与设置…」清除。";
    NSSecureTextField *key = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0,0,360,26)];
    key.placeholderString = @"在线聊天请填 DeepSeek API Key";
    key.toolTip = @"deepseek-flash · https://api.deepseek.com/anthropic/v1/messages";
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
    if (importPackage) [alert addButtonWithTitle:@"导入角色包…"];
    [alert addButtonWithTitle:@"退出"];
    [NSApp activateIgnoringOtherApps:YES];
    while (true) {
        alert.informativeText = [NSString stringWithFormat:@"%@\n\n%@",packageStatus,instructions];
        NSModalResponse result = [alert runModal];
        if (importPackage && result == NSAlertThirdButtonReturn) {
            NSString *updated = importPackage();
            if (updated) packageStatus = updated;
            continue;
        }
        if (result != NSAlertFirstButtonReturn && result != NSAlertSecondButtonReturn) exit(0);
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
        alert.messageText = @"密钥格式不对，请重新粘贴以 sk- 开头的完整密钥，或选择离线进入";
    }
}
