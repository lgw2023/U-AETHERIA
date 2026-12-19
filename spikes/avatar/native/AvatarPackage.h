#pragma once
#import <Cocoa/Cocoa.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <sys/stat.h>
#import <fcntl.h>
#import <unistd.h>

static constexpr NSUInteger stageLimit = 96u << 20;
static NSString *const importedName = @"ImportedStage.bundledata";
static NSString *const stageHelp = @"请向角色发布方获取已签名的角色包。将 .avatar 和同名的 .avatar.sig 放在同一文件夹，导入时选择 .avatar 文件。也可以稍后从菜单栏的小鱼图标导入。";

// Take a bounded snapshot from one regular file. Do not follow a substituted
// symlink or block on a pipe in an untrusted download directory.
static NSData *stageBytes(NSString *path, NSUInteger limit) {
    int fd = open(path.fileSystemRepresentation,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat st;
    NSMutableData *data = nil;
    if (!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size > 0 && (uint64_t)st.st_size <= limit) {
        data = [NSMutableData dataWithLength:st.st_size];
        if (read(fd,data.mutableBytes,data.length) != st.st_size) data = nil;
    }
    close(fd);
    return data;
}

static NSData *stageRoot(NSString *resources, NSDictionary *trust) {
    if (![@[@"release",@"acceptance"] containsObject:trust[@"channel"] ?: @""]) return nil;
    NSData *pub = stageBytes([resources stringByAppendingPathComponent:@"Avatar.p256"],65);
    if (pub.length != 65 || ((const uint8_t *)pub.bytes)[0] != 4) return nil;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(pub.bytes,(CC_LONG)pub.length,digest);
    NSMutableString *hex = [NSMutableString string];
    for (auto b : digest) [hex appendFormat:@"%02x",b];
    return [hex isEqual:trust[@"sha256"]] ? pub : nil;
}

static BOOL authenticStage(NSData *pub, NSData *data, NSData *sig) {
    if (!pub || data.length < 80 || data.length > stageLimit || memcmp(data.bytes,"C03METAL",8) ||
        !sig.length || sig.length > 128) return NO;
    NSDictionary *attrs = @{(__bridge id)kSecAttrKeyType:(__bridge id)kSecAttrKeyTypeECSECPrimeRandom,
                            (__bridge id)kSecAttrKeyClass:(__bridge id)kSecAttrKeyClassPublic};
    SecKeyRef key = SecKeyCreateWithData((__bridge CFDataRef)pub, (__bridge CFDictionaryRef)attrs, nil);
    if (!key) return NO;
    BOOL ok = SecKeyVerifySignature(key,kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
                                   (__bridge CFDataRef)data,(__bridge CFDataRef)sig,nil);
    CFRelease(key);
    return ok;
}

// A single atomic replacement keeps the previous installation usable if
// import fails. Format: one byte DER length, detached DER, original archive.
static NSString *importStage(NSString *root, NSData *pub, NSString *path) {
    if (![path.pathExtension.lowercaseString isEqual:@"avatar"]) return @"请选择扩展名为 .avatar 的角色包。";
    NSData *data = stageBytes(path,stageLimit);
    if (!data) return @"无法读取角色包。请选择已下载到本机的普通文件，大小不超过 96 MiB。";
    NSData *sig = stageBytes([path stringByAppendingPathExtension:@"sig"],128);
    if (!sig) return @"未能读取同目录下的配套签名。请保留完整文件名，例如 stage.avatar.sig。";
    if (!authenticStage(pub,data,sig)) return @"角色包格式或签名不匹配。请从发布方重新获取配套文件。";
    uint8_t n = sig.length;
    NSMutableData *pair = [NSMutableData dataWithBytes:&n length:1];
    [pair appendData:sig];
    [pair appendData:data];
    if (![pair writeToFile:[root stringByAppendingPathComponent:importedName] options:NSDataWritingAtomic error:nil])
        return @"未能保存角色包。请检查磁盘空间和资料目录写入权限。";
    return nil;
}

static NSFileHandle *verifiedStage(NSString *root, NSData *pub, NSString **status) {
    if (!pub) {
        *status = @"当前应用缺少有效的角色发行公钥，暂时只能聊天。请获取带公钥的完整版本。";
        return nil;
    }
    NSString *path = [root stringByAppendingPathComponent:importedName];
    struct stat st;
    NSData *data = nil, *sig = nil;
    if (!lstat(path.fileSystemRepresentation,&st) || errno != ENOENT) {
        NSData *pair = stageBytes(path,stageLimit+129);
        if (pair.length) {
            NSUInteger n = ((const uint8_t *)pair.bytes)[0];
            if (n && n <= 128 && pair.length > 1+n) {
                sig = [pair subdataWithRange:NSMakeRange(1,n)];
                data = [pair subdataWithRange:NSMakeRange(1+n,pair.length-1-n)];
            }
        }
    } else {
        path = [root stringByAppendingPathComponent:@"stage.avatar"];
        data = stageBytes(path,stageLimit);
        sig = stageBytes([path stringByAppendingPathExtension:@"sig"],128);
        if (!data || !sig) {
            *status = data ? @"角色包缺少可读的 stage.avatar.sig 签名。" : @"尚未找到可读取的角色包，仍可聊天。";
            return nil;
        }
    }
    *status = @"角色包格式或签名验证失败。请重新导入发布方提供的配套文件。";
    if (!authenticStage(pub,data,sig)) return nil;
    *status = @"已验签，临时空间不足，无法加载桌宠。";
    FILE *file = tmpfile();
    if (!file) return nil;
    NSFileHandle *verified = nil;
    if (fwrite(data.bytes,1,data.length,file) == data.length && !fseek(file,0,SEEK_SET)) {
        int fd = fcntl(fileno(file), F_DUPFD_CLOEXEC, 0);
        if (fd >= 0) verified = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES];
    }
    fclose(file);
    if (verified) *status = @"角色包签名已验证。";
    return verified;
}

static BOOL chooseStage(NSString *root, NSData *pub) {
    NSOpenPanel *picker = [NSOpenPanel openPanel];
    picker.title = @"导入角色包";
    picker.message = stageHelp;
    picker.prompt = @"验证并导入";
    picker.allowsMultipleSelection = NO;
    picker.canChooseDirectories = NO;
    picker.resolvesAliases = NO;
    if ([picker runModal] != NSModalResponseOK) return NO;
    NSString *error = importStage(root,pub,picker.URL.path);
    if (!error) return YES;
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"未导入角色包";
    alert.informativeText = error;
    [alert runModal];
    return NO;
}
