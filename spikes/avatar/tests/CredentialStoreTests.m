// Build twice (normal + PET_INSTRUMENTATION). Only the parent creates a fresh random account.
#import <Foundation/Foundation.h>
#import <Security/Security.h>

static NSDictionary *readJSON(NSData *data) {
    return [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
}
#import "../local_app/Keychain.h"

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2) return 2;
#ifdef PET_INSTRUMENTATION
        NSString *account = [NSString stringWithUTF8String:argv[1]];
        return [readItem(account, NO)[@"state"] isEqual:@"missing"] &&
            [readItemInDomain(account, NO, YES)[@"state"] isEqual:@"missing"] ? 0 : 1;
#else
        NSString *account = [@"test." stringByAppendingString:NSUUID.UUID.UUIDString];
        NSString *first = NSUUID.UUID.UUIDString, *second = NSUUID.UUID.UUIDString;
        NSString *k1 = NSUUID.UUID.UUIDString, *k2 = NSUUID.UUID.UUIDString;
        if (![readItem(account, NO)[@"state"] isEqual:@"missing"]) return 3;
        if (![changeItem(account,@"",@"save",first,k1,NO) isEqual:@"ok"]) return 4;
        int result = 1;
        BOOL discoveryCreated = NO;
        @try {
            if (![readItemInDomain(account, NO, YES)[@"state"] isEqual:@"missing"] ||
                ![changeItemInDomain(account,@"",@"save",first,k1,NO,YES) isEqual:@"ok"]) return 14;
            discoveryCreated = YES;
            NSTask *probe = [NSTask new];
            probe.executableURL = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]];
            probe.arguments = @[account];
            if (![probe launchAndReturnError:nil]) return 5;
            [probe waitUntilExit];
            if (probe.terminationStatus != 0) return 6;
            if (![readItem(account,NO)[@"key"] isEqual:k1]) return 7;
            if (![changeItem(account,@"",@"save",second,k2,NO) isEqual:@"conflict"]) return 8;
            if (![changeItem(account,first,@"save",second,k2,NO) isEqual:@"ok"]) return 9;
            if (![changeItem(account,first,@"remove",NSUUID.UUID.UUIDString,@"",NO) isEqual:@"conflict"]) return 10;
            if (![readItem(account,NO)[@"key"] isEqual:k2] ||
                ![readItemInDomain(account,NO,YES)[@"key"] isEqual:k1]) return 11;
            if (![itemState(errSecUserCanceled) isEqual:@"cancelled"] ||
                ![itemState(errSecNotAvailable) isEqual:@"unavailable"] ||
                ![itemState(errSecInteractionNotAllowed) isEqual:@"interaction_required"] ||
                ![itemState(errSecInvalidOwnerEdit) isEqual:@"owner_edit"] ||
                ![itemState(errSecAuthFailed) isEqual:@"denied"]) return 12;
            result = 0;
        } @finally {
            if (discoveryCreated && ![changeItemInDomain(account,first,@"remove",second,@"",NO,YES) isEqual:@"ok"])
                result = 15;
            NSDictionary *item = readItem(account, NO);
            if (![changeItem(account,item[@"generation"],@"remove",NSUUID.UUID.UUIDString,@"",NO) isEqual:@"ok"] ||
                ![readItem(account,NO)[@"state"] isEqual:@"missing"]) result = 13;
        }
        if (!result) puts("Keychain add/read/update/delete, stale writes, namespace isolation: passed. Injected OSStatus mapping: passed.");
        return result;
#endif
    }
}
