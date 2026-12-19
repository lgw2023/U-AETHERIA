// Generate an ephemeral signer in memory. No release or acceptance key is needed.
#import "AvatarPackage.h"
#include <cassert>

int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc==2);
        NSString *root = @(argv[1]), *message = nil;
        auto attrs = @{(__bridge id)kSecAttrKeyType:(__bridge id)kSecAttrKeyTypeECSECPrimeRandom,
                       (__bridge id)kSecAttrKeySizeInBits:@256};
        SecKeyRef signer = SecKeyCreateRandomKey((__bridge CFDictionaryRef)attrs,nil);
        assert(signer);
        SecKeyRef key = SecKeyCopyPublicKey(signer);
        NSData *pub = CFBridgingRelease(SecKeyCopyExternalRepresentation(key,nil));
        CFRelease(key);
        assert([pub writeToFile:[root stringByAppendingPathComponent:@"Avatar.p256"] atomically:YES]);
        assert(!stageRoot(root,@{@"channel":@"release",@"sha256":@"wrong"}));
        assert(!verifiedStage(root,nil,&message));
        assert(!verifiedStage(root,pub,&message));
        NSString *path = [root stringByAppendingPathComponent:@"stage.avatar"];
        NSString *sigPath = [path stringByAppendingPathExtension:@"sig"];
        NSMutableData *body = [NSMutableData dataWithLength:80];
        memcpy(body.mutableBytes,"C03METAL",8);
        assert([body writeToFile:path atomically:YES]);
        assert(importStage(root,pub,path));
        NSData *sig = CFBridgingRelease(SecKeyCreateSignature(signer,kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
                                                               (__bridge CFDataRef)body,nil));
        CFRelease(signer);
        assert([sig writeToFile:sigPath atomically:YES]);
        assert(verifiedStage(root,pub,&message));
        assert(!importStage(root,pub,path));
        NSFileHandle *snapshot = verifiedStage(root,pub,&message);
        assert(snapshot);
        ((uint8_t *)body.mutableBytes)[79] = 1;
        assert([body writeToFile:path atomically:YES]);
        assert(importStage(root,pub,path)); // rejected replacement preserves the installation
        assert(verifiedStage(root,pub,&message));
        NSString *saved = [root stringByAppendingPathComponent:importedName];
        assert([body writeToFile:saved atomically:YES]);
        assert(!verifiedStage(root,pub,&message));
        assert(!unlink(saved.fileSystemRepresentation));
        assert(!verifiedStage(root,pub,&message));
        assert(!unlink(path.fileSystemRepresentation));
        assert(!symlink(sigPath.fileSystemRepresentation,path.fileSystemRepresentation));
        assert(!stageBytes(path,stageLimit));
        ((uint8_t *)body.mutableBytes)[79] = 0;
        assert([[snapshot readDataToEndOfFile] isEqual:body]);
        puts("verified missing root, pin mismatch, pair, replacement, tamper, symlink and snapshot");
    }
}
