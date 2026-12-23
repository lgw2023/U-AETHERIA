#pragma once
#import <Cocoa/Cocoa.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <sys/stat.h>
#import <sys/mman.h>
#import <fcntl.h>
#import <unistd.h>

static constexpr NSUInteger stageLimit = 96u << 20;
static NSString *const importedName = @"ImportedStage.bundledata";
static NSString *const stageHelp = @"点「导入角色包…」，只选 .avatar 文件。同名的 .avatar.sig 留在同一文件夹。也可稍后点菜单栏的小鱼导入。";

// Take a bounded snapshot from one regular file. Do not follow a substituted
// symlink or block on a pipe in an untrusted download directory.
static NSData *stageBytes(NSString *path, NSUInteger limit) {
    int fd = open(path.fileSystemRepresentation,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat st;
    NSData *data = nil;
    if (!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size > 0 && (uint64_t)st.st_size <= limit) {
        // Snapshot into anonymous pages. A mutable file mapping would allow
        // replacement after verification. Unmap large inputs on release instead
        // of parking a whole archive in the allocator's large-block cache.
        size_t size = st.st_size;
        if (size < (1u << 20)) {
            NSMutableData *small = [NSMutableData dataWithLength:size];
            if (read(fd,small.mutableBytes,size) == st.st_size) data = small;
        } else {
            void *bytes = mmap(nullptr,size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0);
            if (bytes != MAP_FAILED) {
                if (read(fd,bytes,size) == st.st_size)
                    data = [[NSData alloc] initWithBytesNoCopy:bytes length:size
                        deallocator:^(void *p, NSUInteger n) { munmap(p,n); }];
                else munmap(bytes,size);
            }
        }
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
    if (!pub || data.length < 80 || data.length > stageLimit || (memcmp(data.bytes,"C03METAL",8) &&
        memcmp(data.bytes,"FLOATMT1",8) && memcmp(data.bytes,"AVATAR-STUDIO/1\n",16)) ||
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

static NSFileHandle *stageHandle(NSData *data) {
    if (!data.length) return nil;
    FILE *file = tmpfile();
    if (!file) return nil;
    NSFileHandle *verified = nil;
    if (fwrite(data.bytes,1,data.length,file) == data.length && !fseek(file,0,SEEK_SET)) {
        int fd = fcntl(fileno(file), F_DUPFD_CLOEXEC, 0);
        if (fd >= 0) verified = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES];
    }
    fclose(file);
    return verified;
}

static NSString *stageID(NSData *data) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes,(CC_LONG)data.length,digest);
    NSMutableString *key = [NSMutableString string];
    for (auto b : digest) [key appendFormat:@"%02x",b];
    return key;
}

// Preserve the P8 atomic format: one DER length byte, detached signature, archive.
static NSData *stagePair(NSData *data, NSData *sig) {
    if (!data.length || !sig.length || sig.length>128) return nil;
    uint8_t n = sig.length;
    NSMutableData *pair = [NSMutableData dataWithBytes:&n length:1];
    [pair appendData:sig];
    [pair appendData:data];
    return pair;
}
static NSData *stagePayload(NSData *pub, NSData *pair) {
    if (!pair.length || pair.length > stageLimit+129) return nil;
    NSUInteger n = ((const uint8_t *)pair.bytes)[0];
    if (!n || n>128 || pair.length<=1+n) return nil;
    NSData *sig = [pair subdataWithRange:NSMakeRange(1,n)];
    NSData *data = [pair subdataWithRange:NSMakeRange(1+n,pair.length-1-n)];
    return authenticStage(pub,data,sig) ? data : nil;
}

static NSString *stagePath(NSString *root, NSString *key) {
    return [root stringByAppendingPathComponent:[NSString stringWithFormat:@"Avatar-%@.bundledata",key]];
}

static NSData *installedPair(NSString *root) {
    NSString *path = [root stringByAppendingPathComponent:importedName];
    struct stat st;
    if (!lstat(path.fileSystemRepresentation,&st) || errno != ENOENT) return stageBytes(path,stageLimit+129);
    path = [root stringByAppendingPathComponent:@"stage.avatar"];
    return stagePair(stageBytes(path,stageLimit),stageBytes([path stringByAppendingPathExtension:@"sig"],128));
}

typedef BOOL (^StageCheck)(NSData *pair);
static NSFileHandle *verifiedStage(NSString *root, NSData *pub, NSString **status, NSString **key = nullptr,
                                   StageCheck preflight = nil) {
    if (!pub) {
        *status = @"当前应用缺少有效的角色发行公钥，暂时只能聊天。请获取带公钥的完整版本。";
        return nil;
    }
    // A detached sibling already has its own bounded snapshot. Only build a
    // combined archive if the FLOAT preflight actually needs one.
    NSString *archive = [root stringByAppendingPathComponent:importedName];
    struct stat st;
    NSData *pair = nil, *data = nil, *sig = nil;
    if (lstat(archive.fileSystemRepresentation,&st) && errno == ENOENT) {
        NSString *path = [root stringByAppendingPathComponent:@"stage.avatar"];
        data = stageBytes(path,stageLimit);
        sig = stageBytes([path stringByAppendingPathExtension:@"sig"],128);
        if (!authenticStage(pub,data,sig)) data = nil;
    } else {
        pair = stageBytes(archive,stageLimit+129);
        data = stagePayload(pub,pair);
    }
    *status = (pair || sig) ? @"角色包格式或签名验证失败。请重新导入配套文件。" : @"还没添加可用的桌宠外观，仍可聊天。";
    if (!data) return nil;
    if (preflight && !memcmp(data.bytes,"FLOATMT1",8) && !preflight(pair ?: stagePair(data,sig))) {
        *status = @"角色包未通过 Metal 检查，仍可聊天。";
        return nil;
    }
    NSFileHandle *file = stageHandle(data);
    if (file && key) *key = stageID(data);
    *status = file ? @"桌宠外观已验证。" : @"已验签，临时空间不足，无法加载桌宠。";
    return file;
}

// The old active pair remains authoritative until the candidate has passed
// signature, identity and renderer checks and both library writes succeeded.
static NSString *activateStage(NSString *root, NSData *pub, NSData *pair, NSString *expected,
                               StageCheck check, NSFileHandle **snapshot, NSString **selected) {
    NSData *data = stagePayload(pub,pair);
    if (!data) return @"角色包格式或签名不匹配。";
    NSString *key = stageID(data);
    if (expected && ![expected isEqual:key]) return @"角色包内容已更改，请重新导入。";
    if (check && !check(pair)) return @"角色包未通过 Metal 渲染检查。";
    NSFileHandle *file = stageHandle(data);
    if (!file) return @"未能创建临时快照。";
    NSString *failure = @"无法保存角色包，请检查磁盘空间和资料目录。";
    @autoreleasepool {
        NSData *old = installedPair(root);
        NSData *previous = stagePayload(pub,old);
        if (previous && ![old writeToFile:stagePath(root,stageID(previous)) options:NSDataWritingAtomic error:nil])
            return failure;
    }
    if (![pair writeToFile:stagePath(root,key) options:NSDataWritingAtomic error:nil] ||
        ![pair writeToFile:[root stringByAppendingPathComponent:importedName] options:NSDataWritingAtomic error:nil])
        return failure;
    if (snapshot) *snapshot = file;
    if (selected) *selected = key;
    return nil;
}

static NSString *importStage(NSString *root, NSData *pub, NSString *path, StageCheck check = nil,
                             NSFileHandle **snapshot = nullptr, NSString **selected = nullptr) {
    if (![path.pathExtension.lowercaseString isEqual:@"avatar"]) return @"请选择 .avatar 文件。";
    NSData *data = stageBytes(path,stageLimit);
    if (!data) return @"请使用已下载到本机的普通文件，大小不超过 96 MiB。";
    NSData *sig = stageBytes([path stringByAppendingPathExtension:@"sig"],128);
    if (!sig) return @"缺少同目录下的 .avatar.sig 签名。";
    NSString *key = nil;
    NSString *error = activateStage(root,pub,stagePair(data,sig),nil,check,snapshot,&key);
    if (!error) {
        if (selected) *selected = key;
        [path.lastPathComponent.stringByDeletingPathExtension writeToFile:
            [stagePath(root,key) stringByAppendingString:@".name"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
    }
    return error;
}

static NSString *chooseStage(void) {
    NSOpenPanel *picker = [NSOpenPanel openPanel];
    picker.title = @"导入角色包";
    picker.message = stageHelp;
    picker.prompt = @"验证并导入";
    picker.allowsMultipleSelection = NO;
    picker.canChooseDirectories = NO;
    picker.resolvesAliases = NO;
    if ([picker runModal] != NSModalResponseOK) return nil;
    return picker.URL.path;
}
