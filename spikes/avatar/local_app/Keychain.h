// File-based macOS Keychain for the current ad-hoc signed executable.
// One exact service/account per query. The default system item ACL remains in force.
static NSString *itemState(OSStatus status) {
    switch (status) {
        case errSecSuccess: return @"ok";
        case errSecItemNotFound: return @"missing";
        case errSecUserCanceled: return @"cancelled";
        case errSecAuthFailed: return @"denied";
        case errSecInteractionNotAllowed: return @"interaction_required";
        case errSecInvalidOwnerEdit: return @"owner_edit";
        case errSecDuplicateItem: return @"conflict";
        default: return @"unavailable";
    }
}
static NSString *itemMessage(NSString *state) {
    return @{@"ok":@"已保存，可读取", @"missing":@"缺少凭据", @"cancelled":@"已取消系统授权",
             @"denied":@"钥匙串未授权。停止自有连接后可点「系统授权并重新读取」。也可用原位置的原签名包移除后重新输入。",
             @"interaction_required":@"钥匙串需要解锁或系统交互。停止自有连接后可点「系统授权并重新读取」。",
             @"owner_edit":@"系统拒绝修改此项。可用原签名包在原位置移除，再重新输入。",
             @"conflict":@"凭据已改变，请重新读取", @"unavailable":@"钥匙串暂不可用"}[state] ?: @"钥匙串暂不可用";
}
static NSMutableDictionary *itemQuery(NSString *account, BOOL discovery) {
#ifdef PET_INSTRUMENTATION
    NSString *service = discovery ? @"org.uaetheria.local.probe.discovery" : @"org.uaetheria.local.probe.text";
#else
    NSString *service = discovery ? @"org.uaetheria.local.discovery" : @"org.uaetheria.local.text";
#endif
    return [@{(__bridge id)kSecClass:(__bridge id)kSecClassGenericPassword,
              (__bridge id)kSecAttrService:service, (__bridge id)kSecAttrAccount:account} mutableCopy];
}
// Authentication UI is disabled for unattended reads and enabled only on explicit request.
// Called only on the Bootstrap main thread. Cancel/denial never imply a missing item.
static NSDictionary *readItemInDomain(NSString *account, BOOL interactive, BOOL discovery) {
    NSMutableDictionary *query = itemQuery(account, discovery);
    query[(__bridge id)kSecReturnData] = @YES;
    CFTypeRef value = NULL;
    SecKeychainSetUserInteractionAllowed(interactive);
    OSStatus code = SecItemCopyMatching((__bridge CFDictionaryRef)query,&value);
    SecKeychainSetUserInteractionAllowed(false);
    NSData *data = CFBridgingRelease(value);
    if (code != errSecSuccess) return @{@"state":itemState(code)};
    NSDictionary *record = readJSON(data);
    if (![record[@"generation"] isKindOfClass:NSString.class] || ![record[@"key"] isKindOfClass:NSString.class] ||
        ![record[@"key"] length]) return @{@"state":@"unavailable"};
    return @{@"state":@"ok", @"generation":record[@"generation"], @"key":record[@"key"]};
}
static NSString *changeItemInDomain(NSString *account, NSString *previous, NSString *operation, NSString *generation,
                                    NSString *key, BOOL interactive, BOOL discovery) {
    NSDictionary *old = readItemInDomain(account, interactive, discovery);
    if (![@[@"ok",@"missing"] containsObject:old[@"state"]]) return old[@"state"];
    if (![(old[@"generation"] ?: @"") isEqual:previous]) return @"conflict";
    NSMutableDictionary *query = itemQuery(account, discovery);
    OSStatus code;
    SecKeychainSetUserInteractionAllowed(interactive);
    if ([operation isEqual:@"remove"]) {
        code = SecItemDelete((__bridge CFDictionaryRef)query);
    } else {
        NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"key":key,@"generation":generation} options:0 error:nil];
        NSDictionary *changes = @{(__bridge id)kSecValueData:data};
        if ([old[@"state"] isEqual:@"missing"]) {
            [query addEntriesFromDictionary:changes];
            code = SecItemAdd((__bridge CFDictionaryRef)query,NULL);
        } else code = SecItemUpdate((__bridge CFDictionaryRef)query,(__bridge CFDictionaryRef)changes);
    }
    SecKeychainSetUserInteractionAllowed(false);
    return itemState(code);
}

static inline NSDictionary *readItem(NSString *account, BOOL interactive) {
    return readItemInDomain(account, interactive, NO);
}

static inline NSString *changeItem(NSString *account, NSString *previous, NSString *operation, NSString *generation,
                                   NSString *key, BOOL interactive) {
    return changeItemInDomain(account, previous, operation, generation, key, interactive, NO);
}
